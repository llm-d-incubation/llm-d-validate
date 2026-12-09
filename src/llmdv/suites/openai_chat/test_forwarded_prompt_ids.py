"""Prompt token ids forwarded in `kv_transfer_params`, judged by the prompt the engine read.

In disaggregated serving the decode stage can reuse the token ids the prefill stage rendered,
sent as `kv_transfer_params["prompt_token_ids"]` next to `messages`, and skip rendering. A server
that reuses them runs whatever ids it is sent, so outside a trusted prefill/decode pair the ids
replace the prompt that `messages` says (vllm-project/vllm#62307). Since vllm-project/vllm#62333
a server without a connector that reuses them ignores the ids and renders `messages`, unless it
is started with `--enable-prompt-token-ids`. The fix before it refused every such request with a
400, which broke routers that forward ids with the messages to an aggregated server.

The profile declares the disposition in `capabilities.chat_fields.kv_transfer_prompt_token_ids`:
`ignored` (the prompt is rendered from `messages`), `accepted` (the ids are the prompt) or
`rejected` (a clean 4xx, which `openai_chat.request_field` checks). The engine's prompt token
count tells the two prompts apart, so the forwarded list is longer than the rendered one.
"""

from __future__ import annotations

import pytest

from ...assertions import fail
from ...assertions.field_disposition import assert_field_status
from ...evidence import journal
from ..conftest import budget_for, check_basic_completion
from ..openai_contract import check_generation

pytestmark = pytest.mark.surface("chat_completions")

FIELD = "kv_transfer_prompt_token_ids"
# How many more ids are forwarded than `messages` renders to, so the two counts never meet.
EXTRA = 48


def forwarded_ids(count: int) -> list[int]:
    # Any ids work: the oracle is how many prompt tokens the engine reads, not what they decode to.
    return [1000 + i % 4 for i in range(count)]


@pytest.mark.case_id("openai_chat.forwarded_prompt_ids")
def test_chat_forwarded_prompt_ids(client, surface, model, ingress):
    """The engine reads `messages` or the forwarded ids, as declared, and never the other."""
    disposition = ingress.capabilities.chat_fields.get(FIELD)
    if disposition is None:
        pytest.skip(f"[undeclared] ingress {ingress.id!r} declares no disposition for {FIELD}")
    if disposition == "rejected":
        pytest.skip(
            f"[undeclared] ingress {ingress.id!r} declares {FIELD} rejected, so no prompt is "
            "read; openai_chat.request_field checks the refusal"
        )
    budget = budget_for(model)
    control = check_basic_completion(
        client.post(surface.path, json_body=surface.minimal_body(model.public_id, budget)),
        surface,
        model,
        ingress,
    )
    rendered = control.usage.prompt_tokens
    forwarded = forwarded_ids(rendered + EXTRA)
    body = {
        **surface.minimal_body(model.public_id, budget),
        "kv_transfer_params": {"prompt_token_ids": forwarded},
    }
    exchange = client.post(surface.path, json_body=body)
    assert_field_status(exchange, surface, ingress, FIELD, disposition)
    # Forwarded ids need not decode to anything the model answers, so output is not required.
    completion = check_generation(exchange, surface, model, ingress)
    expected = rendered if disposition == "ignored" else len(forwarded)
    source = "the rendered messages" if disposition == "ignored" else "the forwarded ids"
    observed = {
        "prompt_tokens": completion.usage.prompt_tokens,
        "rendered": rendered,
        "forwarded": len(forwarded),
    }
    wanted = f"{expected} prompt tokens, from {source}"
    if completion.usage.prompt_tokens != expected:
        fail("prompt_source", observed, wanted)
    journal.record("prompt_source", observed, wanted, ok=True)
