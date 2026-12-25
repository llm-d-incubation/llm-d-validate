"""The scenario catalog: cards that test a serving stack under load, failure and change.

A card is data in `scenarios/cards/<family>.yaml`: the question it answers, the load it sends,
its timed steps, and the rules that decide it. This module loads the catalog, validates every
card, load shape and suite against the vocabulary in `scenarios/suite.yaml`, selects the cards a
run would take for a target's capabilities, and renders `scenarios/CATALOG.md`.

Nothing here sends a request or reads a cluster. `python -m llmdv.scenarios.catalog` rewrites
CATALOG.md from the cards; a test keeps the two in step.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3] / "scenarios"

CARD_KEYS = {
    "id",
    "title",
    "layer",
    "tier",
    "requires",
    "question",
    "load",
    "steps",
    "passes_when",
    "runner",
    "minutes",
}
OPTIONAL_KEYS = {"why", "invalid_when", "restore", "during"}
# `scenario` is the scenario runner; `llmdv` is a card that `llmdv verify` already answers.
RUNNERS = {"scenario", "llmdv"}
# A load parameter may be relative to what a run measures on the target.
RELATIVE = re.compile(r"^\d+(\.\d+)?x (saturation|knee)$")


def load_all(root: Path = ROOT) -> tuple[dict, dict, list[dict]]:
    """The suite vocabulary, the load shapes, and the families in the suite's order."""
    suite = yaml.safe_load((root / "suite.yaml").read_text())
    loads = yaml.safe_load((root / "loads.yaml").read_text())["shapes"]
    families = [
        yaml.safe_load(p.read_text()) | {"_file": p.name}
        for p in sorted((root / "cards").glob("*.yaml"))
    ]
    order = {f: i for i, f in enumerate(suite.get("families", []))}
    families.sort(key=lambda f: order.get(f.get("family"), len(order)))
    return suite, loads, families


def shape_params(loads: dict, name: str) -> dict:
    """A shape's parameters over those of the shapes it extends.

    Raises ValueError when the chain names a shape not in loads.yaml, comes back to a shape
    already in it, or meets a shape, an extends or a params of the wrong type.
    """
    chain: list[str] = []
    while name is not None:
        if name in chain:
            raise ValueError(f"extends cycle {' -> '.join([*chain, name])}")
        if name not in loads:
            raise ValueError(f"extends unknown shape {name}")
        shape = loads[name]
        if not isinstance(shape, dict):
            raise ValueError(f"shape {name} must be a mapping, not {type(shape).__name__}")
        chain.append(name)
        name = shape.get("extends")
        if name is not None and not isinstance(name, str):
            raise ValueError(f"extends must name one shape, not {type(name).__name__} {name!r}")
    params: dict = {}
    for link in reversed(chain):
        own = loads[link].get("params")
        if own is None:
            continue
        if not isinstance(own, dict):
            raise ValueError(f"shape {link} params must be a mapping, not {type(own).__name__}")
        params |= own
    return params


