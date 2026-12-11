"""List what reference profiles declare at one ingress that a new profile does not, and what the
new profile copied from them verbatim.

    python profile_gaps.py <new profile> <ingress id> <reference profile>...

Run it after copying the closest profiles and before the first live run. Every profile is loaded
as llmdv loads it, `extends` composed and per-ingress overrides applied, so the comparison is of
effective values, not of YAML text. It reports, for that ingress:

- capabilities, `model` fields (tool markup among them), `error_status` classes and change
  sentinels that references set and the new profile leaves empty: each is either declared from
  evidence or named in the profile as a deliberate exclusion, since an undeclared capability
  skips its cases without failing;
- capabilities whose value equals one reference's where the references disagree, so the value is
  that reference's own measurement, not a shared fact: each is unverified on the new deployment
  until probed;
- known failures every reference carries at that ingress: the defects to expect. Label one only
  after the new profile's own run shows it.

Use the Python interpreter from the environment where llmdv is installed, with the variables the
profiles name set to any value. It sends nothing to any stack.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import sys
from pathlib import Path

from llmdv.profile import loader
from llmdv.profile.errors import ProfileError

SENTINELS = ("prompt_pins", "render_pins", "contract_baseline")
EMPTY = (None, False, "", (), [], {})


def plain(value):
    """A dataclass tree as JSON-comparable data, with unordered collections sorted."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, dict):
        return {str(plain(k)): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return sorted((plain(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True))
    return value if isinstance(value, (str, int, float, bool, type(None))) else str(value)


def view(path: str, ingress_id: str) -> dict:
    """The effective declarations one ingress of one profile runs under."""
    profile = loader.load(path)
    ingress = next((i for i in profile.ingresses if i.id == ingress_id), None)
    if ingress is None:
        raise ProfileError(f"no ingress {ingress_id!r}")
    capabilities = plain(ingress.capabilities)
    model = plain(ingress.model)
    # Nested blocks compare field by field: a whole block is never empty, so a reasoning parser
    # the references set and the new profile does not would otherwise go unreported.
    for block in ("reasoning", "tools"):
        model.update({f"{block}.{k}": v for k, v in (model.pop(block, None) or {}).items()})
    failures = {
        json.dumps([k.check, sorted(k.cases), k.issue])
        for k in profile.known_failures
        if not k.ingresses or ingress_id in k.ingresses
    }
    return {
        "capabilities": {k: v for k, v in capabilities.items() if k not in SENTINELS},
        "sentinels": {k: capabilities.get(k) for k in SENTINELS},
        "model": model,
        "error_status": plain(ingress.error_status) or {},
        "known_failures": failures,
    }


def unset(value) -> bool:
    return value in EMPTY


def gaps(new: dict, refs: dict[str, dict]) -> list[str]:
    names = sorted(refs)
    out = []

    def missing(section: str, title: str):
        rows = []
        keys = sorted({k for r in refs.values() for k, v in r[section].items() if not unset(v)})
        for key in keys:
            if unset(new[section].get(key)):
                who = [n for n in names if not unset(refs[n][section].get(key))]
                rows.append(f"- `{key}`: set by {len(who)}/{len(names)} ({', '.join(who)})")
        out.extend([f"## {title}", "", *(rows or ["None."]), ""])

    missing("capabilities", "Capabilities the references declare and this profile leaves empty")
    missing("model", "Model fields the references set and this profile leaves empty")
    missing("error_status", "Error classes the references declare and this profile does not")
    missing("sentinels", "Change sentinels the references carry and this profile does not")

    copied = []
    for key, value in sorted(new["capabilities"].items()):
        if unset(value):
            continue
        same = [n for n in names if refs[n]["capabilities"].get(key) == value]
        if same and len(same) < len(names):
            copied.append(f"- `{key}`: identical to {', '.join(same)}; the others differ")
    out += ["## Copied from one reference where they disagree (unverified until probed here)", ""]
    out += [*(copied or ["None."]), ""]

    common = set.intersection(*(r["known_failures"] for r in refs.values()))
    expected = sorted(common - new["known_failures"])
    out += [
        f"## Known failures every reference carries ({len(common)}; "
        f"{len(common & new['known_failures'])} already in this profile)",
        "",
        "Expect these; label one only after this profile's own run shows it.",
        "",
    ]
    for entry in expected:
        check, cases, issue = json.loads(entry)
        out.append(f"- `{check}` {', '.join(cases) or '(any case)'}: {issue}")
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 3 or args[0] in ("-h", "--help"):
        sys.stdout.write(__doc__)
        return 0 if args[:1] in (["-h"], ["--help"]) else 2
    new_path, ingress_id, *ref_paths = args
    views = {}
    for path in (new_path, *ref_paths):
        try:
            views[path] = view(path, ingress_id)
        except ProfileError as e:
            sys.stderr.write(f"{path}: {e}\n")
            return 2
    new = views[new_path]
    refs = {Path(path).stem: views[path] for path in ref_paths}
    header = f"# {new_path} at ingress {ingress_id}, against {len(refs)} references\n\n"
    sys.stdout.write(header + "\n".join(gaps(new, refs)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
