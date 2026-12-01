"""Offline regressions for `field_options.stop_skips_reasoning`.

The fakes reason by default about one prompt. With `reasons=True` they match a stop string in
the reasoning, as vLLM does without vllm-project/vllm#64088; with `"stop_skips_reasoning"` they
match the answer only, as it does with it.
"""

from __future__ import annotations

import pytest
import yaml

from llmdv.suites.field_options.test_stop_in_reasoning import stop_phrase
from tests.fakes import FakeFleet
from tests.test_suites_against_fake import run_suites, write_profile

CASE = "test_stop_string_in_reasoning_keeps_the_answer"
SURFACES = ["chat_completions", "messages"]
MODES = ["json", "sse"]
RUNS = [f"{surface}/{mode}" for surface in SURFACES for mode in MODES]
PARSED = {"parser": "fake", "field_name": "reasoning", "default_on": True}


def run(tmp_path, reasons, capability=True, reasoning=PARSED):
    with FakeFleet(
        openai_contract=True, openai_reasons=reasons, anthropic={"reasons": reasons}
    ) as fleet:
        path = write_profile(tmp_path, fleet, responses=False)
        raw = yaml.safe_load(path.read_text())
        raw["ingresses"][0]["surfaces"] = SURFACES
        raw["model"]["reasoning"] = reasoning
        raw["capabilities"] = {"stop_skips_reasoning": capability}
        path.write_text(yaml.safe_dump(raw))
        code, records = run_suites(path, tmp_path / "run", "-k", CASE)
    assert records, f"no results for {CASE}"
    return code, {r["variant"]: r for r in records}


def test_passes_where_stop_strings_skip_the_reasoning(tmp_path):
    code, records = run(tmp_path, "stop_skips_reasoning")
    assert {k: r["outcome"] for k, r in records.items()} == dict.fromkeys(RUNS, "pass")
    assert code == 0
    for record in records.values():
        checks = {c["name"]: c for c in record["checks"]}
        assert checks["stop_phrase"]["observed"] == "user asks"
        assert checks["stop_in_reasoning"]["ok"]


def test_fails_where_a_stop_string_in_the_reasoning_ends_the_request(tmp_path):
    code, records = run(tmp_path, True)
    assert code == 1
    assert set(records) == set(RUNS)
    for key, record in records.items():
        assert record["outcome"] == "fail", record
        failed = [c["name"] for c in record["checks"] if not c["ok"]]
        assert failed == ["stop_in_reasoning"], (key, record["checks"])


@pytest.mark.parametrize(
    "capability,reasoning",
    [
        (False, PARSED),
        (["messages"], PARSED),
        (True, {"parser": None, "inline_tag": "think", "default_on": True}),
        (True, {**PARSED, "default_on": False}),
    ],
    ids=["undeclared", "other_surface", "inline_reasoning", "reasoning_off_by_default"],
)
def test_skips_as_undeclared(tmp_path, capability, reasoning):
    code, records = run(tmp_path, True, capability, reasoning)
    for record in records.values():
        if capability == ["messages"] and record["surface"] == "messages":
            assert record["outcome"] == "fail"  # declared there, and the fake matches reasoning
            continue
        assert record["outcome"] == "skip", record
        assert record["skip_class"] == "undeclared", record


def test_stop_phrase_avoids_the_first_word_and_the_answer():
    assert stop_phrase("The user asks for Paris", "Paris") == "user asks"
    assert stop_phrase("The answer is Paris", "The answer is Paris") is None
    assert stop_phrase("Hm", "Paris") is None
