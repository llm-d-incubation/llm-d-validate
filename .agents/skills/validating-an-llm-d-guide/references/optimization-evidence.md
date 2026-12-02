# Gather evidence for an optimization claim

Use this when a guide promises routing, caching, transfer, scaling or decoding behavior that
API success alone cannot establish. Observability supplies telemetry, collection and dashboards;
llmdv sends selected requests, judges declared expectations and preserves evidence. Do not add
telemetry installation, configuration changes or a new observability framework to validation.

## Define the observation before sending traffic

Write the property, the signal that could disprove it, and what remains outside the claim.
Inventory available counters, logs and external trace exports, their versions, labels, scope,
scrape interval and retention. Use existing profile-supported read-only readers where applicable;
an external trace export is not a built-in llmdv trace-query capability.

Read the relevant case before declaring coverage. Existing `metrics.bounds`, `metrics.agree`,
`metrics.spread` and `metrics.header_label` checks have specific semantics; they are not a
universal optimization assertion. In particular, header-correlated counter growth does not
prove cache placement, successful transfer or lower latency. If the needed assertion is absent,
record a test-library gap and use the case-authoring workflow rather than inventing a capability.

## Collect a bounded window

For authorized live investigation, choose a request count and observation deadline with the
owner's available budget. Prefer existing run evidence before generating new traffic.

1. Capture baseline telemetry and timestamps, including replica identity and restarts where
   available. Record the signal's units and whether it is cumulative, a rate or a gauge.
2. Run only the agreed selection. Preserve request/exchange IDs and the complete sequence for
   cache or session behavior. Record overlapping traffic and configuration changes that could
   confound aggregate measurements.
3. Capture after-observations within a bounded scrape-lag allowance. Read-only polling may wait
   for telemetry; it must not repeat inference. Record the actual window and query used.
4. Keep raw observations or access-controlled references beside the run, together with the
   interpretation. Preserve the original results and every explicit rerun separately. Sanitize
   anything shared; raw external logs are not automatically covered by llmdv's redaction.

Stop at the deadline and state the evidence gap. Do not restart pods, enable debug logging,
rescale or disable an optimization to manufacture evidence. An owner may arrange a separate
controlled comparison; validation itself does not mutate the stack.

## Interpret only what the signal establishes

| Observation | Interpretation to check |
|---|---|
| Missing series or logs | Missing instrumentation, wrong scope, expired evidence or no relevant activity; not zero or success |
| Flat counter | No relevant work, disabled feature, intentional mode or wrong query; inspect effective configuration and traffic |
| Counter reset or changed replicas | A naive before/after subtraction is invalid; isolate stable series or use a supported reset-aware method and disclose limits |
| Ratio with no denominator | Undefined, not zero; aggregate compatible numerator/denominator scopes before division rather than averaging per-replica ratios |
| No new cache/transfer log | A cache hit can avoid the observed path; retained logs may also exclude the relevant pod or window |
| Lower acceptance or a latency change | Check workload, adaptive settings and background load before treating the change as a regression |

Do not switch on `absent_is_zero` simply to silence missing telemetry; only supported rules
with an independently justified meaning of absence should use it. Keep the recorded verdict
unchanged even when later investigation explains it.

Correlation needs a matching request or defensible bounded window. Aggregate movement alone
cannot attribute work to this run when other traffic shares the scope. Report separately what
was observed, the supported conclusion, alternative explanations and the next discriminating
measurement. A successful functional check does not establish a performance benefit without a
comparable baseline and a suitable measurement design.
