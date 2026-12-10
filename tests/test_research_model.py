"""The research helper reads a model's intent offline, from the text it was given."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def research():
    path = (
        Path(__file__).resolve().parents[1]
        / ".agents/skills/writing-an-infra-profile/research_model.py"
    )
    spec = importlib.util.spec_from_file_location("research_model", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_template_switches_name_the_kwargs_a_request_can_flip(research):
    template = (
        "{%- if enable_thinking is defined and enable_thinking is false %}<no-think>{% endif %}"
        "{%- if tools %}{{ tools | tojson }}{% endif %}"
        "{%- for m in messages %}{{ m.content }}{% endfor %}"
    )
    switches = research.template_switches(template)
    assert switches["tested"] == ["enable_thinking"]
    assert switches["counts"]["enable_thinking"] == 2
    assert switches["counts"]["reasoning_effort"] == 0
    assert switches["counts"]["tools"] == 2


def test_card_lines_keep_limitations_and_drop_unrelated_lines(research):
    card = "\n".join(
        [
            "# A model",
            "Trained on many tokens.",
            "## Bias, Risks and Limitations",
            "- Text only: the model cannot read images.",
            "- Fixed reasoning effort: the model always reasons.",
            "Licensed under the model license.",
        ]
    )
    lines = research.card_lines(card)
    assert lines == [
        "3: ## Bias, Risks and Limitations",
        "4: - Text only: the model cannot read images.",
        "5: - Fixed reasoning effort: the model always reasons.",
    ]


def test_card_lines_stop_at_the_limit(research):
    assert len(research.card_lines("\n".join(["tool use"] * 100), limit=7)) == 7


def test_main_asks_for_the_stacks_repositories_instead_of_assuming_them(research, capsys):
    with pytest.raises(SystemExit):
        research.main(["Org/Model"])
    err = capsys.readouterr().err
    assert "--repo" in err
    assert "vllm-project/vllm" in err and "sgl-project/sglang" in err


def test_report_searches_only_the_named_repositories(research, monkeypatch):
    searched = []
    monkeypatch.setattr(research, "fetch", lambda path: None)
    monkeypatch.setattr(
        research, "github_hits", lambda repo, term, limit: searched.append(repo) or []
    )
    research.report("Org/Model", [], 5, ["sgl-project/sglang"])
    assert searched == ["sgl-project/sglang"]


def test_a_failed_search_is_reported_apart_from_no_hits(research, monkeypatch):
    def hits(repo, term, limit):
        if repo == "org/renamed":
            raise RuntimeError("Invalid search query")
        return []

    monkeypatch.setattr(research, "fetch", lambda path: None)
    monkeypatch.setattr(research, "github_hits", hits)
    out = research.report("Org/Model", [], 5, ["org/renamed", "org/quiet"])
    renamed, quiet = out.split('### org/renamed: "Model"')[1].split('### org/quiet: "Model"')
    assert "Search failed" in renamed and "Invalid search query" in renamed
    assert "None found." in quiet.split("## Read by hand")[0]
    assert "Search failed" not in quiet


def hub(research, monkeypatch, files: dict):
    """Serve `files` (path to bytes, or an HTTP status) in place of the Hugging Face hub."""
    import io
    import urllib.error

    def urlopen(request, timeout):
        path = request.full_url.removeprefix(research.HUB + "/")
        found = files.get(path, 404)
        if isinstance(found, int):
            raise urllib.error.HTTPError(request.full_url, found, "", {}, None)
        return io.BytesIO(found)

    monkeypatch.setattr(research.urllib.request, "urlopen", urlopen)


def test_a_gated_model_reads_as_unread_not_as_absent(research, monkeypatch):
    raw = "Org/Gated/raw/main/"
    hub(
        research,
        monkeypatch,
        {
            "api/models/Org/Gated": b'{"gated": "manual", "siblings": []}',
            "api/models/Org/Gated/discussions": b'{"discussions": []}',
            **{raw + name: 401 for name in ("README.md", "chat_template.jinja", "config.json")},
            **{raw + name: 401 for name in ("tokenizer_config.json", "generation_config.json")},
        },
    )
    out = research.report("Org/Gated", [], 5, [])
    assert "No chat template on the hub" not in out
    assert "Could not read the chat template: HTTP 401" in out
    assert "Could not read the card: HTTP 401" in out
    assert "generation_config: could not read (HTTP 401" in out
    assert "gated: manual" in out


def test_a_missing_file_still_reads_as_absent(research, monkeypatch):
    hub(research, monkeypatch, {"api/models/Org/Bare": b'{"siblings": []}'})
    out = research.report("Org/Bare", [], 5, [])
    assert "No chat template on the hub." in out and "No model card on the hub." in out
    assert "generation_config: none" in out


def test_named_templates_in_tokenizer_config_are_all_read(research, monkeypatch):
    named = [
        {"name": "default", "template": "{{ messages }}"},
        {"name": "tool_use", "template": "{%- if tools is defined %}{{ tools }}{% endif %}"},
    ]
    config = json.dumps({"chat_template": named}).encode()
    hub(research, monkeypatch, {"Org/Named/raw/main/tokenizer_config.json": config})
    out = research.report("Org/Named", [], 5, [])
    assert "from tokenizer_config.json (default, tool_use)" in out
    assert "tested with `is defined`: tools" in out


def test_a_processor_chat_template_json_is_read(research, monkeypatch):
    template = json.dumps({"chat_template": "{%- if enable_thinking is defined %}{% endif %}"})
    hub(research, monkeypatch, {"Org/Vision/raw/main/chat_template.json": template.encode()})
    out = research.report("Org/Vision", [], 5, [])
    assert "tested with `is defined`: enable_thinking" in out


def test_a_missing_gh_is_a_failed_search(research, monkeypatch):
    def run(*args, **kwargs):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(research.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="gh did not run"):
        research.github_hits("org/repo", "Model", 5)
