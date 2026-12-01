"""A stop string that occurs in the reasoning leaves the answer intact, where the fleet says so.

Clients cut answers with stop strings (`stop`, `stop_sequences`). An engine that also matches
them in the reasoning ends the request there whenever the model happens to reason with the
string, so the client gets an empty answer on HTTP 200. vLLM matches them in the reasoning
unless it carries vllm-project/vllm#64088. Nothing promises either behaviour (GROUND-TRUTH), so
the case runs only where the profile declares `stop_skips_reasoning`.

Two greedy requests. The first sends no stop string, and records the reasoning and the answer.
The second sends, as its stop string, a phrase from the start of that reasoning which the answer
does not contain. Matching only the answer leaves the answer; matching the reasoning cuts the
request inside it and leaves none.
"""

from __future__ import annotations

import pytest

from ...assertions import fail
from ...evidence import journal
from ..conftest import budget_for, check_basic_completion

PROMPT = "What is the capital of France? Answer with one word."
# How far into the reasoning the phrase may start. Greedy repeats agree on an early prefix.
SEARCH_WORDS = 24


def stop_phrase(reasoning: str, answer: str) -> str | None:
    """Two words from the start of the reasoning that the answer does not contain.

    It starts at the second word, so a request cut there still carries some reasoning and fails
    this case's check rather than the shared output check.
    """
    words = reasoning.split()
    for start in range(1, min(len(words) - 1, SEARCH_WORDS)):
        phrase = " ".join(words[start : start + 2])
        if len(phrase) >= 6 and phrase in reasoning and phrase not in answer:
            return phrase
    return None


@pytest.mark.surface_generic("stop_strings")
@pytest.mark.needs("stop_skips_reasoning")
@pytest.mark.case_id("field_options.stop_skips_reasoning")
def test_stop_string_in_reasoning_keeps_the_answer(client, surface, model, ingress):
    if model.reasoning.parser is None:
        pytest.skip(
            "[undeclared] the profile declares no reasoning parser: the reasoning is part of "
            "the answer text, so a stop string in it is in the answer"
        )
    if not model.reasoning.default_on:
        pytest.skip(
            "[undeclared] the model does not reason by default, and a request that turns "
            "reasoning on is not greedy on every surface"
        )
    budget = budget_for(model, floor=256)
    control = check_basic_completion(
        client.post(surface.path, json_body=surface.minimal_body(model.public_id, budget, PROMPT)),
        surface,
        model,
        ingress,
    )
    reasoning, answer = control.reasoning_text, control.text.strip()
    seen = {"reasoning": reasoning[:200], "answer": answer[:80]}
    if not reasoning.strip() or not answer:
        fail("control", seen, "reasoning, then an answer, with no stop string")
    journal.record("control", seen, "reasoning, then an answer, with no stop string")
    phrase = stop_phrase(reasoning, answer)
    if phrase is None:
        fail("stop_phrase", reasoning[:200], "two early reasoning words the answer lacks")
    journal.record("stop_phrase", phrase, "taken from the control's reasoning", ok=True)

    body = surface.stop_body(model.public_id, budget, PROMPT, [phrase])
    stopped = check_basic_completion(
        client.post(surface.path, json_body=body), surface, model, ingress
    )
    observed = {
        "answer": stopped.text.strip()[:80],
        "reasoning_end": stopped.reasoning_text[-80:],
        "phrase_in_reasoning": phrase in stopped.reasoning_text,
        "finish_reason": stopped.finish_reason,
    }
    wanted = f"the answer, with {phrase!r} left in the reasoning"
    if not stopped.text.strip():
        # The defect: the request ended where the reasoning reached the stop string.
        fail("stop_in_reasoning", observed, wanted)
    if phrase not in stopped.reasoning_text:
        # The repeat reasoned differently, so the stop string was never in its reasoning.
        fail("stop_reached_reasoning", observed, wanted)
    journal.record("stop_in_reasoning", observed, wanted, ok=True)
