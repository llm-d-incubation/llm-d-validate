"""The research helper reads a model's intent offline, from the text it was given."""

from __future__ import annotations

import importlib.util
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
