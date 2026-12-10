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

from ..openai_contract import check_forwarded_prompt_ids

pytestmark = pytest.mark.surface("chat_completions")

FIELD = "kv_transfer_prompt_token_ids"


@pytest.mark.case_id("openai_chat.forwarded_prompt_ids")
def test_chat_forwarded_prompt_ids(client, surface, model, ingress):
    """The engine reads `messages` or the forwarded ids, as declared, and never the other."""
    check_forwarded_prompt_ids(
        client,
        surface,
        model,
        ingress,
        FIELD,
        ingress.capabilities.chat_fields.get(FIELD),
        "openai_chat.request_field",
    )
