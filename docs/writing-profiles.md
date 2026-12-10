# Writing a profile

A profile tells `llmdv` what your stack is and how a correct one behaves: the model it serves, each
layer you can reach (an *ingress*), the APIs each layer exposes, and what each should answer.
`llmdv` reads it, decides which cases apply, and checks the stack against it. This page walks
through writing one; every field is in [REFERENCE.md](../profiles/REFERENCE.md).

## The steps

1. **Research the model before probing it**: its card, chat template and configs say what it is
   meant to do, and its open upstream issues say what will fail
   ([research the model](#research-the-model-before-declaring)).
2. **Copy the minimal starter or closest example** to a gitignored `profiles/<system>/<model>.local.yaml`
   ([start from the closest example](#start-from-the-closest-example)). Then list what you copied:
   another deployment's declaration is that deployment's measurement, not yours.
3. **Name the model**: `model.public_id` is the id the ingress advertises on `GET /v1/models`, and
   `model.max_model_len` its context window ([the minimum](#the-minimum)).
4. **Describe each layer you can reach** as an ingress: its `kind` is where it sits (`gateway`,
   `router` or `engine`), and `base_url_env` names the variable that holds its URL.
5. **Name the credential by variable** with `auth: {type: bearer, key_env: <VAR>}`, or
   `auth: {type: none}` for a layer that authenticates nothing. The key never enters the file.
6. **Declare what the stack serves**: each ingress's `surfaces`, its `error_status`, and the
   `capabilities` it supports, as a correct stack behaves
   ([declare intended behaviour](#declare-intended-behaviour)).
7. **Check it offline** with `llmdv profile validate`, inspect overrides with
   `llmdv profile explain`, and preview what runs with `llmdv plan`. Then `llmdv preflight`
   confirms the key, model and context window answer, without running a case.
8. **Run the declarations first** with `llmdv verify --full-suite -m contract`, then the full
   suite, and triage it before calling the profile done
   ([validate, plan, verify](#validate-plan-verify)).

## Start from the closest example

[Choose a profile](../profiles/README.md#your-own-stack) lists the examples by deployment shape,
including [measured profiles](../profiles/examples/custom-llm-d/README.md). Copy the minimal starter
for a first profile, or reuse a matching profile through `extends`:

```sh
cp profiles/examples/example-minimal.yaml profiles/my-stack.local.yaml
```

Replace the placeholders and inspect the intended APIs. Local `*.local.yaml` files are
ignored by Git. A committed profile names URLs and credentials by variable and contains no
cluster-identifying values. For the first live run, follow
[Getting started](getting-started.md#run-your-own-stack).

## Reuse a profile with `extends`

To change a few declarations of a profile without copying it, write a file that names it and holds
only the changes. This keeps real cluster values out of a committed profile: the committed file
names URLs and keys by variable, and a gitignored file beside it adds the namespace and
port-forwards.

```yaml
# profiles/<system>/<model>.local.yaml
extends: <model>.yaml           # relative to this file
vantage: external              # this example reaches the engine through a local port-forward
environment:
  namespace: my-namespace
ingresses:
  - id: engine                  # keyed by id: only setup changes on this ingress
    setup:
      requires:
        - {kind: port_forward, namespace: my-namespace, selector: app=engine, local_port: 18100, remote_port: 8000}
```

To combine independent parts, list them. Each is merged over the ones before it, and the file's
own keys last, so one file per engine and model replaces one file per combination. Parts live in
a `parts/` folder; every other file is a profile you can run:

```yaml
# profiles/<system>/<group>/vllm-<model>.yaml
extends: [../parts/base.yaml, ../parts/engines/vllm.yaml, ../parts/models/<model>.yaml, parts/common.yaml]
```

Mappings merge, lists and other values replace, `null` clears a value, and ingresses are keyed by
`id`, so they merge like mappings; [REFERENCE.md](../profiles/REFERENCE.md#extends) has the rules. A `name` is
not inherited: a file that sets none is named after itself. `llmdv profile show` and
`llmdv profile validate` check the composed result. A run archives standalone declarations
in `profile.used.yaml`; when a model ID came from an environment variable, it pins the resolved
IDs for replay. See [archive semantics](../profiles/REFERENCE.md#extends). Keep the source files
for editing and use `profile explain` to inspect where each setting came from.

## Inspect before running

Set `P` to your local profile path, for example `P=profiles/my-stack.local.yaml`.
These commands are offline and do not need URL or credential variables to be set:

```sh
llmdv profile validate "$P"
llmdv profile explain "$P"
llmdv profile explain "$P" --field 'ingresses[gateway].model'
llmdv profile show "$P" --yaml > /tmp/profile-expanded.yaml
llmdv plan --profile "$P"
```

`explain` shows effective values and the source assignments that led to them. The default view
focuses on declared fields; `--field` also shows omitted fields and their library defaults.
Model and capability defaults apply before ingress overrides, even when a later file changes a
global default. For example, an ingress's `model.max_model_len: 8192` still wins over a later
parent's top-level `model.max_model_len: 4096`.

Mappings merge, but ordinary lists replace: changing `surfaces: [chat_completions, messages]`
to `[chat_completions]` removes `messages`; it does not append to the old list. Ingress lists
merge by `id`, so `ingresses: []` does not remove inherited ingresses. `null` clears a value
where the schema permits it; `{}` leaves inherited mapping entries intact.

`show --yaml` exports the composed declarations without `extends`. It preserves URL and key
variable names, makes client executable paths absolute, and keeps the profile's name when saved
elsewhere. It does not fill in every library default or preserve original comments. Keep the
source files for editing. Do not redirect this output over a source file: the shell truncates it
before the command reads it. These authoring views do not display values read from environment
variables; literals already written into a profile remain visible.

## The minimum

A profile needs a model, one ingress, its URL and authentication settings, the surfaces it
serves, and the error statuses a correct stack returns:

```yaml
schema: llmdv.profile/1
name: my-model             # optional; defaults to the file name

model:
  public_id: my-org/my-model   # the id GET /v1/models advertises at this ingress
  max_model_len: 32768         # optional; enables the context-overflow case

ingresses:
  - id: gateway                # becomes the column name; `--ingress gateway` selects it
    kind: gateway              # where it sits: gateway, router or engine (required)
    base_url_env: MY_BASE_URL  # the URL comes from $MY_BASE_URL, never the file
    auth:
      type: bearer
      key_env: MY_TOKEN        # the key comes from $MY_TOKEN
    surfaces: [chat_completions, messages]
    error_status:              # what a correct stack answers; absent means any 4xx
      unknown_model: [404]
      unknown_path: [404]
      wrong_method: [405]
      bad_credentials: [401]
```

Add `test_sets.default` to make plain `plan`, `verify` and `job` commands work. For example:

```yaml
test_sets:
  default:
    - contract.*
    - discovery.models_lists_declared_model
    - openai_chat.basic_non_streaming
    - openai_chat.streaming_sse
```

Without a default, choose `--test-set smoke`, another named set, `--all-test-sets`, or
`--full-suite`; a plain run exits 2. Other declarations are optional. A capability you leave out
makes its selected cases skip as `undeclared`, so
a short profile runs fewer cases rather than failing more. Add declarations as you learn what the
fleet should do: reasoning and tool parsers under `model`, optional features under
`capabilities`, per-layer differences under each ingress.

If other people's traffic or dashboards depend on the fleet, set `fleet_policy: shared`.
Disruptive cases then skip as `excluded_by_policy`. The default, `dedicated`, permits those
cases within the chosen test sets or full suite; it does not expand the scope.

## Choose how much to run

Keep expected behavior and coverage separate. To run less, choose a smaller test set instead of
removing a promised capability. Define sets using [the schema](../profiles/REFERENCE.md#test_sets)
and select them using [the CLI rules](cli.md#test-sets-and-coverage). Preview with `plan` before
sending requests. Guide defaults are focused starting points; use
[the coverage progression](getting-started.md#widen-coverage) to expand them for your APIs,
clients and production requirements. Add cases when the library does not yet express your contract.

## Declarations are verified, not trusted

The `contract` suite checks the declared surfaces and header dispositions against the live fleet,
and surfaces fail in **both** directions:

- Declared present, actually absent: the surface regressed.
- Declared absent, actually present: the profile is stale and that surface is going untested.

A declaration `llmdv` cannot check from outside skips with the missing instrument named, rather
than passing green.

## Declare intended behaviour

A profile states how a **correct** stack behaves, not what this fleet happens to do today. If the
gateway answers an unknown model with a 400 where the API calls for a 404, declare `[404]` and let
the case fail. The failure is a finding for the team to triage as a false positive, intended
behaviour or a defect. Declaring the observed 400 would hide it.

Keep four kinds of information distinct:

- **Deployment facts:** model id, endpoint position, URL variable and configured parsers.
- **Expected behavior:** the APIs and capabilities the deployment is meant to support.
- **Observations:** probe results and run evidence, including failures against that expectation.
- **Accepted deviations:** intentional exceptions with a rationale and an issue or tracking note.

Do not disable a promised capability because its test fails. `known_failures` can annotate a
tracked failure without changing its verdict. Use `unstructured_errors` only for an explicitly
accepted envelope deviation: it reverses the assertion and requires the envelope to be absent.
Optional fields omitted from the starter are coverage gaps to review in `plan`, not evidence of
a working feature.

Probe the fleet while you write, and record what you saw in a YAML comment beside the declaration:

```yaml
    error_status:
      # Probed: a nonexistent model id returns 400 with LiteLLM's own error body.
      unknown_model: [404]
```

Review every eligible case family and record why any capability is omitted. Use
[Profile evidence and provenance](profile-provenance.md) to measure deployment facts, identify
layers, seed change sentinels, combine guide configurations and prepare a public profile.

Header dispositions describe what the layer does. `stripped`, `forwarded` and `rewritten`
require instrumentation to verify; `consumed` requires load. Do not substitute an observable
disposition to obtain a passing result. A triaged success status in `error_status` declares
that the layer does not enforce that class; cite the decision when changing it.

## Research the model before declaring

A probe shows what a deployment does today; only the model's own sources say what it is meant to
do. Read them first, and write the answers down before the first declaration:

| Question | Source |
| --- | --- |
| Text-only, or which inputs? | the Hugging Face card's limitations; `config.json` (a `vision_config`?) |
| Reasoning on by default? A fixed effort or tiers? The off switch? | the card; the **chat template**: the kwargs it tests (`enable_thinking`, `reasoning_effort`) are the switches a request can flip |
| Context window, default output cap | `config.json` `max_position_embeddings`; `generation_config.json` `max_new_tokens` |
| Parsers, frontend, speculative decoding, routing | the engine's guide for the model (a vLLM recipe, the SGLang cookbook), its day-0 post, then the deployment's own flags |
| Cached tokens in usage? | the engine flags (on vLLM, `--enable-prompt-tokens-details`) |

`research_model.py` in the writing-an-infra-profile skill collects the card, chat template and
configs, and lists the engine guides to read by hand; the deployment's flags come from whoever
runs it. Where sources
disagree, the card and the chat template win over cookbooks and third-party guides, and a
measurement wins over all of them for what the deployment does today. Record the disagreement.

**Find the known issues before the first run.** A new model usually ships with open parser,
frontend and gateway issues. First establish which repositories make up the stack under test,
since stacks differ: the engine may be vLLM, SGLang or another server, the router llm-d or none,
the gateway LiteLLM, an Envoy-based gateway or none, and a deployment may build from a fork. Ask
whoever runs the deployment, and check that each ingress in the profile has its repository on the
list. Then search those repositories for the model and its parser name (`research_model.py
--repo`), and note each issue that bears on a case family in the profile:
the issue, what it breaks, and which cases should fail. These are predictions. A
[`known_failures`](../profiles/REFERENCE.md#known_failures) entry needs the check and case from a
run that showed the failure, with the upstream `issue` and, once one exists, its `fix`.

**Intent beats a contradiction you can see.** When a source says a feature does not exist (a
fixed effort, no image input), declare that, so the cases that assume it skip. Declaring the
feature and expecting its cases to "fail by design" files a false finding on every run.

**Attribute a surprise before declaring around it.** When a result is unexpected, repeat the probe
on another model behind the same ingress (`probe_model.py --control`). Behaviour both share belongs
to the ingress or the engine, not to the model: keep the intended declaration and report it once.

What a measurement means for a declaration (`probe_model.py` in the
probing-a-fleet-before-asserting skill takes each of these):

| You measured | Declare |
| --- | --- |
| An image answers 400 naming a text-only model | `error_status.image_input: [400]` and every image feature `rejected`; no `vision`; no `image_read` client session |
| Every effort answers 200 and renders the same prompt, and the card says the effort is fixed | one entry in `chat_reasoning_efforts` (the order case needs two and skips); `messages_checks` without `effort_effect`; `effort_rendering: null`. Keep the quiet effort that turns reasoning off |
| Efforts render different prompts (Chat `prompt_logprobs`) | `effort_rendering` with the marker you read |
| A history holding a tool call renders between fixed markers | those markers in `model.tools.markup`, so the markup-leak checks arm |
| Usage reports no cached tokens | no `cache_reuse`; ask for the engine flag. The cases needing it skip |
| A repeat reads floor((P−1)/B)·B − w·B tokens on every prompt size | `cache_reuse.block_size: B`, `withheld_blocks: w` |
| A prefix cached on one API is read whole on another | those APIs in `render_equivalent` |
| Two settings share the whole prefix | that pair in `equivalent_settings` |
| Tool schema keys render in the order sent | `canonical_tool_keys: false` |
| A salted repeat reads nothing on an API | `cache_salt` in `extension_options`, with `block_size` (a salted read must be zero) or `cold_max_ratio` |
| A different salt reads the same cache on an API, and on the control model too | keep the declaration; the salt is lost before the cache, at the ingress or an engine front end, so report it once ([GROUND-TRUTH](../.agents/GROUND-TRUTH.md)) |

## Validate, plan, verify

```sh
llmdv profile validate "$P"           # offline: schema and consistency
llmdv plan --profile "$P"             # offline: what runs, what skips
llmdv preflight --profile "$P"        # live: key, model and context window; no case runs
llmdv verify --profile "$P" --full-suite -m contract   # the declarations, live
llmdv verify --profile "$P"             # the default coverage
```

`llmdv profile validate` is offline by design: no cluster, no credentials. That keeps "your
profile is wrong" (exit 2) apart from "your vantage point is wrong" (exit 3) and "the fleet is
broken" (exit 1). `llmdv plan` lists the cases; `llmdv profile show <profile> --matrix` prints
the surface matrix the profile implies, including what will skip.

`--full-suite -m contract` selects the surface and header checks to find stale `surfaces` or
`headers` lines; duration depends on the selected ingresses and endpoint responsiveness. Other
declarations are judged by the cases that use them. After reviewing the results, run the
profile’s default or another deliberately chosen scope. Use `--full-suite` when you need to
assess all existing library cases, and review applicability skips. The [CLI reference](cli.md) covers exit codes,
narrowing a run and what a run writes.

## Further reading

- [REFERENCE.md](../profiles/REFERENCE.md): every field, its type, default and meaning, and the
  `fleet` rules.
- [profiles/llm-d/README.md](../profiles/llm-d/README.md): the llm-d guide profiles in detail.
- [Profile evidence and provenance](profile-provenance.md): probes, baselines and shared configurations.
- [Writing tests](writing-tests.md): adding a case or a suite.
