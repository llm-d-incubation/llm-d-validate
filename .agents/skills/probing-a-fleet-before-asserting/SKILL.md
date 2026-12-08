---
name: probing-a-fleet-before-asserting
description: Use when measuring a model's behaviour to write its profile declarations (efforts, rendered prompt, cache block size, tool markup, salt isolation), when writing or changing an `llmdv` assertion about a response from deployed serving infrastructure (vLLM, an llm-d router or EPP, LiteLLM), when a live case fails and you are tempted to adjust the assertion, or when you are about to rely on a spec or SDK for a status, field or stream shape you have not seen.
---

# Probing a fleet before asserting

The recurring failure here is an assertion that is plausible, reads correctly in review, and is wrong about the stack. Sending one request catches it; reasoning about the request does not.

**Never write an assertion about a field you have not seen.** Not the status, not the field name, not whether it is populated, not where it appears in a stream.

## Procedure

1. **Read [`.agents/GROUND-TRUTH.md`](../../GROUND-TRUTH.md) first.** It lists behaviours already measured, so you do not rediscover them, and its "Tooling pitfalls" section covers common probe mistakes (inline JSON, `| head`).
2. **Reach the layer directly.** Export the profile's `base_url_env` and `auth.key_env` variables and call that URL; the testing-a-model-deployment skill shows the credential mapping. If the profile declares local setup, `llmdv profile show <profile> --setup` prints it, with pods resolved live (a profile that declares none prints "no setup required").

3. **Send the real request and keep the whole response.** Body in a file, output to a file:
   ```sh
   cat > body.json <<'JSON'
   {"model":"<model>","messages":[{"role":"user","content":"hi"}],"max_tokens":16}
   JSON
   # Map these example variables to the selected ingress’s URL and key variables.
   curl -sS --max-time 120 "$BASE_URL/v1/chat/completions" \
     -H "Authorization: Bearer $API_KEY" \
     -H 'Content-Type: application/json' -d @body.json -D headers.txt > probe.json
   ```
   Use the authentication the selected ingress declares. Omit `Authorization` only for an ingress with `auth: {type: none}`; router access may require credentials. The best capture is often a recorded one: `llmdv verify --profile <profile> --evidence all -k <case>` writes every exchange to `exchanges.jsonl` (add `--full-suite` if the profile's `test_sets.default` leaves the case out).

   To measure what a profile declares about a model, `probe_model.py` beside this file sends the
   requests for each declaration and prints what it bears on: `efforts` (the prompt each effort
   renders), `inputs`, `markup` (the rendered tool-call markers), `cache` (block size, withheld
   blocks, cross-API and setting equivalence, tool-key order), `salt` and `effect` (whether effort
   changes output size). It reads the ingress's URL and key variables and never prints them.

4. **Probe each selected, authorized layer.** Engine, router and gateway ingresses disagree on error status, on which paths exist, on which headers come back, and on whether a response is transformed.

5. **For a stream, capture the raw frames.** Count them, find which carry a finish reason, check for the terminal sentinel, and run it with and without any option you will assert on. The absence case is as much a contract as the presence case.

6. **Write the capture into a fixture** under `tests/fixtures/`. A real capture holds the parser to what a server sends, vendor fields included; a hand-written one tests your assumptions. Strip internal hostnames and Service names first (`x-litellm-model-api-base`, `x-envoy-decorator-operation`, backend headers): a fixture is a committed file.

7. **Write the assertion**, recording what it observed through `journal.record` so the verdict carries its evidence.

8. **Prove it can fail.** Add the matching defect to the fake fleet (see extending-llmdv for which file) and assert the case fails against it.

On a fleet declared `shared`, keep probes to well-formed requests: malformed bodies, huge prompts and disconnects belong to the disruptive families the policy excludes.

## When a case fails

Find out which side is wrong before changing anything. Repeat the probe on a second model behind
the same ingress (`probe_model.py --control <model>`): behaviour both models share belongs to the
ingress or the engine, so it is reported once and not declared around per model. The behaviour may also be legitimate and differ by layer. Do not loosen the assertion until it passes everywhere: keep the case failing for the team to triage, and declare a deviation only after triage, as writing-an-infra-profile describes.

## What to check

- Is the terminal condition a status, a field, or a sentinel frame?
- Is the field populated, or is the content inline in another field?
- Does the layer add or strip anything?
- Does an absent route answer 404, or does body validation answer 400 first? A generic 400 does not prove a route exists: some routers return it for unknown paths. Use a valid request and inspect the response, not just the status.
- Does the response differ between layers?

## Red flags

| Thought | Reality |
|---|---|
| "The OpenAI spec says this field is present" | The spec is not the fleet. Probe it. |
| "It worked in the non-streaming case" | Streaming has its own grammar and its own failures. |
| "The test fails, so loosen the assertion" | Find out which side is wrong first. Loosening is how a suite stops catching things. |
| "My probe already told me what it returns" | A probe is an instrument and instruments lie. When an ad-hoc curl and a recorded test exchange disagree, the recorded exchange wins. |
| "I'll assert the status, that's enough" | A draining replica returns a good status with an abort reason. |
| "I loosened it so a healthy fleet stops failing" | Now write down what the looser assertion can no longer see. Two sound loosenings can combine into a blind spot. |
| "Every response was correct, so the stack is fine" | Some defects live between responses: a prefix that moves, reuse that collapses. |
| "It fails on the new model, so it is the model's defect" | Run the same probe on another model behind that ingress. A gateway that drops a field drops it for every model. |
| "This fleet has it, so fleets have it" | Capability varies per fleet and per role. Declare it in the profile and gate the case. |
