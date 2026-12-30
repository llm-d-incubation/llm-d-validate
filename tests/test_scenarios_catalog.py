"""The scenario catalog: the shipped cards pass, each kind of broken card is caught, selection
skips with a reason, and CATALOG.md is in step with the cards."""

from __future__ import annotations

import copy
import shutil

import pytest

from llmdv.scenarios import catalog


@pytest.fixture
def parts():
    return catalog.load_all()


def errors_after(parts, change):
    suite, loads, families = copy.deepcopy(parts)
    change(suite, loads, families)
    return catalog.check(suite, loads, families)[0]


def card(families, cid):
    return next(c for f in families for c in f["cards"] if c["id"] == cid)


def test_shipped_cards_pass(parts):
    errors, cards = catalog.check(*parts)
    assert errors == []
    assert cards


def test_catalog_md_is_in_step(parts):
    _, _, families = parts
    assert (catalog.ROOT / "CATALOG.md").read_text() == catalog.render(families), (
        "run: python -m llmdv.scenarios.catalog"
    )


@pytest.mark.parametrize(
    "cid,key,value,expect",
    [
        ("RT-01", "layer", "integration", "unknown layer"),
        ("RT-01", "tier", "gentle", "unknown tier"),
        ("RT-01", "requires", ["router", "warp-drive"], "unknown capability"),
        ("RT-01", "runner", "magic", "unknown runner"),
        ("RT-01", "load", {"shape": "agentic-sessions", "sessionz": 3}, "no parameter sessionz"),
        ("RT-01", "load", {"shape": "agentic-sessions", "sessions": "lots"}, "neither a number"),
        ("RT-01", "load", {"shape": "nope"}, "must be null or name a shape"),
        ("RT-01", "passes_when", [], "passes_when is empty"),
        ("RT-01", "minutes", 0, "0 exactly when the card has during"),
        ("RO-02", "during", "XX-99", "during unknown card"),
        ("RO-02", "load", {"shape": "chat-short"}, "load must be null"),
        ("MC-02", "during", "MC-03", "comes later in catalog order"),
    ],
)
def test_broken_card_is_caught(parts, cid, key, value, expect):
    errs = errors_after(parts, lambda s, ld, f: card(f, cid).__setitem__(key, value))
    assert any(expect in e for e in errs), errs


def test_duplicate_id_and_missing_field(parts):
    def change(s, ld, f):
        f[0]["cards"].append(copy.deepcopy(f[0]["cards"][0]))
        del f[0]["cards"][1]["question"]

    errs = errors_after(parts, change)
    assert any("id also in" in e for e in errs)
    assert any("missing question" in e for e in errs)


def test_unlisted_family_and_unknown_suite_card(parts):
    def change(s, ld, f):
        s["families"].remove("AG")
        s["suites"]["production-ready"]["ids"].append("ZZ-01")

    errs = errors_after(parts, change)
    assert any("family AG is not in suite.yaml families" in e for e in errs)
    assert any("unknown card ZZ-01" in e for e in errs)


def test_relative_load_values_accepted(parts):
    load = {"shape": "sweep", "levels": ["0.5x saturation", 8], "minutes": "until-done"}
    errs = errors_after(parts, lambda s, ld, f: card(f, "RT-01").__setitem__("load", load))
    assert errs == []


@pytest.mark.parametrize(
    "shape,extends,expect",
    [
        ("priority-mix", "no-such-shape", "priority-mix: extends unknown shape no-such-shape"),
        ("agentic-sessions", "priority-mix", "extends cycle agentic-sessions -> priority-mix -> "),
        ("chat-short", "chat-short", "chat-short: extends cycle chat-short -> chat-short"),
    ],
)
def test_broken_extends_is_reported_not_raised(parts, shape, extends, expect):
    errs = errors_after(parts, lambda s, ld, f: ld[shape].__setitem__("extends", extends))
    assert any(expect in e for e in errs), errs


@pytest.mark.parametrize(
    "extends,expect",
    [
        (["agentic-sessions"], "agentic-sessions-x: extends must name one shape, not list"),
        (
            {"shape": "agentic-sessions"},
            "agentic-sessions-x: extends must name one shape, not dict",
        ),
    ],
)
def test_extends_that_is_not_a_name_is_reported_not_raised(parts, extends, expect):
    def change(s, ld, f):
        ld["agentic-sessions-x"] = {"extends": extends}

    errs = errors_after(parts, change)
    assert any(expect in e for e in errs), errs


