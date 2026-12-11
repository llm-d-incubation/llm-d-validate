"""Measure what a profile declares about a model, at one ingress, with read-only requests.

    python probe_model.py --model ID [--url-env VAR] [--key-env VAR] [--control ID] [phase...]

The URL and key come from the environment variables the profile's ingress names (default
LLMDV_GATEWAY_URL and LLMDV_GATEWAY_KEY; `--key-env ''` for an ingress without auth). The output
never contains the URL, its host, the key or any host an error body names (a gateway's 5xx often
names the backend it could not reach). Each phase prints what it measured and the declaration it
bears on, and draws a conclusion only from requests that answered; `profiles/REFERENCE.md` is the
authority on each field. The exit status is 1 when any request failed (5xx, 429 or no response),
so a phase that measured nothing is never read as a result.

  efforts  each Chat `reasoning_effort` and the prompt it renders (Chat `prompt_logprobs`), each
           Responses effort and Messages thinking mode: the effort lists, `chat_quiet_efforts`,
           `effort_rendering`
  inputs   an image on Chat and Messages, Messages documents and search results, completions
           `suffix`, `max_tokens` past the window: `error_status.image_input`, the `*_features`
           dispositions
  markup   the rendered prompt of a history holding a tool call: `model.tools.markup`
  cache    block size and withheld blocks, cross-API rendering, setting pairs, tool-key order:
           `cache_reuse` (needs cached tokens in usage)
  salt     `cache_salt` isolation on each API: `cold_max_ratio`, and whether the salt reaches the
           engine on that API
  effect   whether low and high effort change output size, 4 samples each:
           `messages_checks: [effort_effect]`, `openai_chat.reasoning_effort_order`. Slow.

`--control ID` repeats every named phase on a second model behind the same ingress: what both
models do belongs to the ingress or the engine, not to the model under test.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

PHASES = ("efforts", "inputs", "markup", "cache", "salt", "effect")
PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5E"
    "rkJggg=="
)
PATHS = {"chat": "/v1/chat/completions", "messages": "/v1/messages", "responses": "/v1/responses"}
TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Weather for a city",
        "parameters": {
            "required": ["city"],
            "type": "object",
            "properties": {"city": {"type": "string"}},
        },
    },
}


def say(*parts) -> None:
    sys.stdout.write(" ".join(str(p) for p in parts) + "\n")
    sys.stdout.flush()


def block_fits(samples: list[tuple[int, int]], sizes=(16, 32, 64, 128, 256, 512), most=2):
    """The (block_size, withheld_blocks) pairs every (prompt, cached) sample agrees with.

    A repeat of a P-token prompt reads floor((P - 1) / B) blocks of B tokens, less the w trailing
    blocks a deployment withholds by design. The largest size left is the engine's block size.
    """
    return sorted(
        (size, withheld)
        for size in sizes
        for withheld in range(most + 1)
        if all(((p - 1) // size - withheld) * size == c for p, c in samples)
    )


def rendered_text(prompt_logprobs) -> str:
    """The rendered prompt, rebuilt from Chat `prompt_logprobs: 0` one decoded token at a time."""
    tokens = []
    for entry in prompt_logprobs or []:
        if entry:
            best = min(entry.values(), key=lambda v: v.get("rank", 99))
            tokens.append(best.get("decoded_token", ""))
    return "".join(tokens)


def compare_prompts(base: str | None, render: str | None) -> str:
    """Whether an effort rendered the same prompt as no effort, claimed only from two prompts read.

    Without prompt_logprobs both are None, and None == None would read as "same prompt": the very
    evidence for declaring a fixed effort.
    """
    if base is None or render is None:
        return "rendered prompt unreadable: no comparison"
    return "same prompt as no effort" if render == base else "prompt differs"


def cache_reporting(status: int, body: dict) -> str | None:
    """Why the cache phase cannot measure, or None when usage reports cached tokens.

    A failed request is a probe failure, not a measurement: reading it as "no cached tokens" would
    drop cache_reuse on a transient error.
    """
    if status != 200:
        return f"probe request failed (HTTP {status}); rerun the cache phase"
    details = (body.get("usage") or {}).get("prompt_tokens_details")
    if not isinstance(details, dict) or details.get("cached_tokens") is None:
        return (
            "usage reports no cached tokens: cache_reuse cannot be declared until the engine does"
        )
    return None


HOSTS = (
    re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'\\,)]+", re.I),
    re.compile(r"(?<![\w.-])(?:[a-z0-9-]+\.){2,}[a-z0-9-]+(?::\d+)?(?![\w-])", re.I),
    re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"),
    re.compile(r"(?<=\bhost )[^\s\"'\\,)]+", re.I),
)


def scrub_hosts(text: str) -> str:
    """Replace URLs, dotted host names, IP addresses and the word after "host" with <host>.

    A host has at least two dots, so `litellm.InternalServerError` stays readable while a backend's
    `name.namespace.svc` does not.
    """
    for pattern in HOSTS:
        text = pattern.sub("<host>", text)
    return text


def salt_verdict(row: dict[str, int | None]) -> str:
    """What one API's salt row (cached tokens per request) says, or why it says nothing."""
    if any(v is None for v in row.values()):
        return "a request failed or reported no cached tokens: no conclusion"
    if not row["A again"]:
        return "the repeat read nothing: no cache to isolate, no conclusion"
    if row["B"] == 0 and row["none"] == 0:
        return "isolated: cold_max_ratio holds on this API"
    if row["B"] >= row["A again"]:
        return "B read what A again read: the salt never reached the engine on this API"
    if row["B"] == 0:
        return "B read nothing, so cold_max_ratio holds; the unsalted request read cached tokens"
    return "B read part of the prefix: partly isolated"


