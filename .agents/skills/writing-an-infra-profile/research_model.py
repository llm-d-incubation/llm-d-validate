"""Collect a model's intended behaviour and its known upstream issues before writing its profile.

    python research_model.py <Hugging Face id> --repo OWNER/NAME... [--term TEXT]... [--limit N]
    python research_model.py <Hugging Face id> --no-github

Reads public sources only and sends nothing to any stack:

- the Hugging Face model card's lines on reasoning, effort, thinking, modalities, context, tools,
  caching and limitations;
- what the model's chat template tests (`enable_thinking`, `reasoning_effort` and other kwargs are
  the real switches a request can flip), and its `generation_config.json` and `config.json`;
- the model's Hugging Face discussions;
- GitHub issues and PRs naming the model, or each `--term` (such as the parser name), in each
  `--repo`, through an authenticated `gh`.

There is no default repository list, because stacks differ: the engine may be vLLM, SGLang or
another server, the router llm-d or none, the gateway LiteLLM, an Envoy-based gateway or none.
Ask the person which repositories make up the stack under test, one per layer the profile has an
ingress for, plus any the deployment patches or builds from (a fork, the model's own repository).
Run without `--repo` to see suggestions by layer.

A gated model needs `HF_TOKEN` set. The report is Markdown on stdout: paste the intent it shows
into the profile's comments, and the issues that bear on a case into its known-issues notes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

HUB = "https://huggingface.co"
# Suggestions only, by layer: the person names the stack's repositories with --repo.
SUGGESTED_REPOS = {
    "engine": ("vllm-project/vllm", "sgl-project/sglang", "NVIDIA/TensorRT-LLM"),
    "router": ("llm-d/llm-d", "llm-d/llm-d-router"),
    "gateway": ("BerriAI/litellm", "envoyproxy/ai-gateway", "kgateway-dev/kgateway"),
}
CARD_TERMS = re.compile(
    r"reason|effort|think|multimodal|image|vision|audio|text[- ]only|context|max_model_len|"
    r"tool|function call|cache|limitation|known issue|not supported|chat_template|kwargs|parser",
    re.IGNORECASE,
)
TEMPLATE_KEYS = (
    "enable_thinking",
    "thinking",
    "reasoning_effort",
    "effort",
    "tools",
    "tool_choice",
    "image",
    "system",
)
CONFIG_KEYS = (
    "architectures",
    "model_type",
    "max_position_embeddings",
    "vision_config",
    "num_experts",
    "rope_scaling",
)


def card_lines(text: str, limit: int = 60) -> list[str]:
    """Numbered model-card lines that bear on a profile declaration."""
    hits = [f"{n}: {line.strip()}" for n, line in enumerate(text.splitlines(), 1)]
    return [h for h in hits if CARD_TERMS.search(h.split(": ", 1)[1])][:limit]


def template_switches(text: str) -> dict:
    """What a chat template tests with `is defined`, and how often it names each known switch."""
    tested = sorted(set(re.findall(r"\b([a-z_][a-z0-9_]*)\s+is\s+(?:not\s+)?defined", text)))
    counts = {key: len(re.findall(rf"\b{key}\b", text)) for key in TEMPLATE_KEYS}
    return {"tested": tested, "counts": counts}


class Unreadable(Exception):
    """The hub would not let us look: a network failure, or an HTTP status other than 404."""


# The hub answers 401 for a private or misspelled id and for a gated model's files without a
# token, and 403 for a token the gate has not granted.
HTTP_HINTS = {
    401: "gated, private or misspelled; a gated model needs HF_TOKEN",
    403: "HF_TOKEN has not been granted this gated model",
}


def fetch(path: str) -> bytes | None:
    """The file at `path`, or None when the hub says it does not exist.

    Raises Unreadable for anything else, so a file that could not be read is never reported as
    one the model does not have.
    """
    request = urllib.request.Request(f"{HUB}/{path}")
    if os.environ.get("HF_TOKEN"):
        request.add_header("Authorization", f"Bearer {os.environ['HF_TOKEN']}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        hint = HTTP_HINTS.get(e.code)
        raise Unreadable(f"HTTP {e.code}" + (f": {hint}" if hint else "")) from e
    except (urllib.error.URLError, OSError) as e:
        raise Unreadable(str(getattr(e, "reason", e))) from e


def fetch_json(path: str):
    raw = fetch(path)
    try:
        return json.loads(raw) if raw else None
    except json.JSONDecodeError as e:
        raise Unreadable(f"{path} is not JSON") from e


def chat_template(model_id: str) -> tuple[str, str] | None:
    """The chat template and the file it came from, or None when the repository has none.

    Newer repositories keep it in `chat_template.jinja`, older ones in `tokenizer_config.json`
    (a string, or a list of named templates such as `default` and `tool_use`), and multimodal
    ones in the processor's `chat_template.json`.
    """
    raw = fetch(f"{model_id}/raw/main/chat_template.jinja")
    if raw:
        return raw.decode(errors="replace"), "chat_template.jinja"
    for name in ("tokenizer_config.json", "chat_template.json"):
        found = (fetch_json(f"{model_id}/raw/main/{name}") or {}).get("chat_template")
        if isinstance(found, list):
            named = [t for t in found if isinstance(t, dict)]
            where = f"{name} ({', '.join(str(t.get('name')) for t in named)})"
            found = "\n".join(t.get("template") or "" for t in named)
            name = where
        if found:
            return found, name
    return None


def github_hits(repo: str, term: str, limit: int) -> list[dict]:
    """Issues and PRs in `repo` matching `term`, open ones first.

    Raises RuntimeError when the search itself fails (an unknown or renamed repository, `gh` not
    logged in, a rate limit), so a failed search is never reported as no known issues.
    """
    try:
        result = subprocess.run(
            [
                "gh",
                "search",
                "issues",
                "--repo",
                repo,
                term,
                "--include-prs",
                "--limit",
                str(limit),
                "--sort",
                "updated",
                "--json",
                "number,title,state,isPullRequest,url",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as e:
        raise RuntimeError(f"gh did not run: {e}") from e
    if result.returncode:
        lines = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(lines[0] if lines else f"gh exited {result.returncode}")
    return sorted(json.loads(result.stdout or "[]"), key=lambda hit: hit["state"] != "open")


def attempt(read, *args):
    """What `read` returned and None, or None and why the hub could not be read."""
    try:
        return read(*args), None
    except Unreadable as e:
        return None, e


def shown(value, why) -> str:
    if why:
        return f"could not read ({why})"
    return json.dumps(value)[:300] if value else "none"


def report(model_id: str, terms: list[str], limit: int, repos: list[str]) -> str:
    out = [f"# {model_id}", "", "## Hugging Face"]
    info, why = attempt(fetch_json, f"api/models/{model_id}")
    if info is None:
        out.append(f"The model API did not answer ({why or 'HTTP 404: no such model'}).")
    else:
        files = [s["rfilename"] for s in info.get("siblings", [])]
        out += [
            f"- pipeline_tag: {info.get('pipeline_tag')}; last modified {info.get('lastModified')}"
            f"; gated: {info.get('gated') or 'no'}",
            f"- tags: {', '.join(t for t in info.get('tags', []) if ':' not in t)}",
            f"- files: {', '.join(f for f in files if not f.endswith('.safetensors'))}",
        ]
    card, why = attempt(fetch, f"{model_id}/raw/main/README.md")
    out += ["", "### Model card lines on intent", ""]
    if card:
        out += [f"    {line[:200]}" for line in card_lines(card.decode(errors="replace"))]
    else:
        out.append(f"Could not read the card: {why}." if why else "No model card on the hub.")
    template, why = attempt(chat_template, model_id)
    out += ["", "### Chat template switches", ""]
    if template:
        text, source = template
        switches = template_switches(text)
        out.append(f"- from {source}")
        out.append(f"- tested with `is defined`: {', '.join(switches['tested']) or 'nothing'}")
        out += [f"- `{key}`: {n} references" for key, n in switches["counts"].items()]
    else:
        out.append(
            f"Could not read the chat template: {why}." if why else "No chat template on the hub."
        )
    generation, generation_why = attempt(fetch_json, f"{model_id}/raw/main/generation_config.json")
    config, config_why = attempt(fetch_json, f"{model_id}/raw/main/config.json")
    picked = {k: config[k] for k in CONFIG_KEYS if k in config} if config else None
    out += [
        "",
        "### Configs",
        "",
        f"- generation_config: {shown(generation, generation_why)}",
        f"- config: {shown(picked, config_why)}",
        "",
        "### Discussions",
        "",
    ]
    page, why = attempt(fetch_json, f"api/models/{model_id}/discussions")
    discussions = (page or {}).get("discussions", [])
    for d in discussions[:15]:
        kind = " PR" if d.get("isPullRequest") else ""
        out.append(f"- #{d.get('num')} [{d.get('status')}{kind}] {(d.get('title') or '')[:100]}")
    if why:
        out.append(f"Could not read the discussions: {why}.")
    elif not discussions:
        out.append("None found.")

    out += ["", "## GitHub issues and PRs"]
    if not repos:
        out.append("Skipped (--no-github).")
    else:
        for repo in repos:
            for term in [model_id.split("/")[-1], *terms]:
                out += ["", f'### {repo}: "{term}"', ""]
                try:
                    hits = github_hits(repo, term, limit)
                except RuntimeError as e:
                    out.append(f"Search failed, so nothing is known yet: {e}")
                    continue
                out += [
                    f"- {h['state']}{' PR' if h['isPullRequest'] else ''} #{h['number']} "
                    f"{h['title'][:100]} {h['url']}"
                    for h in hits
                ] or ["None found."]
    out += [
        "",
        "## Read by hand",
        "",
        f"- {HUB}/{model_id}: the card in full, Limitations and Usage",
        "- the serving engine's own guide for the model (for vLLM, "
        f"https://recipes.vllm.ai/{model_id}; for SGLang, its cookbook): flags, parsers, caveats",
        "- each stack repository's release notes and day-0 posts for the model",
        "- the provider pages the card links to: what a hosted copy promises",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("model_id", help="the Hugging Face id, such as Amazon-FMR/Ergo")
    parser.add_argument("--term", action="append", default=[], help="another GitHub search term")
    parser.add_argument("--limit", type=int, default=15, help="results per repository and term")
    parser.add_argument(
        "--repo",
        action="append",
        default=[],
        metavar="OWNER/NAME",
        help="a repository of the stack under test, one per flag; ask the person which",
    )
    parser.add_argument("--no-github", action="store_true", help="skip the GitHub search")
    args = parser.parse_args(argv)
    if not args.repo and not args.no_github:
        suggestions = "; ".join(f"{layer}: {', '.join(r)}" for layer, r in SUGGESTED_REPOS.items())
        parser.error(
            "name the stack's repositories with --repo (ask the person which engine, router and "
            f"gateway it runs, and any fork it builds from). Common ones: {suggestions}"
        )
    sys.stdout.write(report(args.model_id, args.term, args.limit, args.repo))
    return 0


if __name__ == "__main__":
    sys.exit(main())
