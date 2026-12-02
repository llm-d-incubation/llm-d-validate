# Hand a diagnosed failure to its owner

Prepare this after triage, when another maintainer needs to reproduce or fix a cause. Keep the
draft beside the run by default. Posting it requires the user's instruction; deployment findings
do not belong in the llmdv issue tracker.

Find the current component repository and its contribution instructions, `OWNERS` or equivalent.
For llm-d, [SIGS.md](https://github.com/llm-d/llm-d/blob/main/SIGS.md) helps route work to routing,
KV disaggregation, installation, observability and other owners. Follow its current links rather
than guessing a repository or naming individuals from memory. An operator configuration fix
belongs with the deployment owner; a demonstrated test or parser defect belongs with llmdv.
Search the likely tracker for matching symptoms and builds, and explain uncertainty if ownership
is not yet established.

Use the receiving project's template, supplying these details where relevant:

- **Behavior:** affected case IDs, ingress position and variant; expected versus observed result,
  with the API contract, guide promise or configuration that supports the expectation.
- **Environment:** llmdv version, profile/guide revision, affected component builds and relevant
  sanitized configuration. Note mixed replicas and which versions were actually observed.
- **Reproduction:** the smallest request or complete multi-step sequence that still fails,
  prerequisites and credential environment-variable names. Preserve setup, cache state and
  request order when reducing them would remove the failure. Distinguish a verified reproduction
  from a suggested one; do not claim a standalone curl command reproduces an entire session.
- **Evidence:** deciding recorded checks, sanitized exchange/log excerpts and timestamps or
  accessible artifact references. Include useful passing controls and failures/attempts for
  intermittent behavior; a successful rerun does not erase the original failure.
- **Ownership and next step:** likely responsible component, confidence and remaining alternatives;
  proposed correction or smallest experiment that separates them. Label hypotheses as such.
- **Regression protection:** a healthy control plus the failing input/condition the owner's test
  should cover. For llmdv changes, name the case and injected fake defect needed to prove the
  test catches the bug without rejecting valid behavior.

Remove cluster names, namespaces, pod/service names, addresses and secrets from shared text and
attachments. Replace them consistently so topology and request relationships remain intelligible.
A local path alone is not accessible evidence for an upstream maintainer; attach a sanitized
minimal excerpt or use an authorized artifact destination when sharing is requested.

For example, “gateway streaming failed” is not sufficient ownership evidence. A useful handoff
shows the malformed event, the expected stream rule, the relevant builds, and a comparable direct
router control, while stating whether the gateway and router reached the same backend. If that
last condition is unknown, retain gateway-path attribution as a hypothesis rather than filing a
confirmed gateway defect.
