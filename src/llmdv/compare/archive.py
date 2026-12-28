"""Read finished runs back out of the place `--remote-output` put them.

The sinks are write-only by design: a run publishes and forgets. Comparison needs the opposite,
so this adds the two reads it takes -- which runs exist for a profile, and what one of them
found -- without giving the sinks a general read surface nobody else wants.

Layout is the one `publish` writes: `<prefix>/<profile>/<run-id>/results.jsonl`. Run ids begin
with a UTC timestamp, so lexical order is chronological and "the previous run" is a sort away.
"""

from __future__ import annotations

import difflib
import json
from pathlib import Path

from ..http.redact import scrub
from ..log.setup import get_logger
from ..output import manifest
from ..output.paths import UnsafeName as UnsafeName
from ..output.paths import contained_path, safe
from ..output.remote import UnsupportedRemote, parse_remote_uri
from ..results.read import OUTCOMES, UnreadableSchema, check_schema

log = get_logger("compare.archive")


class NoSuchRun(Exception):
    pass


class InvalidRun(Exception):
    """Results cannot support a comparison because a record is malformed."""


class ArchiveUnreadable(Exception):
    """The store holding the runs cannot be read: the operator's environment, not the runs."""


def _s3(target, patience=None):
    """A sink for reading. Advisory by default: a comparison is worth a few seconds, not a
    nightly's patience, and the job must not sit on a flapping store to enrich a report."""
    from ..output.remote import GLANCE
    from ..output.s3 import S3Sink

    return S3Sink(target, patience or GLANCE)


def list_runs(uri: str, profile: str) -> list[str]:
    """Completely published run ids for one profile, oldest first."""
    profile = safe(profile, "profile name")
    target = parse_remote_uri(uri)
    if target.scheme == "file":
        base = Path(target.location) / profile
        try:
            if not base.is_dir():
                return []
            return sorted(
                d.name
                for d in base.iterdir()
                if (d / "results.jsonl").is_file() and (d / manifest.FILENAME).is_file()
            )
        except OSError as exc:
            raise ArchiveUnreadable(_unreadable(f"list runs under {uri}", exc)) from exc
    if target.scheme == "s3":
        # Results may arrive before another upload fails. Only the manifest, published last,
        # marks a complete publication; require both files under the same immediate run id.
        from ..output.s3 import sdk_errors

        try:
            keys = set(_s3(target).list_keys(profile))
        except sdk_errors() as exc:
            raise ArchiveUnreadable(_unreadable(f"list runs under {uri}", exc)) from exc
        names = {rest.rsplit("/", 1)[0] for rest in keys if rest.endswith("/results.jsonl")}
        return sorted(n for n in names if n and "/" not in n and f"{n}/{manifest.FILENAME}" in keys)
    raise UnsupportedRemote(f"cannot read runs from {target.scheme}://")


def _unreadable(action: str, exc: Exception) -> str:
    return scrub(f"cannot {action}: {type(exc).__name__}: {exc}")


def _not_found(exc: Exception) -> bool:
    """Whether a store's error says the object is not there, rather than that it cannot be read."""
    error = (getattr(exc, "response", None) or {}).get("Error") or {}
    return str(error.get("Code")) in {"NoSuchKey", "NotFound", "404"}


def read_results(uri: str, profile: str, run_id: str) -> list[dict]:
    """One run's results.jsonl, as records.

    A run that is not there is NoSuchRun. A file that is there and cannot be read, or is not
    text, is ArchiveUnreadable: the store or its permissions, not the run."""
    profile = safe(profile, "profile name")
    run_id = safe(run_id, "run id")
    target = parse_remote_uri(uri)
    name = f"{profile}/{run_id}/results.jsonl"
    try:
        if target.scheme == "file":
            path = Path(target.location) / profile / run_id / "results.jsonl"
            if not path.is_file():
                raise NoSuchRun(f"no results.jsonl for {profile}/{run_id} under {uri}")
            text = path.read_text(encoding="utf-8")
        elif target.scheme == "s3":
            from ..output.s3 import sdk_errors

            try:
                text = _s3(target).get_bytes(profile, run_id, "results.jsonl").decode("utf-8")
            except sdk_errors() as exc:
                if _not_found(exc):
                    raise NoSuchRun(f"no results.jsonl for {profile}/{run_id} under {uri}") from exc
                raise
        else:
            raise UnsupportedRemote(f"cannot read runs from {target.scheme}://")
    except (NoSuchRun, UnsupportedRemote):
        raise
    except Exception as exc:  # noqa: BLE001 -- OSError, UnicodeError, or whatever the SDK raises
        raise ArchiveUnreadable(_unreadable(f"read {name} under {uri}", exc)) from exc
    return _records(text, run_id, name)


