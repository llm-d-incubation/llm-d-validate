"""The llmdv pytest plugin: fixtures, the ingress matrix, skip classification, reporting.

Registered through a `pytest11` entry point, so `pytest --llmdv-profile=... -m contract` behaves
exactly like `llmdv verify`. The CLI is an ergonomic wrapper, never a gatekeeper -- which also
means debugging the suite with native pytest, `-x` and `--pdb` stays available.

Two things here carry design weight.

**The ingress matrix is a parametrisation**, with the ingress id as the parameter id. That is
what makes `-k litellm` collapse the matrix to one column for free, and it is what lets the
same logical case run through every layer unchanged -- the precondition for attribution
meaning anything.

**Skips are classified, not bare.** `undeclared` (the fleet does not expose it),
`not_implemented` (llmdv cannot drive it yet), `requires_instrumentation` and `requires_load`
are four different facts. Collapsing them into one grey cell makes a matrix read as coverage,
so the class travels into results.jsonl with every record.
"""

from __future__ import annotations

import dataclasses
import difflib
import functools
import hashlib
import json
import re
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from . import __version__, preflight
from . import surfaces as surfaces_pkg
from .assertions import samples as sampling
from .cli import style
from .evidence import FailureContext, journal
from .evidence import write as write_evidence
from .ingress import client_for, served_by, version_signals
from .log.setup import get_logger
from .output import Offloader, reference, run_prefix, whole
from .profile import known, loader, test_sets
from .profile.schema import (
    CHAT_OPTIONS,
    CHAT_REASONING_EFFORTS,
    CLIENT_SESSIONS,
    MESSAGES_CHECKS,
    MESSAGES_EFFORTS,
    MESSAGES_THINKING_MODES,
    RESPONSES_OPTIONS,
    RESPONSES_REASONING_EFFORTS,
    SCENARIO_CHECKS,
    Capabilities,
    FleetPolicy,
    Ingress,
    Model,
    Profile,
    SkipClass,
    matches_case,
)
from .results.read import read as read_results
from .results.record import ResultRecord, ResultsWriter, new_run_id
from .surfaces.base import SURFACE_FEATURES, SURFACE_PATHS, SurfaceKind

log = get_logger("plugin")

# nodeid -> live state for the case currently running, read by the reporter after the fact.
_ACTIVE: dict[str, dict[str, Any]] = {}

MARKERS = (
    "surface(name): the one API surface this case exercises",
    "surface_generic(*features): run once per drivable surface having these features",
    "case_id(id): stable identifier for this case, used as the matrix row key",
    "contract: verifies a profile declaration against reality; runs before functional suites",
    "needs(*capabilities): capabilities the case requires, skipped as undeclared when absent",
    "samples(kind, n, **bounds): the default statistical rule of the case's one check over n "
    "samples, which the profile's capabilities.samples entry for the case may override",
    "disruptive(reason): costs the fleet real work or sends deliberately malformed input; "
    "skipped where the profile declares the fleet shared",
)

# One marker per suite package, applied automatically, so the name a reader reaches for is a
# selector that works: `-m discovery` selects the discovery suite. Without these the package
# names look like markers and silently select nothing -- a narrower green run, which is worse
# than an error. A case whose case_id prefix names another suite carries that suite's marker
# too, since the prefix is what the output shows: `-m openai_chat` selects
# `openai_chat.disconnect_recovery`, which lives in `streaming/`.
SUITES_DIR = Path(__file__).parent / "suites"


@functools.cache
def suite_markers() -> tuple[str, ...]:
    """Suite package names that actually contain cases. Read once: every collected case asks."""
    if not SUITES_DIR.is_dir():
        return ()
    return tuple(
        sorted(
            d.name
            for d in SUITES_DIR.iterdir()
            if d.is_dir() and not d.name.startswith("_") and any(d.glob("test_*.py"))
        )
    )


def known_markers() -> set[str]:
    """Every marker name `-m` can legitimately name."""
    base = {marker.split("(")[0].split(":")[0].strip() for marker in MARKERS}
    return base | set(suite_markers())


def _suite_of(item: pytest.Item) -> str | None:
    """The suite package a case lives in, from its module path."""
    module = getattr(item, "module", None)
    name = getattr(module, "__name__", "") if module else ""
    parts = name.split(".")
    if "suites" in parts:
        index = parts.index("suites")
        if index + 1 < len(parts):
            return parts[index + 1]
    return None


def _prefix_of(item: pytest.Item) -> str | None:
    """The group before the first dot of a case's case_id, or None without one."""
    marker = item.get_closest_marker("case_id")
    if marker and marker.args and "." in marker.args[0]:
        return marker.args[0].split(".", 1)[0]
    return None


# The case_id prefixes allowed to differ from the package their cases live in, by package. A
# prefix is the phase heading, the marker a reader reaches for and part of the compare key, so
# moving a case or renaming its id is not free; these were reviewed and kept. A new mismatch
# fails collection: either match the package, or add it here with its reason.
PREFIX_EXCEPTIONS: dict[str, dict[str, str]] = {
    "fleet": {
        "config": "fleet config reads; a sub-area of fleet, not a suite",
        "logs": "forbidden log lines; its own phase, ordered last in PHASE_ORDER",
        "metrics": "Prometheus bounds; a sub-area of fleet, not a suite",
    },
    "streaming": {
        "anthropic_messages": "disconnect then recover, reported under the surface it breaks",
        "openai_chat": "disconnect then recover, reported under the surface it breaks",
        "openai_responses": "disconnect then recover, reported under the surface it breaks",
        "transport": "stream encoding is a transport property measured on a stream",
    },
    "tools": {
        "anthropic_messages": "parallel tool calls in the Messages grammar",
    },
    "unhappy": {
        "headers": "credential and auth header handling; a sub-area of unhappy, not a suite",
    },
}


def _check_case_prefixes(items: list[pytest.Item]) -> None:
    """A case_id prefix that differs from its package must be a reviewed exception.

    The output groups a case under its prefix and `-m` selects by package and by a prefix that
    names a suite. A prefix that drifts from both sends a case somewhere a reader does not look
    for it, so a new mismatch fails collection rather than quietly growing the list.
    """
    problems = []
    for item in items:
        suite, prefix = _suite_of(item), _prefix_of(item)
        if suite is None or prefix is None or prefix == suite:
            continue
        if prefix not in PREFIX_EXCEPTIONS.get(suite, {}):
            problems.append(f"{item.nodeid}: case_id prefix {prefix!r} in package {suite!r}")
    if problems:
        raise pytest.UsageError(
            "case_id prefix differs from its suite package: "
            + "; ".join(sorted(set(problems)))
            + ". Match the package, or add the pair to PREFIX_EXCEPTIONS in llmdv/plugin.py "
            "with the reason it is kept."
        )


# ------------------------------------------------------------------ configuration


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("llmdv", "llm-d-validate functional validation")
    group.addoption(
        "--llmdv-profile", action="store", default=None, help="path to an infra-profile YAML file"
    )
    group.addoption(
        "--llmdv-ingress",
        action="append",
        default=[],
        help="restrict to these ingress ids (repeatable; a union)",
    )
    group.addoption(
        "--llmdv-client",
        action="append",
        default=[],
        help="restrict to surfaces this client needs (repeatable; a union)",
    )
    group.addoption(
        "--llmdv-surface",
        action="append",
        default=[],
        help="restrict to these surfaces (repeatable; a union)",
    )
    group.addoption("--llmdv-test-set", action="append", default=[], help="named test set")
    group.addoption("--llmdv-all-test-sets", action="store_true", help="all profile test sets")
    group.addoption("--llmdv-full-suite", action="store_true", help="all library cases")
    group.addoption(
        "--llmdv-run-dir",
        action="store",
        default=None,
        help="run directory for results.jsonl and evidence",
    )
    group.addoption(
        "--llmdv-run-id",
        action="store",
        default=None,
        help="run id to record; `llmdv verify` passes its own so every artifact agrees",
    )
    group.addoption(
        "--llmdv-kubeconfig",
        action="store",
        default=None,
        help="kubeconfig used for read-only cluster lookups",
    )
    group.addoption(
        "--llmdv-context", action="store", default=None, help="kubeconfig context override"
    )
    group.addoption(
        "--llmdv-kube-cli", action="store", default=None, help="cluster CLI executable override"
    )
    group.addoption(
        "--llmdv-started-at",
        action="store",
        default=None,
        help="UTC start of the verification window",
    )
    group.addoption(
        "--llmdv-show-checks",
        action="store_true",
        default=False,
        help="print the recorded checks under each case (what -v turns on)",
    )
    group.addoption(
        "--llmdv-transcript-cap",
        action="store",
        type=int,
        default=None,
        help="cap a stored SSE transcript at N bytes, dropping from the middle; 0 keeps everything",
    )
    group.addoption(
        "--llmdv-artifact-sink",
        action="store",
        default=None,
        help="store oversized artifacts whole in file:// or s3://, keeping the capped local copy",
    )
    group.addoption(
        "--llmdv-evidence",
        action="store",
        default="failures",
        choices=["failures", "all"],
        help="write an evidence bundle for failures only (default) or every case",
    )
    group.addoption(
        "--llmdv-resume",
        default=None,
        help="an earlier run directory: keep its passing results and run every other case",
    )


