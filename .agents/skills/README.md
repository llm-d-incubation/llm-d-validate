# Skills

One procedure per task. Each lives at `<name>/SKILL.md`; load the one that matches before you
start. [AGENTS.md](../../AGENTS.md) lists when to use each.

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