def check(suite: dict, loads: dict, families: list[dict]) -> tuple[list[str], dict[str, dict]]:
    """Every problem in the catalog, each with its file and card, and the cards by id."""
    errors = []
    for name in loads:
        try:
            shape_params(loads, name)
        except ValueError as error:
            errors.append(f"loads.yaml {name}: {error}")
    all_ids = {c.get("id") for f in families for c in f.get("cards", [])}
    for sname, sel in suite["suites"].items():
        for i in sel.get("ids", []):
            if i not in all_ids:
                errors.append(f"suite.yaml {sname}: unknown card {i}")
        for key, vocab in (("layers", suite["layers"]), ("tiers", suite["tiers"])):
            for v in sel.get(key, []):
                if v not in vocab:
                    errors.append(f"suite.yaml {sname}: unknown {key[:-1]} {v}")
    cards: dict[str, tuple[str, dict]] = {}
    listed = suite.get("families", [])
    for fam in families:
        where = fam["_file"]
        if fam.get("family") not in listed:
            errors.append(f"{where}: family {fam.get('family')} is not in suite.yaml families")
        for key in ("family", "name", "about", "cards"):
            if key not in fam:
                errors.append(f"{where}: missing {key}")
        for c in fam.get("cards", []):
            cid = c.get("id", "?")
            at = f"{where} {cid}"
            missing, unknown = CARD_KEYS - c.keys(), c.keys() - CARD_KEYS - OPTIONAL_KEYS
            if missing:
                errors.append(f"{at}: missing {', '.join(sorted(missing))}")
            if unknown:
                errors.append(f"{at}: unknown {', '.join(sorted(unknown))}")
            if not re.fullmatch(rf"{fam.get('family')}-\d\d", str(cid)):
                errors.append(f"{at}: id must be {fam.get('family')}-NN")
            if cid in cards:
                errors.append(f"{at}: id also in {cards[cid][0]}")
            cards[cid] = (where, c)
            if c.get("layer") not in suite["layers"]:
                errors.append(f"{at}: unknown layer {c.get('layer')}")
            if c.get("tier") not in suite["tiers"]:
                errors.append(f"{at}: unknown tier {c.get('tier')}")
            for cap in c.get("requires") or []:
                if cap not in suite["capabilities"]:
                    errors.append(f"{at}: unknown capability {cap}")
            if not c.get("passes_when"):
                errors.append(f"{at}: passes_when is empty")
            errors += _check_load(at, c.get("load"), loads)
            if c.get("runner") not in RUNNERS:
                errors.append(f"{at}: unknown runner {c.get('runner')}")
            m = c.get("minutes")
            if not isinstance(m, int) or m < 0 or (m == 0) != ("during" in c):
                errors.append(
                    f"{at}: minutes must be a whole number, 0 exactly when the card has during"
                )
    order = list(cards)
    for cid, (where, c) in cards.items():
        host = c.get("during")
        if host is None:
            continue
        if host not in cards:
            errors.append(f"{where} {cid}: during unknown card {host}")
        elif "during" in cards[host][1]:
            errors.append(f"{where} {cid}: during {host}, which itself runs during another card")
        elif c.get("load") is not None:
            errors.append(
                f"{where} {cid}: a card that runs during another takes its load; load must be null"
            )
        elif order.index(host) > order.index(cid):
            errors.append(f"{where} {cid}: during {host}, which comes later in catalog order")
    return errors, {cid: c for cid, (_, c) in cards.items()}


def _check_load(at: str, load, loads: dict) -> list[str]:
    if load is None:
        return []
    if (
        not isinstance(load, dict)
        or not isinstance(load.get("shape"), str)
        or load["shape"] not in loads
    ):
        return [f"{at}: load must be null or name a shape in loads.yaml"]
    try:
        params = shape_params(loads, load["shape"])
    except ValueError:
        return []  # the shape's own error, from loads.yaml, says what is wrong
    errors = []
    for key, value in load.items():
        if key == "shape":
            continue
        if key not in params:
            errors.append(f"{at}: load shape {load['shape']} has no parameter {key}")
        for v in value if isinstance(value, list) else [value]:
            if isinstance(v, str) and not (RELATIVE.match(v) or v == "until-done"):
                errors.append(
                    f"{at}: load {key}={v!r} is neither a number, "
                    "'Nx saturation', 'Nx knee' nor until-done"
                )
    return errors


