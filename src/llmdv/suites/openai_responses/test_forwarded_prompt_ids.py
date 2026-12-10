"""Prompt token ids forwarded in `kv_transfer_params`, judged by the prompt the engine read.

vLLM's Responses server reuses ids forwarded as `kv_transfer_params["prompt_token_ids"]` the
same way its Chat server does, with the same fix (vllm-project/vllm#62333): a server without a
connector that reuses them ignores the ids and renders `input` unless it is started with
`--enable-prompt-token-ids`. See `suites/openai_chat/test_forwarded_prompt_ids.py`.

The profile declares the disposition in
`capabilities.responses_features.kv_transfer_prompt_token_ids`: `ignored`, `accepted` or
`rejected` (a clean 4xx, which `openai_responses.request_feature` checks).
"""

from __future__ import annotations

import pytest

from ..openai_contract import check_forwarded_prompt_ids

pytestmark = pytest.mark.surface("responses")

FEATURE = "kv_transfer_prompt_token_ids"


@pytest.mark.case_id("openai_responses.forwarded_prompt_ids")
def test_responses_forwarded_prompt_ids(client, surface, model, ingress):
    """The engine reads `input` or the forwarded ids, as declared, and never the other."""
    check_forwarded_prompt_ids(
        client,
        surface,
        model,
        ingress,
        FEATURE,
        ingress.capabilities.responses_features.get(FEATURE),
        "openai_responses.request_feature",
    )
