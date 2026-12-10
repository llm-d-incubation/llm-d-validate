import pytest
import yaml

from tests.fakes import FakeFleet
from tests.test_suites_against_fake import run_suites, write_profile

FIELD = "kv_transfer_prompt_token_ids"
# Surface -> (the case's test function, the declaration block, the refusal case's selector).
SURFACES = {
    "chat_completions": (
        "test_chat_forwarded_prompt_ids",
        "chat_fields",
        "test_chat_request_field",
    ),
    "responses": (
        "test_responses_forwarded_prompt_ids",
        "responses_features",
        "test_responses_request_feature",
    ),
}


def run_case(tmp_path, surface, fleet_mode, declared, known=(), refusal=False):
    case, block, refusal_case = SURFACES[surface]
    with FakeFleet(forwarded_prompt_ids=fleet_mode) as fleet:
        path = write_profile(tmp_path, fleet, responses=True)
        raw = yaml.safe_load(path.read_text())
        raw["ingresses"][0]["surfaces"] = [surface]
        raw["capabilities"] = {block: {FIELD: declared}}
        if known:
            raw["known_failures"] = list(known)
        path.write_text(yaml.safe_dump(raw))
        selector = f"{case} or ({refusal_case} and {FIELD})" if refusal else case
        return run_suites(path, tmp_path / "run", "-k", selector)


@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize("disposition", ["ignored", "accepted"])
def test_declared_prompt_source_passes(tmp_path, surface, disposition):
    code, records = run_case(tmp_path, surface, disposition, disposition)
    assert code == 0, records
    assert [r["outcome"] for r in records] == ["pass"], records
    assert any(c["name"] == "prompt_source" and c["ok"] for c in records[0]["checks"])


@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize(
    ("fleet_mode", "declared", "check"),
    [
        # vllm-project/vllm#62307: an aggregated server runs the forwarded ids as the prompt.
        ("accepted", "ignored", "prompt_source"),
        # The fix before vllm-project/vllm#62333: an aggregated server refuses the request.
        ("rejected", "ignored", "field_status"),
        # A disaggregated decode stage that drops the ids and renders the request again.
        ("ignored", "accepted", "prompt_source"),
    ],
)
def test_undeclared_prompt_source_fails(tmp_path, surface, fleet_mode, declared, check):
    code, records = run_case(tmp_path, surface, fleet_mode, declared)
    assert code == 1, records
    assert [r["outcome"] for r in records] == ["fail"], records
    assert any(c["name"] == check and not c["ok"] for c in records[0]["checks"]), records


@pytest.mark.parametrize("surface", SURFACES)
def test_rejected_is_left_to_the_field_probe(tmp_path, surface):
    code, records = run_case(tmp_path, surface, "rejected", "rejected", refusal=True)
    assert code == 0, records
    outcomes = sorted(r["outcome"] for r in records)
    assert outcomes == ["pass", "skip"], records
    skipped = [r for r in records if r["outcome"] == "skip"]
    assert skipped[0]["case_id"].endswith(".forwarded_prompt_ids"), records


@pytest.mark.parametrize("surface", SURFACES)
def test_pre_fix_substitution_is_labelled_known(tmp_path, surface):
    entry = {
        "check": "prompt_source",
        "cases": ["openai_*.forwarded_prompt_ids"],
        "issue": "vllm-project/vllm#62307",
        "fix": "vllm-project/vllm#62333",
    }
    code, records = run_case(tmp_path, surface, "accepted", "ignored", known=[entry])
    assert code == 1, records
    assert records[0]["outcome"] == "fail"
    assert records[0]["known_failure"]["status"] == "known", records
