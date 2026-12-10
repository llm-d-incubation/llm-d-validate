---
name: writing-an-infra-profile
description: Use when writing, updating or reviewing an `llmdv` infra-profile; when onboarding a new model and deciding what it is meant to do (reasoning effort, thinking, modalities, tool markup); when copying declarations from another model's profile; when choosing error_status, unstructured_errors, header dispositions, efforts, capabilities or change sentinels; when deciding which case families to leave out; when tempted to declare what a probe returned; before naming LiteLLM, an llm-d router or EPP, or vLLM behind an ingress; when one stack needs several profiles (models, engines, an llm-d guide's deployment configurations); when publishing a profile that was written against a private stack; or when a profile change must be reflected in its folder README's description of what a verification command selects.
---

# Writing an infra-profile

Follow [Writing a profile](../../../docs/writing-profiles.md) and
[Profile evidence and provenance](../../../docs/profile-provenance.md). Field semantics live
in [REFERENCE.md](../../../profiles/REFERENCE.md). This checklist retains agent obligations.

## Procedure

1. **Research the model before anything else.** First ask the person which repositories make up
   the stack under test: the engine (vLLM, SGLang or another), the router (llm-d or none), the
   gateway (LiteLLM, an Envoy-based gateway or none), and any fork or patched build the deployment
   uses. Check the answer against the profile's ingresses: each layer it reaches has a repository.
   Never assume vLLM or LiteLLM. Then run
   `python .agents/skills/writing-an-infra-profile/research_model.py <Hugging Face id> --repo <owner/name>... --term <parser>`
   and read [Research the model](../../../docs/writing-profiles.md#research-the-model-before-declaring).
   Write down what the card, the chat template's kwargs and the configs say about inputs,
   reasoning, effort, context and tools, and which open upstream issues bear on which cases. Put
   both in the profile's comments. This is the intent every later declaration answers to.
2. Reuse the [closest profile](../../../profiles/README.md), or copy the minimal starter to a
   gitignored `*.local.yaml`. Declare only reachable ingresses. The starter is partial coverage.
   Then run `python .agents/skills/writing-an-infra-profile/profile_gaps.py <new> <ingress> <references>...`
   (with the venv active): everything it lists as copied from one reference is unverified here,
   and everything the references declare that you do not is declared from evidence or named as
   an exclusion.
3. Before any live step, read [ENVIRONMENT.md](../../ENVIRONMENT.md), establish available access
   and load credentials without printing them. Never mutate the cluster. Run
   `llmdv preflight --profile <profile> --ingress <ingress>` to confirm the key, model and
   context window answer before probing; it runs no case and exits `3` on an environment gap.
4. Measure deployment facts and confirm layer identities with read-only evidence. Follow
   [the probing skill](../probing-a-fleet-before-asserting/SKILL.md) and its `probe_model.py`
   before asserting live behavior. Repeat any surprise on a second model behind the same ingress
   (`--control`) before attributing it to the model.
5. Declare intended behavior; record probes separately. Where the research says a feature does
   not exist (a fixed effort, no image input), declare that so its cases skip; never declare it and
   plan for the cases to fail. Review vocabulary values relevant to the target surfaces and
   declare the intended contract, respecting schema constraints. Name each exclusion and its
   reason; an unprobed or failing promised feature is not an exclusion.
6. Validate, explain and plan offline; then, within the authorized live scope, run
   `--full-suite -m contract`, then the full suite, before calling a newly authored profile done.
7. Seed sentinels from a known-good run using the [seeding procedure](../../../docs/profile-provenance.md#seed-change-sentinels).
   Never invent measured values; keep unseeded status visible until evidence exists.
8. Keep failures for triage. Change a behavior expectation only after a recorded decision.
   Known-failure labels never turn a failure into a pass. A predicted upstream issue becomes a
   label only when the run shows it, with that run's check and cases, and its `issue` and `fix`
   (the vLLM `kv_transfer_params` entries in `profiles/llm-d/parts/engines/vllm.yaml` are the shape).
9. Keep committed profiles, comments, issues and PRs free of cluster-identifying details.
   Update the folder README and generated selection section with the profile.

## Update an existing stack or guide profile

Use `profile explain` to find which file owns a value before editing a shared part. Distinguish
an intended deployment change from a profile error and from a failure needing triage. Preserve
comparison identity unless the configuration genuinely changes; free-form labels do not isolate
baselines. Check model IDs and auth independently per ingress, and model `fronts` as actual
forwarding relationships, not guessed product ordering.

For guide updates, read the guide and deployed overlays at the relevant upstream revision;
use [tracking-llm-d-guide-drift](../tracking-llm-d-guide-drift/SKILL.md) for upstream changes.
Explain what the profile validates about that guide and what still needs load or instruments.
Use `fleet_policy: dedicated` for the intended functional coverage unless the owner requires
shared policy. Keep measured sentinel values distinct from unseeded placeholders.

Validate and plan every affected combination and named test set, not just the file edited.
Report declaration/selection changes and whether they were validated offline or live.

## Test sets for shorter runs

Use [selecting-profile-tests](../selecting-profile-tests/SKILL.md) to choose coverage from the
deployment’s promises and available evidence. Respect requested scope. Use the [CLI selection rules](../../../docs/cli.md#test-sets-and-coverage)
and report partial coverage as partial coverage. A smaller test set does not justify removing
an intended capability. The broader-validation requirements for maintained guide profiles appear below.

### Keep each folder's "What `llmdv verify` selects" section current

Follow [coverage documentation maintenance](../../../docs/maintaining-docs.md#generated-profile-coverage).
Run `selection_docs.py` and its `--check` mode whenever profiles or case IDs change. Commit the
generated README changes in the same PR.

## More than one configuration: parts and combinations

Use the [parts and combinations procedure](../../../docs/profile-provenance.md#more-than-one-configuration-parts-and-combinations).
Write each fact once; name combinations by client-visible configuration, and distinguish configurations
with identity flags, never labels.

### Profiles for an llm-d guide

For the complete guide-owner workflow, start with
[validating-an-llm-d-guide](../validating-an-llm-d-guide/SKILL.md); this skill owns the profile work.

Read nightly workflows, deploy scripts, rendered overlays, `guide.yaml` and the guide README.
Profile the configurations those workflows deploy; record disagreements with other sources. Follow the
[guide procedure](../../../docs/profile-provenance.md#profiles-for-an-llm-d-guide), including a
full-suite validation run for each configuration and distinct engine build.

#### How profiles/llm-d is built

The [layout and source ownership](../../../docs/profile-provenance.md#how-profilesllm-d-is-built)
define where each declaration belongs and how its provenance is recorded.

### Publishing a profile written against a private stack

Follow [the publication procedure](../../../docs/profile-provenance.md#publishing-a-profile-written-against-a-private-stack).
Scrub identifiers, preserve measured behavior, retain a private overlay and run
`compare_profiles.py` per ingress to prove equivalence. Review the diff, commit and PR text.

## Rule 1: declare intent; probes go in comments

Use [intended behavior](../../../docs/writing-profiles.md#declare-intended-behaviour). Never fit
expectations to a failing response or downgrade a header disposition to produce a green cell.

## Rule 2: no stack claim without read-only evidence

Use [layer evidence](../../../docs/profile-provenance.md#identify-layers-with-evidence), state
confidence, and never quote backend-identifying values. A passed-through engine fingerprint
does not identify the ingress itself.

## Rule 3: everything eligible runs

Follow [coverage requirements](../../../docs/profile-provenance.md#coverage-and-known-failures).
Record gaps explicitly; do not silently widen a user's requested run.

## Rule 4: failures are left for the team

Keep the case failing until triage establishes a defect or an intended deviation. Use
[known failures](../../../profiles/REFERENCE.md#known_failures) only for tracked findings.

In guide documentation and YAML comments, lead with deployment configuration and validation
purpose. Put upstream workflow mappings in labeled maintainer provenance. Follow the
[documentation terminology guidance](../../../docs/maintaining-docs.md).

## Rule 5: research before you probe

A probe says what a deployment does; the card and chat template say what the model is meant to
do, and only the second can decide a declaration. Read them first, search the upstream issues, and
let each declaration cite its source: intent (card, template, recipe), deployment fact (flags) or
measurement (a probe, with its result). A declaration copied from another profile cites none.

| Thought | Reality |
| --- | --- |
| "I'll probe first and read the card later" | The card often states the answer. A fixed reasoning effort is in the limitations, not in any probe. |
| "Every effort answered 200, so declare them all" | Accepted is not acted on. A fixed-effort model fails `effort_effect` and the effort-order case at random. |
| "Those cases will fail by design; triage will sort it out" | If the intent is known, declare it now; a known-wrong declaration is a false finding on every run. |
| "The reference profile declares it" | A reference's declaration is that deployment's measurement. `profile_gaps.py` lists what you inherited. |
| "Unmeasured, so leave it undeclared" | Undeclared skips silently. Probe it, or declare the intent and let the run decide. |
| "This failure is the new model's defect" | Run the same probe on another model behind the ingress first. |
| "A new model, so no known issues yet" | Day-0 models ship with open parser and frontend issues. Search before the first run. |
| "It's a vLLM and LiteLLM stack, like the last one" | Ask which engine, router and gateway this stack runs, and any fork it builds from. Searching the wrong repositories finds nothing and reads as "no known issues". |

## Composed custom profiles

The GLM, DeepSeek and Muse examples live in
[`profiles/examples/custom-llm-d/`](../../../profiles/examples/custom-llm-d/README.md).
Run the combination file; use `profile explain` to locate a declaration before editing a shared
part. Check every combination affected by a shared-part edit and regenerate its folder's coverage.
Keep deployment overrides in a local overlay rather than copying or flattening all the parts.

For a refactor, compare the entire loaded `Profile` before and after, excluding only the
intentionally changed name and source path, and compare planned selections too.
`compare_profiles.py` is a publication-scrubbing helper: it omits connection details and
sentinels by design, so a zero-difference result is not proof of lossless profile refactoring.