def pytest_configure(config: pytest.Config) -> None:
    for marker in MARKERS:
        config.addinivalue_line("markers", marker)
    for suite in suite_markers():
        config.addinivalue_line("markers", f"{suite}: cases in the {suite} suite")

    # An -m expression naming a marker that does not exist selects nothing, and pytest reports
    # that as a successful run over an empty set. llmdv refuses the same shape elsewhere -- it
    # will not print PASSED over zero cases, and it rejects an unknown --llmdv-client -- so an
    # unknown marker name is a usage error here too, rather than a quietly narrower run.
    expression = (getattr(config.option, "markexpr", "") or "").strip()
    if expression:
        allowed = known_markers()
        # pytest reads `True`, `False` and `None` as marker names too, so `not True` would
        # select everything. Only the arguments of `name(key=value)` are not names.
        bare = re.sub(r"\b(?!(?:and|or|not)\()(\w+)\([^()]*\)", r"\1", expression)
        named = {
            token
            for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", bare)
            if token not in {"and", "or", "not"}
        }
        unknown = sorted(named - allowed)
        if unknown:
            raise pytest.UsageError(
                f"-m names no such marker: {', '.join(unknown)} "
                f"(known: {', '.join(sorted(allowed))}). "
                "Use -k to select by test or parameter name instead."
            )

    path = config.getoption("--llmdv-profile")
    try:
        config._llmdv_profile = loader.load(path) if path else None  # type: ignore[attr-defined]
        if config._llmdv_profile:
            errors = [
                d for d in loader.validate_models(config._llmdv_profile) if d.level == "error"
            ]
            if errors:
                raise loader.ProfileError("\n".join(map(str, errors)))
    except loader.ProfileError as exc:
        raise pytest.UsageError(str(exc)) from None
    config._llmdv_secrets = (  # type: ignore[attr-defined]
        loader.resolve_all_secrets(config._llmdv_profile) if config._llmdv_profile else {}
    )

    run_dir = config.getoption("--llmdv-run-dir")
    # Digest of the profile file as loaded. Two runs are only comparable if they were driven
    # from the same declarations, so the matrix needs this to tell "the fleet changed" from
    # "the profile changed".
    config._llmdv_profile_digest = _digest(config._llmdv_profile)  # type: ignore[attr-defined]

    config._llmdv_run_dir = Path(run_dir) if run_dir else None  # type: ignore[attr-defined]
    config._llmdv_run_id = config.getoption("--llmdv-run-id") or new_run_id()  # type: ignore[attr-defined]
    artifact_uri = config.getoption("--llmdv-artifact-sink")
    if artifact_uri:
        from .output.remote import UnsupportedRemote, parse_remote_uri

        try:
            parse_remote_uri(artifact_uri, flag="--artifact-sink")
        except UnsupportedRemote as exc:
            raise pytest.UsageError(str(exc)) from None
    config._llmdv_offloader = Offloader(  # type: ignore[attr-defined]
        artifact_uri if config._llmdv_profile else None,
        run_prefix(config._llmdv_profile.name, config._llmdv_run_id)
        if config._llmdv_profile and artifact_uri
        else "",
    )
    config._llmdv_results = None  # type: ignore[attr-defined]
    # Ingress id -> how its local connection was lost, once a case found it gone mid-run.
    config._llmdv_connection_lost = {}  # type: ignore[attr-defined]
    # Ingress id -> consecutive failed cases that never connected, and, once it stopped
    # answering, the case at which it was given up on.
    config._llmdv_strikes = {}  # type: ignore[attr-defined]
    config._llmdv_unreachable = {}  # type: ignore[attr-defined]
    if config._llmdv_run_dir:  # type: ignore[attr-defined]
        config._llmdv_run_dir.mkdir(parents=True, exist_ok=True)  # type: ignore[attr-defined]
        config._llmdv_results = ResultsWriter(  # type: ignore[attr-defined]
            config._llmdv_run_dir / "results.jsonl"  # type: ignore[attr-defined]
        )
        # Every HTTP exchange of every case, pass or fail. This is the audit trail that makes a
        # PASS checkable: without it, a green verdict is a claim with nothing behind it.
        config._llmdv_exchanges = (  # type: ignore[attr-defined]
            config._llmdv_run_dir / "exchanges.jsonl"  # type: ignore[attr-defined]
        ).open("a", encoding="utf-8", buffering=1)

    # Registered so an unredacted key can never reach a log record or an evidence file.
    from .http import redact

    redact.install_secrets(list(config._llmdv_secrets.values()))  # type: ignore[attr-defined]


def pytest_unconfigure(config: pytest.Config) -> None:
    writer = getattr(config, "_llmdv_results", None)
    if writer is not None:
        writer.close()
    handle = getattr(config, "_llmdv_exchanges", None)
    if handle is not None:
        handle.close()


# ------------------------------------------------------------------ the matrix


