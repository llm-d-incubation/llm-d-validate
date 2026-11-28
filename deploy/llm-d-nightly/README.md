# Router smoke validation in llm-d nightlies

[`smoke-step.sh`](smoke-step.sh) checks a deployed guide's router after benchmarking and
before teardown. CI runs separate `prepare`, `verify`, and `finalize` phases, then uploads
the evidence. It remains the orchestrator; this wrapper does not use `llmdv job`.

[Scope and enablement](#scope-and-enablement) · [Find the evidence](#find-the-evidence) ·
[Invoke the phases](#invoke-the-phases) · [Settings](#what-it-reads) · [Exit status](#exit-status)

## Scope and enablement

The [proposed llm-d-infra integration](https://github.com/llm-d/llm-d-infra/pull/304) is opt-in
per caller and requires `standup_method: kustomize`. An empty `llmdv_version` disables it.
To enable a first nonblocking trial in a caller's `with` mapping:

```yaml
llmdv_version: '0.1.4'
llmdv_blocking: 'false'
```

Version **0.1.4** is the first release with the separate phases and recovery fixes. Use its
matching checkout, PyPI package and image. Version 0.1.3 cannot run the phased workflow.
No-argument mode remains available for callers that want one process.

The wrapper selects `--ingress router --test-set smoke`: discovery and basic generation and
streaming checks against the profile's declared APIs. A pass establishes those checks, not
routing, caching, autoscaling or performance correctness. It does not run the guide's default
test set or the full library, and does not select gateway or engine ingresses.

The nightly's existing scenario and overlay settings select an exact entry in
[`overlays.yaml`](overlays.yaml). The map covers configurations of optimized-baseline,
prefill/decode disaggregation, precise-prefix-cache routing, predicted-latency routing,
tiered-prefix-cache, wide-EP, fast-model-actuation and multimodal serving. A configuration
without a matching entry skips; the wrapper never guesses a profile.

Agentic API, async multitenant, flow control, pod snapshot and KEDA/EPP autoscaling use separate
workflows and appear under `not_run`. Their profiles exist, but this integration does not enable
validation for them. A map entry alone also does not override the kustomize requirement.

This integration retains current-run GitHub artifacts. It does not publish to S3, send Slack
notifications or compare against a baseline. A failing check is evidence of a contract failure;
calling it a new regression requires comparison with an earlier run.

## Find the evidence

Open the job summary and download its `llmdv-...` artifact. The wrapper collects into
`$RUNNER_TEMP/llmdv-runs`; the CI workflow uploads that directory after guide teardown.

- `integration.json` describes orchestration, the recorded verification exit and collection.
- `profile-source.json`, when preparation reached that step, records the selected profile path,
  requested ref, resolved source commit, runtime version and runtime commit.
- `runs/<run-directory>/` holds a successfully collected run: open `dashboard.html` for its
  checks and exchanges. The directory also contains results, run logs, the profile and available
  failure evidence. This invocation disables serving-pod log collection.
- `runs.partial-*/` preserves unsuccessful copy attempts and may contain incomplete evidence.
  A setup failure may leave no verification run; read the step logs and summary.

A green advisory job does not mean verification passed. Read the [status fields](#exit-status)
and the artifact upload step, which reports whether the collected files reached GitHub.

## Invoke the phases

The job supplies `LLMDV_VERSION`, `RUNNER_TEMP` and the deployment variables below. Clone the
release once, into a fresh work directory for this invocation:

```sh
git clone -q --depth 1 --branch "v$LLMDV_VERSION" https://github.com/llm-d-incubation/llm-d-validate.git "$RUNNER_TEMP/llmdv"
```

Each command belongs in its **own Actions step**, sharing the same `RUNNER_TEMP`. `exec`
replaces the step's shell so cancellation signals reach the wrapper.

1. **Prepare.** Validate and export the selected profile, create the temporary ConfigMap and
   pod, and wait for readiness. **Test requests begin when the pod starts.**

   ```sh
   exec bash "$RUNNER_TEMP/llmdv/deploy/llm-d-nightly/smoke-step.sh" prepare
   ```

2. **Verify.** Wait for that same run; this does not start another one. Run the step only when
   preparation reports `status=prepared` and the job has not been cancelled.

   ```sh
   exec bash "$RUNNER_TEMP/llmdv/deploy/llm-d-nightly/smoke-step.sh" verify
   ```

3. **Finalize.** Use `always()` and run when recovery state exists, including after cancellation.
   Stop unfinished verification, collect its evidence, and delete the temporary resources.

   ```sh
   if [ -f "$RUNNER_TEMP/llmdv-state.json" ]; then
     exec bash "$RUNNER_TEMP/llmdv/deploy/llm-d-nightly/smoke-step.sh" finalize
   fi
   ```

The workflow must tolerate setup and collection step failures so guide teardown can still run.
Upload artifacts after teardown with its own `continue-on-error: true`, then apply any optional
verification gate. The [infra proposal](https://github.com/llm-d/llm-d-infra/pull/304) includes
step conditions and time reserves for this sequence.

## What it reads

The wrapper reuses the deployment settings the nightly already has:

| Variable | Used for |
| --- | --- |
| `LLMDBENCH_CICD_SCENARIO` | Scenario, such as `optimized-baseline` or `multimodal-serving/aggregation`; its last segment names the router Service, `<segment>-epp` |
| `LLMDBENCH_CICD_ACCELERATOR`, `_BACKEND`, `_CONNECTOR`, `_OFFLOADING_TARGET`, `_INFRA_PROVIDER` | Exact overlay key: values joined in this order with `/`, empty segments dropped, such as `gpu/vllm/gke` |
| `LLMDBENCH_CICD_NS` | Namespace where the guide is deployed |
| `RUNNER_TEMP` | Shared work directory for the three phases; collected artifacts go under `llmdv-runs/` |
| `LLMDV_VERSION` | Release used for the runner's PyPI package and the pod image |
| `LLMDV_PROFILE_ROOT` | Optional separate profile checkout; defaults to the runtime checkout |
| `LLMDV_PROFILE` | Optional YAML path relative to the profile checkout; bypasses the map and its identity flags |
| `LLMDV_PROFILE_REPOSITORY`, `LLMDV_PROFILE_REF` | Optional provenance labels; setting these alone does not fetch or switch profiles |
| `LLMDV_IMAGE`, `LLMDV_PACKAGE` | Optional test image and local wheel; the installed wheel must match `LLMDV_VERSION` |
| `LLMDV_CANCELLED` | Set to `true` in the finalizer after job cancellation to shorten recovery |
| `LLMDV_READY_TIMEOUT`, `LLMDV_TIMEOUT`, `LLMDV_FINALIZE_TIMEOUT` | Seconds for pod startup (600), verification (900) and graceful finalization (60) |

The profile checkout supplies the map and YAML, never executable integration code. By default,
all come from the runtime release. To try independent profile changes, CI fetches that checkout
and passes `LLMDV_PROFILE_ROOT`. The full inheritance chain must stay inside it, including
symlink targets.

Mapped entries supply a profile and the `--identity` flags from its guide README's maintainer
table. An explicit profile path retains profile-derived identity but does not add the map's
accelerator, provider or flavor flags. The profile must declare `id: router`, `kind: router`
and `base_url_env: LLMDV_ROUTER_URL`, with no inline URL, so it tests the intended router.

## What it does

Preparation looks up the scenario/overlay pair unless an explicit profile is supplied. An
unreadable or malformed map is a setup error, distinct from a valid map with no matching entry.
It reads the router Service's port: 80 first, then a port named `http` or `https`, then one
targeting 8081, then the first declared port. Requests use `http://<segment>-epp:<port>`.

The wrapper installs the pinned release in a private virtual environment and checks its
version. It exports the composed profile and plans the router smoke selection offline before
creating resources. An existing `llmdv` on the runner cannot replace this exporter, and an
incompatible profile fails setup before any test pod starts.

The pod uses the restrictions in [`../base/cronjob.yaml`](../base/cronjob.yaml): non-root,
read-only root filesystem, no capabilities and no Kubernetes API token. It runs `llmdv verify`
with the selected profile, router, smoke set and identity flags, builds the dashboard, and
waits for collection. All cluster writes belong to this CI wrapper; the verification library
only tests the serving stack and does not deploy or change it.

### Recovery and its limits

Before creating resources, preparation must atomically save their identity to
`$RUNNER_TEMP/llmdv-state.json`. This private recovery state is outside the uploaded directory.
Later checkpoints preserve known verdicts when storage is writable. Reporting or log-write
failures do not prevent collection and cleanup.

The finalizer requests a graceful stop when needed, then copies the evidence with up to three
attempts. It checks the finalized outcome, JSONL completeness, counts and required artifacts
before accepting a collection. Partial attempts and available diagnostics are retained. Cleanup
reserves time for deletion of both the pod and ConfigMap; the private virtual environment is
removed before upload.

Abnormal process exits and stopped containers are detected without waiting for the verification
timeout. Diagnostics retain the process exit or termination reason. Unhandled SIGINT/SIGTERM
means interruption; other abnormal exits mean a tool failure, never a pass or guide failure.

Recovery is bounded to roughly four minutes, or roughly 80 seconds with `LLMDV_CANCELLED=true`
to leave time for guide teardown. Runner loss or forced cancellation can still prevent recovery.
The pod deadline stops abandoned verification but cannot delete its Kubernetes objects. The
[lifecycle issue](https://github.com/llm-d-incubation/llm-d-validate/issues/230) explains the design.

## Exit status

The wrapper's exit controls the optional gate, not the full meaning of the run:

| Wrapper exit | Meaning |
| --- | --- |
| `1` | Verification recorded test failures (exit `1`), even if evidence delivery failed |
| `0` | No recorded verification exit `1`; this also includes skips, setup errors and interruptions |

Use `integration.json` and the step outputs to distinguish those outcomes:

| Field | Meaning |
| --- | --- |
| `status` | `prepared`, `completed`, `skipped`, `setup_error`, `timed_out` or `interrupted`; `completed` means verification exited, not that it passed |
| `verification_exit` | The [llmdv exit code](../../docs/cli.md#exit-codes); `null` in JSON or empty in step outputs when no verdict was obtained |
| `collection_status` | `not_attempted`, `complete` or `failed`; `complete` means evidence reached the runner, not that tests passed or upload succeeded |

Gate only when `llmdv_blocking == 'true'` **and** the recorded `verification_exit == '1'`.
Failure categorization should read that gate, not the setup step. The gate blocks recorded test
failures; it does not require validation to have run. Existing benchmark and infrastructure
failures still determine the nightly result. Report artifact upload failures separately.

## Testing it

[The kind workflow](../../.github/workflows/smoke-step-e2e.yaml) exercises the wrapper against a
stand-in router under the `restricted` Pod Security Standard. It covers a passing router, a
router defect, an unmapped overlay, a missing router Service, a Service without a backend and
graceful timeout of a slow router. The harness is in [`tests/e2e_llm_d_nightly/`](../../tests/e2e_llm_d_nightly/).

`tests/test_nightly_smoke_step.py` covers lookup failures, version isolation, collection retries,
partial files, timeout/cancellation ordering and verdict precedence without a cluster. Kind uses
a wheel and image from the same checkout; production uses the pinned PyPI release. These checks
exercise the integration mechanism; each real guide configuration still needs a nonblocking trial.
