import pytest
import yaml

from tests.fakes import FakeFleet
from tests.test_suites_against_fake import run_suites, write_profile

CASE = "test_chat_forwarded_prompt_ids"


def run_case(tmp_path, fleet_mode, declared, *selector):
    with FakeFleet(forwarded_prompt_ids=fleet_mode) as fleet:
        path = write_profile(tmp_path, fleet)
        raw = yaml.safe_load(path.read_text())
        raw["capabilities"] = {"chat_fields": {"kv_transfer_prompt_token_ids": declared}}
        path.write_text(yaml.safe_dump(raw))
        return run_suites(path, tmp_path / "run", "-k", " or ".join(selector or (CASE,)))


@pytest.mark.parametrize("disposition", ["ignored", "accepted"])
def test_declared_prompt_source_passes(tmp_path, disposition):
    code, records = run_case(tmp_path, disposition, disposition)
    assert code == 0, records
    assert [r["outcome"] for r in records] == ["pass"], records
    assert any(c["name"] == "prompt_source" and c["ok"] for c in records[0]["checks"])


@pytest.mark.parametrize(
    ("fleet_mode", "declared", "check"),
    [
        # vllm-project/vllm#62307: an aggregated server runs the forwarded ids as the prompt.
        ("accepted", "ignored", "prompt_source"),
        # The fix before vllm-project/vllm#62333: an aggregated server refuses the request.
        ("rejected", "ignored", "field_status"),
        # A disaggregated decode stage that drops the ids and renders `messages` again.
        ("ignored", "accepted", "prompt_source"),
    ],
)
def test_undeclared_prompt_source_fails(tmp_path, fleet_mode, declared, check):
    code, records = run_case(tmp_path, fleet_mode, declared)
    assert code == 1, records
    assert [r["outcome"] for r in records] == ["fail"], records
    assert any(c["name"] == check and not c["ok"] for c in records[0]["checks"]), records


def test_rejected_is_left_to_the_field_probe(tmp_path):
    code, records = run_case(
        tmp_path,
        "rejected",
        "rejected",
        CASE,
        "test_chat_request_field and kv_transfer_prompt_token_ids",
    )
    assert code == 0, records
    outcomes = {r["case_id"]: r["outcome"] for r in records}
    assert outcomes == {
        "openai_chat.forwarded_prompt_ids": "skip",
        "openai_chat.request_field": "pass",
    }, records


def test_pre_fix_substitution_is_labelled_known(tmp_path):
    with FakeFleet(forwarded_prompt_ids="accepted") as fleet:
        path = write_profile(tmp_path, fleet)
        raw = yaml.safe_load(path.read_text())
        raw["capabilities"] = {"chat_fields": {"kv_transfer_prompt_token_ids": "ignored"}}
        raw["known_failures"] = [
            {
                "check": "prompt_source",
                "cases": ["openai_chat.forwarded_prompt_ids"],
                "issue": "vllm-project/vllm#62307",
                "fix": "vllm-project/vllm#62333",
            }
        ]
        path.write_text(yaml.safe_dump(raw))
        code, records = run_suites(path, tmp_path / "run", "-k", CASE)
    assert code == 1, records
    assert records[0]["outcome"] == "fail"
    assert records[0]["known_failure"]["status"] == "known", records
