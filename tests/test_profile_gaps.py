"""Profile gaps compare effective declarations, not YAML text."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def gaps():
    path = (
        Path(__file__).resolve().parents[1]
        / ".agents/skills/writing-an-infra-profile/profile_gaps.py"
    )
    spec = importlib.util.spec_from_file_location("profile_gaps", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def view(capabilities=None, model=None, error_status=None, failures=()):
    return {
        "capabilities": capabilities or {},
        "sentinels": {"prompt_pins": None, "render_pins": None, "contract_baseline": None},
        "model": model or {},
        "error_status": error_status or {},
        "known_failures": {json.dumps(f) for f in failures},
    }


def test_reports_what_references_declare_and_the_new_profile_leaves_empty(gaps):
    new = view({"cache_reuse": None}, {"tools.markup": []})
    refs = {
        "a": view(
            {"cache_reuse": {"min_ratio": 0.9}},
            {"tools.markup": ["<tool_call>"]},
            {"image_input": [400]},
        ),
        "b": view({"cache_reuse": {"min_ratio": 0.9}}, {"tools.markup": ["<|call|>"]}),
    }
    text = "\n".join(gaps.gaps(new, refs))
    assert "`cache_reuse`: set by 2/2 (a, b)" in text
    assert "`tools.markup`: set by 2/2 (a, b)" in text
    assert "`image_input`: set by 1/2 (a)" in text


def test_a_value_every_reference_shares_is_not_reported_as_copied(gaps):
    efforts = ["low", "medium", "high"]
    new = view({"chat_reasoning_efforts": efforts, "messages_efforts": efforts})
    refs = {
        "a": view({"chat_reasoning_efforts": efforts, "messages_efforts": efforts}),
        "b": view({"chat_reasoning_efforts": ["high"], "messages_efforts": efforts}),
    }
    text = "\n".join(gaps.gaps(new, refs))
    assert "`chat_reasoning_efforts`: identical to a; the others differ" in text
    assert "messages_efforts`: identical" not in text


def test_known_failures_every_reference_carries_are_expected_not_labelled(gaps):
    shared = ["choice_index", [], "BerriAI/litellm#47109"]
    only_a = ["stop_reason", ["openai_chat.stop_reason"], "BerriAI/litellm#47945"]
    refs = {"a": view(failures=[shared, only_a]), "b": view(failures=[shared])}
    text = "\n".join(gaps.gaps(view(), refs))
    assert "`choice_index` (any case): BerriAI/litellm#47109" in text
    assert "stop_reason" not in text


def profile(path: Path, reasoning: str = "", failures: str = "") -> str:
    path.write_text(
        "schema: llmdv.profile/1\n"
        f"name: {path.stem}\n"
        f"model: {{public_id: org/model{reasoning}}}\n"
        "ingresses:\n"
        "  - {id: gateway, kind: gateway, base_url: 'http://gateway.invalid'}\n"
        "  - {id: router, kind: router, base_url: 'http://router.invalid'}\n"
        f"{failures}"
    )
    return str(path)


def test_a_reasoning_field_the_references_set_is_reported_field_by_field(gaps, tmp_path):
    new = gaps.view(profile(tmp_path / "new.yaml"), "gateway")
    ref = gaps.view(profile(tmp_path / "ref.yaml", ", reasoning: {parser: deepseek_r1}"), "gateway")
    text = "\n".join(gaps.gaps(new, {"ref": ref}))
    assert "`reasoning.parser`: set by 1/1 (ref)" in text


def test_known_failures_are_scoped_to_the_ingress_with_their_case_lists(gaps, tmp_path):
    failures = (
        "known_failures:\n"
        "  - {check: stop_reason, cases: [b.case, a.case], issue: org/repo#1, fix: org/repo#2}\n"
        "  - {check: choice_index, ingress: router, issue: org/repo#3}\n"
    )
    ref = gaps.view(profile(tmp_path / "ref.yaml", failures=failures), "gateway")
    text = "\n".join(gaps.gaps(gaps.view(profile(tmp_path / "new.yaml"), "gateway"), {"r": ref}))
    assert "`stop_reason` a.case, b.case: org/repo#1" in text
    assert "choice_index" not in text


def test_a_profile_that_does_not_load_exits_2_naming_the_file(gaps, tmp_path, capsys):
    new = profile(tmp_path / "new.yaml")
    assert gaps.main([new, "gateway", str(tmp_path / "missing.yaml")]) == 2
    assert gaps.main([new, "absent", new]) == 2
    err = capsys.readouterr().err
    assert "missing.yaml" in err and "no ingress 'absent'" in err