def effect_verdict(low: list[int], high: list[int], ratio: float = 1.25) -> str:
    """Whether high effort produced more output than low, from the samples that answered."""
    if not low or not high:
        return "no data: no conclusion"
    if statistics.mean(high) >= ratio * statistics.mean(low):
        return "high produces more output: the effort acts"
    if statistics.mean(low) >= ratio * statistics.mean(high):
        return "low produces more output than high: the effort order is inverted"
    return "low and high alike: if the card says the effort is fixed, declare one Chat effort"


def unique_text(words: int) -> str:
    tag = uuid.uuid4().hex[:8]
    return f"[{tag}] " + " ".join(f"w{tag}{i}" for i in range(words))


class Ingress:
    def __init__(self, url: str, key: str | None, model: str, timeout: int):
        self.url, self.key, self.model, self.timeout = url.rstrip("/"), key, model, timeout
        parts = urllib.parse.urlsplit(self.url)
        # The netloc with its port, then the bare host name an error may name without one.
        self.hosts = [h for h in (parts.netloc, parts.hostname) if h]
        self.failures = 0

    def scrub(self, text) -> str:
        text = re.sub(re.escape(self.url), "<url>", str(text), flags=re.I)
        for host in self.hosts:
            text = re.sub(re.escape(host), "<host>", text, flags=re.I)
        text = text.replace(self.key, "<key>") if self.key else text
        return scrub_hosts(text)

    def post(self, path: str, body: dict) -> tuple[int, dict]:
        headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        request = urllib.request.Request(
            self.url + path, data=json.dumps(body).encode(), headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except (OSError, http.client.HTTPException) as e:
            # URLError, a timeout, or a connection dropped while the body was read.
            self.failures += 1
            return 0, {"_text": f"no response: {type(e).__name__}"}
        if status >= 500 or status == 429:
            # A rate limit measured nothing either.
            self.failures += 1
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            return status, data
        return status, {"_text": raw[:200].decode(errors="replace")}

    def error(self, status: int, body: dict) -> str:
        return "" if status == 200 else self.scrub(json.dumps(body))[:160]

    def send(self, api: str, content: str, extra=None, max_tokens=16):
        """One request; returns (status, body, prompt tokens, cached tokens, output tokens)."""
        if api == "responses":
            body = {"model": self.model, "input": content, "max_output_tokens": max(16, max_tokens)}
        else:
            body = {"model": self.model, "max_tokens": max_tokens}
            body["messages"] = [{"role": "user", "content": content}]
        body.update(extra or {})
        thinking = body.get("thinking") or {}
        if api == "messages" and thinking.get("type") == "enabled":
            body["max_tokens"] = max(body["max_tokens"], thinking.get("budget_tokens", 1024) + 1024)
        status, data = self.post(PATHS[api], body)
        usage = data.get("usage") or {}
        if api == "chat":
            details = usage.get("prompt_tokens_details") or {}
            return (
                status,
                data,
                usage.get("prompt_tokens"),
                details.get("cached_tokens"),
                usage.get("completion_tokens"),
            )
        if api == "messages":
            return (
                status,
                data,
                usage.get("input_tokens"),
                usage.get("cache_read_input_tokens"),
                usage.get("output_tokens"),
            )
        details = usage.get("input_tokens_details") or {}
        return (
            status,
            data,
            usage.get("input_tokens"),
            details.get("cached_tokens"),
            usage.get("output_tokens"),
        )

    def rendered(self, extra=None, messages=None) -> str | None:
        body = {"model": self.model, "max_tokens": 1, "prompt_logprobs": 0}
        body["messages"] = messages or [{"role": "user", "content": "hi"}]
        body.update(extra or {})
        status, data = self.post(PATHS["chat"], body)
        logprobs = data.get("prompt_logprobs") or (data.get("choices") or [{}])[0].get(
            "prompt_logprobs"
        )
        # Scrubbed: a gateway-injected system prompt can name a host too.
        return self.scrub(rendered_text(logprobs)) if status == 200 and logprobs else None


def efforts(ing: Ingress) -> None:
    base = ing.rendered()
    say(
        "rendered prompt, no effort:",
        repr(base[-160:]) if base else "unreadable (no Chat logprobs)",
    )
    question = [{"role": "user", "content": "What is 17 times 23? Number only."}]
    seen = []
    for effort in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "not-an-effort"):
        body = {"model": ing.model, "max_tokens": 1024, "reasoning_effort": effort}
        status, data = ing.post(PATHS["chat"], dict(body, messages=question))
        note = ing.error(status, data)
        if status == 200:
            message = data["choices"][0]["message"]
            reasons = message.get("reasoning_content") or message.get("reasoning")
            render = ing.rendered({"reasoning_effort": effort})
            note = f"reasoning {'yes' if reasons else 'no'}; {compare_prompts(base, render)}"
        seen.append((status, note))
        say(f"  chat reasoning_effort={effort:13} {status} {note}")
    for effort in ("none", "minimal", "low", "medium", "high", "xhigh", "max"):
        body = {"model": ing.model, "input": "17*23? Number only.", "max_output_tokens": 1024}
        status, data = ing.post(PATHS["responses"], dict(body, reasoning={"effort": effort}))
        outcome = data.get("status", "") if status == 200 else ing.error(status, data)
        say(f"  responses effort={effort:8} {status} {outcome}")
    for mode in (
        {"type": "enabled", "budget_tokens": 2048},
        {"type": "adaptive"},
        {"type": "disabled"},
    ):
        status, data, *_ = ing.send("messages", "17*23? Number only.", {"thinking": mode}, 4096)
        blocks = [b.get("type") for b in data.get("content", [])] if status == 200 else ""
        say(f"  messages thinking={mode['type']:9} {status} {blocks}{ing.error(status, data)}")
    known = [note for status, note in seen[:-1] if status == 200]
    if len(known) < len(seen) - 1:
        say("  not every Chat effort answered 200: no conclusion on effort rendering")
    elif all(note.endswith("same prompt as no effort") for note in known):
        say(
            "  every effort 200 with the same prompt: the effort is not rendered. Read the model "
            "card and chat template before declaring several efforts, and run the effect phase."
        )


