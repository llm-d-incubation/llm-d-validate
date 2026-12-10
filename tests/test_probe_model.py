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


def test_scrub_removes_the_backend_host_a_gateway_error_names(probe):
    ingress = probe.Ingress("https://gw.example.test/", "sk-secret", "m", 5)
    body = (
        '{"error": {"message": "litellm.InternalServerError: Hosted_vllmException - Cannot '
        "connect to host model-serving.team-a.svc.cluster.local:8000 ssl:default via "
        'http://10.1.2.3:8000/v1 for sk-secret at gw.example.test"}}'
    )
    text = ingress.scrub(body)
    for secret in ("team-a", "svc.cluster", "10.1.2.3", "sk-secret", "gw.example.test"):
        assert secret not in text
    assert "litellm.InternalServerError" in text


def test_error_scrubs_before_it_truncates(probe):
    ingress = probe.Ingress("https://gw.example.test", None, "m", 5)
    host = "private-backend.ns.svc.cluster.local"
    body = {"error": {"message": "x" * 100 + f" Cannot connect to host {host}"}}
    assert "private" not in ingress.error(500, body)


def test_salt_draws_no_conclusion_from_failed_requests(probe):
    failed = {"A": None, "A again": None, "B": None, "none": None, "none again": None}
    assert "no conclusion" in probe.salt_verdict(failed)


def test_salt_tells_isolation_from_a_dropped_salt(probe):
    isolated = {"A": 0, "A again": 19456, "B": 0, "none": 0, "none again": 0}
    dropped = {"A": 0, "A again": 23040, "B": 23040, "none": 23040, "none again": 23040}
    assert probe.salt_verdict(isolated).startswith("isolated")
    assert "never reached the engine" in probe.salt_verdict(dropped)


def test_effect_reads_a_larger_high_effort_as_acting(probe):
    # Measured through a gateway: high effort spent about 1.7 times the output of low.
    assert "acts" in probe.effect_verdict([231, 142, 189, 175], [292, 252, 421, 270])
    assert "alike" in probe.effect_verdict([200, 210, 190, 205], [205, 198, 215, 200])
    assert "no conclusion" in probe.effect_verdict([], [])


def test_a_phase_whose_requests_all_fail_exits_nonzero(probe, monkeypatch, capsys):
    monkeypatch.setenv("LLMDV_GATEWAY_URL", "https://gw.example.test")
    monkeypatch.setenv("LLMDV_GATEWAY_KEY", "k")

    def post(self, path, body):
        self.failures += 1
        return 500, {"error": {"message": "Cannot connect to host a.b.svc"}}

    monkeypatch.setattr(probe.Ingress, "post", post)
    assert probe.main(["--model", "m", "salt", "inputs"]) == 1
    out = capsys.readouterr().out
    assert "isolated" not in out and "declare image_input" not in out
    assert "a.b.svc" not in out
    assert "rerun this phase" in out


def test_control_repeats_every_phase_named(probe, monkeypatch):
    monkeypatch.setenv("LLMDV_GATEWAY_URL", "https://gw.example.test")
    monkeypatch.setenv("LLMDV_GATEWAY_KEY", "k")
    seen = []
    monkeypatch.setattr(probe, "markup", lambda ingress: seen.append(ingress.model))
    probe.main(["--model", "m", "--control", "c", "markup"])
    assert seen == ["m", "c"]