def select(
    suite: dict,
    cards: dict[str, dict],
    caps: set[str],
    suite_name: str | None = None,
    families: list[str] | None = None,
    only: list[str] | None = None,
    layers: list[str] | None = None,
    budget: int | None = None,
    allow_disruptive: bool = False,
) -> tuple[list[tuple[dict, str]], int]:
    """The cards a run takes, in catalog order, each with RUN or SKIP and why, and the minutes.

    `only` names cards. Otherwise a suite picks layers, tiers or ids, and `families` and `layers`
    narrow it; with neither a suite nor a narrowing, the `pr` suite. A card that runs during
    another brings its host. `budget` keeps cards in order while they fit.
    """
    if only:
        unknown = [i for i in only if i not in cards]
        if unknown:
            raise ValueError(f"unknown card {', '.join(unknown)}")
        picked = [c for c in cards.values() if c["id"] in only]
    else:
        if suite_name and suite_name not in suite["suites"]:
            raise ValueError(f"unknown suite {suite_name}; one of {', '.join(suite['suites'])}")
        if suite_name:
            sel = suite["suites"][suite_name]
        else:
            sel = {} if families or layers else suite["suites"]["pr"]
        picked = [
            c
            for c in cards.values()
            if c["layer"] in sel.get("layers", suite["layers"])
            and c["tier"] in sel.get("tiers", suite["tiers"])
            and ("ids" not in sel or c["id"] in sel["ids"])
            and (not families or c["id"].split("-")[0] in families)
            and (not layers or c["layer"] in layers)
        ]
    hosts = {c["during"] for c in picked if "during" in c}
    ids = {c["id"] for c in picked} | hosts  # a card that runs during another brings its host
    picked = [c for c in cards.values() if c["id"] in ids]
    status: dict[str, str] = {}
    spent = 0
    for c in picked:  # catalog order puts a host card before the cards that run during it
        lacking = [r for r in c["requires"] if r not in caps]
        if lacking:
            s = f"SKIP target lacks {', '.join(lacking)}"
        elif c["tier"] == "disruptive" and not allow_disruptive:
            s = "SKIP disruptive, and disruption is not allowed"
        elif c["runner"] != "scenario":
            s = f"SKIP runs with {c['runner']}"
        elif "during" in c and not status.get(c["during"], "").startswith("RUN"):
            s = f"SKIP runs during {c['during']}, which does not run"
        elif budget is not None and spent + c["minutes"] > budget:
            s = "SKIP over the budget"
        else:
            spent += c["minutes"]
            s = "RUN " + (f"during {c['during']}" if "during" in c else f"{c['minutes']} min")
        status[c["id"]] = s
    return [(c, status[c["id"]]) for c in picked], spent


def _fmt_load(load) -> str:
    if load is None:
        return "none"
    extra = ", ".join(f"{k} {v}" for k, v in load.items() if k != "shape")
    return f"`{load['shape']}`" + (f" ({extra})" if extra else "")


def render(families: list[dict]) -> str:
    """CATALOG.md: a table of every card, then each card in full."""
    out = [
        "# Scenario catalog",
        "",
        "Generated by `python -m llmdv.scenarios.catalog` from `cards/`; "
        "edit the cards, not this file.",
        "",
        "| ID | Test | Layer | Tier | Needs | Runner | Minutes |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for fam in families:
        for c in fam["cards"]:
            mins = f"during {c['during']}" if "during" in c else str(c["minutes"])
            out.append(
                f"| [{c['id']}](#{c['id'].lower()}) | {c['title']} | {c['layer']} | {c['tier']} "
                f"| {', '.join(c['requires']) or '-'} | `{c['runner']}` | {mins} |"
            )
    for fam in families:
        out += ["", f"## {fam['name']} ({fam['family']})", "", fam["about"]]
        for c in fam["cards"]:
            out += ["", f"### {c['id']}", "", f"**{c['title']}.** {c['question']}", ""]
            if c.get("why"):
                out += [f"Why: {c['why']}", ""]
            when = f"during {c['during']}" if "during" in c else f"{c['minutes']} min"
            needs = ", ".join(c["requires"]) or "nothing"
            out += [
                f"{c['layer']}, {c['tier']}, {when}; needs {needs}; "
                f"runner `{c['runner']}`; load {_fmt_load(c['load'])}",
                "",
            ]
            for label, key in (
                ("Steps", "steps"),
                ("Passes when", "passes_when"),
                ("Invalid when", "invalid_when"),
            ):
                if c.get(key):
                    out += [f"{label}:", ""] + [f"- {s}" for s in c[key]] + [""]
            if c.get("restore"):
                out += [f"Restores: {c['restore']}", ""]
            while out[-1] == "":
                out.pop()
    return "\n".join(out) + "\n"


def main(root: Path = ROOT) -> int:
    """Validate the catalog and rewrite CATALOG.md; 2 when the catalog has an error."""
    suite, loads, families = load_all(root)
    errors, _ = check(suite, loads, families)
    if errors:
        sys.stderr.write("\n".join(errors) + "\n")
        return 2
    (root / "CATALOG.md").write_text(render(families))
    return 0


if __name__ == "__main__":
    sys.exit(main())
