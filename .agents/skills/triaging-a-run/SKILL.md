---
name: triaging-a-run
description: Use when asked what broke in an `llmdv` run, why cases failed, whether failures are transient or already tracked by an issue, which layer (LiteLLM, the llm-d router or EPP, vLLM, the model, the deployment) is responsible, or how to reproduce a failure; when deep-diving a run directory, its failure bundles, logs or dashboard.
---

# Triaging a run

Turn a run directory into a short list of causes, each with the issue that tracks it (or none), whether it is real or transient, the layer responsible and how sure that is, and a command that reproduces it. Building the HTML dashboard and its notes is reporting-a-run. Keep fleet findings with the run evidence; this repository tracks defects in `llmdv`, not deployment failures.

Investigate read-only against the fleet: rerunning cases and sending single requests is fine; changing a deployment to test a theory needs the user's explicit approval. Writing your notes into the run directory is fine.

The run directory alone answers most of this. The rest depends on what the person has ([`.agents/ENVIRONMENT.md`](../../ENVIRONMENT.md)): `gh` for issue and PR search, cluster access (`kubectl` or `oc`) for pod state and logs, bucket access for other runs. Check first; without one, do that step from what is left and say what you could not check.

## What a run directory holds

| File | Use it for |
|---|---|
| `outcome.json` | `verification.counts` and `class` (exit `1` = fleet), `stack` (every build and version header seen, with counts: multiple fingerprints may reflect a rollout or heterogeneous replicas), `started`/`finished` |
| `results.jsonl` | one record per case: `nodeid`, `case_id`, `outcome`, `checks` (each with `name`, `observed`, `expected`, `ok`), `reason`, `ingress`, `surface`, `ts`, `served_by`, `known_failure`, `skip_class` |
| `exchanges.jsonl` | every request and response: `nodeid`, `url`, `status`, `request_body`, `request_headers`, `response_headers`, `response_body`, `transport_error`, `elapsed_s`, and `seq` (numbered within a case, not across the run: order the run by the case's `ts` in `results.jsonl`) |
| `failures/<ingress>/<case>__<variant>/` | `verdict.txt` (the failed check's observed and expected), `request.json`, `response.json`, `exchanges.json`, `checks.json`, `assertion.txt`, `meta.json`, `repro.sh` |
| `reproduce.sh` | reruns the whole run as it was invoked |
| `summary.md` | the case-by-ingress table; with several ingresses, an attribution reading |
| `profile.used.yaml` | the declarations the verdicts were made against, with source comments where preserved; consult the matching source profile for missing provenance notes |
| `llmdv.log`, `env.json` | the full transcript; `llmdv` and SDK versions and the resolved setup |
| `logs/` (`--pod-logs`) | pod logs, when the profile declares a log source |
| `dashboard.html` (`--analyze`) | every case with its checks, exchanges and a replay curl (reporting-a-run) |

The recording client supplies `x-request-id`, `x-llmdv-run-id` and `x-llmdv-case-id` by default; cases can override them. Inspect the recorded headers before searching server logs. A downstream layer may replace a request ID, so use the time window and other correlation fields too.

The real hostname is in `repro.sh`, `verdict.txt`, `meta.json`, `reason` and `request_headers`: keep all of them out of anything shared.

## 1. Group the failures

Set `RUN` to the actual run directory printed by `verify`. Start with `llmdv analyze "$RUN"` for validated reading of the evidence. The snippets below inspect complete JSONL records and deliberately report parsing errors rather than silently dropping damaged records.

One cause usually fails many cases. Group by the first failing check **and** what it observed (a status, an error body's first words), largest first, so unrelated 400s and 500s under one check name stay apart:

```sh
python3 - "$RUN" <<'EOF'
import json, sys, collections
groups = collections.defaultdict(list)
for line in open(sys.argv[1] + "/results.jsonl"):
    r = json.loads(line)
    if r["outcome"] not in ("fail", "error"):
        continue
    bad = [c for c in r.get("checks", []) if c.get("ok") is False]
    check = bad[0]["name"] if bad else "reason"
    reason = (r.get("reason") or "").splitlines()
    observed = bad[0].get("observed") if bad else next(iter(reason), "no recorded failing check")
    seen = str(observed)[:50]
    groups[(check, seen)].append(r)
for (check, seen), rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
    known = sorted({(r.get("known_failure") or {}).get("issue") for r in rs} - {None})
    print(f"{len(rs):4} {check:28} {seen!r:52} known={known or '-'}")
    print("      " + ", ".join(sorted({r["case_id"] for r in rs})))
EOF
```

Then join groups that share one cause. A defect usually shows under several checks: a 500 on every forced tool call fails `http_status` for plain requests and `stream_transport_error`, `messages_stream_error` and `choice_object` for streamed ones. Split the failing requests by **what they asked for** to find the shared factor:

```sh
python3 - "$RUN" <<'EOF'
import json, sys, collections
from urllib.parse import urlsplit
split = collections.Counter()
for line in open(sys.argv[1] + "/exchanges.jsonl"):
    e = json.loads(line); b = e.get("request_body") if isinstance(e.get("request_body"), dict) else {}
    tc = b.get("tool_choice")
    if isinstance(tc, dict):
        tc = json.dumps(tc, sort_keys=True)
    elif tc is not None and not isinstance(tc, str):
        tc = "invalid: " + json.dumps(tc)
    key = (urlsplit(e["url"]).path, bool(b.get("stream")), bool(b.get("tools")), tc,
           bool(b.get("response_format") or b.get("structured_outputs")), e["status"])
    split[key] += 1
for (path, stream, tools, tc, fmt, status), n in sorted(split.items(), key=lambda kv: str(kv[0])):
    print(f"{n:4} {path:24} stream={stream!s:5} tools={tools!s:5} tool_choice={tc!s:10} format={fmt!s:5} -> {status}")
EOF
```

A status that follows one field exactly (every forced choice 500, every `auto` 200) names the trigger. Add fields to the key until it does. A stream opens with 200 before it fails, so for streamed requests read `transport_error` and the stream checks, not the status.

## 2. For each cause, answer five questions

### Is it already tracked?

- `known_failure` on the records: `status: known` names the issue and the build the fix ships in; `fix_expected` means the fix should have landed and did not, which is a comment on that issue. Null means the profile declares no matching entry, not that nothing tracks it.
- The comment beside the profile line the case judges: a `TRIAGED <date>` note records a team decision (intended, false positive).
- Open issues in the trackers of the layers involved (for example llm-d/llm-d, or the gateway's or engine's own repository) and in llm-d-incubation/llm-d-validate, searching the check name, the case id and the symptom:
  ```sh
  for r in "<owner>/<repo>" llm-d-incubation/llm-d-validate; do
    gh issue list -R "$r" --state all --search "<keywords>" -L 20 --json number,title,state -q '.[] | "\(.number) \(.state) \(.title)"'
  done
  gh search prs --owner "<owner>" "<error signature or symptom>" --json repository,number,title,state
  ```
  Without `gh`, give the person these searches to run in the browser. Search pull requests too: a fix often arrives as a deployment PR that quotes the error. Search for the error's own words (an exception name, a log line) as well as the case. Read the candidates' bodies; a title match is not a match.
- The same case on other models' profiles: look for published runs when a results bucket is configured (running-and-comparing-live-runs, "Pull a run back"), or the user’s local run directories (match on `profile` in `results.jsonl`). A shared failure suggests a common component or configuration; it still affects each deployment.

### Is it transient?

Suspect a moment in the fleet when failures:
- cluster in time **and** are interleaved with passing requests of the same shape that failed nothing: a burst of 5xx, `ReadTimeout` or `peer closed connection` inside a few minutes can suggest a restart, rollout or overload; confirm with logs. Cases run in a fixed order, suite by suite, so a deterministic defect in one suite also looks like a burst; if every request of that shape fails across the whole window, the run alone cannot establish transience;
- carry an HTML error body (which may come from a proxy or backend) or a 503 "not ready";
- coincide with two `system_fingerprint` values in `outcome.json` `stack`, or a pod restart (`kubectl get pod … -o jsonpath='{.status.containerStatuses[0].restartCount}'`). Compare the build part of the fingerprint (`vllm-<version>+g<sha>`); the suffix after the parallelism (`-tp<n>-<hash>`) differs between deployments of one build, so it alone does not mean a different engine;
- flip between runs: check the same cases in the previous runs (running-and-comparing-live-runs).

Then rerun the two or three smallest cases now: `llmdv verify --profile <profile> --evidence all -k "<test functions>"`. `-k` is a substring expression, not an exact case selector. Preview it with `llmdv plan` using the same selection flags and confirm the intended variants before running. Add `--full-suite` when the case is outside the profile's `test_sets.default` (every llm-d guide profile declares one, and a run made with `--full-suite` records `coverage.mode: full-suite` in `outcome.json`); otherwise `-k` finds nothing to run. Model-dependent cases (tool arguments, effort ordering, repeats at temperature 0) can flip without any change; one run cannot establish their stability or prove a fix.

### How did it fail?

- `verdict.txt`: the observed value against the expected one.
- `request.json` and `response.json`: the exact exchange; `exchanges.json` when the case sent several requests.
- A control: a sibling that passes the same check (the non-streamed variant, another surface). If no comparable control is recorded, say that the evidence cannot isolate the difference.
- The split from step 1, which shows where the defect is and is not.
- The server's own logs (read-only, with access to the cluster serving it; `oc` works the same), found by the request id in `request_headers` or by time:
  ```sh
  kubectl -n "<namespace>" logs "deploy/<epp>" --since=3h | grep -F "<x-request-id>"
  kubectl -n "<namespace>" logs "deploy/<vllm>" --since=3h | grep -E ' (ERROR|CRITICAL) |Traceback' | sort | uniq -c | sort -rn | head
  ```
  A traceback names the code path; the exact source is in the image's build (vLLM's commit is in `system_fingerprint`, e.g. `+g<sha>`), read that commit, not upstream `main`.
  Without cluster access, or when the logs are gone (the pod was replaced), look for them quoted in issues and PRs, ask the deployment owner, and rerun the failing cases with `--pod-logs all` if the profile declares a log source.

### Which layer is responsible?

Name a layer only as far as the evidence goes (writing-an-infra-profile Rule 2), and give a confidence:

| Evidence | Points at |
|---|---|
| fails at the `gateway` ingress, passes at the `router` ingress of the same run (`summary.md`); with a single ingress, the same case against the next layer's endpoint | the gateway path; confirm both requests reached comparable backends |
| a recognizable gateway, router or engine error envelope | a clue to where the error was formatted; logs and forwarding evidence are needed to identify its origin |
| the same case fails on other models through the same layer | a shared component or configuration; compare requests and logs before assigning blame |
| fails on one deployment, passes on another with the same image and arguments | state, routing or unrecorded configuration differences to investigate |
| fails only with this model's template, parser or tool format | the model package (template, parser plugin) |
| differs only by a deployment flag between two deployments | the deployment |

A run directory does not record the deployment's arguments: read them from the deployment's manifests or, with cluster access, `oc -n <namespace> get deploy <name> -o jsonpath='{.spec.template.spec.containers[0].args}'`.

Prove it with an A/B where you can: the same request against two endpoints that differ in one thing (gateway vs router, prod vs staging, one flag), recorded with the observed status and body. Two candidate causes need two experiments, not one argument.

### How is it reproduced?

- The bundle's `repro.sh` replays the exact request. It embeds the real hostname and no credential: it rebuilds the auth header from the variable the profile's `auth.key_env` names and refuses to run until you export it. Replace the host with `$BASE` before sharing it anywhere.
- Trim it to the smallest request that still fails, run it, and keep the real output; a filter (`jq`, a status) that shows the defect makes it readable.
- The library repro is `llmdv verify --profile <profile path> --evidence all -k "<test function>"`: the committed profile if there is one, else the run's own `profile.used.yaml` (with its URL variables exported), plus `--full-suite` when the case is outside the profile's `test_sets.default`. `reproduce.sh` reruns the whole run.
- The dashboard has a replay curl per exchange too.

## 3. Hand back a triage

Write `$RUN/triage.md`, one row per cause (not per check), largest first:

| Cause | Cases | Tracked | Transient? | Layer (confidence) | Evidence | Repro | Next |
|---|---|---|---|---|---|---|---|

**Evidence** is the observation that decided the row (the split, the log line, the A/B); **Next** is the action and who owns it (rerun after a fix, file, comment on an issue, ask the owner).

Lead with what changed against a baseline run of the same profile (running-and-comparing-live-runs for published runs; for local runs, use `llmdv.compare.diff.key` to match the two `results.jsonl` files on `(ingress or "-", case_id or nodeid or "?", variant or surface or "")`; never join on `nodeid` alone, whose file prefix can differ across older runs): new causes, fixed ones, and cases a new cause now hides (a case that fails earlier for the new reason says nothing about its old one). Then what is real and whose, and what is noise. Hand the per-group notes to reporting-a-run for the dashboard. Keep hostnames out of anything shared.

## Red flags

| Thought | Reality |
|---|---|
| "221 failures, so 221 problems" | Group them. One defect commonly fails dozens of cases. |
| "It was the only configuration difference, so it is the cause" | Same image and arguments can still differ by state. Test it before naming it. |
| "It passed this time, so it is fixed" | Model-dependent cases flip run to run. Look at several runs. |
| "The title matches an open issue" | Read the body; the same symptom can have another cause. |
| "Restarting the pod would tell us" | It would also destroy the evidence, and it changes the deployment: ask first. |
| "The upstream source shows the bug" | Read the commit the image was built from; `main` may already differ. |
