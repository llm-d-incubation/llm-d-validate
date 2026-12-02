---
name: selecting-profile-tests
description: Decide which functional cases a stack or llm-d guide profile should select in test_sets, balancing guide claims, API contracts, deployment capabilities, instrumentation and run cost. Use for coverage choices, not changing assertions to make failures pass.
---

# Selecting profile tests

A profile declares correct behavior. Its **test sets** choose which cases to exercise; suites
organize the library by topic. The profile field is `test_sets`, not `test-suites`.
Use [CLI selection rules](../../../docs/cli.md#test-sets-and-coverage) and
[the field reference](../../../profiles/REFERENCE.md#test_sets) for syntax.

## Start from the deployment's promises

Read the resolved profile with `llmdv profile explain "$P"` and the relevant
[suite catalog entries](../../../docs/test-suites.md). For a guide, read its README and the
actual deployed configuration: explain how each chosen check relates to what that guide enables.
Use [writing-an-infra-profile](../writing-an-infra-profile/SKILL.md) when declarations need work.

Build a short coverage rationale before editing: **promise → case(s) → required declarations or
instruments → what the result cannot prove**. Use these questions to choose cases:

| Deployment concern | Coverage to inspect |
|---|---|
| APIs and model discovery | Contract, discovery, basic generation and streaming for declared surfaces |
| Tools, reasoning, structured output or multimodal inputs | The corresponding behavioral suites, gated by intended support at each ingress |
| Gateway/router forwarding and headers | Relevant header and error-path cases across reachable layers; topology supplies attribution hypotheses |
| Cache routing or prefill/decode behavior | Relevant cache/routing cases and measured sentinels; functional responses alone do not prove placement or cache efficiency |
| Scaling, flow control or operational behavior | Available fleet checks and their log/metrics/load prerequisites; name guide claims the library cannot verify |
| Client compatibility | SDK or real-client cases only for the client contract being promised; honor their runtime and isolation requirements |

A guide default should be a useful kick start toward production: enough to verify its API
contracts and distinctive behavior without making users run unrelated exhaustive checks.
Production users can build as extensive a set as their API obligations require, including the
full library where applicable. Neither a small guide set nor `--full-suite` proves complete API
coverage; missing cases, declarations and instruments remain gaps.

## Choose scope, then filters

- Keep built-in `smoke` for quick discovery and basic generation/streaming. It omits exhaustive
  contract and advanced behavior checks; it cannot be redefined.
- Define `test_sets.default` for ordinary verification. Add named sets for meaningful additional
  obligations, rather than one set per ad-hoc investigation.
- Use stable case-ID patterns. A family wildcard opts into future matching cases too; enumerate
  IDs when cost or scope must be deliberately reviewed. Existing `default: ['*']` is valid and
  need not be replaced merely for style.
- A smaller selection must not erase intended capabilities, exclude known failures to look
  healthy, or substitute for classified applicability skips.
- `--test-set NAME` replaces the default; repeated names form a union. `--all-test-sets` combines
  profile-defined sets. `--full-suite` selects all library cases. These modes are mutually exclusive.
- `--ingress`, `--surface`, `--client`, `-m` and `-k` then narrow that scope. Omitting `--ingress`
  means all declared ingresses; a comma-separated list restricts it. `-m tools` alone cannot add
  tools cases excluded by the selected set. Use `--full-suite -m tools` to inspect the whole suite.

Keep `fleet_policy: dedicated` for the intended full functional checks unless the deployment
owner requires shared policy. Cost and disruptive markers still matter when choosing a routine
set; policy is separate from scope. Don't infer safety from the absence of prior incidents.

## Verify the actual selection

Set `P` to the profile path; replace `SET` with a name you defined:

```sh
llmdv profile validate "$P"
llmdv profile show "$P" --test-sets
llmdv plan --profile "$P" --json
llmdv plan --profile "$P" --test-set "$SET" --json
llmdv plan --profile "$P" --full-suite -q
```

Check selected cases, ingress/surface variants, excluded coverage and each skip class. An
unmatched pattern in a chosen set or filters selecting nothing is an error. Plan every named
set you changed: unused patterns are not matched during an unrelated plan. Plan all combinations
affected by a shared part. Planning is offline and cannot predict every runtime skip.

Regenerate the folder's [selection documentation](../../../docs/maintaining-docs.md#generated-profile-coverage).
Hand back the chosen sets, what each proves, the reason for costly checks being optional, and
remaining gaps. If the user requested a run, use exactly the agreed selection in
[testing-a-model-deployment](../testing-a-model-deployment/SKILL.md).
