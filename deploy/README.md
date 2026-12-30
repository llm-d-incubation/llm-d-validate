# Running `llmdv` unattended

Deploy `llmdv job` to a cluster, give it credentials, start runs on demand, and read what they
left. Object storage and Slack are optional. Installation and first checks are in [Getting started](../docs/getting-started.md).
Publishing, retrieval and local jobs are in [Running and sharing results](../docs/running.md); every flag, exit code and
output file is in [docs/cli.md](../docs/cli.md).

| Path | What it is |
| --- | --- |
| [`llm-d-nightly/`](llm-d-nightly/) | optional router smoke checks in llm-d nightlies; CI orchestrates `verify`, recovery, and artifact collection |
| [`trigger.sh`](trigger.sh) | starts a one-off run from the CronJob's own pod spec, optionally with a per-run profile |
| [`infra-smoke.sh`](infra-smoke.sh), [`infra-smoke.py`](infra-smoke.py) | checks the runner and S3 publication before a fleet is available |
| [`base/`](base/) | the kustomize base, with no cluster detail: `cronjob.yaml` (the one pod spec, scheduled nightly, cloned by `trigger.sh`) and `role-trigger.yaml` (the `llmdv-trigger` Role a caller needs) |
| [`overlays/example/`](overlays/example/) | a placeholder overlay to copy: `kustomization.yaml` (namespace, image, the `llmdv-settings` and profile ConfigMaps) and `profile.yaml` (`vantage: in-cluster`, reaching the fleet by Service DNS) |
| [`secrets.env.example`](secrets.env.example) | empty credential fields to fill in outside the repository |
| [`../Containerfile`](../Containerfile) | the image: `llmdv` with both publishing backends and pinned Claude Code, running `llmdv job` |

Real overlays carry cluster detail: keep them with the fleet's manifests or in a gitignored
`deploy/overlays/*.local/` directory.

## Use the released image locally

You need Git and a running Docker-compatible container engine. Clone the release for its
profiles and shared parts; the image contains the tool, not the profile catalog:

```sh
git clone --branch v0.1.4 https://github.com/llm-d-incubation/llm-d-validate.git
cd llm-d-validate
export LLMDV_IMAGE=ghcr.io/llm-d-incubation/llm-d-validate:v0.1.4
docker pull "$LLMDV_IMAGE"
export P=profiles/llm-d/optimized-baseline/vllm-qwen3-32b-parsers-standalone.yaml
mkdir -p runs
```

Choose the profile matching your deployment. Mount the complete `profiles/` tree read-only so
relative `extends` paths resolve. The following Linux/macOS example uses your host UID/GID so
local run files remain writable. With rootless Podman, run it as `podman run` and add
`--userns=keep-id`: without it, the host UID is remapped inside the container, and `verify` stops
with `Permission denied` and exit 3 creating its run directory. Override the image's default
`llmdv job` entrypoint to call `plan` or `verify` directly:

```sh
docker run --rm --user "$(id -u):$(id -g)" --entrypoint llmdv \
  -v "$PWD/profiles:/profiles:ro" \
  "$LLMDV_IMAGE" plan --profile "/$P" --test-set smoke

export LLMDV_ROUTER_URL='https://your-router.example'
docker run --rm --user "$(id -u):$(id -g)" --entrypoint llmdv \
  -e LLMDV_ROUTER_URL \
  -v "$PWD/profiles:/profiles:ro" -v "$PWD/runs:/work/runs" \
  "$LLMDV_IMAGE" verify --profile "/$P" --test-set smoke --analyze \
  --local-output /work/runs
```

Replace the endpoint with an address reachable **from the container**; `localhost` there refers
to the container, not your host or a host port-forward. This router example needs no key. For
other profiles, load and forward every selected ingress's URL and credential variables with
`-e VARIABLE_NAME`, without putting secret values in the command. Pass any model-ID override
variables the same way. Results persist in the host's `runs/` directory after `--rm` removes the
container. A printed `/work/runs/<run>` path corresponds to `runs/<run>` on the host.

