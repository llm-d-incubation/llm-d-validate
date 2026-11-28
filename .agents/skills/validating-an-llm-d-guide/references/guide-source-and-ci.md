# Change the guide source and verify its consumers

Use this when validation work changes an upstream guide or claims coverage in its automation.
Read the owner's checked-out revision of [llm-d's authoring reference](https://github.com/llm-d/llm-d/blob/main/guides/templates/README.md):
its renderer and CI consumers can change independently of llmdv.

## Edit the source that owns the content

`guide.yaml` owns machine-readable environment and command steps. README prose explains the
purpose and limitations; bodies between paired `<!-- guide:<path> start -->` and end markers
are generated. Change the YAML for those commands, then render; hand-editing generated bodies
loses the fix on the next render. Keep llmdv profile selection documentation in its own profile
folder, rather than copying the guide's deployment instructions into it.

From the llm-d checkout, set `GUIDE` to the chosen guide directory. For review, these checks do
not rewrite the guide:

```sh
scripts/guide.py check "$GUIDE"
scripts/guide.py render "$GUIDE" --check
scripts/guide.py render "$GUIDE" --dry-run
```

For an authorized guide edit, run `scripts/guide.py render "$GUIDE"` and inspect the generated
diff, then repeat the checks. Checking README structure alone (`check --md`) does not validate
YAML path resolution. Use that revision's `scripts/tests/` and CI checks for renderer changes.
These commands validate documents; they do not establish deployment or API success.

## Trace the actual caller

Follow workflow → reusable workflow/action or script → guide consumer → llmdv invocation.
Record the selected engine, accelerator, configuration, ingress and test set at the invocation.
Check defaults and overrides along the entire path. A profile, mapping row or `support` cell
marked `validated` does not prove llmdv is invoked: upstream uses that status for nightly E2E
coverage, which may exercise different behavior.

- `when:` selects deployment variable values declared in `env.static`; `skip_in:` selects the
  consumer context, such as `ci`. They are not interchangeable.
- For new automation, consume structured YAML through the supported `guide.py emit` interface;
  rendered README comments cannot reliably enforce every deployment condition. Inspect legacy
  README consumers for skipped nondefault engine/accelerator groups before claiming coverage.
- Inspect `emit --help` at the target revision. Select the exact sections and supply the caller's
  context and variable overrides. Named siblings such as `deploy.standalone` and `deploy.gateway`
  are not inherently exclusive: emitting parent `deploy` can concatenate both.
- Inspect emitted bash as text. Do not source, eval or pipe it into a shell as a selection check:
  it can contain deployment commands and default command substitutions. Use no secrets in a
  shared preview.

For the llmdv wrapper's current boundaries, follow
[CI integration](../../running-and-comparing-live-runs/references/ci-integration.md#when-using-the-llm-d-nightly-wrapper).
Hand back the actual caller path and resolved selection, any missing wiring, and offline versus
live evidence. Keep proposed enablement distinct from what the workflow runs today.
