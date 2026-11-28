---
name: comparing-runs
description: Compare llmdv runs for regressions, recoveries, flaky history and coverage changes, choosing a valid archive and baseline. Use for comparison of existing runs; use testing-a-model-deployment to produce a new run first.
---

# Comparing runs

Use [`llmdv compare`](../../../docs/compare.md) to preserve the library's identity, coverage,
known-failure and skip semantics. Do not substitute a join on pytest `nodeid`.

## Locate comparable evidence

Read [ENVIRONMENT.md](../../ENVIRONMENT.md) before archive access. Identify the profile's
`name:`, archive URI and intended current run. Compare takes a **profile name**, not a YAML path.

An archive has `<profile name>/<run id>/results.jsonl` and `MANIFEST.json`. `--local-output`
creates working directories, not this archive layout. If two unpublished local runs need a
standard comparison, publish copies through `llmdv publish` to an agreed local `file://` archive;
see [publication](../../../docs/running.md#publish-a-run). This updates publication metadata,
so do not republish a run already bound to another destination. For that run, use its archive.
A comparison request does not authorize uploading evidence to a new external destination.

Set `ARCHIVE` to that URI and `PROFILE_NAME` to the recorded name:

```sh
llmdv compare --from "$ARCHIVE" --profile "$PROFILE_NAME" --list
llmdv compare --from "$ARCHIVE" --profile "$PROFILE_NAME"
```

Standalone compare judges the latest complete run, not an arbitrary current-run ID. Confirm
that it is the run the user intends. `llmdv job --compare` instead judges the finishing job's
own run; do not introduce `job` into a workflow whose CI already orchestrates the steps.

## Choose the baseline deliberately

Automatic selection requires matching configuration identity, including trigger and flavor.
Labels do not separate baselines. Inspect profile, stack and tool-version changes before
attributing a result change to the deployment. See [baseline rules](../../../docs/compare.md#how-a-baseline-is-chosen)
for digest filtering and older runs without identity.

```sh
llmdv compare --from "$ARCHIVE" --profile "$PROFILE_NAME" --baseline "$BASELINE_ID"
llmdv compare --from "$ARCHIVE" --profile "$PROFILE_NAME" --window 3
```

An explicit baseline does not waive a mismatch when both identities are present. A window is
historical evidence, not test retries: consistent previous passes followed by failure are a
regression; mixed verdicts are flaky history. The command's transport `transient` annotation
does not prove the cause is temporary, and HTTP 5xx responses are not in that annotation.

## Interpret and hand back

Report the actual current and baseline IDs, identity, window used, declaration/build changes,
regressions, recoveries, existing failures and coverage loss. Keep these distinctions:

- A skip or excluded case supplies no passing verdict. Newly exercised failures and failures
  outside previous coverage are not evidence of a regression.
- A known-failure label does not excuse a new regression or change a verification verdict.
- Exit `2` means no usable comparison or invalid input; `3` means the archive could not be read.
  Neither means “no regressions.” `--no-fail` suppresses only the regression exit.
- Cross-model or differently configured deployments need an explicit comparative analysis,
  not a forced identity match. Use `llmdv.compare.diff.key` from matching source, map equivalent
  ingresses deliberately, and describe noncomparable cases. Its key is ingress + case ID +
  variant, with legacy fallbacks; raw `nodeid` prefixes can differ across older installs.

Link the comparison evidence and its limits. Use
[triaging-a-run](../triaging-a-run/SKILL.md) for causes and reproduction, and
[reporting-a-run](../reporting-a-run/SKILL.md) for an annotated dashboard. Do not launch more
live runs simply because no baseline is available.