def inputs(ing: Ingress) -> None:
    image = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG}"}}
    block = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}
    document = {
        "type": "document",
        "source": {"type": "text", "media_type": "text/plain", "data": "The code is 4417."},
    }
    result = {
        "type": "search_result",
        "source": "https://example.com",
        "title": "t",
        "content": [{"type": "text", "text": "The code is 4417."}],
    }
    ask = {"type": "text", "text": "What does this say?"}
    probes = (
        ("chat image", "chat", {"messages": [{"role": "user", "content": [ask, image]}]}),
        ("chat max_tokens 2,000,000", "chat", {"max_tokens": 2_000_000}),
        ("messages image", "messages", {"messages": [{"role": "user", "content": [block, ask]}]}),
        (
            "messages document_text",
            "messages",
            {"messages": [{"role": "user", "content": [document, ask]}]},
        ),
        (
            "messages search_result",
            "messages",
            {"messages": [{"role": "user", "content": [result, ask]}]},
        ),
        ("messages max_tokens 0", "messages", {"max_tokens": 0}),
    )
    images = []
    for label, api, extra in probes:
        status, data, *_ = ing.send(api, "hi", extra, 64)
        if label.endswith("image"):
            images.append(status)
        say(f"  {label:28} {status} {ing.error(status, data)}")
    body = {"model": ing.model, "prompt": "def f(", "suffix": "return x", "max_tokens": 8}
    status, data = ing.post("/v1/completions", body)
    say(f"  {'completions suffix':28} {status} {ing.error(status, data)}")
    if all(status == 400 for status in images):
        say("  images answered 400: if the error names a text-only model, declare")
        say("  error_status.image_input: [400] and every image feature rejected")


