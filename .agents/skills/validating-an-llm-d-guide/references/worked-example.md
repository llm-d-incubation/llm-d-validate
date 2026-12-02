# Worked validation design: precise prefix-cache routing

Suppose a guide owner asks: “Validate the GPU/vLLM configuration, reuse what exists, and tell me
whether the router actually uses the cache information.” This is an offline design example,
not a claim that new tests below are implemented or that a deployment has been measured.
Check the owner's actual guide revision before applying it.

Start with the [guide's profile folder](../../../../profiles/llm-d/precise-prefix-cache-routing/README.md)
and its [`parts/common.yaml`](../../../../profiles/llm-d/precise-prefix-cache-routing/parts/common.yaml),
which map source claims to checks and gaps. Use the matching GPU parser combination; the TPU
configuration differs and must not inherit the same assumptions about render surfaces.

## Reuse the API and render checks

The guide needs generation through the router and token rendering used by precise routing.
Existing cases already cover parts of those promises:

| Promise | Existing evidence | Boundary |
|---|---|---|
| Chat works through the router | `openai_chat.basic_non_streaming`, `openai_chat.streaming_sse` | Correct answers/streams do not identify the selected pod |
| Declared render APIs work | Applicable `render.*` cases | A client render request succeeding does not prove the router rendered its own generation request |
| Tokenization remains stable | Applicable token-accounting and `evolution.prompt_pin` cases | Pins need known-good measurements; placeholder values are not a baseline |

Set `LLMDV_CHECKOUT` to the skills/profile checkout; from any working directory:

```sh
P="$LLMDV_CHECKOUT/profiles/llm-d/precise-prefix-cache-routing/vllm-qwen3-32b-parsers-standalone.yaml"
llmdv profile validate "$P"
llmdv plan --profile "$P" --json
llmdv plan --profile "$P" --full-suite -m render --json
```

Inspect declarations and planned skips. Reuse the guide default and existing cases instead of
creating a second set of Chat or render tests. A named optional set can collect extra relevant
cases; follow [selection](../../selecting-profile-tests/SKILL.md) and plan it before running.
Keep the guide README clear about measured pins and extra access needed.

## Design a genuinely missing check

A stronger question is: “Did this generation request produce a successful router render,
without a render failure hidden by fallback?” Read the current
[metrics cases](../../../../src/llmdv/suites/fleet/test_metrics.py) before adding code.
`metrics.header_label` already supports a request followed by observed counter growth;
`metrics.bounds` checks declared values. Neither should be described as proving this stronger
combined property unless the configured rule and actual assertions establish it.

If no existing case can express the needed property, propose an extension in the existing fleet
metrics area rather than a guide-named suite:

1. Define a generic rule through profile declarations: relevant queries, ingress, observation
   window and expected deltas. Metric names, labels and endpoints belong in the profile, not
   hardcoded guide knowledge. Any new rule shape needs schema/gate/docs support.
2. Observe counters before one generation request and after the bounded scrape window. Record
   request status, samples, timestamps and deltas before deciding. Polling read-only metrics is
   different from retrying the inference request.
3. Define what makes attribution valid. Other traffic can move counters, replicas can restart,
   and scrapes can lag. Require an isolated observation or suitable correlation; don't infer
   causation from a global counter increase alone. Missing instrumentation is a classified gap.
4. In a fake, show a healthy render success increment with no failure increment passes. Inject a
   fallback that still returns a valid generation while the render fails: the new check must
   fail with the observed delta in its evidence. Also cover missing series, counter resets and
   scrape delay without producing a false pass.
5. Follow [case authoring](../../writing-a-test-case/SKILL.md), validate relevant consumers and
   profile selections, and obtain an authorized capture before claiming the live assertion is
   supported. Label the work “proposed” until implemented and tested; don't invent a selectable
   case ID or profile field in user commands while designing it.

This turns a missing property into a testable implementation plan with an explicit defect
oracle. It does not require deploying or changing the router to manufacture a failure.

## Leave cache placement and performance claims open

Even a successful router render does not show that its cache index is current, that a shared
prefix lands on the correct replica, or that latency improved. Those require their own
observations and, where appropriate, controlled load and comparison. If the user supplies only
a router URL, report the missing instruments instead of declaring the optimization validated.

The handoff should distinguish: **existing checks selected**, **new check proposed or implemented
with fake evidence**, and **guide claims still unverified**. A live run adds measured results
only for what actually executed. An audit stops at that report; an authoring request can proceed
with the requested local implementation scope.
