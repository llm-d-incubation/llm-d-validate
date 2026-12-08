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
