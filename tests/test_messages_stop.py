"""Stop sequences and token limits against fleets that ignore them or misreport them."""

from __future__ import annotations

import pytest
import yaml

from tests.fakes import FakeFleet
from tests.test_messages_features import CONTEXT, by_variant, declare, failed, fake, run, sent
from tests.test_suites_against_fake import run_suites

STOP = "anthropic_messages.stop_sequence"
LIMIT = "anthropic_messages.max_tokens_stop"
PARSED = {"parser": "fake", "field_name": "reasoning", "default_on": True}


@pytest.mark.parametrize(
    "defect,passes",
    [
        (None, True),
        ("ignores_stop_sequence", False),
        ("stop_reason_only", False),
        ("no_stop_sequence_field", False),
    ],
)
def test_stop_sequence_is_honoured_and_named(tmp_path, defect, passes):
    with fake(defect=defect) as fleet:
        code, records = run(tmp_path, fleet, "test_stop_sequence_ends", checks=["stop_sequences"])
    variants = by_variant(records, STOP)
    assert set(variants) == {"message", "stream"}
    for mode, record in variants.items():
        assert record["outcome"] == ("pass" if passes else "fail"), (mode, record)
        assert failed(record, "stop_sequence") is not passes
    assert code == (0 if passes else 1)
    for exchange in sent(tmp_path):
        assert exchange["request_body"]["stop_sequences"] == [", 7"]


def run_reasoning(tmp_path, reasons, thinking):
    """The stop case against a fake that reasons by default, as vLLM serves a thinking model."""
    with fake(reasons=reasons) as fleet:
        path = declare(tmp_path, fleet, checks=["stop_sequences"], messages_thinking=thinking)
        raw = yaml.safe_load(path.read_text())
        raw["model"]["reasoning"] = PARSED
        path.write_text(yaml.safe_dump(raw))
        code, records = run_suites(
            path, tmp_path / "run", "-k", "test_stop_sequence_ends", "--llmdv-evidence", "all"
        )
    return code, by_variant(records, STOP)


def test_stop_sequence_turns_thinking_off_where_the_model_reasons(tmp_path):
    """Thinking off, the sequence meets the answer even where the fleet matches the thinking."""
    code, variants = run_reasoning(tmp_path, True, ["enabled", "disabled"])
    assert {m: r["outcome"] for m, r in variants.items()} == {"message": "pass", "stream": "pass"}
    assert code == 0
    for exchange in sent(tmp_path):
        assert exchange["request_body"]["thinking"] == {"type": "disabled"}


def test_stop_sequence_met_in_the_thinking_is_not_a_pass(tmp_path):
    """With no way to turn thinking off, a request cut inside the thinking has no answer."""
    code, variants = run_reasoning(tmp_path, True, [])
    assert code == 1
    for mode, record in variants.items():
        assert record["outcome"] == "fail", (mode, record)
        assert failed(record, "stop_sequence"), (mode, record["checks"])
    for exchange in sent(tmp_path):
        assert "thinking" not in exchange["request_body"]


def test_stop_sequence_passes_with_thinking_on_where_the_answer_alone_is_matched(tmp_path):
    code, variants = run_reasoning(tmp_path, "stop_skips_reasoning", [])
    assert {m: r["outcome"] for m, r in variants.items()} == {"message": "pass", "stream": "pass"}
    assert code == 0


@pytest.mark.parametrize(
    "fleet_factory,passes",
    [
        (lambda: fake(), True),
        (lambda: fake(defect="overruns_max_tokens"), False),
        (lambda: FakeFleet(max_model_len=CONTEXT), False),
    ],
    ids=["faithful", "overrun", "unaware"],
)
def test_max_tokens_one_stops_at_the_limit(tmp_path, fleet_factory, passes):
    with fleet_factory() as fleet:
        code, records = run(
            tmp_path, fleet, "test_max_tokens_one_stops", checks=["max_tokens_limit"]
        )
    (record,) = [r for r in records if r.get("case_id") == LIMIT]
    assert record["outcome"] == ("pass" if passes else "fail"), record
    assert failed(record, "max_tokens_stop") is not passes
    (exchange,) = sent(tmp_path)
    assert exchange["request_body"]["max_tokens"] == 1


def test_stop_cases_are_opt_in(tmp_path):
    with fake() as fleet:
        code, records = run(tmp_path, fleet, "test_stop_sequence_ends or test_max_tokens_one")
        assert not [s for s in fleet.seen if s[0] == "POST"]
    assert code == 0 and {r["skip_class"] for r in records} == {"undeclared"}
