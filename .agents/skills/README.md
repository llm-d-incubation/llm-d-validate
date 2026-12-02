# Skills

One procedure per task. Each lives at `<name>/SKILL.md`; load the one that matches before you
start. [AGENTS.md](../../AGENTS.md) lists when to use each.

## Use from an llm-d checkout

Installing `llm-d-validate` from PyPI installs the runtime, not these skills or the profile tree.
Keep a separate llm-d-validate checkout containing the skills you want to use. Reuse one if you
already have it; otherwise clone a branch or tag that includes them. New skills may be newer
than your installed release, so don't assume a release tag already contains this catalog.

```sh
# Set these to your chosen branch/tag and an unused destination before cloning.
git clone --branch "$SKILLS_REF" https://github.com/llm-d-incubation/llm-d-validate.git "$LLMDV_CHECKOUT"
llmdv --version
git -C "$LLMDV_CHECKOUT" rev-parse HEAD
```

Keep the full checkout: skills link to sibling skills, code and docs; profiles inherit shared
parts. Copying a single `SKILL.md` or YAML breaks those references. Your llm-d checkout can
remain the working directory. Tell the agent to read the **absolute path** to the chosen skill,
plus this checkout's `AGENTS.md`, and give it the llm-d guide path separately. Explicit file
loading works without configuring automatic skill discovery; discovery locations depend on the
agent client. Do not assume skills in a sibling checkout load automatically.

For example, replace both checkout paths and the configuration in this prompt:

> Read `/path/to/llm-d-validate/AGENTS.md` and
> `/path/to/llm-d-validate/.agents/skills/validating-an-llm-d-guide/SKILL.md`.
> My guide is `/path/to/llm-d/guides/optimized-baseline`, configuration `gpu/vllm/gke`.
> Audit its validation offline and report here. Do not edit files or contact a deployment.

Use absolute profile paths when running from llm-d. Record the runtime version, skills/profile
revision and guide revision separately. Follow [installation](../../docs/getting-started.md#install)
for the runtime; profile compatibility is checked with that installed version's `profile validate`
and `plan`. New CLI flags in newer skills are not automatically available in an older runtime:
check its help and report any version requirement before proposing an upgrade. Editing tests in
the checkout does not change a PyPI install; use the [development installation](../../CONTRIBUTING.md#development-and-testing)
to execute changed test code. When using a container, distinguish host paths used by the agent
from profile paths mounted inside the runner.

## Starting prompts

After telling the agent which skill checkout to read, choose the task and state the scope:

- **Create validation:** “Add validation for guide `<path>` at `<revision>`, overlay `<configuration>`.
  Reuse existing checks, implement genuine gaps locally and explain what remains unverified.
  No live runs or publication.”
- **Implement a promise:** “Use `validating-an-llm-d-guide` to implement checks for `<promise>`
  in guide `<absolute path>` at `<revision>`, configuration `<configuration>`. Read its
  `references/implementing-a-promise.md`. Reuse coverage, prove a semantic defect fails, and
  update the profile selection and documentation. Work locally; no live traffic or publication.
  Report exactly what is proven and what remains unverified.”
- **Review coverage:** “Audit whether profile `<absolute path>` tests this guide's promises.
  Report missing checks, stale declarations and unnecessary routine cost. No edits or live requests.”
- **Run a selected check:** “Use profile `<absolute path>` with the endpoint variables already
  configured to run smoke at ingress `router`. Retain evidence locally; don't expand coverage.”
- **Compare:** “Compare runs from `<archive URI>` for profile name `<name>` against `<baseline ID>`.
  Confirm which run is current and report regressions separately from coverage changes.”
- **Investigate:** “Analyze run `<directory>`, identify likely causes and the smallest justified
  fixes. Use recorded evidence first; propose any live reruns before sending requests.”

Never paste credentials into a prompt. Give their variable names or the local credential-store
location instead. For a complete example, see the guide skill's
[worked validation design](validating-an-llm-d-guide/references/worked-example.md).

## Choose a workflow

Choose the entry point that matches the request; follow linked skills only when the task needs
them. These procedures use the current library and its authoritative docs, not a separate API.

| Task | Start here |
|---|---|
| Turn an llm-d guide’s promises into validation and automation | [validating-an-llm-d-guide](validating-an-llm-d-guide/SKILL.md) |
| Add a new functional suite | [adding-a-test-suite](adding-a-test-suite/SKILL.md) |
| Add or update cases in an existing suite | [writing-a-test-case](writing-a-test-case/SKILL.md) |
| Create or update a stack/llm-d guide profile | [writing-an-infra-profile](writing-an-infra-profile/SKILL.md) |
| Decide what a profile should test and why | [selecting-profile-tests](selecting-profile-tests/SKILL.md) |
| Validate a target, from choosing a profile through regression comparison | [testing-a-model-deployment](testing-a-model-deployment/SKILL.md) |
| Compare existing runs | [comparing-runs](comparing-runs/SKILL.md) |
| Analyze failures, reproduce them, investigate flakes and propose fixes | [triaging-a-run](triaging-a-run/SKILL.md) |
| Build an annotated dashboard or share a report | [reporting-a-run](reporting-a-run/SKILL.md) |
| Integrate existing CI, retain evidence, publish, notify or retrieve runs | [running-and-comparing-live-runs](running-and-comparing-live-runs/SKILL.md) |
| Probe behavior before asserting it | [probing-a-fleet-before-asserting](probing-a-fleet-before-asserting/SKILL.md) |
| Add a surface, client, assertion or capability | [extending-llmdv](extending-llmdv/SKILL.md) |
| Check llm-d guide profiles against upstream changes | [tracking-llm-d-guide-drift](tracking-llm-d-guide-drift/SKILL.md) |

A usual deployment workflow is **test target → select/create profile → choose coverage → plan and
run → compare → triage**. Reporting presents the evidence and diagnosis; it does not change the
verdict. Begin at triage or comparison when the runs already exist, rather than starting new
traffic. Keep fleet findings beside the evidence; this repository is for defects in `llmdv`.
