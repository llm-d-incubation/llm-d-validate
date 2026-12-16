"""The disconnect_propagates cases against a fake engine and a fake metrics source.

The fake engine counts a long generation in `running` until it ends, and the fake Prometheus
answers the declared query with that count, so the cases see what a running-requests gauge
shows. Healthy, a client's cut stops the generation; the `cancel_ignored` defect keeps it
running, as a layer that never passes the disconnect on does.
"""

from __future__ import annotations

import pytest

from llmdv.profile.loader import ProfileError, load
from tests.fakes import FakeFleet, profile_yaml
from tests.fleet_fakes import FakePrometheus, metrics_environment
from tests.test_suites_against_fake import run_suites

QUERY = "sum(engine_running_requests)"
CASES = {
    "openai_chat.disconnect_propagates",
    "openai_responses.disconnect_propagates",
    "anthropic_messages.disconnect_propagates",
}
CUTS = {"headers", "first_output", "non_streaming"}
DECLARED = (
    "  disconnect_propagation:\n"
    f"    query: '{QUERY}'\n"
    "    counted_within_s: 1\n"
    "    idle_within_s: 1.5\n"
    "    interval_s: 0.1\n"
    "    max_tokens: 4096\n"
)


def _run(tmp_path, fleet, *, declare=True, metrics=True, busy=0, count=None, select=""):
    """Run the cases; `count` replaces the engine's running count, None meaning no series."""

    def answer(expr):
        if expr != QUERY:
            return []
        value = count() if count else fleet.running + busy
        return [] if value is None else [({}, value)]

    with FakePrometheus({}, answer=answer) as prom:
        text = profile_yaml(fleet.base_url, fleet.model)
        if declare:
            text = text.replace("capabilities:\n", "capabilities:\n" + DECLARED, 1)
        if metrics:
            text += metrics_environment(prom.base_url)
        path = tmp_path / "profile.yaml"
        path.write_text(text)
        selected = "disconnect_propagates" + (f" and {select}" if select else "")
        code, records = run_suites(path, tmp_path / "run", "-k", selected)
    return code, [r for r in records if r.get("case_id") in CASES]


def _cut(record):
    return record["nodeid"].split("[")[-1].rstrip("]").split("-")[-1]


def _covers_every_case_and_cut(records):
    assert {(r["case_id"], _cut(r)) for r in records} == {(c, k) for c in CASES for k in CUTS}


def test_a_cut_that_reaches_the_engine_passes(tmp_path):
    with FakeFleet(cancel_probe=True) as fleet:
        code, records = _run(tmp_path, fleet)
    _covers_every_case_and_cut(records)
    assert {r["outcome"] for r in records} == {"pass"}, records
    assert code == 0
    for record in records:
        checks = {c["name"]: c for c in record["checks"]}
        assert {"baseline_running", "client_cut", "counted_before_cut", "time_to_idle"} <= set(
            checks
        )
        assert checks["time_to_idle"]["ok"]


@pytest.mark.parametrize("cut", sorted(CUTS))
@pytest.mark.parametrize("api", ["chat", "responses", "messages"])
def test_an_engine_that_keeps_generating_fails_at_every_cut(tmp_path, api, cut):
    """One case per run: the request the defect leaves running would make the next one's
    baseline busy, and that case would skip rather than fail."""
    with FakeFleet(cancel_probe=True, cancel_ignored=True) as fleet:
        code, records = _run(tmp_path, fleet, select=f"{api} and {cut}")
    assert code == 1 and len(records) == 1, records
    assert (records[0]["outcome"], _cut(records[0])) == ("fail", cut), records[0]
    failed = [c["name"] for c in records[0]["checks"] if not c["ok"]]
    assert set(failed) == {"time_to_idle"}, records[0]["checks"]


def test_a_count_that_never_includes_the_request_fails(tmp_path):
    """A read that cannot see the request would pass every cut; it fails instead."""
    with FakeFleet(cancel_probe=True) as fleet:
        code, records = _run(tmp_path, fleet, count=lambda: 0, select="chat")
    assert code == 1 and {_cut(r) for r in records} == CUTS
    for record in records:
        assert record["outcome"] == "fail", record
        failed = [c["name"] for c in record["checks"] if not c["ok"]]
        assert set(failed) == {"counted_before_cut"}, record["checks"]


