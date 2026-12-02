---
name: validating-an-llm-d-guide
description: >-
  Help an llm-d guide owner implement and prove functional checks for guide promises: reuse or add tests, create/update profiles and test sets, validate a deployed configuration, and connect results to ongoing automation. Also use for a read-only audit of existing guide coverage. Start here for guide validation rather than loading every specialist skill.
---

# Validating an llm-d guide

Turn “validate this guide” into checks that explain whether its promised behavior holds. Start
with the guide's intended outcome, reuse existing cases, and add only missing checks. A working
API is necessary evidence, but does not by itself prove a routing or serving optimization works.

## Choose authoring, review or execution

Follow the user's requested mode. **Review/audit** means read source and profiles, run offline
validation/plans when useful, and report findings here. Do not edit profiles/docs, seed sentinels,
send test traffic, query the live cluster, publish evidence or open issues just because later
sections describe those actions. In review mode, return proposed changes instead of performing
them. Authoring permits the requested local changes; execution still needs an authorized target
and selection. If the request is ambiguous, do the read-only mapping first and clarify before
mutations or live work.

For cross-checkout use and prompt examples, see [the skills index](../README.md#use-from-an-llm-d-checkout).
For a concrete example of reuse, a proposed missing check and an unverified optimization, read
[worked validation design](references/worked-example.md) when helpful.

## Implement a guide promise

For an authoring request, follow [implement one guide promise](references/implementing-a-promise.md).
It takes a source-backed expectation through a concrete defect oracle, reusable implementation,
compatibility checks and profile/CI selection. Start with one promise; keep unobservable claims
explicit. The sections below supply the guide context and route to specialist workflows.

## Establish the guide and deployment

Use the guide URL or checkout and revision supplied by the owner. Read its README, `guide.yaml`,
relevant overlays, router values and deployment scripts. Identify the exact model, engine,
accelerator and configuration being validated. Workflows are evidence of what is deployed, not
the definition of the guide's success. Record source disagreements instead of silently picking
one. For guide command changes or automated coverage claims, read
[guide source and CI consumers](references/guide-source-and-ci.md).
Use [tracking-llm-d-guide-drift](../tracking-llm-d-guide-drift/SKILL.md) for upstream drift.

Check [ENVIRONMENT.md](../../ENVIRONMENT.md) and existing context for available access. Ask only
for missing inputs needed by the next step. Without live access, continue the requested offline review or authoring work; use fakes and
plans as appropriate, and list the measurements still needed. Never invent URLs, credentials,
measured sentinels or successful live results. `llmdv` does not deploy or repair the guide.

## Map promises to evidence

Read the guide's existing profile folder and [suite catalog](../../../docs/test-suites.md), then
the relevant case functions. Keep a concise table in the work or guide documentation:

| Guide promise | Existing case or missing check | Prerequisites | What a pass proves / leaves open |
|---|---|---|---|
| Generation through the router | Matching API and streaming cases | Correct model ID, declared surfaces and reachable router | Response contracts hold; placement and efficiency remain unproven |
| Rendering used for cache-aware routing | Applicable render/token cases | Exposed render surface and relevant declarations | Render contract holds; router use of the result and cache affinity need other evidence |
| A routing, cache or scaling optimization | Inspect available fleet/cache/scenario checks before proposing a new one | Appropriate counters, logs, per-pod access or controlled load | State the measured property; unavailable evidence remains a gap |

For every proposed check, ask what fault would make it fail. If disabling the optimization could
leave it green, don't describe it as proof of the optimization. Distinguish an unavailable
instrument from a missing implementation and from an omitted profile declaration. Do not
replace an unobservable claim with a weaker check while keeping the stronger description.

For claims needing telemetry, follow [optimization evidence](references/optimization-evidence.md)
to choose a bounded observation window and distinguish missing signals from successful behavior.

## Audit existing coverage

For a review, compare the promise-to-check mapping with resolved profile declarations, chosen
sets, actual case assertions and plans for affected configurations. Report:

- stale declarations versus the guide/configuration, with the source of the disagreement;
- promised behavior absent from selection, skipped for missing prerequisites, or not implemented;
- claims a passing test cannot establish, including unseeded sentinels presented as measurements;
- routine cost that does not serve a guide promise, distinguishing measured duration from guesses;
- mismatches between documented validation and what the automated workflow actually runs.

Give each finding its file/field or case, practical effect, proposed fix, and confidence. A
broad default is not automatically wasteful, and a focused default is not automatically a gap:
judge it against the owner's stated obligations. Don't invent case counts or call an offline
plan live coverage. Finish a review with findings and next steps; the authoring sections below
are for an explicit request to implement them.

## Reuse first; implement genuine gaps

- Existing cases cover the property: use them through
  [selecting-profile-tests](../selecting-profile-tests/SKILL.md). Don't copy them into a
  guide-named suite or a second smoke suite.
- An existing topic lacks a property: use [writing-a-test-case](../writing-a-test-case/SKILL.md)
  to add a case with a stable ID, declaration gates and deciding evidence.
- A genuinely new topic needs several related cases: use
  [adding-a-test-suite](../adding-a-test-suite/SKILL.md).
- A surface, capability, client or shared assertion is missing: use
  [extending-llmdv](../extending-llmdv/SKILL.md). Prefer the existing recording clients and
  read-only cluster/metrics readers over a parallel collection framework.

Keep guide knowledge in profiles and optional integration data. Core cases must work for any
stack that declares the relevant behavior, without guide-name gates or assumed pod labels.
Prove each added/changed expectation against a healthy fake and an injected defect; test
missing prerequisites and relevant variants. Observe real response shapes before asserting
them, following [probing-a-fleet-before-asserting](../probing-a-fleet-before-asserting/SKILL.md).
If live evidence is unavailable, state that limit; don't claim fake fixtures are measurements.

## Build a useful profile and default

Use [writing-an-infra-profile](../writing-an-infra-profile/SKILL.md) for the matching combination
and inherited parts. Confirm model IDs, surfaces, auth and `kind`/`fronts` per reachable ingress.
Keep local connection details outside committed files. Don't add instruments or declare support
merely to eliminate a skip. Seed change sentinels from known-good evidence before treating them
as measured expectations.

Choose a focused default that checks the guide's API obligations and distinctive behavior.
Keep optional costly or instrumented coverage discoverable, and explain how production users
can extend it. Built-in smoke is a quick start, not the guide default or full coverage. Preserve
intended declarations even when choosing a subset; known failures remain failures.

Plan every affected combination and test set. Match the eventual run’s selection filters;
`--identity` belongs on `verify`/`job`, not `plan`. For `P` set to the chosen profile path:

```sh
llmdv profile validate "$P"
llmdv profile explain "$P"
llmdv profile show "$P" --test-sets
llmdv plan --profile "$P" --json
llmdv plan --profile "$P" --test-set smoke --json
```

Update the guide folder's explanation of **what is tested and why**, prerequisites, limitations
and generated selection section. Keep source provenance in its existing home. A profile mapping
is not evidence that an upstream workflow already runs it.

## Run, investigate and make it repeatable

Use [testing-a-model-deployment](../testing-a-model-deployment/SKILL.md) for authorized execution.
Start with the agreed scope, keep preflight, and retain the fresh run directory. Report selected,
executed and skipped coverage separately. Read results before widening the selection.

Use [triaging-a-run](../triaging-a-run/SKILL.md) to distinguish test/profile problems from access,
deployment and upstream defects. Use [comparing-runs](../comparing-runs/SKILL.md) for a real
baseline, and [reporting-a-run](../reporting-a-run/SKILL.md) for an annotated dashboard.
For automation, use [run operations](../running-and-comparing-live-runs/SKILL.md#integrate-with-existing-ci).
Don't require S3 or `llmdv job` for an initial integration; don't promise cross-run regression
tracking without retained comparable evidence.

Hand back the promise-to-check mapping, profile and selection, tests added and their defect
proof, offline/live validation results, remaining gaps, and exact next commands. Separate
implemented checks from proposals and live measurements from plans. For an authoring task, distinguish validated artifacts from measurements still to perform.
For a live-validation task, do not claim completion without the requested live evidence.
Never make every cell green by weakening the guide’s promises.
