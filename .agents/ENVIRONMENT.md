# What the person you are working for has

The skills assume nothing about the machine they run on. Before a skill's first live step, find
out what this person has; the skill says what to skip without it. Check, then ask only about what
is missing. Never ask for a secret in the conversation: the person loads it into the shell
themselves (in Claude Code, a command prefixed with `!` runs in the session).

## Check

```sh
for t in curl jq python3 gh aws kubectl oc; do command -v $t >/dev/null && echo "have $t" || echo "no $t"; done
if command -v llmdv >/dev/null; then
  llmdv --version
elif test -x .venv/bin/llmdv; then
  .venv/bin/llmdv --version
else
  echo "install llmdv using docs/getting-started.md"
fi
gh auth status >/dev/null 2>&1 && echo "gh logged in"
kubectl config current-context 2>/dev/null || oc whoami --show-context 2>/dev/null
for v in AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_ENDPOINT_URL_S3 AWS_BUCKET; do [ -n "${!v}" ] && echo "$v set"; done
```

A matching release tag is the simplest source of compatible profiles and shared parts. A
separately selected profile revision is also supported: record both versions and validate/plan
with the installed runtime before running. New skills can require a newer checkout than the
release; check runtime help rather than assuming every documented option is available. Activate
the environment before running skill snippets.
Do not replace an installed release with editable source just because `.venv` is absent.

`${!v}` is bash; in zsh use `${(P)v}`. Never `echo` a credential's value: test it with `[ -n "$VAR" ]`.

## What each piece unlocks

| Have | Unlocks | Without it |
|---|---|---|
| An active Python environment with `llm-d-validate` installed from PyPI or editable source | `llmdv` and Python dependencies used by the snippets | follow [installation](../docs/getting-started.md#install); source development uses `./install.sh --dev` |
| `curl`, `jq` | hand checks and probes | install them; `python3 -m json.tool` stands in for pretty-printing only |
| An endpoint URL and any credentials its ingress declares | live runs at that layer | ask the person; authentication depends on the deployment, not whether the ingress is a gateway or router |
| `gh`, logged in | issue and PR search, filing | the person searches or files from the browser; you draft |
| Bucket credentials (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_DEFAULT_REGION`, `AWS_BUCKET`, exported) and the `aws` CLI | published runs, `llmdv compare --from s3://…`, publishing | use a local published archive for comparison; ask someone with access to retrieve a published run |
| `kubectl` or `oc`, logged into the cluster that serves the model | Routes, pod logs, deployment arguments, port-forwards | ask the deployment's owner |

`kubectl` and `oc` are interchangeable for the read-only `get` and `logs` commands the skills use
(`kubectl get route` works on OpenShift). Use whichever the person has, against the context they
name; never switch their context without asking.

## Credentials and endpoints

Where each person keeps gateway URLs, keys and bucket credentials differs (an env file, a shell
profile, a secret manager). Ask where, and have them load it. Then map their names onto the ones a
profile reads (each ingress's `base_url_env` and `auth.key_env`); [testing-a-model-deployment](skills/testing-a-model-deployment/SKILL.md)
shows how to print those.

For example, replace the private path and variable names below with the user's source and the
names required by their profile. Include the key mapping only for an ingress that requires it:

```sh
set -a
source '/private/path/credentials.env'  # exports variables the file sets without export
set +a
export LLMDV_BASE_URL="$GATEWAY_URL"
export LLMDV_API_KEY="$GATEWAY_KEY"
```

## Long runs

Duration depends on the selected cases, model, endpoint latency and timeouts. Use a comparable
previous run when estimating it; keep the machine awake until verification finishes
(`caffeinate -i <command>` on macOS, `systemd-inhibit <command>` on Linux).
Where that is impractical, run it unattended with `llmdv job` or
as a cluster job ([running-and-comparing-live-runs](skills/running-and-comparing-live-runs/SKILL.md)).
