# Working in this repo

What an agent or a new contributor needs before changing anything here.

`llmdv` is a functional test library that points at **already-deployed** model serving stacks.
Before any live step, check what the person you are working for has (tools, access, where they
keep credentials) with [.agents/ENVIRONMENT.md](.agents/ENVIRONMENT.md); the skills assume nothing
about the machine. Start with [docs/architecture.md](docs/architecture.md) for the layout,
[docs/cli.md](docs/cli.md) for every command,
[.agents/GROUND-TRUTH.md](.agents/GROUND-TRUTH.md) for behaviours of serving stacks that are
measured rather than assumed, and [.agents/DECISIONS.md](.agents/DECISIONS.md) for why the design
is the way it is. GROUND-TRUTH will save you from writing assertions that are confidently wrong.

## Skills

Each lives at `.agents/skills/<name>/SKILL.md`. Load the one that matches before you start.

| Skill | Use it when |
|---|---|
| [validating-an-llm-d-guide](.agents/skills/validating-an-llm-d-guide/SKILL.md) | helping guide owners map promises to tests, reuse or add checks, build profiles, validate and automate |
| [writing-an-infra-profile](.agents/skills/writing-an-infra-profile/SKILL.md) | writing, updating or reviewing a profile; choosing any declaration; naming a component behind an ingress; several profiles for one stack or an llm-d guide; publishing a profile written against a private stack |
| [tracking-llm-d-guide-drift](.agents/skills/tracking-llm-d-guide-drift/SKILL.md) | checking `profiles/llm-d/` against llm-d upstream: a new Tier 3 guide or lane with no profile, a removed lane, or a changed overlay, router value or guide statement; before moving the commit the profiles are built from |
| [probing-a-fleet-before-asserting](.agents/skills/probing-a-fleet-before-asserting/SKILL.md) | writing or changing an assertion about a live response, or a live case fails |
| [adding-a-test-suite](.agents/skills/adding-a-test-suite/SKILL.md) | creating a functional suite: purpose, discovery, fixtures, ordering and coverage follow-ups |
| [writing-a-test-case](.agents/skills/writing-a-test-case/SKILL.md) | adding or updating functional cases in an existing suite, with healthy and defective fake evidence |
| [selecting-profile-tests](.agents/skills/selecting-profile-tests/SKILL.md) | choosing profile test sets from deployment/guide promises, prerequisites and run cost |
| [extending-llmdv](.agents/skills/extending-llmdv/SKILL.md) | adding a surface, client, assertion or capability, or supporting another gateway, router or engine product |
| [testing-a-model-deployment](.agents/skills/testing-a-model-deployment/SKILL.md) | testing a model you were handed endpoints for (a LiteLLM gateway, a router or EPP route, or both): picking and pointing a profile, first checks, the run, the comparison |
| [running-and-comparing-live-runs](.agents/skills/running-and-comparing-live-runs/SKILL.md) | operating live runs and existing CI, retaining evidence, publishing, notifying and retrieving runs |
| [comparing-runs](.agents/skills/comparing-runs/SKILL.md) | comparing existing runs: archive, baseline, identity, regressions, flaky history and coverage changes |
| [reporting-a-run](.agents/skills/reporting-a-run/SKILL.md) | sharing a run directory; building the annotated HTML dashboard and its notes |
| [triaging-a-run](.agents/skills/triaging-a-run/SKILL.md) | analyzing results, reproducing failures and flakes, distinguishing test/profile/access problems from deployment or upstream bugs, and proposing evidence-backed fixes |

`.agents/` is the shared place for agent instructions and skills. `.claude/` is gitignored:
keep personal Claude Code settings there. To have Claude Code load these skills automatically,
link them in your own checkout: `ln -s ../.agents/skills .claude/skills` (from the repo root,
after `mkdir -p .claude`).

## Hard rules

**Never mutate a cluster.** `llmdv` tests deployed infrastructure; it does not deploy. Cluster
access goes through `kube.py`, whose verb allowlist leaves no path to `apply`, `delete`,
`scale` or `exec`. If you need a new verb, justify it against that guarantee first.

**Never commit cluster-identifiable detail.** No namespaces, cluster names, kubeconfig
contexts, API server hostnames, pod or service names, or tenant keys — not in code, comments,
profiles, docs, issues, PR bodies or commit messages. The committed `profiles/examples/*.yaml`
carry placeholders; real values live in `profiles/<system>/*.local.yaml`, which is gitignored.

