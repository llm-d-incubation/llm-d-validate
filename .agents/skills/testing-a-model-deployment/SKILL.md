---
name: testing-a-model-deployment
description: Run llmdv against a target model-serving stack from profile selection or creation through verification and regression comparison. Use when given a model, endpoints or a profile and asked whether the deployment works.
---

# Testing a model deployment

Produce a run that answers the user's deployment question, with enough evidence to explain its
verdict and compare it with earlier runs. `llmdv` tests already-deployed infrastructure; never
deploy, patch, restart or scale the target as part of verification.

## Establish the target and scope

Read [ENVIRONMENT.md](../../ENVIRONMENT.md) for available tools, access and credential sources.
Use existing context before asking for missing inputs:

- Model ID at each endpoint; gateways can rename the engine's model.
- Reachable ingress URLs, their positions and authentication. A router is not automatically
  unauthenticated, and a product name does not establish topology.
- Deployment configuration, profile if known, and the intended validation scope: smoke, guide
  default, named functionality or broader API coverage.
- Existing run/archive and configuration identity when regression comparison is requested.

Use the [installation guide](../../../docs/getting-started.md#install) for PyPI, image or source
usage. Profiles are separate from the installed package: obtain the required profile tree,
including inherited parts, and record the tool version and profile revision. Validate their
compatibility instead of assuming a matching release or requiring an editable source install.

For an unknown endpoint, consult supplied deployment manifests or authorized read-only cluster
resources. `/v1/models` can help discover served IDs, but an absent ID, forbidden list or malformed
response is not proof the model cannot be served. Keep HTTP/transport errors visible and use
[profile provenance](../../../docs/profile-provenance.md#identify-layers-with-evidence) before
naming a product behind an ingress. Never guess private hosts from naming conventions.

## Select or create the profile

Use the [profile index](../../../profiles/README.md). Match the actual model, surfaces, engine
configuration and topology, not just a similar filename.

| Target | Starting point |
|---|---|
| An llm-d guide | Its folder README and the profile for the deployed configuration; review what it tests and why |
| A matching custom llm-d example | The runnable combination in `profiles/examples/custom-llm-d/`, not a parts file |
| Another compatible stack | The nearest example, or `profiles/examples/example-minimal.yaml` as a partial starter |
| An existing local profile | Explain its inherited declarations before editing shared parts |

For a new or changed profile, follow
[writing-an-infra-profile](../writing-an-infra-profile/SKILL.md). Keep real deployment details in
ignored `*.local.yaml` files or environment variables. Use
[selecting-profile-tests](../selecting-profile-tests/SKILL.md) to align scope with the deployment's
promises. Do not remove capabilities or exclude failures merely to obtain a passing run.

Set `P` to the profile path. Inspect it without displaying credential values:

```sh
llmdv profile validate "$P"
llmdv profile explain "$P"
llmdv profile show "$P" --matrix
llmdv profile show "$P" --test-sets
```

Load each selected ingress's `base_url_env` and declared authentication variables through the
user's credential store. Literal connection details in local profiles remain visible in explain
output; keep that output local. Use the identity dimensions prescribed by the profile; labels
are descriptive and do not isolate comparison history.

## Preview and run the agreed checks

Use identical selection options for `plan` and `verify`. Apply `--identity` only to `verify`
or `job`: `plan` does not accept it, and identity does not change case selection. For a requested
smoke check:

```sh
llmdv plan --profile "$P" --test-set smoke
llmdv verify --profile "$P" --test-set smoke --local-output ./runs --analyze
```

For the guide/profile default, omit `--test-set smoke` in both commands. For a named set or full
suite, use that requested mode in both. Without `--ingress`, all declared ingresses run; add a
comma-separated subset to both commands when only those layers are in scope.

Check planned runs, skips and exclusions. A smoke pass is a first check, not full guide or API
validation. A new profile ordinarily needs its surface/header contract checked with
`--full-suite -m contract` before broader verification; this is a separate scope, not permission
to expand a requested smoke run. Preflight remains enabled. Do not bypass a profile/deployment
mismatch to get the run started.

Current main runs live cases serially and refuses pytest `-n`; avoid competing runs against the
same target when timing or cache state matters. For long runs, use the existing CI orchestration
or [run operations](../running-and-comparing-live-runs/SKILL.md) as appropriate. Do not switch a
CI workflow to `llmdv job` without a need. Never retry inference inside a case.

## Inspect, compare and report

Use the fresh child directory printed by verification, not the `--local-output` parent. Read
`outcome.json`, `results.jsonl` and the dashboard: distinguish failed checks, six skip classes,
unreadable/incomplete evidence, and delivery status. Exit `0` can include an all-skipped run.

Use [comparing-runs](../comparing-runs/SKILL.md) for the requested regression comparison. It
expects published archive layout, even for a local `file://` archive. Without an eligible
baseline, report that limitation; do not call a first run regression-free. Publishing and
notifications follow the user's configured destinations and authorization.

Use [triaging-a-run](../triaging-a-run/SKILL.md) for failures and
[reporting-a-run](../reporting-a-run/SKILL.md) when annotated evidence is wanted. Hand back:
what was tested and why, profile/tool version and identity, pass/fail/skip counts, incomplete
coverage, comparison status, run path, and the evidence-backed next action. Do not imply that
unreachable layers or unselected guide claims were validated.
