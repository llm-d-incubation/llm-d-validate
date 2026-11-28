# Implement one guide promise

Use this for an authoring request: take one guide promise through reusable code, defect proof,
profile selection and an honest completion report. For review-only requests, return the design
and gaps without editing. This is the per-guide implementation workflow for
[Make guide promises verifiable](https://github.com/llm-d-incubation/llm-d-validate/issues/245).

## Establish the work before changing code

Record the guide checkout/revision, exact configuration, llmdv checkout/runtime, requested
promise and allowed work (local implementation, live execution, upstream changes or publication).
Use existing session context rather than asking again. Read the checkout's contributor
instructions; execute changed cases from its development installation, not an unrelated PyPI
installation. Confirm the imported `llmdv` comes from the intended source before testing.

Start with the profile's existing claim comments, its resolved declarations, actual case bodies
and the workflow invocation. A case name or matching glob alone is not evidence of coverage.
Choose one useful missing property; do not turn one guide request into a rewrite of every guide.
If the owner asks for complete coverage, map every promise and prioritize implementation while
retaining explicit gaps.

## Write a small implementation record

Keep these decisions in the task notes or the existing guide coverage document. No new schema,
manifest or mandatory committed report is needed.

| Decision | Record before implementation |
|---|---|
| Intended behavior | Guide/configuration source, exact promise and applicable variants |
| Existing coverage | Case IDs and the assertions they actually make; reuse versus missing behavior |
| Failure that matters | A concrete broken implementation that could still return valid API responses |
| Deciding evidence | Observation that distinguishes that defect from correct behavior |
| Preconditions | Access, instrumentation, workload/state and any preparation performed by CI/operator |
| Attribution | How evidence belongs to these requests; what interference invalidates the conclusion |
| Budget | Request/sample count, observation deadline and stopping condition |
| Planned change | Case/helper/profile fields needed, existing consumers affected and intended selection |
| Proof | Healthy fake, injected defect, relevant ambiguous observations and live evidence still needed |

Do not assume the example's expectation applies to the owner's configuration. For instance,
cache-aware routing need not always select the same replica. A router render counter also does
not establish prefix affinity. If no observation distinguishes the promised behavior, stop that
assertion's implementation and report the smallest missing instrument or interface. Continue
independent useful coverage work within the requested scope; never substitute an API check
while retaining the stronger claim.

## Implement through existing contracts

Follow [writing-a-test-case](../../writing-a-test-case/SKILL.md) for a case or assertion change;
use [extending-llmdv](../../extending-llmdv/SKILL.md) only when a shared capability is missing.
Read linked implementation instructions rather than duplicating their APIs here.

- Reuse recording clients, surface builders, journal and read-only readers. Keep product/guide
  knowledge in profiles; no guide-name gates or assumed labels in core cases.
- Prefer existing declarations. If a new one is necessary, implement loading, validation,
  defaults/applicability, documentation and tests together. Profiles without it must retain
  their behavior. Do not put proposed fields or case IDs in executable user examples.
- Keep a multi-step invariant in a coherent case where its setup and follow-up evidence remain
  associated. Do not rely on another test having warmed a cache or mutated state first.
- Declare interference concerns through the runner's supported policy/scheduling mechanism.
  Check the current implementation: do not assume serial execution or invent a concurrency
  flag/marker. A case unsafe under supported scheduling is not ready to enable.
- Record observations before the deciding assertion. Unsupported or ambiguous evidence must not
  become success. Preserve existing skip classes and exit semantics; distinguish an unmet
  prerequisite from a measured violation using the current contract.

For telemetry-backed cases, read [optimization evidence](optimization-evidence.md). Keep
cluster mutation and load generation outside this task. A functional request sequence may
change caches or counters; state those effects and bound them. An owner-triggered lifecycle
transition is a prerequisite, not an action for llmdv to perform.

## Prove correctness at the changed boundary

Choose tests that exercise behavior, not just the new implementation's wording. Require:

1. A healthy fake that passes and an injected semantic defect that fails with a recorded not-ok
   deciding check. Where relevant, keep the defective fake's API response valid so ordinary
   conformance cannot mask a useless optimization assertion.
2. Applicable negative controls: undeclared capability, unavailable observations, counter reset,
   replica changes, unrelated traffic or scrape delay. Select those relevant to this check;
   do not add a universal test matrix without a reason.
3. A scenario replay/reproduction assessment: preserve preparation, order and necessary external
   conditions. A one-request curl replay need not reproduce a whole scenario; document that limit.
4. Compatibility checks proportional to changes. A new case using unchanged writers normally
   needs evidence and consumer parsing checks. Changing a shared artifact/schema/helper also
   requires targeted tests of affected analysis, comparison, publishing, notification or replay
   consumers. Do not claim all features tested merely because the case passes.
5. Profile validation and plans for affected variants and selections, including intended skips.
   Check that shared parts did not accidentally select the case for unrelated configurations.

Run the repository's required offline tests, lint and formatting before claiming the code works.
If a check cannot run, report the command and reason. For a live assertion, follow
[probing-a-fleet-before-asserting](../../probing-a-fleet-before-asserting/SKILL.md): evidence from
fakes proves defect detection, not that the real telemetry has the assumed semantics.

## Validate live only within the authorized scope

Preview the selection using the runtime that contains the implementation. Confirm target,
prerequisites and request budget. Retain fresh run directories and the deciding observations.
When investigation needs explicit reruns, preserve every outcome and stop at the agreed budget;
never retry inference inside a case or rerun until green.

Do not manufacture a negative control by changing the cluster. The owner may provide a separate
known-broken deployment or externally prepared comparison. State which healthy/negative controls
were fake and which were live. Missing live access leaves a live-validation dependency; it does
not invalidate completed local implementation, but it limits claims of established guide coverage.

## Enable and hand back

Use [selecting-profile-tests](../../selecting-profile-tests/SKILL.md) to choose an appropriate
default or optional set. Use [guide source and CI consumers](guide-source-and-ci.md) when wiring
upstream execution. A profile default does not change a workflow explicitly running smoke.
Keep CI responsible for provisioning, readiness, lifecycle actions and finalization.

Summarize the result in terms a guide owner can act on:

- **Implemented:** property, case IDs, files and affected configurations; why this proves the
  intended behavior and the limits of that conclusion.
- **Verified:** exact offline checks and observed live outcomes, separated from planned work.
- **Selected:** profile/test set and whether the actual CI caller runs it today.
- **Evidence and reproduction:** run/artifact locations and any external prerequisites.
- **Remaining:** specific unverified promises, missing instruments and the next responsible owner.

Before finishing, review the diff against the implementation record: could the deliberately
broken behavior still pass, could normal variation fail it, did scope expand, and do the docs
claim more than the assertion proves? Fix concrete discrepancies and rerun affected checks.
Do not promise certainty from the checklist alone. Open or update PRs only within the user's
requested publication scope; never file deployment findings in the llmdv tracker.
