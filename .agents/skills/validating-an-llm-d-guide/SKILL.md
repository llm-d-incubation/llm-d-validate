---
name: validating-an-llm-d-guide
description: >-
  Help an llm-d guide owner turn guide promises into functional validation: reuse or add tests, create/update profiles and test sets, validate a deployed configuration, and connect results to ongoing automation. Start here for guide validation rather than loading every specialist skill.
---

# Validating an llm-d guide

Turn “validate this guide” into checks that explain whether its promised behavior holds. Start
with the guide's intended outcome, reuse existing cases, and add only missing checks. A working
API is necessary evidence, but does not by itself prove a routing or serving optimization works.

## Establish the guide and deployment

Use the guide URL or checkout and revision supplied by the owner. Read its README, `guide.yaml`,
relevant overlays, router values and deployment scripts. Identify the exact model, engine,
accelerator and configuration being validated. Workflows are evidence of what is deployed, not
the definition of the guide's success. Record source disagreements instead of silently picking
one. Use [tracking-llm-d-guide-drift](../tracking-llm-d-guide-drift/SKILL.md) for upstream drift.

Check [ENVIRONMENT.md](../../ENVIRONMENT.md) and existing context for available access. Ask only
for missing inputs needed by the next step. Without a live deployment, proceed with authoring,
fakes and offline plans; list the measurements still needed. Never invent URLs, credentials,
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

Plan every affected combination and test set. For `P` set to the chosen profile path:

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
