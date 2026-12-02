---
name: adding-a-test-suite
description: Add a new functional test suite to llmdv, including discovery, fixtures, ordering, fake-fleet verification and coverage documentation. For cases in an existing suite, use writing-a-test-case.
---

# Adding a test suite

Start with the behavior the suite proves, the deployment or client promise behind it, and a
concrete defect it should catch. Check the [suite catalog](../../../docs/test-suites.md) first:
a new variant or capability of an existing topic usually belongs in that suite.

## Create the suite

Follow [Add a new suite](../../../docs/writing-tests.md#add-a-new-suite). The implementation is
in [`plugin.py`](../../../src/llmdv/plugin.py): `suite_markers`, `PREFIX_EXCEPTIONS` and
`PHASE_ORDER` are the relevant entry points.

- Create `src/llmdv/suites/<name>/__init__.py` and a `test_*.py`. A helper-only directory is not
  a suite. The directory supplies its marker automatically; no central registry is needed.
- Use stable `<name>.<behavior>` case IDs. Do not introduce a prefix exception just to fit a
  naming preference: IDs drive selection, evidence and comparison.
- Put suite-only fixtures in its `conftest.py`. Move genuinely shared fixtures to
  `suites/conftest.py`; do not put inference traffic into session setup as a shortcut.
- Preserve contract/discovery before behavioral checks and logs last. Add explicit ordering
  only for a demonstrated dependency; don't depend on incidental filename order.
- Implement each case with [writing-a-test-case](../writing-a-test-case/SKILL.md): native surface
  builders, declaration gates, classified skips and recorded deciding checks. New surfaces or
  capabilities also need [extending-llmdv](../extending-llmdv/SKILL.md).

The core must work for any supported serving stack. A guide name, pod label or product name is
not a test gate; use profile declarations and the provided ingress/surface fixtures.

## Prove discovery and behavior

Set `P` to a representative profile and `SUITE` to the new directory name:

```sh
llmdv plan --profile "$P" --full-suite -m "$SUITE" --json
```

Confirm the intended case IDs and ingress/surface variants are present, and missing declarations
produce the expected skip classes. A successful command with no executed checks is not proof
of coverage. Use the [fake-fleet procedure](../../../docs/writing-tests.md#prove-it-can-fail)
to demonstrate healthy passes and failures for the defects the suite promises to detect.
When changing a shared helper, exercise existing consumers too.

## Connect it to users

Add the suite's purpose, prerequisites and limits to [test-suites.md](../../../docs/test-suites.md).
Use [selecting-profile-tests](../selecting-profile-tests/SKILL.md) to include it in the guide or
stack test sets whose promises it validates; don't enable it everywhere merely because it exists.
Regenerate [profile coverage](../../../docs/maintaining-docs.md#generated-profile-coverage) and
`docs/images/llmdv-coverage.svg` with `python docs/images/make_coverage_svg.py`.

Run the [contributor checks](../../../CONTRIBUTING.md#development-and-testing). Hand back what
the suite proves, why it is a separate topic, its gates, the healthy/defect evidence, and which
profiles select it. Live validation needs authorized endpoints; never describe fake coverage as
a measured deployment result.
