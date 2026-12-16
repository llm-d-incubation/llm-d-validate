"""Reviewed scheduling policy for the shipped live cases. IDs are exact, including every variant."""

# Each group names the reason shared by these specific cases. New IDs default to exclusive.
GROUPS = (
    (
        "eligible",
        "Checks how its own credentials or invalid input are answered, with no timing bound",
        {
            "anthropic_messages": "invalid_effort",
            "headers": (
                "alternate_credentials credentials_ignored malformed_credentials "
                "required_authentication"
            ),
            "unhappy": (
                "bad_credentials empty_input error_envelope_fields image_input invalid_image "
                "invalid_role invalid_thinking_type invalid_token_limit missing_model "
                "missing_token_limit sampling_option server_tool tool_choice_without_tools "
                "unknown_path unsupported_option wrong_method"
            ),
        },
    ),
    (
        "eligible",
        "Checks only the status and retry headers of its own responses",
        {
            "transport": "sdk_retry_signal",
        },
    ),
    (
        "eligible",
        "Checks the content, tokens or event sequence of its own requests",
        {
            "anthropic_messages": (
                "answer_budget basic_non_streaming basic_parses_with_anthropic_sdk "
                "block_form_same_prompt context_management count_tokens count_tokens_feature "
                "count_tokens_parses_with_anthropic_sdk count_tokens_parts "
                "count_tokens_unknown_model max_tokens_stop mid_conversation_system_followed "
                "mid_conversation_system_in_prompt parallel_tool_calls prompt_size_matches_engine "
                "reasoning_effort response_shape stop_sequence stream_parses_with_anthropic_sdk "
                "streamed_parallel_tool_calls streamed_tool_loop streaming_sse "
                "system_blocks_in_prompt thinking_mode thinking_retained "
                "thinking_survives_tool_result token_count_matches_usage "
                "tool_result_error_rendered"
            ),
            "evolution": (
                "big_integer big_integer_history count_tokens_block error_contract "
                "invalid_contract key_order prompt_pin prompt_pin_tools render_pin "
                "render_pin_tools response_contract stream_contract tool_response_contract "
                "tool_stream_contract unicode_escapes unknown_beta unknown_block "
                "unknown_enum_value unknown_header unknown_item unknown_message_field "
                "unknown_tool_type"
            ),
            "field_options": (
                "chat_effort_rendered json_object messages_effort_rendered reasoning_usage "
                "responses_effort_rendered structured_output structured_output_stream"
            ),
            "images": "counted read read_stream read_two",
            "openai_chat": (
                "allowed_tokens answer_budget bad_words basic_non_streaming "
                "basic_parses_with_openai_sdk configured_reasoning constrained_choice "
                "content_parts continue_final_message continuous_usage developer_role "
                "forwarded_prompt_ids logit_bias logprobs_per_token multiple_choices "
                "null_optional_fields number_fidelity output_logprobs prompt_logprobs "
                "reasoning_cut_by_length reasoning_effort reasoning_hidden reasoning_history "
                "request_field response_fields sdk_parse_structured single_token stop_reason "
                "stop_sequence stream_chunk_fields streamed_tool_loop streaming_include_usage "
                "streaming_sse structured_key_order thinking_off token_limit tokens_as_ids "
                "unicode_round_trip"
            ),
            "openai_completions": (
                "basic_non_streaming basic_parses_with_openai_sdk echo echo_logprobs logprobs "
                "multiple_choices null_optional_fields prompt_forms request_field response_fields "
                "stop_reason stop_sequence stream_chunk_fields token_ids token_limit "
                "truncated_prompt"
            ),
            "openai_responses": (
                "agent_request basic_non_streaming compact compact_replay completed_at "
                "encrypted_replay field_option forwarded_prompt_ids function_output incomplete "
                "input_items input_tokens instructions output_replay reasoning_effort "
                "request_feature response_object sdk_parse stream_logprobs streamed_tool_loop "
                "streaming_sse"
            ),
            "render": "stability synthetic_prefix unknown_model",
            "streaming": (
                "after_terminal completions_lifecycle frame_order sentinel_in_content sse_framing "
                "thinking_order"
            ),
            "tools": (
                "additional_tools allowed allowed_chat args_types auto_call auto_no_call "
                "auto_stream big_int_argument chained_calls code_arguments count_tokens "
                "custom_tool deferred_tool_call duplicate_names eager_input_streaming forced_loop "
                "history_bad_arguments history_bad_arguments_responses history_content_forms "
                "history_with_text history_without_tools input_examples legacy_functions "
                "long_description many max_tool_calls n_choices name_charset name_outside_spec "
                "named_second named_stream namespace no_description no_parameters none "
                "offered_names parallel parallel_disabled parallel_stream parallel_three required "
                "result_blocks result_empty result_image result_image_read "
                "result_image_read_responses result_image_responses result_is_error result_large "
                "result_missing_id result_multiple result_partial result_parts "
                "result_quotes_markup result_then_text result_tool_reference result_unicode "
                "result_unknown_id schema_features server_tool strict thinking_round_trip "
                "truncated_call with_output_format"
            ),
        },
    ),
    (
        "eligible",
        "Checks the protocol and headers of its own exchanges, with no timing bound",
        {
            "anthropic_messages": "beta_header",
            "transport": (
                "accept_event_stream alpn bodiless_header chunked_request client_headers "
                "connection cors_preflight expect_continue header_name_case idempotency_key "
                "long_header model_rewrite_header present_paths query_string rate_limit_headers "
                "response_encoding"
            ),
        },
    ),
    (
        "eligible",
        "Looks up only response IDs created or freshly generated by this case",
        {
            "openai_responses": (
                "previous_id_chain previous_id_unknown previous_id_unstored retrieve_unknown "
                "stored_retrieval"
            ),
        },
    ),
    (
        "exclusive",
        "A variant must run alone, and the policy covers every variant of the case",
        {
            "anthropic_messages": "error_type request_feature",
            "field_options": "extension_observable",
        },
    ),
    (
        "exclusive",
        "Belongs to a suite that runs alone until it is reviewed as a whole",
        {
            "config": "field_values ready_endpoints selector_exclusive settings values_agree",
            "scenarios": (
                "blank_turns client_model_names effort_tool_call quiet_effort structured_client"
            ),
        },
    ),
    (
        "exclusive",
        "Client sessions can share local resources or generate additional work",
        {
            "real_clients": (
                "claude_code_compaction claude_code_hook claude_code_image_read "
                "claude_code_multi_file_fix claude_code_nested_subagent "
                "claude_code_parallel_reads claude_code_reuse claude_code_skill claude_code_smoke"
            ),
        },
    ),
    (
        "exclusive",
        "Compares repeated generations or stream and JSON output",
        {
            "anthropic_messages": (
                "effort_effect reasoning_effort_streaming stream_matches_message "
                "thinking_mode_streaming"
            ),
            "field_options": "stop_skips_reasoning",
            "openai_chat": (
                "fresh_generation greedy_repeat reasoning_effort_order seed_repeat "
                "streaming_matches_json"
            ),
            "openai_completions": "streaming_matches_json",
            "tools": "stream_matches_json",
        },
    ),
    (
        "exclusive",
        "Exercises a size or resource boundary",
        {
            "images": "read_large",
            "long_context": "near_limit output_overflow session",
            "transport": "body_limit",
            "unhappy": "context_overflow token_limit_over_context",
        },
    ),
    (
        "exclusive",
        "May submit a background generation",
        {
            "openai_responses": "stateless_contract",
        },
    ),
    (
        "exclusive",
        "Measures timing, cancellation or recovery from abandoned work",
        {
            "anthropic_messages": "disconnect_recovery incremental_stream",
            "openai_chat": "disconnect_recovery",
            "openai_responses": "background_cancellation disconnect_recovery",
            "scenarios": "cancel_burst",
            "streaming": "cancel_then_next disconnect_before_output steady_flow",
            "transport": (
                "absent_paths body_edge content_type header_underscore health_status "
                "http_redirect method_not_allowed path_variant request_gzip retry_after_timeout "
                "stream_encoding"
            ),
        },
    ),
    (
        "exclusive",
        "Observes fleet metrics that can include unrelated requests",
        {
            "metrics": "agree bounds header_label spread",
        },
    ),
    (
        "exclusive",
        "Observes shared cache state or replica placement",
        {
            "cache": (
                "attribution_line cache_hints changed_head changed_tail cli_session compaction "
                "composed_session content_reuse cross_api cross_ingress ide_session image_reuse "
                "inline_system kwargs_effort_reuse many_tools_reuse messages_effort_reuse "
                "native_reuse parallel_subagents reasoning_effort_reuse responses_effort_reuse "
                "salt_isolation salted_session sdk_session sdk_stream_session setting_equivalence "
                "single_token_reuse stream_reuse thinking_mode_reuse tool_choice_reuse "
                "tool_key_order tool_search_reuse tools_reuse turn_reuse unrendered_fields"
            ),
            "images": "generate_after_count read_distinct",
        },
    ),
    (
        "exclusive",
        "The case declares disruptive traffic",
        {
            "anthropic_messages": "count_tokens_invalid_messages version_header",
            "images": "internal_url_refused",
            "unhappy": (
                "invalid_tool_choice invalid_tool_schema malformed_json missing_required_field "
                "streaming_validation wrong_field_type"
            ),
        },
    ),
    (
        "initial",
        "Establishes the profile contract or discovers the model before validation",
        {
            "contract": (
                "declared_surfaces_exist header_backend_disposition header_disposition "
                "undeclared_surfaces_absent"
            ),
            "discovery": (
                "model_entry_fields model_info model_retrieve model_retrieve_unknown "
                "models_lists_declared_model models_parses_with_openai_sdk "
                "unknown_model_no_fallback"
            ),
        },
    ),
    (
        "logs",
        "Scans the original run window after validation traffic",
        {
            "logs": "signatures",
        },
    ),
)


def _catalog() -> dict[str, tuple[str, str]]:
    catalog = {}
    for stage, reason, suites in GROUPS:
        for prefix, names in suites.items():
            for name in names.split():
                case = f"{prefix}.{name}"
                if case in catalog:
                    raise ValueError(f"conflicting execution policies for {case}")
                catalog[case] = (stage, reason)
    return catalog


CATALOG = _catalog()


def policy(case: str | None, suite: str | None, disruptive: str | None) -> tuple[str, str]:
    stage, reason = CATALOG.get(case, ("exclusive", "No reviewed execution policy"))
    if stage == "eligible" and (
        disruptive or suite in {"cache", "fleet", "long_context", "real_clients", "scenarios"}
    ):
        raise ValueError(f"{case}: concurrent execution conflicts with exclusive case requirements")
    if disruptive:
        reason = disruptive
    return stage, reason