def markup(ing: Ingress) -> None:
    history = [
        {"role": "user", "content": "Weather in Paris?"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "get_weather", "arguments": '{"city": "Paris"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "18C sunny"},
    ]
    text = ing.rendered({"tools": [TOOL]}, history)
    if not text:
        say("  the rendered prompt is unreadable at this ingress (no Chat prompt_logprobs)")
        return
    start = max(text.find("Weather in Paris?"), 0)
    say("  rendered call:", repr(text[start : start + 240]))
    say("  declare the strings around the call (its opening and closing markers) as tools.markup")


def cache(ing: Ingress) -> None:
    status, body, *_ = ing.send("chat", unique_text(50))
    problem = cache_reporting(status, body)
    if problem:
        say(f"  {problem} {ing.error(status, body)}")
        return
    samples = []
    for words in (900, 1700, 2600, 3300, 4100, 5000):
        text = unique_text(words)
        ing.send("chat", text)
        status, data, prompt, cached, _ = ing.send("chat", text)
        if status == 200 and isinstance(prompt, int) and isinstance(cached, int):
            samples.append((prompt, cached))
        say(f"  prompt {prompt} cached {cached} on the repeat {ing.error(status, data)}")
    if samples:
        say(
            "  (block_size, withheld_blocks) every sample fits:",
            block_fits(samples),
            "-> the largest block size",
        )
    else:
        say("  no repeat answered with cached tokens: no block size")
    for first, second in (
        ("chat", "messages"),
        ("chat", "responses"),
        ("messages", "chat"),
        ("responses", "chat"),
    ):
        text = unique_text(3000)
        prompt = ing.send(first, text)[2]
        cached = ing.send(second, text)[3]
        say(f"  render_equivalent? {first} -> {second}: prompt {prompt}, cached {cached}")
    pairs = (
        (
            "chat_completions:none",
            "chat",
            {"reasoning_effort": "none"},
            "messages:disabled",
            "messages",
            {"thinking": {"type": "disabled"}},
        ),
        (
            "chat_completions:low",
            "chat",
            {"reasoning_effort": "low"},
            "responses:low",
            "responses",
            {"reasoning": {"effort": "low"}},
        ),
        (
            "chat_completions:medium",
            "chat",
            {"reasoning_effort": "medium"},
            "messages:enabled:2048",
            "messages",
            {"thinking": {"type": "enabled", "budget_tokens": 2048}},
        ),
    )
    for name_a, api_a, extra_a, name_b, api_b, extra_b in pairs:
        text = unique_text(3000)
        prompt = ing.send(api_a, text, extra_a)[2]
        status, data, _, cached, _ = ing.send(api_b, text, extra_b)
        say(
            f"  equivalent_settings? {name_a} -> {name_b}: prompt {prompt}, cached {cached} "
            f"{ing.error(status, data)}"
        )
    text = ing.rendered({"tools": [TOOL]}) or ""
    at = text.find('"parameters"')
    say(
        "  tool keys sent required,type,properties render as:",
        repr(text[at : at + 80]) if at >= 0 else "unreadable",
        "-> canonical_tool_keys only if the template reorders them",
    )


def salt(ing: Ingress) -> None:
    for api in ("chat", "messages", "responses"):
        text, a, b = unique_text(2500), uuid.uuid4().hex, uuid.uuid4().hex
        row, cached_by = [], {}
        for label, extra in (
            ("A", {"cache_salt": a}),
            ("A again", {"cache_salt": a}),
            ("B", {"cache_salt": b}),
            ("none", {}),
            ("none again", {}),
        ):
            status, _, _, cached, _ = ing.send(api, text, extra)
            row.append(f"{label}={cached if status == 200 else status}")
            cached_by[label] = cached if status == 200 else None
        say(f"  {api:9}", "  ".join(row), "->", salt_verdict(cached_by))


def effect(ing: Ingress) -> None:
    question = (
        "A train leaves at 9:40 at 71 km/h; a second leaves the same station at 10:05 at "
        "90 km/h on the same track. When does the second catch the first? Answer briefly."
    )
    cases = (
        ("chat reasoning_effort", "chat", lambda e: {"reasoning_effort": e}),
        ("responses reasoning.effort", "responses", lambda e: {"reasoning": {"effort": e}}),
        ("messages output_config.effort", "messages", lambda e: {"output_config": {"effort": e}}),
    )
    for name, api, extra in cases:
        means, samples = {}, {}
        for effort in ("low", "high"):
            outputs = [ing.send(api, question, extra(effort), 16000)[4] for _ in range(4)]
            numbers = samples[effort] = [n for n in outputs if isinstance(n, int)]
            means[effort] = f"{statistics.mean(numbers):.0f} {numbers}" if numbers else "no data"
        say(f"  {name:30} low {means['low']} | high {means['high']}")
        say(f"  {'':30} -> {effect_verdict(samples['low'], samples['high'])}")
    say("  where low and high are alike on every API, leave effort_effect out of messages_checks")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n", 1)[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("\n\n", 2)[2],
    )
    parser.add_argument("--model", required=True, help="the model id the ingress serves")
    parser.add_argument("--url-env", default="LLMDV_GATEWAY_URL")
    parser.add_argument("--key-env", default="LLMDV_GATEWAY_KEY", help="'' for no auth")
    parser.add_argument("--control", help="a second model behind the same ingress")
    parser.add_argument("--timeout", type=int, default=180, help="seconds per request")
    parser.add_argument("phases", nargs="*", metavar="phase", help=", ".join(PHASES))
    args = parser.parse_args(argv)
    unknown = [p for p in args.phases if p not in PHASES]
    if unknown or not args.phases:
        parser.error(f"name one or more phases from {', '.join(PHASES)}")
    url = os.environ.get(args.url_env)
    key = os.environ.get(args.key_env) if args.key_env else None
    if not url or (args.key_env and not key):
        parser.error(f"set {args.url_env}" + (f" and {args.key_env}" if args.key_env else ""))
    run = {
        "efforts": efforts,
        "inputs": inputs,
        "markup": markup,
        "cache": cache,
        "salt": salt,
        "effect": effect,
    }
    failed = 0
    for phase in args.phases:
        models = [args.model, args.control] if args.control else [args.model]
        for model in models:
            ingress = Ingress(url, key, model, args.timeout)
            say(f"\n## {phase} | {model}")
            try:
                run[phase](ingress)
            except Exception as e:  # noqa: BLE001 -- an unscrubbed traceback could name a host
                ingress.failures += 1
                say("  probe error:", ingress.scrub(repr(e))[:200])
            if ingress.failures:
                say(f"  {ingress.failures} request(s) failed: rerun this phase before declaring")
            failed += ingress.failures
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
