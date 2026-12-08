# Scenario catalog

`llmdv verify` asks whether each surface answers correctly, one request at a time. The cards here
ask what a single request cannot show: where requests land, who waits under saturation, what a
failure costs, how fast the stack recovers, and whether a build moved latency. Each card states
the question it answers, the load it sends, what it does to the deployment, and the rule that
decides it. The cards are data in [`cards/`](cards/); [`CATALOG.md`](CATALOG.md) lists them all.

A card's `runner` says what answers it: `llmdv` for a question `llmdv verify` already answers,
`scenario` for one that needs load, timed actions or both. `llmdv`'s core stays read-only and
sends no load; a card with tier `traffic` or `disruptive` describes what a scenario run does.

## How a card runs

1. **Discover.** Read the target: its routers, engines and their roles, the objectives, any hub
   and its spokes, the flow-control and saturation settings, and every image digest. Check each
   capability the target declares.
2. **Preflight.** Stop before any change when a guard fails (see [Safety](#safety)). Check that no
   engine has running requests the run did not send.
3. **Warm up.** Send the card's load for 60 s and discard it.
4. **Measure.** Send the card's load for its measured window. Steps act at fixed offsets into the
   window ("at 150 s force-delete one decode engine pod"), so every run of a card acts at the same
   point of the same arrival process.
5. **Decide.** Compute the verdict from the run's files only, so a finished run gives the same
   verdict later.
6. **Restore.** Put back everything the card changed, also when the run stops early, and record
   each change with its time.

| Verdict | Meaning |
| --- | --- |
| PASS | every rule in `passes_when` held |
| FAIL | a rule did not hold; the report names which, with the numbers |
| INVALID | the run cannot answer the question: a rule in `invalid_when` held, other load reached the engines, fewer than 99% of requests have the observation the rule reads, or a step's action does not show in the cluster |
| SKIP | the target lacks a capability the card needs, or its tier is not allowed |

## Reproducible by construction

- **Seeded load.** Every shape in [`loads.yaml`](loads.yaml) draws prompt text from a seed, sends
  answers of a fixed length, and follows a seeded Poisson clock or a closed loop. A rerun with the
  same seed sends the same requests in the same order.
- **No user content.** A run sends only what it generates, and reads metrics, logs and ids.
- **Relative load.** A load given as `2.0x saturation` or `0.7x knee` is sized from the target's
  saturation limit or its measured knee (PF-02), so one card fits a small model and a large one.
- **Comparisons in turn.** Baseline and candidate run as baseline, candidate, candidate,
  baseline, so each side runs twice and drift cancels. A baseline whose own two runs spread wider
  than the limit is INVALID.
- **One load, many questions.** A card that only reads names the card whose run it observes
  (`during`), so cards that ask different questions of the same load share one run. Selecting
  such a card brings its host.
- **One fact, one place.** A limit is written once, in its card's `passes_when`.

## Safety

- A run that sends load or changes anything starts only against namespaces that carry the label
  `llmdv/scenarios=allowed`, and refuses a kube context whose API server is not the target's.
- `disruptive` cards run only when disruption is allowed for the run. Each restores what it
  changed; a card's `restore` line says what that is when it is more than the starting state.

## Layers, tiers and suites

| Layer | Question |
| --- | --- |
| smoke | is the stack up and wired end to end |
| functional | does every API surface answer correctly, one request at a time |
| scenario | does the system behave as designed under a specific traffic pattern |
| fault | what does a failure cost, and does the system recover without help |
| performance | how fast, how much, and has it moved against the baseline |
| soak | does it stay healthy over hours |

A tier says what a card does to the target: `read` sends no request, `traffic` sends requests
and changes nothing, `disruptive` changes the deployment and restores it.

A suite in [`suite.yaml`](suite.yaml) selects layers and tiers, or names cards: `smoke`, `pr`
(no disruption), `nightly` (everything that does not disrupt, with a soak), `production-ready`
(what a deployment, a new model or a new build passes before it serves users) and `release`
(everything). A selection can also name families, layers or cards, and a minutes budget.

## Writing a card

Add it to the family file in [`cards/`](cards/) it belongs to, then run
`python -m llmdv.scenarios.catalog`, which validates the catalog and rewrites `CATALOG.md`.
`tests/test_scenarios_catalog.py` fails when the two differ.

| Field | Content |
| --- | --- |
| `id`, `title` | `<family>-NN`, and a title that says what is checked |
| `layer`, `tier` | from [`suite.yaml`](suite.yaml) |
| `requires` | the capabilities without which the question does not apply |
| `question` | one question, answerable yes or no from the run |
| `why` | optional: the failure it protects against |
| `load` | a shape from [`loads.yaml`](loads.yaml) with overrides, or `null` for a scripted handful of requests |
| `during` | optional: the card whose run this one observes, sending no load of its own; its `minutes` is 0 |
| `steps` | what happens, with fixed offsets into the measured window |
| `passes_when` | rules over numbers the run records, each with its limit |
| `invalid_when` | optional: what makes the run unable to answer |
| `restore` | optional: what the card changes that a restart of the run would not put back |
| `runner`, `minutes` | `scenario` or `llmdv`, and the card's wall time |

A good card asks one question, reads its answer from what the system itself records (client
rows, counters, decision records), declares when its run cannot answer, and leaves the deployment
as it found it.