Use `llmdv job` for unattended orchestration as described in
[the job workflow](../docs/running.md#run-unattended). The deployment instructions below cover
cluster execution; [building an image](#build-a-custom-image) is optional.

## Deploying

Replace the quoted placeholders below with your overlay, namespace and image values.

1. Prefer the released image `ghcr.io/llm-d-incubation/llm-d-validate:v0.1.4` with profiles
   from the matching tag. A `sha-<short sha>` tag from a successful main build is also available
   when deliberately testing unreleased changes. Set the example overlay's `newTag` to that exact tag;
   `replace-with-published-tag` is a placeholder. New releases do not update your overlay.
2. Write an overlay from [`overlays/example/`](overlays/example/): namespace, image tag, an
   in-cluster profile (Service DNS, empty `setup`; check it with `llmdv profile validate`),
   `LLMDV_RESULTS_URI`, and the schedule.
3. Optionally create `llmdv-secrets` ([Credentials](#credentials)). Without it, runs keep local
   artifacts and send no Slack message.
4. `kubectl apply -k <overlay>`.
5. Run it once by hand before trusting the schedule, and check the bucket and Slack:
   ```sh
   job="$(deploy/trigger.sh -n '<namespace>' --trigger manual --id first-run)" &&
   kubectl -n '<namespace>' logs -f "job/$job"
   ```

### Build a custom image

For changes to the runner or its dependencies, build and push from the repository root, then set both `newName` and
`newTag` in your overlay to match:

```sh
podman build -f Containerfile --build-arg LLMDV_GIT_SHA="$(git rev-parse HEAD)" \
    -t '<registry>/<org>/llmdv':"$(git rev-parse --short HEAD)" .
podman push '<registry>/<org>/llmdv':"$(git rev-parse --short HEAD)"
```

### Infrastructure smoke test

Before a model is deployed, check image startup, non-root execution, writable `/tmp` and
`LLMDV_WORK_DIR`, and S3 authentication and upload. Apply your overlay with the CronJob
suspended (the profile ConfigMap must exist if mounted; the probe never loads it), then, with
Bash and `jq`:

```sh
smoke_job="$(bash deploy/infra-smoke.sh -n '<namespace>' --cronjob llmdv)" &&
kubectl -n '<namespace>' logs -f "job/$smoke_job" --pod-running-timeout=180s &&
kubectl -n '<namespace>' wait --for=condition=complete "job/$smoke_job" --timeout=300s
```

On OpenShift pass `--cli oc`. The Job runs `infra-smoke.py` from the CronJob's pod spec with a
five-minute deadline, and must publish `infrastructure.json` and `MANIFEST.json` under
`<LLMDV_RESULTS_URI>/infra-smoke/<run id>/`. It exits 0, or 2 (invalid destination), 3 (local
problem) or 5 (publication failed). It does not test inference, `llmdv job` or Slack.

## Credentials

The CronJob reads a Secret named `llmdv-secrets` in its own namespace through `envFrom`. The
reference is optional, so the pod starts without it. Nothing creates it for you.

1. Copy [`secrets.env.example`](secrets.env.example) to a private path outside Git and
   `chmod 600` it. Fill only what you use, as `KEY=value` without quotes or `export`. Never put
   credentials in a profile, ConfigMap, image or committed manifest.
2. Create or update the Secret. Repeat after editing to rotate; new pods get the new values,
   running pods keep theirs.
   ```sh
   kubectl --context '<context>' -n '<namespace>' create secret generic llmdv-secrets \
       --from-env-file=/secure/path/llmdv-secrets.env --dry-run=client -o yaml |
       kubectl --context '<context>' -n '<namespace>' apply -f -
   ```
3. Keep nonsecret settings (`LLMDV_RESULTS_URI`, region, `AWS_ENDPOINT_URL`) in the overlay's
   `llmdv-settings`. The S3 identity needs object-write access under the destination, including
   `<prefix>/.llmdv-write-check`, which preflight writes.

For an authenticated inference endpoint, add the key the profile names to the same Secret, such
as `INFERENCE_API_KEY` for `auth: {type: bearer, key_env: INFERENCE_API_KEY}`. Unlike S3 and
Slack credentials, it is required: a missing key fails preflight.

### When credentials are missing

`llmdv job` runs with neither S3 credentials nor a Slack webhook, and logs what it skips:

| Missing | `llmdv job` |
| --- | --- |
| a destination (`LLMDV_RESULTS_URI`, `--remote-output`) | keeps local artifacts |
| credentials for the S3 auth mode | skips the S3 preflight write and uploads, verifies normally, records `publication.status: skipped` and the reason |
| `LLMDV_NOTIFY_WEBHOOK` (or empty, or whitespace) | sends nothing; when set, the summary includes any skipped-publication reason |

A destination or webhook that is configured and rejects delivery is an error: exit `5` if
verification passed.

The `aws` mode uses
[boto3's credential chain](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html), so
missing access-key variables alone do not disable publication; `ibm-iam` checks only its two
variables. Only `llmdv job` is this lenient: `verify --remote-output`, `publish` and `notify`
treat missing credentials as errors.

<details>
<summary><b>IBM Cloud Object Storage with IAM</b></summary>

With IBM COS
[HMAC credentials](https://cloud.ibm.com/docs/cloud-object-storage?topic=cloud-object-storage-uhc-hmac-credentials-main),
use the default `LLMDV_S3_AUTH=aws` with `AWS_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID` and
`AWS_SECRET_ACCESS_KEY`.

A storage Secret holding `api-key` and `service-instance-id` uses IAM through
[`ibm-cos-sdk`](https://cloud.ibm.com/docs/cloud-object-storage?topic=cloud-object-storage-python)
(the `ibm-cos` extra, in the image), which exchanges the key for a token and refreshes it. `llmdv`
registers the key and tokens for redaction. In `llmdv-settings`:

```yaml
literals:
  - LLMDV_RESULTS_URI=s3://example-bucket/llmdv
  - LLMDV_S3_AUTH=ibm-iam
  - IBM_COS_ENDPOINT=https://s3.<region>.cloud-object-storage.appdomain.cloud
```

Supply `IBM_COS_API_KEY` and `IBM_COS_SERVICE_INSTANCE_ID` in `llmdv-secrets`, or reference an
existing Secret from the `llmdv` container's `env` in your overlay:

```yaml
- name: IBM_COS_API_KEY
  valueFrom:
    secretKeyRef: {name: cos-credentials, key: api-key, optional: true}
- name: IBM_COS_SERVICE_INSTANCE_ID
  valueFrom:
    secretKeyRef: {name: cos-credentials, key: service-instance-id, optional: true}
```

`optional: true` lets `llmdv job` skip publication if a key is absent; a rejected key is a
delivery failure. Outside the cluster, install the [`llm-d-validate[ibm-cos]` extra](../docs/running.md#publish-a-run) and export the same settings,
with the two credentials decoded (not base64). `IBM_COS_AUTH_ENDPOINT`, if overridden, is the
full token URL ending in `/identity/token`. No bucket is created. Before switching the CronJob,
prove a real upload from the intended environment with
`llmdv publish <unpublished run> --remote-output s3://example-bucket/llmdv/staging` and check for
`MANIFEST.json`.

</details>

## Environment

| Variable | Source | Meaning |
| --- | --- | --- |
| `LLMDV_RESULTS_URI` | `llmdv-settings` ConfigMap | `s3://bucket/prefix`; unset keeps results in the pod only |
| `LLMDV_S3_AUTH` | `llmdv-settings` | `aws` (default) or `ibm-iam` |
| `AWS_ENDPOINT_URL` (or `AWS_ENDPOINT_URL_S3`, which wins) | `llmdv-settings` | only for an S3-compatible store |
| `AWS_DEFAULT_REGION` | `llmdv-settings` | the region your object store requires |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | `llmdv-secrets` Secret | or any other source in boto3's credential chain |
| `AWS_SESSION_TOKEN` | `llmdv-secrets` | also needed with temporary credentials |
| `IBM_COS_ENDPOINT` | `llmdv-settings` | required S3 service URL in `ibm-iam` mode |
| `IBM_COS_API_KEY`, `IBM_COS_SERVICE_INSTANCE_ID` | a Secret | required in `ibm-iam` mode; decoded API key and instance ID/CRN |
| `IBM_COS_AUTH_ENDPOINT` | `llmdv-settings` | optional full IAM token URL; defaults to `https://iam.cloud.ibm.com/identity/token` |
| `LLMDV_NOTIFY_WEBHOOK` | `llmdv-secrets` | Slack incoming-webhook URL; unset sends nothing. Never logged |
| `LLMDV_FALLBACK_URI` | overlay patch | `file:///results` on an existing PVC; used only when `LLMDV_RESULTS_URI` is unavailable (`--fallback-output`) |
| `LLMDV_RUN_BUDGET` | CronJob | seconds before tests are interrupted (`--budget`, default 3000); keep it below `activeDeadlineSeconds` |
| `LLMDV_STOP_GRACE` | default | seconds verify has to record and publish after it is asked to stop, before `llmdv job` kills it (`--stop-grace`, default 90); keep it below `terminationGracePeriodSeconds` |
| `LLMDV_PROFILE` | default | `/etc/llmdv/profile.yaml`, from the `llmdv-profile` ConfigMap (`--profile`) |
| `LLMDV_WORK_DIR` | image | `/work/runs`, where run directories go (`--work-dir`) |

To use a fallback PVC you already have, uncomment the patch in
[`overlays/example/kustomization.yaml`](overlays/example/kustomization.yaml) and set its
`claimName`. Nothing creates the PVC.

## Running on demand

`trigger.sh` creates a Job from the CronJob's template with only its arguments replaced, prints
the Job's name, and returns:

```sh
deploy/trigger.sh -n '<namespace>' --trigger manual --id "$RUN_ID" -- --compare
deploy/trigger.sh -n '<namespace>' --id "$ROLLOUT_ID" -- --client agent --label deployment="$IMAGE_DIGEST"
deploy/trigger.sh -n '<namespace>' --trigger manual --profile-file /secure/path/profile.yaml -- --full-suite -m contract
```

| Option | Default | Meaning |
| --- | --- | --- |
| `-n` | required | the CronJob's namespace |
| `--trigger` | `rollout` | becomes `--identity trigger=<value>` |
| `--id` | UTC timestamp | becomes `--label <trigger>=<id>` and names the Job |
| `--cronjob` | `llmdv` | the CronJob to copy |
| `--cli` | `kubectl` | or `oc` |
| `--profile-file` | none | a local in-cluster profile (top-level `vantage: in-cluster`) for this run only |

Arguments after `--` replace the CronJob's `args:` entirely, so pass test-set, filter and comparison
options explicitly. The caller waits on the Job itself and needs the `llmdv-trigger` Role: get
CronJobs, create Jobs and ConfigMaps (the last for `--profile-file`, whose ConfigMap goes with
the Job). Label a rollout run with an immutable deployment reference.

On-demand runs are never baselines for nightly runs, because their trigger differs
([docs/compare.md](../docs/compare.md)). A
triggered run can overlap a nightly one; run ids never collide. For on-demand runs only, suspend
the CronJob (the example overlay has the patch).

## What one run does

```
llmdv job [llmdv verify arguments...]
  1. resolve optional S3 credentials; if unavailable, log and keep results local
  2. llmdv verify, as a child process, within $LLMDV_RUN_BUDGET seconds
  3. compare     with --compare
  4. publish     when enabled; a no-op if verify published, otherwise uploads what it left
  5. notify      if LLMDV_NOTIFY_WEBHOOK is nonempty
  6. print outcome.json to the job log, then alerts.json as its last line
  7. exit: the verification code if non-zero (a 5 is superseded by step 4), else 1 on a regression,
     else 2 if --compare had no archive, else 5 if an enabled delivery failed, else 0
```

An empty `args:` runs the profile's `test_sets.default`, or exits 2 if it has none.
Use repeated `--test-set NAME` flags to combine named sets, `--all-test-sets` for all
profile-defined sets, or `--full-suite` for the library. Filters still narrow that scope.

Coverage flags and filters go in the Job's `args:`; flags `llmdv job` does not know, such as `--artifact-sink`,
pass through to verify. `--analyze` builds `dashboard.html` after the comparison and publishes it
with the run. The pod never calls the Kubernetes API, so it needs no token or Role. Verify runs as
a separate process so that `llmdv job` outlives it:

| The run... | What happens |
| --- | --- |
| passes, fails, or hits an invalid profile or failed preflight | verify publishes the bundle; `outcome.json` says which |
| runs out of budget, or the pod is stopped | verify gets SIGTERM, stops testing, publishes and notifies within the grace period; exit `6` |
| does not stop within `$LLMDV_STOP_GRACE` seconds of that SIGTERM | `llmdv job` kills it, then records it as crashed (137), notifies, and uploads what it left, as for an OOM kill. More signals do not extend the grace. If verify had already recorded its verdict before it was killed, for example while a slow upload was running, that verdict is kept and the job exits with it instead of 137 |
| is killed outright (OOM) | `llmdv job` records it as crashed with its code (137) in `outcome.json`, notifies, and uploads what it left if there is somewhere to publish |

Exit codes are `llmdv verify`'s ([docs/cli.md](../docs/cli.md#exit-codes)), as are those of
`llmdv publish` and `llmdv notify`, the same two steps run by hand on a run directory.

### What a published run guarantees

A run lands at `<prefix>/<profile name>/<run id>/` (S3, any S3-compatible store, or
`file:///path`). Preflight checks the destination is writable, so a bad bucket fails before a long
run.

- **The manifest is last.** The bundle is frozen (`llmdv.log` closed) before it is hashed, and
  `MANIFEST.json` goes up last. A run is published if and only if its manifest exists; it means
  "publication complete", not "tests passed". If one file fails, the rest still go and the
  manifest is withheld. Retention is a bucket lifecycle rule.
- **A fallback keeps the layout.** When S3 is unavailable and a fallback is configured, the
  bundle goes there; `outcome.json` and the Slack message name the destination that failed and
  why.
- **`publication.status`** in the local `outcome.json` is `published`, `failed`, `not_requested`
  (no destination) or `skipped` (no credentials). A destination with no status means the upload
  was cut off; `llmdv publish` uploads the run again, manifest last, and records a killed run as
  crashed.
- **Delivery never leaks.** `llmdv notify` retries a failing webhook within bounds and never logs
  its URL. Everything published is redacted at capture, in the logging layer and in every run-file
  writer.

## Offline image checks

Image CI tests both architectures before publishing. The offline smoke test checks `llmdv`
startup, suite collection, both publishing SDKs, dependency consistency, writable storage, and
Claude startup as UID 10001 with a read-only root filesystem and no network. To repeat it with
a locally built Docker image:

```sh
bash .github/scripts/smoke-image.sh '<image>' linux/amd64   # or linux/arm64
```

## Claude Code in the runner

The image includes the native Claude Code binary at `/usr/local/bin/claude` (amd64 and arm64),
version `CLAUDE_CODE_VERSION` in the [Containerfile](../Containerfile), currently **2.1.330**:
checksum-verified, background updates off, working with a read-only root filesystem and a
non-root UID, and with no Claude credentials baked in.

Declare it in the profile mounted at `/etc/llmdv`, on an ingress that also declares `messages`:

```yaml
clients:
  - id: claude-code
    surfaces: [messages]
    binaries:
      - version: "2.1.330"
        executable: /usr/local/bin/claude
```

Start with `--full-suite --client claude-code -k test_claude_code_smoke` so the case is
available even when the profile’s default test set omits real clients. Tool-using sessions execute
model-generated code: run them only in a disposable pod, and size the memory limit for them; the
base's 1 GiB is for the ordinary runner.

To check the executable under the same restrictions, without calling a model:

```sh
podman run --rm --network none --read-only --user 10001:0 \
    --cap-drop ALL --security-opt no-new-privileges \
    --tmpfs /work:rw,mode=1777 --tmpfs /tmp:rw,mode=1777 \
    --entrypoint /usr/local/bin/claude '<image>' --version
```

`--user 10001:0` is deliberate: like OpenShift, it runs as a UID the image does not know, with
group 0, rather than the image's own `USER 1001`.

To move the pin, take the `linux-x64` and `linux-arm64` checksums from
`https://downloads.claude.ai/claude-code-releases/<version>/manifest.json`
([verification guidance](https://code.claude.com/docs/en/setup#binary-integrity-and-code-signing)).
Update `CLAUDE_CODE_VERSION`, both `CLAUDE_CODE_SHA256_*` defaults, the manifest comment, and the
version in profiles and docs together. Rebuild and repeat the check above per architecture.

## Refreshing the image's pins

The base image is pinned by digest, Python runtime dependencies by hash, the setuptools build
backend by exact version in `pyproject.toml`, and Claude Code by version and checksum
([above](#claude-code-in-the-runner)). Update the setuptools pin deliberately and verify both
the wheel and image builds when changing it. To update the base or runtime dependencies, from
the repository root:

```sh
uv pip compile pyproject.toml --extra s3 --extra ibm-cos --universal --generate-hashes \
    --python-version 3.11 --no-header -o requirements.lock    # then restore its header comment
curl -sI -H 'Accept: application/vnd.docker.distribution.manifest.list.v2+json' \
    https://registry.access.redhat.com/v2/ubi9/python-311/manifests/latest | grep -i digest
```

Put the new digest in the Containerfile's `FROM`, rebuild, and run the tests.
`tests/test_requirements_lock.py` fails if `pyproject.toml` gains a dependency the lock lacks, and
checks both publishing extras: dropping `--extra ibm-cos` would silently remove `ibm-cos-sdk` from
the image.

## Limits

- A lost node, an image-pull failure or a Job that never starts leaves nothing to publish. Use
  platform alerts for failed Jobs and missed schedules.
- `/work` is an `emptyDir`: without S3, copy artifacts out before the pod goes, or mount
  persistent storage. A finishing `llmdv job` prints `outcome.json` to the job log; an abrupt
  termination can prevent that, so retain logs and use persistent storage when the evidence
  must survive pod loss.
- The image carries neither `kubectl` nor `oc`, so pod logs are not collected; the run says
  `no pod logs: neither kubectl nor oc is on PATH`. To collect them, add a CLI and a Role
  granting `get`/`list` on pods and `get` on `pods/log`.
- Without a CLI, `fleet.config` rules skip as `requires_instrumentation`. With one, they need
  `get`/`list` on each kind a rule names, on `pods`, and on `endpointslices` or `endpoints` where
  a rule checks selectors or ready endpoints; log-signature cases need pod-log access. Grant
  nothing on Secrets: the loader refuses rules that read them.