def read_local_results(run_dir: Path) -> list[dict]:
    """Read the finishing run strictly, even before its publication has completed."""
    path = run_dir / "results.jsonl"
    if not path.is_file():
        return []
    return _records(path.read_text(encoding="utf-8"), run_dir.name, str(path))


def _records(text: str, run_id: str, source: str) -> list[dict]:
    """Reject partial or malformed input instead of comparing a silently reduced set.
    `source` names the file in the refusal of a schema this llmdv cannot read."""
    records = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        where = f"run {run_id}, line {line_number}"
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise InvalidRun(f"{where}: invalid JSON") from exc
        if not isinstance(record, dict) or record.get("outcome") not in OUTCOMES:
            raise InvalidRun(f"{where}: expected a result with outcome pass, fail, skip or error")
        try:
            check_schema(record, f"{source}, line {line_number}")
        except UnreadableSchema as exc:
            raise InvalidRun(str(exc)) from exc
        records.append(record)
    return records


class EmptyRun(Exception):
    """A run that recorded no results. Not a comparison, and never a clean one."""


def require_records(records: list[dict], run_id: str) -> list[dict]:
    """Zero cases is not a pass.

    A run can record nothing for reasons that have nothing to do with the fleet: an OOM kill, a
    selector that matched no cases, a preflight failure. Compared against a healthy run every
    case simply vanishes, and without this guard that renders as "unchanged, nothing failing"
    with a clean exit -- a green verdict over an empty set, which is the worst thing this tool
    could say. `banner.finish` refuses the same shape for the same reason.
    """
    if not records:
        raise EmptyRun(f"run {run_id} recorded no results; there is nothing to compare")
    return records


def pick_baseline(runs: list[str], exclude: str | None = None, baseline: str | None = None) -> str:
    """The archive run to compare a just-finished run against.

    `exclude` is the finishing run's own id: if it is already in the archive -- a rerun, or a
    comparison made after publishing -- comparing it to itself would report a clean diff and
    hide whatever actually changed.
    """
    candidates = [run for run in runs if run != exclude]
    if baseline:
        if baseline not in candidates:
            raise NoSuchRun(f"baseline run {baseline!r} not found in the archive")
        return baseline
    if not candidates:
        raise NoSuchRun("the archive holds no earlier run of this profile")
    return candidates[-1]


def pick_window(
    runs: list[str], exclude: str | None = None, baseline: str | None = None, size: int = 1
) -> list[str]:
    """The runs to judge a finishing run against, oldest first.

    One run by default: the comparison answers "what changed since last time", and the most
    recent run is what "last time" means. A larger window trades that directness for tolerance
    of a flaky case, and is worth setting once a profile has a flake worth tolerating.

    An explicit baseline pins a single comparison point and ignores the window: when somebody
    names the run from before a rollout, they mean that run, not a consensus around it.
    """
    candidates = [run for run in runs if run != exclude]
    if baseline:
        if baseline not in candidates:
            raise NoSuchRun(f"baseline run {baseline!r} not found in the archive")
        return [baseline]
    if not candidates:
        raise NoSuchRun("the archive holds no earlier run of this profile")
    return candidates[-max(1, size) :]


def pick_pair(runs: list[str], baseline: str | None = None) -> tuple[str, str]:
    """The two runs to compare: a named baseline and the latest, or the latest two.

    Refuses rather than guesses when there is only one run. A comparison against nothing is not
    a clean bill of health, and reporting it as one is how a first run gets mistaken for a pass.
    """
    if not runs:
        raise NoSuchRun("no runs found for that profile")
    if baseline:
        if baseline not in runs:
            raise NoSuchRun(f"baseline run {baseline!r} not found")
        if baseline == runs[-1]:
            raise NoSuchRun(f"baseline {baseline!r} is the latest run; nothing to compare it to")
        return baseline, runs[-1]
    if len(runs) < 2:
        raise NoSuchRun(f"only one run exists ({runs[0]}); nothing to compare it to")
    return runs[-2], runs[-1]


PROFILE_FILE = "profile.used.yaml"
NIGHTLY_TRIGGER = "nightly"


