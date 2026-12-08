"""Every prompt form, echo, choices and streaming of the prompt API.

Harnesses send batches of prompts and pre-tokenized prompts to `/v1/completions`, ask for the
prompt back with `echo`, and compare streamed text with the JSON result. Each form has its own
observable effect: one choice per prompt, a prompt count equal to the ids sent, the prompt at
the head of the text, the same text either way.

Each choice must also answer its own prompt. A stack that decodes every prompt of a list from
the first prompt's KV (a prefill/decode split that hands one KV transfer to several prompts)
returns well-formed choices with the first prompt's answer, so the strings ask for two facts
with one well-known word each, and the token-id lists must not share a continuation.
"""

from __future__ import annotations

import re

import pytest

from ...assertions import assert_usage_present_and_consistent, fail
from ...assertions.samples import draw, judge, sample
from ...evidence import journal
from ..conftest import budget_for, check_choice, check_completion, last_seq, throttle_aware
from ..openai_contract import (
    assemble_stream,
    check_generation,
    require_contract,
    stream_frames,
)

pytestmark = pytest.mark.surface("completions")

IDS = [1000, 1001, 1002, 1003, 1004, 1005, 1006, 1007]
FORMS = {
    "strings": (["The capital of France is", "The capital of Japan is"], 2, None),
    "token_ids": (IDS, 1, len(IDS)),
    "token_id_lists": ([IDS[:4], IDS[4:]], 2, len(IDS)),
}
# The word each string prompt's continuation names at temperature 0.
ANSWERS = {"strings": ["Paris", "Tokyo"]}


def _choices(response: dict, count: int) -> list[dict]:
    choices = response.get("choices")
    indices = sorted(
        c.get("index") for c in choices or [] if isinstance(c, dict) and type(c.get("index")) is int
    )
    if not (isinstance(choices, list) and indices == list(range(count))):
        fail("choice_indices", indices, f"indexes 0..{count - 1}, one per prompt and sample")
    journal.record("choice_indices", indices, f"indexes 0..{count - 1}", ok=True)
    return choices


def _check_prompt_answers(choices: list[dict], form: str, count: int) -> None:
    """Choice i answers prompt i: names its prompt's word, or differs from the other choices."""
    texts = [next(c.get("text") for c in choices if c.get("index") == i) for i in range(count)]
    words = ANSWERS.get(form)
    if words:
        expected = ", ".join(f"choice {i} names {word}" for i, word in enumerate(words))
        right = all(
            re.search(rf"\b{word}\b", t, re.I) for t, word in zip(texts, words, strict=True)
        )
    else:
        expected = "a different text for each distinct prompt"
        right = len(set(texts)) == count
    if not right:
        fail("prompt_answer", texts, f"{expected}: each choice answers its own prompt")
    journal.record("prompt_answer", texts, expected, ok=True)


@pytest.mark.case_id("openai_completions.prompt_forms")
@pytest.mark.parametrize("form", list(FORMS))
def test_completions_prompt_forms(client, surface, model, ingress, form):
    require_contract(ingress, surface)
    prompt, count, prompt_tokens = FORMS[form]
    body = surface.minimal_body(model.public_id, 8, prompt)
    completion = check_generation(
        client.post(surface.path, json_body=body), surface, model, ingress
    )
    choices = _choices(completion.raw, count)
    for choice in choices:
        if not isinstance(choice.get("text"), str):
            fail("choice_text", choice.get("text"), "a string")
    if count > 1:
        _check_prompt_answers(choices, form, count)
    if prompt_tokens is not None:
        observed = completion.usage.prompt_tokens
        if observed != prompt_tokens:
            fail("prompt_tokens", observed, f"{prompt_tokens}, the number of ids sent")
        journal.record("prompt_tokens", observed, f"{prompt_tokens} ids sent", ok=True)


@pytest.mark.case_id("openai_completions.echo")
def test_completions_echo(client, surface, model, ingress):
    require_contract(ingress, surface)
    prompt = "The capital of France is"
    body = surface.minimal_body(model.public_id, 8, prompt, echo=True)
    completion = check_generation(
        client.post(surface.path, json_body=body), surface, model, ingress
    )
    text = completion.raw["choices"][0].get("text") or ""
    if not text.startswith(prompt):
        fail("echoed_prompt", text, f"text starting with {prompt!r}")
    journal.record("echoed_prompt", text, f"text starting with {prompt!r}", ok=True)