def test_a_query_with_no_series_fails(tmp_path):
    with FakeFleet(cancel_probe=True) as fleet:
        code, records = _run(tmp_path, fleet, count=lambda: None, select="chat and headers")
    assert code == 1 and len(records) == 1
    failed = [c["name"] for c in records[0]["checks"] if not c["ok"]]
    assert set(failed) == {"baseline series"}, records[0]["checks"]
    assert fleet.posts == 0


def test_without_the_declaration_every_case_is_undeclared(tmp_path):
    with FakeFleet(cancel_probe=True) as fleet:
        _, records = _run(tmp_path, fleet, declare=False)
    _covers_every_case_and_cut(records)
    assert {(r["outcome"], r["skip_class"]) for r in records} == {("skip", "undeclared")}
    assert fleet.posts == 0


def test_without_a_metrics_source_every_case_needs_instrumentation(tmp_path):
    with FakeFleet(cancel_probe=True) as fleet:
        _, records = _run(tmp_path, fleet, metrics=False)
    _covers_every_case_and_cut(records)
    assert {(r["outcome"], r["skip_class"]) for r in records} == {
        ("skip", "requires_instrumentation")
    }
    assert fleet.posts == 0


def test_a_busy_baseline_skips_before_sending(tmp_path):
    with FakeFleet(cancel_probe=True) as fleet:
        _, records = _run(tmp_path, fleet, busy=1)
    _covers_every_case_and_cut(records)
    assert {(r["outcome"], r["skip_class"]) for r in records} == {
        ("skip", "requires_instrumentation")
    }
    assert all("idle deployment" in r["reason"] for r in records)
    assert fleet.posts == 0


def test_a_shared_fleet_excludes_the_cases(tmp_path):
    with FakeFleet(cancel_probe=True) as fleet, FakePrometheus({}) as prom:
        text = profile_yaml(fleet.base_url, fleet.model, fleet_policy="shared")
        text = text.replace("capabilities:\n", "capabilities:\n" + DECLARED, 1)
        path = tmp_path / "profile.yaml"
        path.write_text(text + metrics_environment(prom.base_url))
        _, records = run_suites(path, tmp_path / "run", "-k", "disconnect_propagates")
    records = [r for r in records if r.get("case_id") in CASES]
    assert records
    assert {(r["outcome"], r["skip_class"]) for r in records} == {("skip", "excluded_by_policy")}
    assert fleet.posts == 0


BASE = """
schema: llmdv.profile/1
name: p
vantage: external
model: {public_id: m}
capabilities:
  disconnect_propagation: %s
ingresses:
  - id: a
    kind: engine
    base_url: http://localhost:1
    auth: {type: none}
    surfaces: [chat_completions]
"""


def load_with(tmp_path, block, ingress_extra=""):
    path = tmp_path / "p.yaml"
    path.write_text(BASE % block + ingress_extra)
    return load(path)


@pytest.mark.parametrize(
    ("block", "problem"),
    [
        ("{idle: 0}", "query: expected a PromQL"),
        (f"{{query: '{QUERY}', idle_within_s: 0}}", "idle_within_s: expected a positive"),
        (f"{{query: '{QUERY}', interval_s: 5, counted_within_s: 2}}", "shorter than interval"),
        (f"{{query: '{QUERY}', max_tokens: 0}}", "max_tokens: expected a positive integer"),
        (f"{{query: '{QUERY}', idle: -1}}", "idle: expected a number of zero or more"),
        (f"{{query: '{QUERY}', within_s: 10}}", "within_s"),
    ],
)
def test_an_invalid_declaration_is_refused(tmp_path, block, problem):
    with pytest.raises(ProfileError, match=problem):
        load_with(tmp_path, block)


def test_defaults_and_an_ingress_override_or_clear(tmp_path):
    profile = load_with(tmp_path, f"{{query: '{QUERY}'}}")
    config = profile.ingresses[0].capabilities.disconnect_propagation
    assert (config.query, config.idle, config.max_tokens) == (QUERY, 0.0, 8192)
    assert (config.counted_within_s, config.idle_within_s, config.interval_s) == (30, 30, 1)

    override = "    capabilities:\n      disconnect_propagation: {idle_within_s: 5}\n"
    overridden = load_with(tmp_path, f"{{query: '{QUERY}'}}", override)
    assert overridden.ingresses[0].capabilities.disconnect_propagation.idle_within_s == 5
    assert overridden.ingresses[0].capabilities.disconnect_propagation.query == QUERY

    cleared = "    capabilities: {disconnect_propagation: null}\n"
    profile = load_with(tmp_path, f"{{query: '{QUERY}'}}", cleared)
    assert profile.ingresses[0].capabilities.disconnect_propagation is None
