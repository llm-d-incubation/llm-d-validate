# optimized-baseline

Profiles for testing a deployment of llm-d's [optimized-baseline](https://github.com/llm-d/llm-d/tree/main/guides/optimized-baseline) guide, in which a model server runs behind llm-d's router (the EPP), which places each request by prefix-cache affinity and token load.

[What it tests](#what-it-tests) · [Pick your profile](#pick-your-profile) · [Run it](#run-it) · [What `llmdv verify` selects](#what-llmdv-verify-selects) · [Not covered](#not-covered) · [For maintainers](#for-maintainers)

## What it tests

**Validation focus: the baseline router-to-model API contract.** Check advertised models, generation, streaming, parsers and errors because later guide configurations depend on this serving contract.

API correctness does not establish prefix affinity, throughput or backend placement.

A pass applies to the checks that ran. [Widen coverage](../../../docs/getting-started.md#widen-coverage)
for the APIs, clients and operating conditions your deployment needs.

<details>
<summary>Why these checks relate to the guide</summary>

The base tests every guide gets: each API through the router, error handling, streaming pass-through, the parsers and the context window, and that the deployment serves exactly one model. The guide's own check, `/v1/completions` answering, also ten times with a shared prefix, is covered by the completions cases. For the Atom profile no source states the window, so its context-overflow and long-context cases skip as `undeclared` until a run supplies it.

The declaration rationale and claim-to-case mapping live in
[`parts/common.yaml`](parts/common.yaml). [Not covered](#not-covered) explains the remaining
access, instrumentation and load requirements.

</details>

## Pick your profile

Pick the profile for the overlay you deployed (under `guides/optimized-baseline/modelserver/`, as `ACCELERATOR_TYPE/MODEL_SERVER/INFRA_PROVIDER`). A provider overlay changes only node, cache and NCCL settings, so overlays that differ only in provider share a profile.

| Profile for your model configuration | Overlays |
| --- | --- |
| [Qwen3-32B on vLLM, with reasoning and tool-call parsers](vllm-qwen3-32b-parsers-standalone.yaml) | `gpu/vllm/base`, `gpu/vllm/gke`, `gpu/vllm/ocp` |
| [Qwen3-32B on vLLM, reasoning inline, no tool parser](vllm-qwen3-32b-inline-standalone.yaml) | `amd/vllm/amd-ci`, `tpu/v5p/vllm` |
| [Qwen3-0.6B on vLLM (an Intel XPU build), reasoning inline, no tool parser](vllm-qwen3-0.6b-inline-standalone.yaml) | `xpu/vllm` |
| [Qwen3-32B on SGLang, with parsers](sglang-qwen3-32b-parsers-standalone.yaml) | `gpu/sglang/gke` |
| [Qwen3-32B on SGLang, 16k window, with parsers](sglang-qwen3-32b-ctx16k-parsers-standalone.yaml) | `tpu/v5p/sglang` |
| [Qwen3-32B on SGLang, reasoning inline, no tool parser](sglang-qwen3-32b-inline-standalone.yaml) | `amd/sglang/amd-ci` |
| [Qwen3-32B on Atom, reasoning inline, no tool parser, window not yet known](atom-qwen3-32b-ctxunknown-inline-standalone.yaml) | `amd/atom/amd-ci` |
| [the llm-d inference simulator answering as Qwen3-32B](sim-qwen3-32b-standalone.yaml) | none: simulator replicas in place of the model server |
| [the same simulator, through an agentgateway-managed Gateway](sim-qwen3-32b-gateway.yaml) | none: simulator replicas behind the guide's gateway mode |

`sim-qwen3-32b-standalone` is for a cluster without accelerators, such as kind: it runs the guide's router in front of llm-d-inference-sim, so it tests the router, not an engine. `sim-qwen3-32b-gateway` puts the same backend behind an agentgateway-managed Gateway whose InferencePool consults the router; it is functional smoke coverage of that path.

## Run it

All profiles but `sim-qwen3-32b-gateway` test the guide's router (the EPP). Give `llmdv` its URL:

```sh
export LLMDV_ROUTER_URL='https://your-router.example' # replace with your router's URL
llmdv verify --profile 'profiles/llm-d/optimized-baseline/<profile>.yaml'
```

To test a gateway or the engine as well, [add it as another ingress](../../README.md#include-a-gateway-or-engine). `--identity` flags are optional for verification. Set them when comparing deployments that share a profile, so their recorded configuration dimensions remain distinct; for example `--identity accelerator=gpu --identity provider=gke`, read off your overlay path (`provider=base` if you applied the accelerator folder's own kustomization).

The gateway profile has its own script, which deploys llm-d's agentgateway recipe, the router as the pool's endpoint picker and the simulator into a kind cluster, then runs the smoke set through the Gateway listener. [CI](../../../.github/workflows/agentgateway-smoke.yaml) runs the same script. It needs kind, kubectl 1.31+, helm, curl and `llmdv`:

```sh
kind create cluster --name agentgateway-smoke
bash tests/e2e_agentgateway/run.sh
```

Against a Gateway you already deployed, set `LLMDV_GATEWAY_URL` and run `llmdv verify --profile profiles/llm-d/optimized-baseline/sim-qwen3-32b-gateway.yaml --ingress gateway --test-set smoke`. The profile declares the simulator's model and behaviour, so it does not fit a real engine.


## What `llmdv verify` selects

The default is defined once in [`parts/common.yaml`](parts/common.yaml) and used unchanged by every profile here.
See [selection rules](../../../docs/cli.md#test-sets-and-coverage) for smoke, full-library coverage and filters.

<details>
<summary>The default's case-ID patterns</summary>

`*` selects the whole library; `suite.*` selects a suite. Other patterns select matching cases.

**contract**

- `contract.*`

**discovery**

- `discovery.models_lists_declared_model`
- `discovery.unknown_model_no_fallback`
- `discovery.models_parses_with_openai_sdk`

**openai_chat**

- `openai_chat.basic_non_streaming`
- `openai_chat.streaming_sse`
- `openai_chat.stop_reason`
- `openai_chat.configured_reasoning`

**openai_completions**

- `openai_completions.basic_non_streaming`
- `openai_completions.streaming_matches_json`
- `openai_completions.stop_reason`
- `openai_completions.prompt_forms`

**anthropic_messages**

- `anthropic_messages.basic_non_streaming`
- `anthropic_messages.streaming_sse`

**openai_responses**

- `openai_responses.basic_non_streaming`
- `openai_responses.streaming_sse`

**streaming**

- `streaming.sse_framing`
- `streaming.*`

**unhappy**

- `unhappy.unknown_path`
- `unhappy.malformed_json`
- `unhappy.missing_model`
- `unhappy.wrong_method`
- `unhappy.error_envelope_fields`
- `unhappy.context_overflow`
- `unhappy.token_limit_over_context`

**transport**

- `transport.connection`
- `transport.health_status`

**tools**

- `tools.auto_call`
- `tools.auto_stream`

**long_context**

- `long_context.*`


</details>

Counted offline by `llmdv plan`, one case per ingress and variant. Planned runs can still skip at runtime. Expand a profile for its scope counts and separate skip classes.

The default is also `--all-test-sets` for these profiles.

<details>
<summary>atom-qwen3-32b-ctxunknown-inline-standalone.yaml</summary>

[Open the profile](atom-qwen3-32b-ctxunknown-inline-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 94 | 12 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 682 | 418 |

Planned skips by class:

- **Default:** 12 `undeclared`.
- **Full library:** 418 `undeclared`.

</details>

<details>
<summary>sglang-qwen3-32b-ctx16k-parsers-standalone.yaml</summary>

[Open the profile](sglang-qwen3-32b-ctx16k-parsers-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 100 | 6 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 924 | 176 |

Planned skips by class:

- **Default:** 6 `undeclared`.
- **Full library:** 176 `undeclared`.

</details>

<details>
<summary>sglang-qwen3-32b-inline-standalone.yaml</summary>

[Open the profile](sglang-qwen3-32b-inline-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 94 | 12 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 682 | 418 |

Planned skips by class:

- **Default:** 12 `undeclared`.
- **Full library:** 418 `undeclared`.

</details>

<details>
<summary>sglang-qwen3-32b-parsers-standalone.yaml</summary>

[Open the profile](sglang-qwen3-32b-parsers-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 100 | 6 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 924 | 176 |

Planned skips by class:

- **Default:** 6 `undeclared`.
- **Full library:** 176 `undeclared`.

</details>

<details>
<summary>sim-qwen3-32b-gateway.yaml</summary>

[Open the profile](sim-qwen3-32b-gateway.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 92 | 14 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 652 | 448 |

Planned skips by class:

- **Default:** 14 `undeclared`.
- **Full library:** 448 `undeclared`.

</details>

<details>
<summary>sim-qwen3-32b-standalone.yaml</summary>

[Open the profile](sim-qwen3-32b-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 92 | 14 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 652 | 448 |

Planned skips by class:

- **Default:** 14 `undeclared`.
- **Full library:** 448 `undeclared`.

</details>

<details>
<summary>vllm-qwen3-0.6b-inline-standalone.yaml</summary>

[Open the profile](vllm-qwen3-0.6b-inline-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 94 | 12 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 682 | 418 |

Planned skips by class:

- **Default:** 12 `undeclared`.
- **Full library:** 418 `undeclared`.

</details>

<details>
<summary>vllm-qwen3-32b-inline-standalone.yaml</summary>

[Open the profile](vllm-qwen3-32b-inline-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 94 | 12 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 682 | 418 |

Planned skips by class:

- **Default:** 12 `undeclared`.
- **Full library:** 418 `undeclared`.

</details>

<details>
<summary>vllm-qwen3-32b-parsers-standalone.yaml</summary>

[Open the profile](vllm-qwen3-32b-parsers-standalone.yaml).

| Scope | Selected | Planned run | Planned skip |
| --- | ---: | ---: | ---: |
| Default | 106 | 100 | 6 |
| Smoke | 9 | 9 | 0 |
| Full library | 1100 | 924 | 176 |

Planned skips by class:

- **Default:** 6 `undeclared`.
- **Full library:** 176 `undeclared`.

</details>

Preview cases and reasons with `llmdv plan --profile <profile>`.

## Not covered

These configurations have no profile: the community
overlays (TPU v6e and v7, TPU v7 dynamic slicing, Rebellions NPU, CPU, Iluvatar, MetaX, Biren,
Enflame, Moore Threads, TensorRT-LLM, and SGLang on Intel XPU), gateway mode with a real engine or
with a gateway other than agentgateway, and agentgateway as the standalone sidecar proxy.

For library-wide limitations, see the [shared guide gaps](../README.md#not-covered).

## For maintainers

<details>
<summary>llm-d's nightly workflows, and how each maps to a profile</summary>

Workflows share a profile when their model, context window, parsers and engine match. Provider-only node, cache and NCCL settings do not require another profile. These workflows use no `flavor` dimension.

Every llm-d workflow runs standalone: the client calls the `<GUIDE_NAME>-epp` Service on port 80 (the workflows' `gateway_host`). Workflows that share a profile are told apart by `--identity`; the provider value is the overlay's `INFRA_PROVIDER` folder, and `base` for a workflow that sets none, which applies the `base` overlay.

| upstream workflow (`nightly-e2e-optimized-baseline-<workflow-suffix>`) | Overlay it deploys (`ACCELERATOR_TYPE/MODEL_SERVER/INFRA_PROVIDER`) | Profile | Identity flags |
| --- | --- | --- | --- |
| `cks-acc-gpu-vllm-x` | `gpu/vllm/base` | `vllm-qwen3-32b-parsers-standalone` | `--identity accelerator=gpu --identity provider=base` |
| `gke-acc-gpu-vllm-x` | `gpu/vllm/gke` | `vllm-qwen3-32b-parsers-standalone` | `--identity accelerator=gpu --identity provider=gke` |
| `ibm-acc-gpu-vllm-x` | `gpu/vllm/ocp` | `vllm-qwen3-32b-parsers-standalone` | `--identity accelerator=gpu --identity provider=ocp` |
| `amd-acc-rocm-vllm-x` | `amd/vllm/amd-ci` | `vllm-qwen3-32b-inline-standalone` | `--identity accelerator=amd --identity provider=amd-ci` |
| `gke-acc-tpu-vllm-x` | `tpu/v5p/vllm` | `vllm-qwen3-32b-inline-standalone` | `--identity accelerator=tpu/v5p --identity provider=base` |
| `intel-acc-xpu-vllm-x` | `xpu/vllm` | `vllm-qwen3-0.6b-inline-standalone` | `--identity accelerator=xpu --identity provider=base` |
| `gke-acc-gpu-sglang-x` | `gpu/sglang/gke` | `sglang-qwen3-32b-parsers-standalone` | `--identity accelerator=gpu --identity provider=gke` |
| `gke-acc-tpu-sglang-x` | `tpu/v5p/sglang` | `sglang-qwen3-32b-ctx16k-parsers-standalone` | `--identity accelerator=tpu/v5p --identity provider=base` |
| `amd-acc-rocm-sglang-x` | `amd/sglang/amd-ci` | `sglang-qwen3-32b-inline-standalone` | `--identity accelerator=amd --identity provider=amd-ci` |
| `amd-acc-rocm-atom-x` | `amd/atom/amd-ci` | `atom-qwen3-32b-ctxunknown-inline-standalone` | `--identity accelerator=amd --identity provider=amd-ci` |

`sim-qwen3-32b-standalone` is not a workflow: it runs the guide's router in front of llm-d-inference-sim, for local or automated testing without accelerators.

Neither is `sim-qwen3-32b-gateway`: no llm-d workflow runs gateway mode. This repository's `agentgateway-smoke.yaml` runs it, as functional smoke coverage.

For manual guide validation, run the profile's `test_sets.default` from `parts/common.yaml`.
[Broader validation assignments](../README.md#for-maintainers) recommend which configurations
also need full-library checks. These are coverage recommendations, not a statement that the
upstream workflows execute them. The [proposed nightly integration](../../../deploy/llm-d-nightly/README.md)
starts with opt-in router smoke checks.

</details>