@pytest.mark.parametrize(
    "shape,expect",
    [
        ({"params": 42}, "unused: shape unused params must be a mapping, not int"),
        ({"params": ["rate"]}, "unused: shape unused params must be a mapping, not list"),
        (42, "unused: shape unused must be a mapping, not int"),
    ],
)
def test_unused_shape_of_the_wrong_type_is_reported_not_raised(parts, shape, expect):
    errs = errors_after(parts, lambda s, ld, f: ld.__setitem__("unused", shape))
    assert any(expect in e for e in errs), errs


def test_card_load_shape_that_is_not_a_name_is_reported(parts):
    errs = errors_after(
        parts, lambda s, ld, f: card(f, "RT-01").__setitem__("load", {"shape": ["chat-short"]})
    )
    assert any("RT-01: load must be null or name a shape" in e for e in errs), errs


def test_main_reports_a_list_extends_and_leaves_catalog_md(tmp_path, capsys):
    root = tmp_path / "scenarios"
    shutil.copytree(catalog.ROOT, root)
    loads = root / "loads.yaml"
    loads.write_text(
        loads.read_text().replace("extends: agentic-sessions", "extends: [agentic-sessions]", 1)
    )
    before = (root / "CATALOG.md").read_text()
    assert catalog.main(root) == 2
    assert "extends must name one shape, not list" in capsys.readouterr().err
    assert (root / "CATALOG.md").read_text() == before


def test_main_reports_a_broken_extends_and_leaves_catalog_md(tmp_path, capsys):
    root = tmp_path / "scenarios"
    shutil.copytree(catalog.ROOT, root)
    loads = root / "loads.yaml"
    loads.write_text(
        loads.read_text().replace("extends: agentic-sessions", "extends: no-such-shape", 1)
    )
    before = (root / "CATALOG.md").read_text()
    assert catalog.main(root) == 2
    assert "extends unknown shape no-such-shape" in capsys.readouterr().err
    assert (root / "CATALOG.md").read_text() == before


def test_select_skips_by_capability_tier_runner_host_and_budget(parts):
    suite, _, _ = parts
    _, cards = catalog.check(*parts)
    rows, _ = catalog.select(suite, cards, {"router"}, "release")
    st = {c["id"]: s for c, s in rows}
    assert st["MC-01"] == "SKIP target lacks hub"
    assert st["RS-01"].startswith("SKIP disruptive")
    assert st["FN-01"] == "SKIP runs with llmdv"
    assert st["RT-01"].startswith("RUN")
    rows, spent = catalog.select(
        suite, cards, {"hub"}, families=["MC"], budget=10, allow_disruptive=True
    )
    st = {c["id"]: s for c, s in rows}
    assert st["MC-01"].startswith("RUN") and st["MC-02"] == "RUN during MC-01"
    assert st["MC-03"] == "SKIP over the budget"
    assert st["MC-04"] == "SKIP runs during MC-03, which does not run"
    assert spent == 8


def test_family_without_suite_takes_every_layer(parts):
    suite, _, _ = parts
    _, cards = catalog.check(*parts)
    rows, _ = catalog.select(
        suite, cards, set(suite["capabilities"]), families=["MC"], allow_disruptive=True
    )
    assert {c["id"] for c, _ in rows} == {f"MC-0{i}" for i in range(1, 10)}


def test_a_card_brings_its_host(parts):
    suite, _, _ = parts
    _, cards = catalog.check(*parts)
    rows, spent = catalog.select(suite, cards, set(suite["capabilities"]), only=["OB-01", "KV-02"])
    assert [(c["id"], s) for c, s in rows] == [
        ("RT-01", "RUN 12 min"),
        ("KV-02", "RUN during RT-01"),
        ("OB-01", "RUN during RT-01"),
    ]
    assert spent == 12
    rows, _ = catalog.select(suite, cards, {"router", "pd"}, only=["KV-04"], budget=5)
    assert [(c["id"], s) for c, s in rows] == [
        ("RT-01", "SKIP over the budget"),
        ("KV-04", "SKIP runs during RT-01, which does not run"),
    ]


def test_unknown_selection_is_refused(parts):
    suite, _, _ = parts
    _, cards = catalog.check(*parts)
    with pytest.raises(ValueError, match="unknown card XX-01"):
        catalog.select(suite, cards, set(), only=["XX-01"])
    with pytest.raises(ValueError, match="unknown suite"):
        catalog.select(suite, cards, set(), "weekly")