**The core validates any model-serving stack.** Validating llm-d's guides efficiently is the
main goal, and a custom llm-d deployment or a stack with no llm-d at all must work just as well:
any OpenAI- or Anthropic-compatible gateways, routers and engines in any acyclic arrangement in
which each layer fronts only layers at its own position or deeper, described by its own profile. An ingress's `kind` is its position (`gateway`, `router`,
`engine`), never a product; `fronts` declares which ingresses it forwards to when `kind` alone
cannot say.
Nothing in `src/` depends on an llm-d guide, a guide's name, `guide.yaml` or llm-d's
`llm-d.ai/*` pod labels. Guide support is data (the guide profiles) and optional conveniences
layered on top; a profile without them behaves exactly as before. Pods are found through
selectors the profile declares, never by assuming a label. `tests/test_stack_agnostic_core.py`
enforces this.

## Conventions that are enforced

**No `print`.** Ruff rule `T20`. Everything goes through the logger tree: diagnostics to
stderr under `--log-level`, primary output to stdout through a logger the level never
suppresses. See `log/setup.py`.

**argparse, not Typer.** Click writes help and errors straight to stdout, which fights the
single-logger contract, and `parse_known_args` is what forwards unknown arguments to pytest.
`argparse.REMAINDER` is specifically avoided — it swallows later flags.

**Six skip classes, never collapsed** (`SkipClass` in `profile/schema.py`). `undeclared` is a
fleet gap, `not_implemented` a tool gap, `requires_instrumentation` and `requires_load` name a
missing instrument, `excluded_by_policy` is a choice not to run on a shared fleet, and
`throttled` is our own quota. A matrix that merges them reads as coverage when it is not.

**Exit codes separate blame** (`EXITS` in `cli/exit_codes.py`). `0` ok, `1` test failures (the
fleet), `2` usage or invalid profile, `3` the operator's environment (preflight unsatisfied, a
local port that refuses connections mid-run with no fleet failure, or a results store that cannot
be used), `4` a `llmdv` defect, `5` verification passed but results or the notification were not
delivered, `6` interrupted. Never
widen `1` to cover an environment problem, and never let `5` mask a verification failure: the
verification code takes precedence.

**Test requests are never retried; deliveries are, within bounds.** A retried inference
request hides the failure under test. A retried upload or notification preserves evidence.

**A verdict carries its evidence.** Assertions record what they observed through
`journal.record`, before deciding, so a failure shows the value that caused it. A pass with no
recorded checks is indistinguishable from a test that checked nothing.

**Redaction is a logging filter**, not just an evidence-writer concern. httpx logs request
headers at DEBUG and the run directory is published.

## Before you say it works

```sh
source .venv/bin/activate                     # ./install.sh --dev creates it
python -m pytest tests/ -q -n auto            # no cluster needed; -n needs ./install.sh --dev
ruff check src/ tests/
ruff format --check src/ tests/               # the pre-commit hook gates on this too
```

The repo pins `ruff` exactly, in `pyproject.toml` and in `.pre-commit-config.yaml`, which must
stay in sync. `ruff check` alone is not the whole gate: formatting is enforced by a
`ruff-format` pre-commit hook, so a change that lints clean can still be rejected on commit.
`./install.sh --dev` installs both tools, and `pytest-xdist` for `-n auto`. Use `-n` only for
offline tests. `llmdv verify` and `llmdv job` own their live scheduler: serial by default,
with `--concurrency N` for reviewed independent cases. Exclusive cases run alone across all
ingresses in the run.

A live run needs a profile and a URL for each ingress it names. A profile that declares local
setup prints it with `--setup`:

```sh
llmdv profile show '<profile>' --setup           # any setup the profile declares, pods resolved live
llmdv verify --profile '<profile>'
```

If you add a test case, add the corresponding defect to `tests/fakes.py` and prove the case
fails against it. A case that has never failed has not been tested.

## Repo workflow notes

These have each cost time at least once:

- GitHub renders a single newline in an **issue or PR body** as a line break. Do not hard-wrap
  prose there. Files like `README.md` do reflow, so wrapping is fine in those.
- A closing keyword binds only to the first reference in a comma-separated list. `Closes #1,
  #2` closes one issue.
- Closing keywords in a commit only fire when the commit reaches the default branch. On a
  feature branch, close the issue explicitly with a pointer to the commit.
- If you replay history, generate file lists with `git show --name-only --no-renames`. Rename
  detection collapses a rename to the new path and silently drops the deletion.
- Every PR starts from an issue in this repo and links it (`Closes #N` or `Part of #N`); keep
  each PR small. Sign your commits and run the pre-commit hooks before pushing. See
  [CONTRIBUTING.md](CONTRIBUTING.md).
- Prefer independent branches off `main` to stacked PRs. If you do stack, a squash merge of the
  parent rewrites its commits, so rebase each child onto main past the old parent:
  `git rebase --onto origin/main <old parent tip>`.