def read_outcome(uri: str, profile: str, run_id: str) -> dict | None:
    """A run's outcome.json as published, or None when it is genuinely absent.

    A present outcome that cannot be read is an archive/environment failure, not a legacy run.
    """
    profile = safe(profile, "profile name")
    run_id = safe(run_id, "run id")
    target = parse_remote_uri(uri)
    if target.scheme == "file":
        path = Path(target.location) / profile / run_id / "outcome.json"
        if not path.exists():
            return None
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 -- filesystem and JSON failures are environment errors
            raise ArchiveUnreadable(_unreadable(f"read {path}", exc)) from exc
        if not isinstance(body, dict):
            raise ArchiveUnreadable(f"{path} is not a JSON object")
        return body
    if target.scheme == "s3":
        from ..output.s3 import sdk_errors

        try:
            text = _s3(target).get_bytes(profile, run_id, "outcome.json").decode("utf-8")
        except sdk_errors() as exc:
            if _not_found(exc):
                return None
            raise ArchiveUnreadable(
                _unreadable(f"read {profile}/{run_id}/outcome.json", exc)
            ) from exc
        except Exception as exc:  # noqa: BLE001 -- decoding and transport failures are unreadable
            raise ArchiveUnreadable(
                _unreadable(f"read {profile}/{run_id}/outcome.json", exc)
            ) from exc
        try:
            body = json.loads(text)
        except Exception as exc:  # noqa: BLE001 -- malformed published metadata is unreadable
            raise ArchiveUnreadable(
                _unreadable(f"read {profile}/{run_id}/outcome.json", exc)
            ) from exc
        if not isinstance(body, dict):
            raise ArchiveUnreadable(f"{profile}/{run_id}/outcome.json is not a JSON object")
        return body
    return None


def read_trigger(uri: str, profile: str, run_id: str) -> str | None:
    """Read a run's trigger label, or None when its outcome cannot identify one."""
    labels = (read_outcome(uri, profile, run_id) or {}).get("labels", {})
    return labels.get("trigger") if isinstance(labels, dict) else None


def read_identity(uri: str, profile: str, run_id: str) -> dict | None:
    identity = (read_outcome(uri, profile, run_id) or {}).get("identity")
    return identity if isinstance(identity, dict) and identity else None


def baseline_identity(uri: str, profile: str, run_id: str) -> dict | None:
    """The identity an automatic baseline is matched on, or None when the run cannot be one.

    A run that gave up on an ingress has skips where verdicts should be, so a later failure
    would not read as new against it. `--baseline` can still name it.
    """
    body = read_outcome(uri, profile, run_id) or {}
    if body.get("unreachable"):
        log.info("not using %s as a baseline: an ingress stopped answering in it", run_id)
        return None
    identity = body.get("identity")
    return identity if isinstance(identity, dict) and identity else None


def read_stack(uri: str, profile: str, run_id: str) -> dict:
    """The stack block a published run recorded, or an empty one for runs that predate it."""
    stack = (read_outcome(uri, profile, run_id) or {}).get("stack")
    return stack if isinstance(stack, dict) else {}


def read_profile(uri: str, profile: str, run_id: str) -> str | None:
    """The profile a run was driven with, as it was published beside the results.

    Returns None rather than raising: knowing a profile changed is already useful, and failing
    to fetch the old one must not cost the comparison.
    """
    profile = safe(profile, "profile name")
    run_id = safe(run_id, "run id")
    target = parse_remote_uri(uri)
    try:
        if target.scheme == "file":
            path = Path(target.location) / profile / run_id / PROFILE_FILE
            return path.read_text(encoding="utf-8") if path.is_file() else None
        if target.scheme == "s3":
            return _s3(target).get_bytes(profile, run_id, PROFILE_FILE).decode("utf-8")
    except Exception:  # noqa: BLE001 -- advisory; the drift warning stands without it
        return None
    return None


def declaration_diff(before: str | None, after: str | None, cap: int = 12) -> list[str]:
    """What actually changed between two profiles, comments and blank lines ignored.

    "The profile changed" leaves a reader to find the difference themselves, and a single
    tightened declaration can explain an entire delta -- adding one surface to a profile
    explained every case that moved, in one line.
    """
    if not before or not after:
        return []

    def meaningful(text: str) -> list[str]:
        return [
            line.rstrip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]

    changed = [
        line
        for line in difflib.unified_diff(meaningful(before), meaningful(after), lineterm="", n=0)
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    ]
    return changed[:cap] + ([f"… and {len(changed) - cap} more"] if len(changed) > cap else [])


def publish_one(uri: str, profile: str, run_id: str, path: Path) -> str:
    """Upload a single file into a run that has already been published.

    `llmdv job` hands `--remote-output` to the verify child, so the run uploads itself inside that
    process and `publish_run` afterwards is only a fallback. Anything the job writes once verify
    has returned -- the comparison, for instance -- therefore misses the upload entirely and
    lives only in a pod's temporary directory. This puts that one file where the rest of the run
    already is. Raises; the caller decides whether losing it matters.
    """
    profile = safe(profile, "profile name")
    run_id = safe(run_id, "run id")
    target = parse_remote_uri(uri)
    if target.scheme == "file":
        destination = contained_path(Path(target.location), profile, run_id, path.name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(path.read_bytes())
        return str(destination)
    if target.scheme == "s3":
        return _s3(target).put_bytes(path.read_bytes(), profile, run_id, path.name)
    raise UnsupportedRemote(f"cannot publish to {target.scheme}://")