@pytest.mark.case_id("openai_completions.multiple_choices")
def test_completions_multiple_choices(client, surface, model, ingress):
    require_contract(ingress, surface)
    if "n" not in ingress.capabilities.chat_options:
        pytest.skip(f"[undeclared] ingress {ingress.id!r} does not declare n")
    body = surface.minimal_body(
        model.public_id, budget_for(model), surface.reply_prompt, n=2, temperature=1
    )
    completion = check_generation(
        client.post(surface.path, json_body=body), surface, model, ingress
    )
    for choice in _choices(completion.raw, 2):
        check_choice(
            surface.parse_completion({**completion.raw, "choices": [choice]}), surface, model
        )


def _json_side(completion) -> list:
    return [
        completion.raw["choices"][0].get("text"),
        completion.usage.prompt_tokens,
        completion.usage.completion_tokens,
    ]


@pytest.mark.samples("count", n=2, min=2)
@pytest.mark.case_id("openai_completions.streaming_matches_json")
def test_completions_streaming_matches_json(client, surface, model, ingress, samples):
    """At temperature 0 a stream carries the same text and counts as the JSON answer.

    A stream can only be held to the JSON answer where greedy decoding repeats, so the JSON
    requests of the `samples` rule go first, and their agreement is recorded as `greedy_repeat`.
    Where the profile declares `deterministic_repeats`, the rule is the verdict, a
    disagreement beyond it fails as `greedy_repeat`, and the stream is held to the most common
    answer, or to any of them where several are equally common. Otherwise the agreement is a
    measurement, and any disagreement skips the case: the stream has no one answer to be held
    to.
    """
    require_contract(ingress, surface)
    if "greedy" not in ingress.capabilities.chat_repeats:
        pytest.skip(f"[undeclared] ingress {ingress.id!r} does not declare chat_repeats greedy")
    prompt = "The three primary colors are"
    body = surface.minimal_body(model.public_id, 24, prompt)
    repeats = []

    def take(_group):
        exchange = client.post(surface.path, json_body=body)
        repeats.append(_json_side(check_generation(exchange, surface, model, ingress)))
        return sample(repeats[-1], last_seq(client), preview=repeats[-1][0])

    expected = f"the same text and token counts for {samples.n} temperature-0 requests"
    deterministic = ingress.capabilities.deterministic_repeats
    agreement = judge(
        "greedy_repeat", samples, draw(samples, take), expected, decides=deterministic
    )
    if agreement["distinct"] > 1 and not deterministic:
        pytest.skip(
            f"[undeclared] {agreement['count']} of {agreement['n']} temperature-0 answers agree "
            "and the profile does not declare deterministic_repeats, so the stream has no one "
            "answer to be held to"
        )
    body = surface.stream_body(model.public_id, 24, include_usage=True, prompt=prompt)
    streamed = assemble_stream(surface, stream_frames(client, surface, body, ingress))
    check_completion(streamed, surface, model)
    sse = [
        "".join(c.get("text") or "" for f in streamed.raw["chunks"] for c in f["choices"]),
        streamed.usage.prompt_tokens,
        streamed.usage.completion_tokens,
    ]
    most = max(map(repeats.count, repeats))
    common = [answer for answer in repeats if repeats.count(answer) == most]
    pair = {"json": sse if sse in common else common[0], "sse": sse}
    if pair["json"] != pair["sse"]:
        fail("stream_matches_json", pair, "the same text and token counts")
    journal.record("stream_matches_json", pair, "the same text and token counts", ok=True)


@pytest.mark.case_id("openai_completions.basic_parses_with_openai_sdk")
def test_completions_parse_with_pinned_sdk(openai_client, surface, model, ingress):
    require_contract(ingress, surface)
    with throttle_aware(ingress):
        result = openai_client.completions.create(
            model=model.public_id,
            prompt=surface.reply_prompt,
            max_tokens=budget_for(model),
            temperature=0,
        )
    completion = surface.parse_completion(result.to_dict())
    check_completion(completion, surface, model)
    assert_usage_present_and_consistent(completion)
