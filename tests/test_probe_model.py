"""The probe helper's arithmetic and prompt rebuilding, offline."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def probe():
    path = (
        Path(__file__).resolve().parents[1]
        / ".agents/skills/probing-a-fleet-before-asserting/probe_model.py"
    )
    spec = importlib.util.spec_from_file_location("probe_model", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_block_fits_finds_the_block_size_every_repeat_agrees_with(probe):
    # A 64-token block and nothing withheld, as measured on a DSpark deployment.
    samples = [(8946, 8896), (19347, 19328), (35246, 35200), (44046, 44032)]
    assert max(probe.block_fits(samples)) == (64, 0)


def test_block_fits_reads_withheld_blocks(probe):
    # A 512-token block with the last block of every hit withheld for a draft model's KV.
    samples = [(5000, (4999 // 512 - 1) * 512), (9000, (8999 // 512 - 1) * 512)]
    assert (512, 1) in probe.block_fits(samples)
    assert (512, 0) not in probe.block_fits(samples)


def test_block_fits_rejects_a_size_one_sample_contradicts(probe):
    assert (128, 0) not in probe.block_fits([(8946, 8896)])


def test_rendered_text_rebuilds_the_prompt_from_the_top_ranked_tokens(probe):
    logprobs = [
        None,
        {"1": {"rank": 1, "decoded_token": "<ctrl3>"}},
        {"2": {"rank": 1, "decoded_token": "{}"}, "9": {"rank": 2, "decoded_token": "x"}},
        {"3": {"rank": 1, "decoded_token": "<ctrl4>"}},
    ]
    assert probe.rendered_text(logprobs) == "<ctrl3>{}<ctrl4>"


def test_main_refuses_to_run_without_a_phase(probe, capsys):
    with pytest.raises(SystemExit):
        probe.main(["--model", "m"])
    assert "phases" in capsys.readouterr().err


def test_prompts_not_read_are_never_reported_as_the_same(probe):
    assert probe.compare_prompts(None, None) == "rendered prompt unreadable: no comparison"
    assert probe.compare_prompts("a", None) == "rendered prompt unreadable: no comparison"
    assert probe.compare_prompts("a", "a") == "same prompt as no effort"
    assert probe.compare_prompts("a", "b") == "prompt differs"


def test_a_failed_request_is_not_read_as_no_cached_tokens(probe):
    assert probe.cache_reporting(500, {"error": {"message": "boom"}}).startswith(
        "probe request failed"
    )
    assert "no cached tokens" in probe.cache_reporting(200, {"usage": {"prompt_tokens": 9}})
    details = {"usage": {"prompt_tokens_details": {"cached_tokens": 0}}}
    assert probe.cache_reporting(200, details) is None
