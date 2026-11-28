# Integrate validation with existing CI

Keep CI responsible for deployment readiness, invocation, time budgets, evidence retention,
optional delivery and its final gate. `llmdv verify` sends requests and records verdicts; it does
not deploy or mutate the serving stack. Do not introduce `llmdv job` when the existing pipeline
already owns these steps. Use `job` only when its combined unattended operation is wanted.

## Establish the integration contract

Confirm the caller's selected configuration, reachable ingresses, test set, installed release,
profile source, credential sources, artifact retention and desired blocking policy. Default to
the existing pipeline behavior; enabling a blocking gate or external notification is a separate
choice from adding evidence. Read the actual workflow instead of assuming storage support.

Pin the runtime/package/image consistently. A separately pinned profile checkout can supply
new YAML without changing the runtime, but its complete inheritance chain must be available
and validated by that runtime. Record both revisions. Do not execute integration code from an
untrusted profile source. Follow the existing wrapper's restrictions if using it.

## Wire the lifecycle

1. Validate and plan the exact selection before inference. Supply identity for configuration
   matching; labels alone do not separate baselines.
2. Keep verification's exit status even when the runner shell would otherwise stop at failure.
   Arrange evidence collection in an unconditional finalization step. Do not use `|| true`
   without separately preserving and interpreting the verdict.
3. Give each invocation its own `--local-output` parent or capture the actual fresh child it
   produced. Never use the hidden `--run-dir` option as a public CI interface, append to an old
   run, or choose an arbitrary “latest” directory shared by concurrent jobs.
4. Propagate cancellation to verification, allow bounded graceful finalization, and collect
   whatever evidence exists before the CI owner tears down its resources. A hard runner kill
   can prevent collection; never represent missing evidence as success.
5. Preserve `outcome.json`, results, exchanges, logs, profile, replay files and available bundles
   together. A dashboard is a reading aid, not a replacement for the run directory.
6. Record verification, collection, artifact-upload and optional publication/notification
   outcomes separately. A green advisory workflow need not mean verification passed. Use
   [CLI meanings](../../../../docs/cli.md#exit-codes) when defining the final gate; never let
   successful upload erase a failed test or a delivery failure replace its verdict.

Use the existing CI runner's signal/finalization facilities rather than adding another process
supervisor. Any runner pods or ConfigMaps belong to explicitly authorized CI provisioning;
these instructions do not authorize changing the deployment being validated.

## Add capabilities only when the workflow needs them

| Need | Existing capability and boundary |
|---|---|
| Inspect a finished run | `llmdv analyze "$RUN"`; works offline, without new inference |
| Keep evidence in the CI system | Upload the complete run directory in finalization; report upload success separately from collection |
| Publish a comparable archive | `llmdv publish "$RUN" --remote-output "$ARCHIVE"`; configure the chosen storage extra and credentials, and respect the single-destination rule |
| Retain oversized artifacts | Configure `--artifact-sink` for an authorized destination; keep the run’s references and capped evidence alongside the external artifacts |
| Track regressions | Follow [comparing-runs](../../comparing-runs/SKILL.md); requires retained archive evidence and matching baseline identity |
| Notify an owner | `llmdv notify "$RUN"` with an authorized webhook; publish first if the notification should link to the archive |
| Investigate server-side behavior | Configure the profile's supported read-only logs/metrics access; request `--pod-logs` as appropriate, never treat absent telemetry as proof of health |
| Present causes and reproduction | Use [triaging-a-run](../../triaging-a-run/SKILL.md) and [reporting-a-run](../../reporting-a-run/SKILL.md) |

When a run died before writing its verdict, `publish` and `notify` accept `--exit-code` from the
captured process result; see their CLI help. Never synthesize `0`. Don't notify twice when the
CI system already owns notification. External deliveries require an authorized destination.
Only delivery retries are allowed; rerunning inference to make a gate green hides the failure.

Standalone `compare` chooses the latest complete profile run in the archive. Isolate histories
and publication scheduling so another job cannot become “current” unexpectedly; verify the
reported current ID. Do not pretend `--baseline` selects the current run, or introduce an
unsupported current-run flag. If the required comparison cannot be made, report that status.

For upstream guide command changes or variant coverage, trace
[guide source and CI consumers](../../validating-an-llm-d-guide/references/guide-source-and-ci.md)
before claiming the integration runs that configuration.

## When using the llm-d nightly wrapper

Read [its current contract](../../../../deploy/llm-d-nightly/README.md) and
[`overlays.yaml`](../../../../deploy/llm-d-nightly/overlays.yaml). Don't copy the wrapper into a
second implementation or infer its coverage from all available guide profiles.

- The integration is opt-in and subject to caller requirements. Automatic lookup needs the
  exact scenario/overlay mapping; `not_run` identifies separate workflows. Adding a profile or
  map row alone does not wire those workflows into CI.
- It runs the selected profile's **router ingress and built-in smoke set**, not the guide
  default. Broader guide validation needs an explicit integration change and validation.
- Use `prepare`, `verify` and unconditional `finalize` as the existing workflow specifies.
  Requests start during preparation when the pod starts; `verify` waits for the result.
- The supported initial path retains CI artifacts. It does not publish to S3 or compare runs.
  `collection_status: complete` means files reached the runner, not that upload or tests passed.
- Interpret `integration.json` and the recorded `verification_exit`; wrapper exit `0` can also
  mean skipped, setup failure or interruption. Preserve its documented advisory/blocking policy.

Validate changes with the existing wrapper tests and workflow harness. Cover a passing run,
test failure, setup failure, interruption and evidence-delivery failure at the level being
changed. Use local fakes for offline checks; a real CI/cluster exercise requires authorized
infrastructure. Hand back what is enabled now, what remains optional, and which failure paths
were actually tested.
