---
name: triaging-a-run
description: Analyze llmdv results, root-cause and reproduce failures, investigate flakes, and distinguish test or profile problems from access, deployment and upstream component defects. Use for diagnosis and proposed solutions; reporting-a-run builds the annotated dashboard.
---

# Triaging a run

Turn recorded failures into a small set of evidenced causes and next actions. Separate what the
run proves from what still needs an experiment. Keep deployment findings with the run evidence;
this repository tracks `llmdv` defects, not the user's fleet failures. Do not post to any tracker
or change a deployment unless explicitly requested.

## Read the evidence before rerunning

Set `RUN` to the actual run directory. A published run can be retrieved through
[running-and-comparing-live-runs](../running-and-comparing-live-runs/SKILL.md). Read
[ENVIRONMENT.md](../../ENVIRONMENT.md) before any external access. Analysis itself is offline:

```sh
llmdv analyze "$RUN"
```

Start with `outcome.json` for verification, delivery and completeness, then the dashboard's
failure groups. Consult [output files](../../../docs/cli.md#output) for the artifact contract.

| Evidence | Question it answers |
|---|---|
| `results.jsonl` | Which case, ingress and variant failed; which check first disagreed and what it observed? |
| `exchanges.jsonl`, bundle `exchanges.json` | What was actually sent and received, including earlier requests in a multi-step case? |
| Bundle checks, assertion and transcript | Was this an assertion failure, malformed stream, timeout or parsing exception? |
| `profile.used.yaml`, `env.json` | What contract and tool version produced the verdict? Consult matching source for provenance comments missing from the archive |
| `outcome.json` stack/topology and available `logs/` | What builds and paths were observed, and what server evidence corroborates them? |
| Prior runs/comparison | Is this new, persistent, recovered or inconsistent across comparable runs? |

Don't silently discard malformed records or count interrupted/unrecorded cases as passing.
Match exchanges to results within a run by `nodeid`; their `seq` is per case. For cross-run
matching, use [comparing-runs](../comparing-runs/SKILL.md), not raw `nodeid` joins.

Group by first failing check **and observed symptom**, then inspect representative bundles.
One status check can hide several causes; one broken stream can fail many checks. Keep pass,
skip and non-streaming controls when they make a meaningful comparison. No control means the
cause is less isolated, not that another layer passed.

## Decide what kind of problem it is

Read the case and helpers at the run's recorded `llmdv` version, the profile's intended contract,
and relevant [ground truth](../../GROUND-TRUTH.md). Observations from one deployment are clues,
not universal API requirements.

| Candidate | Evidence needed | Next action |
|---|---|---|
| Test/parser defect | Valid behavior rejected, or unguarded parsing raises instead of recording a useful verdict | Fix the case/helper with a healthy control and a regression fixture; use [writing-a-test-case](../writing-a-test-case/SKILL.md) |
| Profile mismatch | The declared model, surface or capability differs from the intended deployed configuration | Confirm intent with the owner; correct the profile through [writing-an-infra-profile](../writing-an-infra-profile/SKILL.md), preserving the original run |
| Operator environment | Credential, tunnel, DNS, proxy, tool or storage failure supported by connection/delivery evidence | Correct access or setup and repeat only the affected scope; don't label it a serving-stack defect |
| Deployment problem | Wrong model/template/parser/flag, missing route, inconsistent replicas or unavailable dependencies demonstrated in effective configuration/logs | Give the deployment owner the relevant configuration change and validation needed |
| Upstream component bug | A supported valid request fails in the responsible component/build under the intended configuration, isolated by logs or a controlled comparison | Prepare a minimal sanitized reproduction and identify the owning upstream project |
| Insufficient evidence | Several explanations fit, or necessary layers/logs/source are unavailable | State uncertainty and the smallest next observation that separates the candidates |

More than one can apply: malformed server output and a parser crash can require fixes on both
sides. Exit `1` records a failed expectation; it does not by itself prove an upstream bug.
Exit `4` points to a tool problem, but still inspect the underlying exchange. A notification or
upload failure does not undo the verification verdict.

## Locate the responsible layer

Use the recorded `kind`/`fronts` topology and comparable requests at reachable ingresses.
A gateway failure with a direct-router pass points to the gateway path; it is not proof that the
gateway caused it unless the backend/configuration and request semantics are comparable.
Error envelopes may be forwarded or rewritten. Fingerprints identify observed builds, not the
hop that generated an error; multiple builds can mean mixed replicas as well as a rollout.

Inspect recorded request IDs before searching logs; layers may replace them. Use run/case
correlation and the time window where available. Read effective deployment arguments and source
matching the image build, not just upstream `main`. Keep hostnames, selectors and credentials
out of shared reports. Read-only cluster access is optional; say what cannot be established
without it. Never restart a pod to test a theory.

When diagnosing an optimization claim, use
[optimization evidence](../validating-an-llm-d-guide/references/optimization-evidence.md) for
telemetry windows, counter resets and attribution limits.

## Reproduce and investigate flakes

Start with the bundle's `repro.sh` or dashboard replay for one exchange; `reproduce.sh` recreates
the whole selection using archived profile data. A multi-step/cache/session failure may require
the complete case and its setup. Restore declared URL and credential variables without echoing
them, and run only within the authorized scope.

For a focused library rerun, set `P` to the appropriate archived/local profile and `CASE` to the
pytest keyword expression. Add ingress and surface filters when needed:

```sh
llmdv plan --profile "$P" --full-suite -k "$CASE"
llmdv verify --profile "$P" --full-suite -k "$CASE" --evidence all --local-output ./reruns
```

`-k` is not an exact case-ID selector; inspect the plan before sending requests. Keep reruns in
fresh directories and preserve the original evidence. Do not broaden a failed subset silently.

To investigate intermittent behavior, use comparable historical runs first. If more evidence is
needed and live reruns are authorized, agree a small attempt/time budget, hold request and
configuration constant, and retain every verdict. Report failures over attempts and the relevant
builds, timing, throttling and load. Stop at the budget or when evidence isolates the cause.
Never retry an inference inside a case or repeat until green. A single successful rerun does not
prove a fix; a 503 or timeout alone does not establish a flake. Time-clustered failures can also
be deterministic cases grouped by suite order. Separate stochastic model behavior, actual
intermittent serving faults and timing assumptions in the test.

## Propose a solution and hand back

For each cause, record the affected cases, expected/observed behavior, evidence paths, confidence,
smallest reproduction, owner, proposed correction and how to verify it. Search relevant issue
trackers read-only when access is available; check exact symptoms and affected builds before
calling an issue a match. A deployment problem usually belongs with its operator; an upstream
bug needs the component's tracker, not a fleet finding in this repository.

For a maintainer-ready reproduction and ownership decision, use
[maintainer handoff](references/maintainer-handoff.md).

Changing an assertion requires evidence that the expectation was wrong, plus a regression that
still catches malformed behavior. Changing a profile requires confirmed intent, not fitting it
to today's failure. Label known failures only with a tracking decision; they remain failures.
Keep proposed fixes distinct from fixes actually applied and validated.

Write the diagnosis beside the run, for example `$RUN/triage.md`. Use
[reporting-a-run](../reporting-a-run/SKILL.md) to embed notes in a dashboard when requested.
Lead with the causes and decisions, not a chronology of probes; leave unresolved questions
explicit and give the next discriminating check.