def _selected_ingress_ids(config: pytest.Config, profile: Profile) -> list[str]:
    chosen = config.getoption("--llmdv-ingress") or list(profile.ingress_ids)
    unknown = [item for item in chosen if item not in profile.ingress_ids]
    if unknown:
        raise pytest.UsageError(
            f"--llmdv-ingress {unknown} not in profile {profile.name!r} "
            f"(has: {', '.join(profile.ingress_ids)})"
        )
    return [item for item in profile.ingress_ids if item in chosen]


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Parametrise cases across the selected ingresses, and generic cases across surfaces."""
    if "ingress" in metafunc.fixturenames:
        _parametrise_ingress(metafunc)

    # Only a case that takes `surface` depends on one. A surface-generic module can still hold
    # surface-independent cases -- GET /v1/models, an unknown path -- and those run once.
    mark = _surface_marker(metafunc.definition)
    if mark is None or mark.name != "surface_generic" or "surface" not in metafunc.fixturenames:
        return

    unknown = set(mark.args) - SURFACE_FEATURES
    if unknown:
        raise ValueError(
            f"{metafunc.definition.nodeid}: surface_generic names unknown features "
            f"{sorted(unknown)}; known: {sorted(SURFACE_FEATURES)}"
        )
    names = drivable_surfaces(mark.args)
    if not names:
        # One skipped row that says why, where an empty parametrisation would drop the case
        # from the matrix -- and hand the reporter pytest's unserialisable NOTSET placeholder.
        reason = (
            f"[{SkipClass.NOT_IMPLEMENTED.value}] "
            f"no surface llmdv can drive has {sorted(mark.args)}"
        )
        placeholder = pytest.param(None, marks=pytest.mark.skip(reason=reason), id="no-surface")
        metafunc.parametrize("surface", [placeholder], indirect=True)
        return
    # The surface name is the id, so `-k` selects a surface the same way it selects an
    # ingress. `--surface` is exact where a name is a substring of another.
    metafunc.parametrize("surface", names, ids=names, indirect=True)


def _parametrise_ingress(metafunc: pytest.Metafunc) -> None:
    profile: Profile | None = getattr(metafunc.config, "_llmdv_profile", None)
    if profile is None:
        metafunc.parametrize("ingress", [], ids=[])
        return
    ids = _selected_ingress_ids(metafunc.config, profile)
    metafunc.parametrize(
        "ingress",
        [profile.ingress(item) for item in ids],
        ids=ids,
        # The ingress id IS the parametrisation id, so `-k router` selects one column.
        scope="session",
    )


def drivable_surfaces(features: tuple[str, ...] = ()) -> list[str]:
    """Surfaces this build can drive that have every feature asked for, in declaration order.

    Every drivable surface, not only those some ingress exposes: an ingress that does not
    expose one skips it as `undeclared` in `_gate`, which keeps the fleet gap in the matrix.
    """
    return [
        name
        for name in SURFACE_PATHS
        if name in surfaces_pkg.implemented()
        and set(features) <= surfaces_pkg.get(name).features
        and surfaces_pkg.get(name).kind
        == (SurfaceKind.RENDER if "render" in features else SurfaceKind.GENERATION)
    ]


_SURFACE_MARKERS = ("surface", "surface_generic")


def _surface_marker(node: pytest.Item) -> pytest.Mark | None:
    """The closest `surface` or `surface_generic` marker, which alone decides.

    Closest wins, as it does for any one pytest marker: a case pinned to one surface inside a
    generic module is pinned, and a generic case inside a pinned module is generic. Both on the
    same node is a contradiction, so it fails collection rather than picking one silently.
    """
    found = [
        (owner, mark)
        for owner, mark in node.iter_markers_with_node()
        if mark.name in _SURFACE_MARKERS
    ]
    if not found:
        return None
    owner, mark = found[0]
    if any(other is owner and rival.name != mark.name for other, rival in found[1:]):
        raise ValueError(f"{owner.nodeid}: marked both surface(...) and surface_generic; use one")
    return mark


def surface_of(node: pytest.Item) -> str | None:
    """The surface a case exercises: its parameter if generic, else its pinned marker."""
    callspec = getattr(node, "callspec", None)
    if callspec is not None and "surface" in callspec.params:
        return callspec.params["surface"]
    mark = _surface_marker(node)
    return mark.args[0] if mark is not None and mark.name == "surface" and mark.args else None


# Contract runs first because a stale profile makes every later verdict harder to interpret;
# discovery before the surfaces that assume the model exists. `logs` runs last, because its
# cases scan the logs everything before it produced. Everything else is alphabetical.
PHASE_ORDER = {"preflight": 0, "contract": 1, "discovery": 2, "logs": 99}


def phase_of(item: pytest.Item) -> str:
    """The suite phase a case belongs to, taken from its case_id prefix."""
    return _prefix_of(item) or Path(str(getattr(item, "fspath", ""))).parent.name or "other"


def _phase_sort_key(item: pytest.Item, order: dict[str, int] | None = None) -> tuple:
    """Order: phase, then ingress (in profile order), then case.

    Grouping by ingress inside a phase lets a reader scan one layer at a time, which is how the
    attribution question is actually asked -- "did everything pass at vllm?" rather than "did
    this one case pass everywhere?". The summary table answers the latter.

    Profile order rather than alphabetical, because a profile lists ingresses in the order a
    request traverses the stack: vllm, router, litellm. Sorting alphabetically would put
    litellm first and invert the layer ladder the output is meant to make readable.
    """
    phase = phase_of(item)
    callspec = getattr(item, "callspec", None)
    ingress_id = ""
    if callspec is not None:
        for value in callspec.params.values():
            found = getattr(value, "id", None) or getattr(value, "ingress_id", None)
            if isinstance(found, str):
                ingress_id = found
                break
    rank = (order or {}).get(ingress_id, len(order or {}))
    return (PHASE_ORDER.get(phase, len(PHASE_ORDER)), phase, rank, ingress_id, item.nodeid)


def pytest_itemcollected(item: pytest.Item) -> None:
    """Tag each case with its suite, and with the suite its case_id prefix names.

    The second marker only ever adds: `-m streaming` still selects the disconnect cases, and
    `-m openai_chat` now selects `openai_chat.disconnect_recovery` too, the group the output
    shows it under. A prefix that names no suite (`fleet`'s `config.`) adds nothing.

    Done here rather than in `pytest_collection_modifyitems` because pytest applies `-m` in a
    `modifyitems` implementation of its own; a marker added there could be added after the
    filter had already run, and would select nothing.
    """
    suite = _suite_of(item)
    if suite:
        item.add_marker(suite)
        prefix = _prefix_of(item)
        if prefix and prefix != suite and prefix in suite_markers():
            item.add_marker(prefix)


# Names `needs(...)` may use, beyond the fields on Capabilities: these two are read off the
# model rather than the capability block.
_MODEL_CAPABILITIES = frozenset({"tools", "reasoning"})

# Capabilities whose value is a closed vocabulary, so `field:value` can be checked on both
# halves. A field absent here accepts any entry.
_DECLARED_VALUES = {
    "chat_options": frozenset(CHAT_OPTIONS),
    "chat_reasoning_efforts": frozenset(CHAT_REASONING_EFFORTS),
    "client_sessions": frozenset(CLIENT_SESSIONS),
    "messages_checks": frozenset(MESSAGES_CHECKS),
    "messages_efforts": frozenset(MESSAGES_EFFORTS),
    "messages_thinking": frozenset(MESSAGES_THINKING_MODES),
    "responses_options": frozenset(RESPONSES_OPTIONS),
    "responses_reasoning_efforts": frozenset(RESPONSES_REASONING_EFFORTS),
    "scenario_checks": frozenset(SCENARIO_CHECKS),
}


def _check_capability_names(items: list[pytest.Item]) -> None:
    """A `needs(...)` name that matches nothing must be a usage error, not a silent skip.

    `_has_capability` answers False for a name it does not recognise, which is exactly what it
    answers for a fleet that has not declared the capability. So a typo in llmdv's own marker --
    `messages_check:` for `messages_checks:`, or a misspelt entry -- makes every case using it
    skip as `undeclared` on every fleet, for good, and the report looks like honest coverage.

    Checked here rather than in `_has_capability` because a case that skips earlier, for a
    surface it does not run on, never reaches that function at all.
    """
    fields = {entry.name for entry in dataclasses.fields(Capabilities)}
    unknown: set[str] = set()
    for item in items:
        for marker in item.iter_markers("needs"):
            for name in marker.args:
                if name in _MODEL_CAPABILITIES:
                    continue
                field, _, entry = name.partition(":")
                if field not in fields:
                    unknown.add(name)
                elif entry and entry not in _DECLARED_VALUES.get(field, {entry}):
                    unknown.add(name)
    if unknown:
        raise pytest.UsageError(
            f"needs() names no such capability: {', '.join(sorted(unknown))}. "
            f"Known capabilities: {', '.join(sorted(fields | _MODEL_CAPABILITIES))}."
        )


def _check_sample_rules(profile: Profile, items: list[pytest.Item]) -> None:
    """Refuse a `capabilities.samples` entry that names no statistical case, that its case's
    rule cannot take, or that leaves a rule no sample set can fail, before any request.

    The keys are checked against every collected case, before `-k` and `-m` narrow the run, so a
    valid entry for a case left out of this run is still valid. A key naming no case would
    otherwise leave the defaults in force without a word. Which bounds an entry may set
    depends on the case's rule kind, which only the case knows, so that is checked here too.
    """
    rules: dict[str, sampling.Rule] = {}
    case_ids: set[str] = set()
    for item in items:
        case = item.get_closest_marker("case_id")
        if not (case and case.args):
            continue
        case_ids.add(case.args[0])
        marker = item.get_closest_marker("samples")
        if marker is not None:
            rules[case.args[0]] = sampling.Rule(*marker.args, **marker.kwargs)
    problems: set[str] = set()
    for case_id, rule in rules.items():
        why = sampling.unfalsifiable(rule)
        if why:
            problems.add(
                f"{case_id}: its samples marker declares a rule that can never fail: {why}"
            )
    for ingress in profile.ingresses:
        for case_id, override in ingress.capabilities.samples.items():
            where = f"ingresses[{ingress.id}].capabilities.samples.{case_id}"
            if case_id in rules:
                try:
                    sampling.resolve(rules[case_id], override, where)
                except loader.ProfileError as exc:
                    problems.add(str(exc))
            elif case_id in case_ids:
                problems.add(f"{where}: the case has no samples rule to set")
            else:
                close = difflib.get_close_matches(case_id, sorted(rules), n=1)
                hint = f"; did you mean {close[0]}?" if close else ""
                problems.add(f"{where}: no statistical case has this id{hint}")
    if problems:
        raise pytest.UsageError("; ".join(sorted(problems)))


def pytest_collection_modifyitems(
    session: pytest.Session, config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Apply the profile's selection, then --llmdv-client and --llmdv-surface, as intersecting
    filters.

    Selectors narrow; they never widen. A case with no surface marker is infrastructure (the
    contract suite, for instance) and is never filtered out by a surface selector.
    """
    if session.testsfailed and not config.getoption("continue_on_collection_errors"):
        # Let pytest report the collection failure. Validating a partial inventory can
        # otherwise replace the defect with a misleading unmatched test-set usage error.
        # Explicit continuation still applies scope to the surviving cases below.
        return
    _check_capability_names(items)
    _check_case_prefixes(items)

    profile: Profile | None = getattr(config, "_llmdv_profile", None)
    if profile is None:
        return
    _check_sample_rules(profile, items)
    _apply_selection(config, profile, items)

    wanted: set[str] = set()
    for client_id in config.getoption("--llmdv-client") or []:
        try:
            wanted |= set(profile.client(client_id).surfaces)
        except KeyError:
            raise pytest.UsageError(
                f"--llmdv-client {client_id!r} not in profile {profile.name!r} "
                f"(has: {', '.join(item.id for item in profile.clients) or 'none'})"
            ) from None
    for surface in config.getoption("--llmdv-surface") or []:
        wanted.add(surface)

    order = {ingress_id: index for index, ingress_id in enumerate(profile.ingress_ids)}
    if not wanted:
        items.sort(key=lambda item: _phase_sort_key(item, order))
        return

    kept, deselected = [], []
    for item in items:
        surface = surface_of(item)
        if surface is None or surface in wanted:
            kept.append(item)
        else:
            deselected.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = kept
    items.sort(key=lambda item: _phase_sort_key(item, order))


def _apply_selection(config: pytest.Config, profile: Profile, items: list[pytest.Item]) -> None:
    """Deselect cases outside the chosen named subset or profile default; --full-suite bypasses it.

    Deselected rather than skipped: a case left out appears in no result and no skip class, so
    the skip classes keep meaning what the fleet lacks. Runs before `-k` and `-m`, which pytest
    applies in its own `modifyitems`, so a glob is checked against every collected case and one
    naming none is a usage error rather than a quietly empty run. An item without a case_id has
    no name a glob could match short of `*`, so a selection leaves it out like any other case;
    every case under `suites/` carries one, the contract suite's included.
    """
    config._llmdv_left_out = 0  # type: ignore[attr-defined]
    config._llmdv_scope_inventory = [  # type: ignore[attr-defined]
        [
            (ingress.id if (ingress := _ingress_from_params(item, profile)) else "-"),
            _case_id(item) or item.nodeid,
            _variant(item) or surface_of(item) or "",
        ]
        for item in items
    ]
    config._llmdv_after_sets = len(items)  # type: ignore[attr-defined]
    try:
        selected = test_sets.resolve(
            profile,
            config.getoption("--llmdv-test-set"),
            all_sets=config.getoption("--llmdv-all-test-sets"),
            full_suite=config.getoption("--llmdv-full-suite"),
        )
    except loader.ProfileError as exc:
        raise pytest.UsageError(str(exc)) from exc
    config._llmdv_coverage = selected  # type: ignore[attr-defined]
    if not selected.cases:
        return
    names = [(_case_id(item), _variant(item)) for item in items]
    for entry in selected.sets:
        unmatched = [
            glob
            for glob in entry.cases
            if not any(matches_case((glob,), case_id, variant) for case_id, variant in names)
        ]
        if unmatched:
            raise pytest.UsageError(
                f"test_sets.{entry.name}: {', '.join(map(repr, unmatched))} matches no case "
                f"collected for profile {profile.name!r}; use plan --full-suite to list cases"
            )
    if selected.mode == "default" and any(
        case_id
        and case_id.startswith("contract.")
        and not matches_case(selected.cases, case_id, variant)
        for case_id, variant in names
    ):
        log.warning("Default test set omits contract checks; stale declarations may go unnoticed.")
    kept, deselected = [], []
    for item, (case_id, variant) in zip(items, names, strict=True):
        (kept if matches_case(selected.cases, case_id, variant) else deselected).append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = kept
    config._llmdv_after_sets = len(items)  # type: ignore[attr-defined]
    config._llmdv_left_out = len(deselected)  # type: ignore[attr-defined]


def _case_id(item: pytest.Item) -> str | None:
    marker = item.get_closest_marker("case_id")
    return marker.args[0] if marker and marker.args else None


# ------------------------------------------------------------------ fixtures


def pytest_runtest_logstart(nodeid: str, location) -> None:
    """Start a fresh check journal for each case."""
    journal.activate(nodeid)


def pytest_runtest_logfinish(nodeid: str, location) -> None:
    journal.deactivate()


def pytest_collection_finish(session: pytest.Session) -> None:
    """Count the cases in each phase, so a heading can state its size before it runs."""
    sizes: dict[str, int] = {}
    for item in session.items:
        phase = phase_of(item)
        sizes[phase] = sizes.get(phase, 0) + 1
    session.config._llmdv_phase_sizes = sizes  # type: ignore[attr-defined]
    session.config._llmdv_phase_seen = None  # type: ignore[attr-defined]
    left_out = getattr(session.config, "_llmdv_left_out", 0)
    selected = getattr(session.config, "_llmdv_coverage", None)
    if selected and not session.config.option.collectonly:
        log.info(
            "Coverage: %s; %d included, %d excluded by test sets",
            selected.label,
            len(session.items),
            left_out,
        )
    if not session.items:
        log.warning("No cases selected; check test sets and other filters.")


def _phase_heading(config: pytest.Config, phase: str) -> None:
    """Emit a heading the first time a phase produces a result."""
    if getattr(config, "_llmdv_phase_seen", None) == phase:
        return
    config._llmdv_phase_seen = phase  # type: ignore[attr-defined]

    rich = style.rich_stderr()
    palette = style.Palette.for_stream(rich)
    size = getattr(config, "_llmdv_phase_sizes", {}).get(phase, 0)
    sep = "\u00b7" if rich else "-"
    label = f"{phase} {sep} {size} case{'s' if size != 1 else ''}"
    bar = style.rule_char(rich)
    log.info("")
    log.info("%s", palette.paint(f"{bar * 2} {label} {bar * max(4, 64 - len(label))}", palette.dim))


@pytest.fixture(scope="session")
def profile(request: pytest.FixtureRequest) -> Profile:
    found: Profile | None = getattr(request.config, "_llmdv_profile", None)
    if found is None:
        pytest.skip("no --llmdv-profile given")
    return found


@pytest.fixture(scope="session")
def model(ingress: Ingress) -> Model:
    """The selected ingress already carries its resolved model."""
    return ingress.model


def _digest(profile: Profile | None) -> str | None:
    """Short digest of the profile's declarations, or None when there is no file to read."""
    if profile is None or not profile.source_path or not profile.source_path.is_file():
        return None
    return loader.contract_digest(profile.source_path)


@pytest.fixture(scope="session")
def profile_digest(request: pytest.FixtureRequest) -> str | None:
    return getattr(request.config, "_llmdv_profile_digest", None)


@pytest.fixture
def surface(request: pytest.FixtureRequest):
    """The Surface implementation this case exercises: its parameter, or its pinned marker."""
    name = surface_of(request.node)
    if name is None:
        pytest.fail(
            "this fixture requires @pytest.mark.surface(<name>) or @pytest.mark.surface_generic"
        )
    return surfaces_pkg.get(name)


@pytest.fixture(autouse=True)
def _gate(request: pytest.FixtureRequest) -> None:
    """Skip, with a classified reason, anything this fleet or this build cannot run.

    Runs before the client is built so an undeclared surface costs no connection. The reason
    string is what distinguishes a fleet gap from a tool gap in the results.
    """
    target = request.getfixturevalue("ingress") if "ingress" in request.fixturenames else None
    decided = gate(request.node, lambda: request.getfixturevalue("profile"), target)
    if decided is not None:
        skip_class, reason = decided
        _mark_skip(request.node, skip_class)
        pytest.skip(reason)
    # Decided during the run, so not in `gate`: `plan` must answer only what collection knows.
    _skip_if_connection_lost(request)
    _skip_if_unreachable(request)


def gate(
    node: pytest.Item, profile: Callable[[], Profile], target: Ingress | None
) -> tuple[SkipClass, str] | None:
    """The classified skip `_gate` applies to a case, or None when the case runs.

    Reads only the profile and the case's markers, so `llmdv plan` asks it the same question
    without setting up a fixture. `profile` is called only when a rule needs it.
    """
    # Policy first, and deliberately before the surface check: a shared fleet is other people's,
    # and a case that costs it real work or puts deliberately malformed input into its logs should
    # be declined before a connection is opened. The row stays in the matrix as
    # excluded_by_policy rather than vanishing, because a missing row reads as coverage.
    disruptive = node.get_closest_marker("disruptive")
    if disruptive and profile().fleet_policy is FleetPolicy.SHARED:
        why = (disruptive.args[0] if disruptive.args else "") or "is disruptive"
        return (
            SkipClass.EXCLUDED_BY_POLICY,
            f"[{SkipClass.EXCLUDED_BY_POLICY.value}] fleet_policy is shared and this case {why}",
        )

    name = surface_of(node)
    if name is None:
        return None

    if target is not None and not target.exposes(name):
        return (
            SkipClass.UNDECLARED,
            f"[{SkipClass.UNDECLARED.value}] ingress {target.id!r} does not "
            f"expose surface {name!r}",
        )

    if name not in surfaces_pkg.implemented():
        return (
            SkipClass.NOT_IMPLEMENTED,
            f"[{SkipClass.NOT_IMPLEMENTED.value}] surface {name!r} is declared by this "
            f"fleet but llmdv {__version__} cannot drive it yet",
        )

    needs = node.get_closest_marker("needs")
    if needs:
        declared = target or profile()
        where = f"ingress {target.id!r}" if target else "profile"
        for capability in needs.args:
            if not _has_capability(declared, capability, name):
                return (
                    SkipClass.UNDECLARED,
                    f"[{SkipClass.UNDECLARED.value}] {where} does not declare "
                    f"capability {capability!r} for surface {name!r}",
                )
    return None


def plan_row(item: pytest.Item) -> dict[str, Any]:
    """What setup would decide for a collected case, without setting anything up.

    The same two steps in the same order as a run: pytest's own skip marks (placed at
    collection, e.g. a fleet check with no declared rule), then `gate`. A case that passes both
    is planned to run; anything its fixtures or body decide later is left to the run.
    """
    from _pytest.skipping import evaluate_skip_marks

    profile: Profile = item.config._llmdv_profile  # type: ignore[attr-defined]
    skip_class: str | None = None
    reason: str | None = None
    marked = evaluate_skip_marks(item)
    if marked is not None:
        reason = marked.reason
        skip_class = _skip_class_from_reason(reason)
    else:
        callspec = getattr(item, "callspec", None)
        target = (
            callspec.params.get("ingress")
            if callspec is not None and "ingress" in getattr(item, "fixturenames", ())
            else None
        )
        decided = gate(item, lambda: profile, target)
        if decided is not None:
            skip_class, reason = decided[0].value, decided[1]
    ingress = _ingress_from_params(item, profile)
    rule = sampling.rule_for(item, ingress)
    case_marker = item.get_closest_marker("case_id")
    selectable = known_markers()
    return {
        "nodeid": item.nodeid,
        "case_id": case_marker.args[0] if case_marker and case_marker.args else None,
        "suite": _suite_of(item),
        "ingress": ingress.id if ingress else None,
        "variant": _variant(item),
        "surface": surface_of(item),
        "samples": rule.n if rule is not None else None,
        "markers": sorted({mark.name for mark in item.iter_markers()} & selectable),
        "outcome": "skip" if reason is not None else "run",
        "skip_class": skip_class,
        "reason": reason,
    }


def _skip_if_connection_lost(request: pytest.FixtureRequest) -> None:
    """Skip a case whose ingress this machine can no longer reach, rather than fail it.

    Checked after `gate`, so a case it would skip anyway keeps its class. A case that would
    have skipped itself in its own body never runs, so it is skipped here. The class is
    `requires_instrumentation`: the instrument missing is this vantage point's own path to the
    ingress, a port-forward that died, and the fleet behind it was never asked. The local port
    is read once more first, and a port that accepts again ends the skipping.
    """
    lost = getattr(request.config, "_llmdv_connection_lost", {})
    if not lost:
        return
    if "ingress" in request.fixturenames:
        target = request.getfixturevalue("ingress")
    else:
        target = _ingress_from_params(request.node, getattr(request.config, "_llmdv_profile", None))
    if target is None or target.id not in lost or not _still_lost(request.config, target):
        return
    _ACTIVE.setdefault(request.node.nodeid, {})["connection_lost"] = target.id
    _mark_skip(request.node, SkipClass.REQUIRES_INSTRUMENTATION)
    pytest.skip(
        f"[{SkipClass.REQUIRES_INSTRUMENTATION.value}] the local connection to ingress "
        f"{target.id!r} was lost at case {lost[target.id]['case']!r}; not run"
    )


def _still_lost(config: Any, target: Ingress) -> bool:
    """Whether a lost ingress's local port still refuses, read once before skipping a case.

    A port that accepts again, a forward someone restarted, is no longer lost: the ingress is
    forgotten and this case and the ones after it run.
    """
    if preflight.refuses_connections(target):
        return True
    del config._llmdv_connection_lost[target.id]
    log.info("the local port of ingress %s accepts connections again; resuming", target.id)
    return False


def _connection_lost(
    config: pytest.Config,
    state: dict[str, Any],
    http: Any,
    ingress: Ingress | None,
    checks: Sequence[Any] = (),
) -> tuple[Ingress, str] | None:
    """The local ingress this failed case lost its connection to, with the error, or None.

    Three things must all hold. A request to a loopback ingress failed at the connection
    level. No check of the case had failed before that request did: a case that already found
    a defect is a fleet result whatever happens to a later request. And the ingress's local
    port itself now refuses connections, read more than once (`preflight.local_end_gone`):
    the port-forward or tunnel on this machine is gone. That read is a TCP connect, not a
    retry of the case's request, and the case keeps its own exchanges as evidence.

    A local port that still accepts keeps the failure as a fleet result, however the request
    died: a reset, a connection closed with nothing sent and a health path that does not
    answer are what a crashing server looks like, and what a pod that died behind a live
    port-forward looks like. llmdv cannot tell those two apart, so it does not guess.
    """
    lost: dict[str, dict[str, Any]] = config._llmdv_connection_lost  # type: ignore[attr-defined]
    client_ingresses = state.get("client_ingresses", {})
    probed: set[str] = set()
    for recorded in state.get("clients") or ([http] if http is not None else []):
        owner: Ingress | None = client_ingresses.get(id(recorded), ingress)
        if owner is None or owner.id in lost or owner.id in probed or not preflight.is_local(owner):
            continue
        failed = next(
            (e for e in recorded.exchanges if getattr(e, "connection_failed", False)), None
        )
        if failed is None:
            continue
        failed_at = getattr(failed, "failed_at", 0.0)
        if any(not check.ok and check.at < failed_at for check in checks):
            log.debug("%s: a check failed before the connection did; the failure stands", owner.id)
            continue
        probed.add(owner.id)
        if not preflight.local_end_gone(owner):
            log.debug("%s still accepts connections on its port; the failure stands", owner.id)
            continue
        return owner, failed.transport_error or "no response"
    return None


# ------------------------------------------------------------- unreachable ingresses

UNREACHABLE_AFTER = 3  # consecutive failed cases that never connected
UNREACHABLE_PROBES = 3
UNREACHABLE_WAIT_S = 10.0
# Phases that read the cluster or Prometheus, so an unreachable ingress does not stop them. One
# that also sends traffic (metrics.header_label) is still skipped when it asks for a client.
READS_BESIDE_INGRESS = {"config", "metrics", "logs"}
# The request never reached a server, so nothing in the case can have caused the failure. A
# read error or a dropped connection is left out: the request may be what crashed the server.
NEVER_CONNECTED = ("ConnectError:", "ConnectTimeout:")


def _count_unreachable(
    config: Any, state: dict[str, Any], ingress: Ingress | None, failed: bool, case: str
) -> None:
    """Give up on an ingress after `UNREACHABLE_AFTER` cases in a row could not connect to it.

    Verdicts are untouched: those cases stay failures. Only the cases after them are not run.
    Loopback ingresses are left to `_connection_lost`.
    """
    client_ingresses = state.get("client_ingresses", {})
    seen: dict[str, tuple[Ingress, list[Any]]] = {}
    for recorded in state.get("clients") or []:
        owner: Ingress | None = client_ingresses.get(id(recorded), ingress)
        if owner is not None and recorded.exchanges:
            seen.setdefault(owner.id, (owner, []))[1].extend(recorded.exchanges)

    given_up: dict[str, str] = config._llmdv_unreachable
    strikes: dict[str, int] = config._llmdv_strikes
    for ingress_id, (owner, exchanges) in seen.items():
        if ingress_id in given_up:
            continue
        never = all(
            e.status is None and (e.transport_error or "").startswith(NEVER_CONNECTED)
            for e in exchanges
        )
        if not (failed and never) or preflight.is_local(owner):
            strikes[ingress_id] = 0
            continue
        strikes[ingress_id] = strikes.get(ingress_id, 0) + 1
        if strikes[ingress_id] < UNREACHABLE_AFTER:
            continue
        if _answers_again(owner):
            strikes[ingress_id] = 0
            continue
        config._llmdv_unreachable[ingress_id] = case
        state["unreachable"] = ingress_id
        log.error(
            "ingress %s stopped answering; skipping its remaining cases. Once it is back, "
            "run verify again with --resume and this run's directory",
            ingress_id,
        )


def _answers_again(ingress: Ingress) -> bool:
    """Probe the health path a few times, spaced out, so that a short blip does not count."""
    for attempt in range(UNREACHABLE_PROBES):
        if attempt:
            time.sleep(UNREACHABLE_WAIT_S)
        if preflight.reachable(ingress)[0]:
            return True
    return False


def _raise_unreachable_skip(node: pytest.Item, ingress_id: str, trigger: str) -> None:
    _ACTIVE.setdefault(node.nodeid, {})["unreachable"] = ingress_id
    _mark_skip(node, SkipClass.REQUIRES_INSTRUMENTATION)
    pytest.skip(
        f"[{SkipClass.REQUIRES_INSTRUMENTATION.value}] ingress {ingress_id!r} stopped "
        f"answering at case {trigger!r}; not run"
    )


def _skip_if_unreachable(request: pytest.FixtureRequest) -> None:
    given_up: dict[str, str] = getattr(request.config, "_llmdv_unreachable", {})
    if not given_up or phase_of(request.node) in READS_BESIDE_INGRESS:
        return
    if "ingress" in request.fixturenames:
        target = request.getfixturevalue("ingress")
    else:
        target = _ingress_from_params(request.node, request.config._llmdv_profile)  # type: ignore[attr-defined]
    if target is None or target.id not in given_up:
        return
    _raise_unreachable_skip(request.node, target.id, given_up[target.id])


# ------------------------------------------------------------------ resume

# Cases whose verdict depends on the rest of the run or live fleet state must always rerun.
ALWAYS_RERUN_PHASES = {"contract", "discovery", "config", "metrics", "logs"}


@pytest.hookimpl(specname="pytest_collection_modifyitems", trylast=True)
def pytest_llmdv_resume(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Carry an earlier run's passes into this one, and run everything else selected.

    results.jsonl is already a per-case checkpoint, so nothing else is saved. `resume.key`
    keeps a pass from being carried across a different llmdv, profile, endpoint or model.
    Last in line, so `-k`, `-m` and test sets have already narrowed `items`.
    """
    writer: ResultsWriter | None = getattr(config, "_llmdv_results", None)
    profile: Profile | None = getattr(config, "_llmdv_profile", None)
    if writer is None or profile is None:
        return
    target = [__version__, config._llmdv_profile_digest]  # type: ignore[attr-defined]
    target += [[i.id, i.base_url, i.model.public_id] for i in profile.ingresses]
    key = hashlib.sha256(json.dumps(target).encode()).hexdigest()
    (config._llmdv_run_dir / "resume.key").write_text(key, encoding="utf-8")  # type: ignore[attr-defined]

    source = config.getoption("--llmdv-resume")
    if not source:
        return
    try:
        earlier = (Path(source) / "resume.key").read_text(encoding="utf-8")
    except OSError:
        raise pytest.UsageError(f"--resume: {source} has no resume.key") from None
    if earlier != key:
        raise pytest.UsageError(
            "--resume: that run used a different llmdv version, profile or endpoint address, "
            "or a different model"
        )
    passed = {
        row["nodeid"]: row
        for row in read_results(Path(source) / "results.jsonl", [])
        if row["outcome"] == "pass"
    }
    done = [
        item
        for item in items
        if item.nodeid in passed and phase_of(item) not in ALWAYS_RERUN_PHASES
    ]
    done_ids = {item.nodeid for item in done}
    new_id = getattr(config, "_llmdv_run_id", None)
    for item in done:
        row = passed[item.nodeid]
        # New run_id so comparisons treat this as a new run. carried_from names the run that
        # ran the case and holds its evidence, however many resumes came in between.
        writer.append(
            ResultRecord(
                **{
                    **row,
                    "run_id": new_id or row["run_id"],
                    "carried_from": row.get("carried_from") or row["run_id"],
                    "evidence": None,
                }
            )
        )
    items[:] = [item for item in items if item.nodeid not in done_ids]
    config.hook.pytest_deselected(items=done)
    config._llmdv_carried = len(done)  # type: ignore[attr-defined]
    log.info("resume: carried %d passing case(s); running %d", len(done), len(items))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """A resume with nothing left to run succeeded; pytest would call it 'no tests'."""
    carried = getattr(session.config, "_llmdv_carried", 0)
    if carried and exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED:
        session.exitstatus = pytest.ExitCode.OK


def _has_capability(declared: Ingress | Profile, name: str, surface: str) -> bool:
    if name == "tools":
        return declared.model.tools.supported
    if name == "reasoning":
        return declared.model.reasoning.parser is not None or declared.model.reasoning.is_inline
    # "field:value" asks for one entry of a capability that is a list of names.
    if ":" in name:
        field, _, entry = name.partition(":")
        return entry in getattr(declared.capabilities, field, ())
    value = getattr(declared.capabilities, name, False)
    return surface in value if isinstance(value, tuple) else bool(value)


def _correlation_headers(config: pytest.Config, node: pytest.Item) -> dict[str, str]:
    """Headers shared by all clients belonging to one selected case."""
    marker = node.get_closest_marker("case_id")
    case_id = marker.args[0] if marker and marker.args else node.nodeid
    return {
        "x-llmdv-run-id": getattr(config, "_llmdv_run_id", "unknown"),
        "x-llmdv-case-id": case_id,
    }


@pytest.fixture
def client(request: pytest.FixtureRequest, ingress: Ingress):
    """A recording HTTP client bound to one ingress, tracked for evidence capture.

    Registering the exchange list before the request runs is what lets the reporter write an
    evidence bundle for a failure it only learns about afterwards.
    """
    secrets: dict[str, str] = getattr(request.config, "_llmdv_secrets", {})
    # Headers the surface's wire shape requires, e.g. `anthropic-version`, so a case never has
    # to know them -- forgetting one would make every request on that surface fail alike.
    name = surface_of(request.node)
    http = client_for(
        ingress,
        secret=secrets.get(ingress.id),
        extra_headers=surfaces_pkg.get(name).extra_headers() if name else None,
        correlation_headers=_correlation_headers(request.config, request.node),
        request_id_factory=lambda: f"llmdv-{uuid.uuid4().hex[:12]}",
        transcript_cap=request.config.getoption("--llmdv-transcript-cap"),
    )
    register_client(request.node, ingress, http)
    try:
        yield http
    finally:
        http.close()


@pytest.fixture
def client_factory(request: pytest.FixtureRequest, profile: Profile):
    """Build a client for an ingress named at runtime, rather than one parametrised in.

    The contract suite's header cases already carry an ingress id in their own parameters.
    Having them also depend on the parametrised `ingress` fixture would form a cross-product
    whose off-diagonal cells exist only to skip themselves -- noise in the matrix and wasted
    collection. This gives those cases a client without that second axis.
    """
    secrets: dict[str, str] = getattr(request.config, "_llmdv_secrets", {})
    built: list[Any] = []

    def make(ingress_id: str):
        given_up: dict[str, str] = getattr(request.config, "_llmdv_unreachable", {})
        if ingress_id in given_up:
            _raise_unreachable_skip(request.node, ingress_id, given_up[ingress_id])
        target = profile.ingress(ingress_id)
        http = client_for(
            target,
            secret=secrets.get(target.id),
            correlation_headers=_correlation_headers(request.config, request.node),
            request_id_factory=lambda: f"llmdv-{uuid.uuid4().hex[:12]}",
            transcript_cap=request.config.getoption("--llmdv-transcript-cap"),
        )
        built.append(http)
        # Registered exactly as the `client` fixture does, so a failure here still produces an
        # evidence bundle with the right ingress attached.
        register_client(request.node, target, http)
        return http

    try:
        yield make
    finally:
        for http in built:
            http.close()


def register_client(node: pytest.Item, ingress: Ingress, http: Any) -> None:
    """Attach a client to the running case so the reporter can collect its evidence.

    Anything exposing `exchanges` and `last` works, which is how an SDK-backed recorder gets
    the same treatment as llmdv's own client.
    """
    case_marker = node.get_closest_marker("case_id")
    state = _ACTIVE.setdefault(node.nodeid, {})
    # Every client, in the order they were built. A case that talks to two ingresses -- the
    # cross-layer prompt-size comparison does -- registers twice, and `client` is the one the
    # verdict belongs to. Keeping only that one lost the other side's exchanges from
    # exchanges.jsonl and from the failure bundle, which is precisely the evidence a layer
    # comparison exists to produce.
    clients = state.setdefault("clients", [])
    if not any(existing is http for existing in clients):
        clients.append(http)
    state.setdefault("client_ingresses", {})[id(http)] = ingress
    state.update(
        {
            "ingress": ingress,
            "surface": surface_of(node),
            "case_id": case_marker.args[0] if case_marker and case_marker.args else None,
            "client": http,
        }
    )


def register_artifact(nodeid: str, name: str, text: str) -> None:
    """Attach a file to this case's evidence bundle instead of to a check.

    Some evidence is too big for `results.jsonl` and too useful to drop: a tool-using client's
    event trace, the project a session edited. A check carries its payload into results.jsonl,
    which `llmdv compare` reads back for every run in a window, so a multi-megabyte observation
    there is paid for on every comparison. A bundle file is written once, beside the verdict.

    Callers clamp before calling; this does not guess a limit on their behalf.
    """
    _ACTIVE.setdefault(nodeid, {}).setdefault("artifacts", {})[name] = text


def _mark_skip(node: pytest.Item, skip_class: SkipClass) -> None:
    _ACTIVE.setdefault(node.nodeid, {})["skip_class"] = skip_class.value


def mark_skip_current(skip_class: SkipClass) -> None:
    """Classify a skip raised from inside an assertion, which has no pytest node to hand.

    Uses the journal's notion of the running case rather than threading a node through every
    assertion signature. A skip raised outside a case silently records nothing, which is correct:
    there is no row for it to classify.
    """
    active = journal.current()
    if active is not None:
        _ACTIVE.setdefault(active.nodeid, {})["skip_class"] = skip_class.value


# ------------------------------------------------------------------ reporting


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    outcome = yield
    report = outcome.get_result()
    # One record per case: its call, or the setup that stopped it running. A setup that
    # skipped or raised leaves no call, so without its own record the case would vanish from
    # results.jsonl, the counts and the comparison. Teardown never writes one: the call
    # already did, and a second record would duplicate the case's key.
    if report.when == "teardown" or (report.when == "setup" and report.passed):
        return

    config = item.config
    profile: Profile | None = getattr(config, "_llmdv_profile", None)
    writer: ResultsWriter | None = getattr(config, "_llmdv_results", None)
    state = _ACTIVE.get(item.nodeid, {})
    state["item"] = item

    ingress: Ingress | None = state.get("ingress")
    # A case that never built a client -- the pinned-SDK cases use their own -- is still
    # parametrised over ingresses, so recover the ingress from the parametrisation. Without
    # this those rows land in the matrix with no column and look like they did not run.
    if ingress is None:
        ingress = _ingress_from_params(item, profile)
    http = state.get("client")
    case_marker = item.get_closest_marker("case_id")
    surface = surface_of(item)

    served: dict[str, Any] = {}
    http_status = None
    if http is not None and http.last is not None:
        http_status = http.last.status
        if ingress is not None:
            served = served_by(http.last, ingress.version_headers).to_dict()

    active = journal.current()
    checks = [check.to_dict() for check in active.checks] if active else []

    verdict, reason = _outcome(report), _reason(report)
    lost = None
    if report.failed:
        lost = _connection_lost(config, state, http, ingress, active.checks if active else ())
    if lost is not None:
        # The case did not test the fleet: the request never reached it. An error with the
        # environment named, so the run's exit code can tell this from a fleet failure.
        target, error = lost
        case = case_marker.args[0] if case_marker and case_marker.args else item.nodeid
        config._llmdv_connection_lost[target.id] = {"case": case}  # type: ignore[attr-defined]
        verdict = "error"
        state["connection_lost"] = target.id
        reason = (
            f"the local connection to ingress {target.id!r} ({target.base_url}) was lost: "
            f"{error}; its local port now refuses connections. Your environment, not the "
            "fleet: a port-forward or tunnel that died. Later cases on it are skipped until "
            "the port accepts again"
        )
        log.error("%s", reason)
    else:
        case = case_marker.args[0] if case_marker and case_marker.args else item.nodeid
        _count_unreachable(config, state, ingress, report.failed, case)

    # The profile's triage of this result, if it has one. Computed from the same checks the
    # record carries, so a reader can verify the label against the evidence beside it.
    known_failure = None
    if profile is not None and profile.known_failures:
        known_failure = known.classify(
            profile.known_failures,
            outcome=verdict,
            case_id=case_marker.args[0] if case_marker and case_marker.args else None,
            variant=_variant(item),
            ingress=ingress.id if ingress else None,
            checks=checks,
            signals=_build_signals(state, http, ingress),
        )

    # The audit trail for every case, not just the failures. A reviewer asking "did that pass
    # really talk to the fleet, and what came back?" answers it from here.
    seq = 0
    client_ingresses = state.get("client_ingresses", {})
    recorded_clients = state.get("clients") or ([http] if http is not None else [])
    from .evidence.bundle import case_slug

    offload_seq = 0
    for recorded in recorded_clients:
        owner = client_ingresses.get(id(recorded), ingress)
        for exchange in recorded.exchanges:
            if exchange.transcript_full is not None and exchange.transcript_ref is None:
                data = exchange.transcript_full.encode("utf-8")
                kept_bytes = len((exchange.response_text or "").encode("utf-8"))
                case_name = case_marker.args[0] if case_marker and case_marker.args else item.nodeid
                slugged_case = case_slug(
                    owner.id if owner else "noingress", case_name, _variant(item)
                )
                relpath = f"transcripts/{slugged_case}/{offload_seq}.sse"
                offload = config._llmdv_offloader.store(  # type: ignore[attr-defined]
                    relpath, data
                )
                exchange.transcript_ref = reference(data, kept_bytes, offload)
                exchange.transcript_full = None
            offload_seq += 1
        # The sequence for exchanges must include non-transcript exchanges too.
        seq = _write_exchanges(
            config,
            item,
            client_ingresses.get(id(recorded), ingress),
            recorded,
            surface,
            case_marker,
            seq,
        )

    partial_evidence = any(
        exchange.transcript_ref is not None and not whole(exchange.transcript_ref)
        for recorded in recorded_clients
        for exchange in recorded.exchanges
    )
    evidence_ref = None
    run_dir: Path | None = getattr(config, "_llmdv_run_dir", None)
    want_all = config.getoption("--llmdv-evidence") == "all"
    if (report.failed or want_all) and run_dir is not None:
        evidence_ref = write_evidence(
            run_dir,
            FailureContext(
                nodeid=item.nodeid,
                case_id=case_marker.args[0] if case_marker and case_marker.args else None,
                ingress=ingress,
                surface=surface,
                exchanges=[
                    exchange
                    for recorded in (state.get("clients") or ([http] if http is not None else []))
                    for exchange in recorded.exchanges
                ],
                artifacts=dict(state.get("artifacts") or {}),
                served_by=served,
                setup_commands=getattr(config, "_llmdv_setup_commands", {}).get(
                    ingress.id if ingress else "", []
                ),
                captured_output=(report.capstdout or "") + (report.capstderr or ""),
                longrepr=str(report.longrepr or ""),
                checks=checks,
                outcome=verdict,
                variant=_variant(item),
                known_failure=known_failure,
            ),
        )

    _log_progress(report, state, ingress, case_marker, active, item, known_failure, verdict)

    if writer is not None and profile is not None:
        writer.append(
            ResultRecord(
                run_id=getattr(config, "_llmdv_run_id", "unknown"),
                nodeid=item.nodeid,
                outcome=verdict,
                profile=profile.name,
                profile_digest=getattr(config, "_llmdv_profile_digest", None),
                case_id=case_marker.args[0] if case_marker and case_marker.args else None,
                variant=_variant(item),
                clients=_clients_for_surface(profile, surface),
                ingress=ingress.id if ingress else None,
                ingress_kind=ingress.kind.value if ingress else None,
                surface=surface,
                skip_class=state.get("skip_class") or _skip_class_from_reason(reason),
                reason=reason,
                duration_s=round(report.duration, 4),
                http_status=http_status,
                served_by=served,
                checks=checks,
                evidence=evidence_ref,
                known_failure=known_failure,
                partial_evidence=partial_evidence,
                connection_lost=state.get("connection_lost"),
                unreachable=state.get("unreachable"),
            )
        )
    _ACTIVE.pop(item.nodeid, None)


def _build_signals(state: dict, http, ingress: Ingress | None) -> list[tuple[str | None, dict]]:
    """The build signals each of this case's responses carried, with the ingress each came
    from: what a `known_failures` entry's `until` is judged against. A cross-layer case holds
    clients for two ingresses, so the per-client map decides whose declared headers apply."""
    client_ingresses = state.get("client_ingresses", {})
    out: list[tuple[str | None, dict]] = []
    for recorded in state.get("clients") or ([http] if http is not None else []):
        owner: Ingress | None = client_ingresses.get(id(recorded), ingress)
        if owner is None:
            continue
        for exchange in recorded.exchanges:
            headers = {
                str(name).lower(): str(value)
                for name, value in (exchange.response_headers or {}).items()
            }
            carried = version_signals(headers, exchange.response_body, owner.version_headers)
            if carried:
                out.append((owner.id, carried))
    return out


_SKIP_CLASS_PREFIX = re.compile(r"\[(" + "|".join(item.value for item in SkipClass) + r")\]")


def _skip_class_from_reason(reason: str | None) -> str | None:
    """Recover the skip class from a reason string beginning "[<class>] ...".

    The gate fixture registers the class directly, but a case that decides to skip in its own
    body -- the header-disposition case, for instance -- would otherwise land in the matrix as a
    bare skip. Parsing the documented prefix means the convention is enough; no test has to
    remember a second registration call for its class to reach results.jsonl.
    """
    if not reason:
        return None
    found = _SKIP_CLASS_PREFIX.search(reason)
    return found.group(1) if found else None


VERDICT = {"pass": "PASS", "fail": "FAIL", "skip": "SKIP", "error": "ERR "}


def _ingress_from_params(item: pytest.Item, profile: Profile | None) -> Ingress | None:
    """Recover a case's ingress from its parametrisation.

    Two shapes need this. The pinned-SDK cases are parametrised over `ingress` but build their
    own client, so nothing registers one. The header cases are not parametrised over `ingress` at
    all and carry it inside a `HeaderCase` -- and they may skip before building a client, which
    without this would put them in no column and read as "did not run".
    """
    callspec = getattr(item, "callspec", None)
    if callspec is None:
        return None
    for value in callspec.params.values():
        if isinstance(value, Ingress):
            return value
        named = getattr(value, "ingress_id", None)
        if named and profile is not None:
            try:
                return profile.ingress(named)
            except KeyError:
                continue
    return None


def _variant(item: pytest.Item) -> str | None:
    """A case's parametrisation other than the ingress, or None when there is none.

    The ingress already has its own column wherever a case is shown, so repeating it would only
    pad the line. What is wanted is the discriminator: which header a disposition case checked,
    so six header cases read as six rows rather than one repeated label.

    The parameter VALUES are read rather than pytest's generated id. The id joins parameters
    with "-", and these parameters are header names that contain "-" themselves, so parsing the
    id turned `x-llm-d-inference-fairness-id` into `x/llm/d/inference/fairness/id`.
    """
    callspec = getattr(item, "callspec", None)
    if callspec is None:
        return None

    parts: list[str] = []
    for name, value in callspec.params.items():
        if name == "ingress":
            continue
        if getattr(value, "header", None):
            # A HeaderCase: the header is the discriminator; its ingress and disposition are
            # already shown in their own column and in the skip reason respectively.
            parts.append(str(value.header))
        elif isinstance(value, tuple) and value:
            parts.append(str(value[0]))
        elif isinstance(value, (str, int, float)):
            parts.append(str(value))
    return "/".join(parts) or None


def _write_exchanges(
    config: pytest.Config,
    item: pytest.Item,
    ingress: Ingress | None,
    http: Any,
    surface: str | None,
    case_marker: pytest.Mark | None,
    start: int = 0,
) -> int:
    """Append every HTTP exchange this case made to exchanges.jsonl, already redacted.

    Returns the next sequence number, so a case that registered more than one client numbers
    its rows continuously rather than restarting at zero for each.
    """
    handle = getattr(config, "_llmdv_exchanges", None)
    if handle is None or http is None:
        return start
    from .http import redact  # local, as at registration: plugin import order matters

    index = start
    for exchange in http.exchanges:
        handle.write(
            json.dumps(
                redact.redact_value(
                    {
                        "run_id": getattr(config, "_llmdv_run_id", None),
                        "nodeid": item.nodeid,
                        "case_id": case_marker.args[0]
                        if case_marker and case_marker.args
                        else None,
                        "ingress": ingress.id if ingress else None,
                        "ingress_kind": ingress.kind.value if ingress else None,
                        "surface": surface,
                        "seq": index,
                        **exchange.to_dict(),
                    }
                )
            )
            + "\n"
        )
        index += 1
    return index


def _log_progress(
    report: pytest.TestReport,
    state: dict[str, Any],
    ingress: Ingress | None,
    case_marker: pytest.Mark | None,
    active: journal.Journal | None = None,
    item: pytest.Item | None = None,
    known_failure: dict[str, Any] | None = None,
    outcome: str | None = None,
) -> None:
    """One line per case: verdict, ingress, case, and timing or skip reason.

    A skip prints its class instead of a duration, because "why did this not run" is the
    question a skipped case actually raises. The recorded checks are printed underneath only
    with --llmdv-show-checks (which -v sets); they are always in results.jsonl and llmdv.log, so
    keeping them off by default costs no evidence and keeps the column alignment intact.
    """
    outcome = outcome or _outcome(report)
    config = item.config if item is not None else None
    if config is not None:
        _phase_heading(config, phase_of(item))

    palette = style.Palette.for_stream(style.rich_stderr())

    # The phase heading already names the phase, so the case line drops the redundant prefix.
    full = (
        case_marker.args[0] if case_marker and case_marker.args else report.nodeid.split("::")[-1]
    )
    case = full.split(".", 1)[1] if "." in full else full
    variant = _variant(item) if item is not None else None
    if variant:
        case = f"{case} [{variant}]"

    detail = state.get("skip_class") or _skip_class_from_reason(_reason(report) or "") or "skipped"
    if outcome != "skip":
        detail = f"{report.duration:.2f}s"
    status = (known_failure or {}).get("status")
    if status == known.KNOWN:
        detail += f"  known: {known_failure['issue']}"
    elif status == known.FIX_EXPECTED:
        detail += f"  fix for {known_failure['issue']} expected on this build, still failing"

    log.info(
        "   %s %-8s %-52s %s",
        style.verdict(outcome, palette, width=5),
        palette.paint(ingress.id if ingress else "-", palette.dim),
        case[:52],
        palette.paint(detail, palette.dim),
    )

    if active and active.checks and config is not None and config.getoption("--llmdv-show-checks"):
        for check in active.checks:
            mark = "" if check.ok else palette.red
            log.info("        %s", palette.paint(check.render(), mark or palette.dim))


def _outcome(report: pytest.TestReport) -> str:
    if report.skipped:
        return "skip"
    if report.failed:
        return "fail" if report.when == "call" else "error"
    return "pass"


def _reason(report: pytest.TestReport) -> str | None:
    """The reason a case did not pass, as the one line worth putting in a matrix cell.

    pytest's `longrepr` leads with fixture values and the source of the failing function and
    ends with the actual message, so head-truncating it keeps the context and throws away the
    finding. `reprcrash.message` is that final message directly. The full traceback is still
    written to assertion.txt in the evidence bundle, so nothing is lost by preferring it here.
    """
    if report.skipped and isinstance(report.longrepr, tuple):
        return str(report.longrepr[2])
    if report.failed:
        crash = getattr(report.longrepr, "reprcrash", None)
        if crash is not None and getattr(crash, "message", None):
            return str(crash.message)[:2000]
        return str(report.longrepr or "")[-2000:]
    return None


def _clients_for_surface(profile: Profile, surface: str | None) -> list[str]:
    """Which declared clients depend on this case's surface.

    Derived rather than annotated: a client's dependencies live in the profile, so a test
    never has to be edited when a client's needs change.
    """
    if surface is None:
        return []
    return [client.id for client in profile.clients if surface in client.surfaces]
