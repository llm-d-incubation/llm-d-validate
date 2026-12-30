"""Cut a long generation at the client, then check the engines stop working on it.

`disconnect_recovery` proves the path still serves the next request; these prove the cancel
reaches the engine. A layer that does not pass a client's disconnect on leaves the engine
generating for nobody until the budget runs out, and no response shows it. The witness is the
engines' own count of the requests they are running, so the profile declares that read
(`capabilities.disconnect_propagation`) and where it comes from (`environment.metrics`); no
metric name or label is llmdv's.

Each case reads the count at rest, sends a long generation, waits for the count to include it,
cuts it, then reads until the count is back at rest. Three cuts: a stream closed once its
headers arrive, a stream closed after its first output, and a non-streaming request abandoned
while the engine generates. The count is shared, so run these on an idle deployment: a count
above rest before the request skips the case rather than blame the fleet for another client.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field

import pytest

from ...assertions import assert_not_throttled, fail
from ...evidence import journal
from ...fleet.prometheus import MetricsError, MetricsErrorKind, PrometheusReader, token_for
from ...http.client import Exchange, RecordingClient
from ...http.sse import Event
from ...profile.schema import DisconnectPropagation, Ingress, Model, Profile, SkipClass
from ...surfaces.base import Surface
from ..conftest import check_sse_response

pytestmark = [
    pytest.mark.disruptive("cuts long generations to watch the engines stop them"),
    pytest.mark.needs("disconnect_propagation"),
]

# Where the client gives up: after the stream's headers, after its first output, or on a
# non-streaming request while the engine is generating.
CUTS = ("headers", "first_output", "non_streaming")

# A task with no natural end, so the budget, not the model, decides how long it would run.
PROMPT = "Count upward from 1, one number per line. Do not stop and do not add anything else."


@pytest.mark.surface("chat_completions")
@pytest.mark.case_id("openai_chat.disconnect_propagates")
@pytest.mark.parametrize("cut", CUTS)
def test_disconnect_propagates_chat(client, surface, model, ingress, profile, cut):
    _propagates(client, surface, model, ingress, profile, cut)


@pytest.mark.surface("responses")
@pytest.mark.case_id("openai_responses.disconnect_propagates")
@pytest.mark.parametrize("cut", CUTS)
def test_disconnect_propagates_responses(client, surface, model, ingress, profile, cut):
    _propagates(client, surface, model, ingress, profile, cut)


@pytest.mark.surface("messages")
@pytest.mark.case_id("anthropic_messages.disconnect_propagates")
@pytest.mark.parametrize("cut", CUTS)
def test_disconnect_propagates_messages(client, surface, model, ingress, profile, cut):
    _propagates(client, surface, model, ingress, profile, cut)


@dataclass
class _Watch:
    """Reads of the running count until a condition holds or a deadline passes."""

    polls: list[tuple[float, float]] = field(default_factory=list)
    reached_s: float | None = None
    error: Exception | None = None


def _read(reader: PrometheusReader, query: str) -> float:
    """One read. More or fewer than one finite series is the declaration's problem."""
    values = [sample.value for sample in reader.query(query)]
    if len(values) != 1 or not math.isfinite(values[0]):
        raise ValueError(f"{values or 'no series'}")
    return values[0]


def _watch(reader, config: DisconnectPropagation, *, counted: bool, within_s: float, stop=None):
    """Poll until the count includes our request (`counted`) or is back at rest.

    Never raises: it runs inside a stream callback, where an exception would lose the exchange.
    The caller judges `error` afterwards.
    """
    watch = _Watch()
    started = time.monotonic()
    while True:
        elapsed = time.monotonic() - started
        try:
            value = _read(reader, config.query)
        except (MetricsError, ValueError) as exc:
            watch.error = exc
            return watch
        watch.polls.append((round(elapsed, 2), value))
        if (value > config.idle) if counted else (value <= config.idle):
            watch.reached_s = round(elapsed, 2)
            return watch
        if elapsed >= within_s or (stop is not None and stop()):
            return watch
        time.sleep(config.interval_s)


def _judge_error(reader: PrometheusReader, config: DisconnectPropagation, error, what: str):
    if isinstance(error, ValueError):
        fail(
            f"{what} series",
            str(error),
            "exactly one finite series; aggregate the declared query, such as sum(...)",
        )
    if isinstance(error, MetricsError):
        if error.kind is MetricsErrorKind.REJECTED:
            fail(what, str(error), f"the metrics source accepts {config.query!r}")
        pytest.skip(
            f"[{SkipClass.REQUIRES_INSTRUMENTATION.value}] metrics source "
            f"{reader.describe()} did not answer: {error}"
        )


def _reader(profile: Profile, ingress: Ingress) -> PrometheusReader:
    source = profile.environment.metrics
    if source is None:
        pytest.skip(
            f"[{SkipClass.REQUIRES_INSTRUMENTATION.value}] ingress {ingress.id!r} declares "
            "disconnect_propagation, but the profile declares no environment.metrics source "
            "to read the running count from"
        )
    return PrometheusReader(source, token_for(source))


def _propagates(
    client: RecordingClient,
    surface: Surface,
    model: Model,
    ingress: Ingress,
    profile: Profile,
    cut: str,
) -> None:
    config = ingress.capabilities.disconnect_propagation
    assert config is not None  # the needs() marker skipped an ingress without it
    reader = _reader(profile, ingress)

    try:
        baseline = _read(reader, config.query)
    except (MetricsError, ValueError) as exc:
        _judge_error(reader, config, exc, "baseline")
    # Not a verdict: a busy count skips below, so this check records the value either way.
    journal.record("baseline_running", baseline, f"at most idle {config.idle:g}", ok=True)
    if baseline > config.idle:
        pytest.skip(
            f"[{SkipClass.REQUIRES_INSTRUMENTATION.value}] the running count reads "
            f"{baseline:g} before the request, above its declared idle {config.idle:g}: other "
            "traffic would hide whether this request stopped; run on an idle deployment"
        )
    journal.record("cut", cut)
    journal.record("max_tokens", config.max_tokens)

    if cut == "non_streaming":
        counted, cut_ok, cut_detail = _cut_non_streaming(
            client, surface, model, ingress, reader, config
        )
    else:
        counted, cut_ok, cut_detail = _cut_stream(
            client, surface, model, ingress, reader, config, cut
        )
    cut_at = time.monotonic()

    journal.record("client_cut", cut_detail, "the client left an unfinished generation", ok=cut_ok)
    if not cut_ok:
        fail(
            "client_cut",
            cut_detail,
            "an unfinished generation to leave; it ended before the cut, with an error or, if "
            "it finished, a budget too small: raise disconnect_propagation.max_tokens",
        )
    _judge_error(reader, config, counted.error, "running count before the cut")
    journal.record(
        "counted_before_cut",
        {"polls": counted.polls, "counted_after_s": counted.reached_s},
        f"above idle {config.idle:g} within {config.counted_within_s:g} s",
        ok=counted.reached_s is not None,
    )
    if counted.reached_s is None:
        fail(
            "counted_before_cut",
            counted.polls,
            f"the declared query to count the request within {config.counted_within_s:g} s; a "
            "request it never counts proves nothing about the cut",
        )

    after = _watch(reader, config, counted=False, within_s=config.idle_within_s)
    _judge_error(reader, config, after.error, "running count after the cut")
    waited = round(time.monotonic() - cut_at, 2)
    journal.record("polls_after_cut", after.polls)
    expected = f"back to idle {config.idle:g} within {config.idle_within_s:g} s of the cut"
    journal.record(
        "time_to_idle",
        after.reached_s if after.reached_s is not None else f"not idle after {waited} s",
        expected,
        ok=after.reached_s is not None,
    )
    if after.reached_s is None:
        fail(
            "time_to_idle",
            {"last": after.polls[-1][1] if after.polls else None, "waited_s": waited},
            f"{expected}; the engine kept the abandoned request running",
        )


def _cut_stream(client, surface, model, ingress, reader, config, cut):
    """Open a stream, hold it until the count includes it, then close it at the cut point."""
    watch: list[_Watch] = []

    def hold() -> None:
        watch.append(_watch(reader, config, counted=True, within_s=config.counted_within_s))

    def output_then_hold(event: Event) -> bool:
        body = event.json()
        if not isinstance(body, dict):
            return False
        chunk = surface.parse_chunk(body)
        if not (chunk.content_delta or chunk.reasoning_delta) or chunk.finish_reason:
            return False
        hold()
        return True

    body = surface.stream_body(model.public_id, max_tokens=config.max_tokens, prompt=PROMPT)
    exchange, transcript = client.stream(
        surface.path,
        json_body=body,
        stop_event=surface.stream_stop,
        close_on_headers=cut == "headers",
        on_open=hold if cut == "headers" else None,
        stop_when=output_then_hold if cut == "first_output" else None,
    )
    check_sse_response(exchange, ingress)
    detail = {
        "events": len(transcript.events),
        "client_closed": transcript.client_closed,
        "terminal_seen": transcript.terminal_seen,
        "closed_after_s": round(exchange.elapsed_s or 0.0, 2),
    }
    return (watch[0] if watch else _Watch()), transcript.client_closed, detail


def _cut_non_streaming(client, surface, model, ingress, reader, config):
    """Send a non-streaming request that the client abandons after `counted_within_s`.

    The request runs on its own thread with that timeout while this one watches the count. The
    timeout is the cut: the client drops the connection with no response read.
    """
    sent: dict[str, Exchange] = {}
    body = surface.minimal_body(model.public_id, max_tokens=config.max_tokens, prompt=PROMPT)

    def send() -> None:
        sent["exchange"] = client.post(
            surface.path, json_body=body, timeout=config.counted_within_s
        )

    worker = threading.Thread(target=send, name="llmdv-disconnect-propagates", daemon=True)
    worker.start()
    watch = _watch(
        reader,
        config,
        counted=True,
        within_s=config.counted_within_s,
        stop=lambda: not worker.is_alive(),
    )
    worker.join()
    exchange = sent["exchange"]
    assert_not_throttled(exchange, ingress)
    detail = {
        "status": exchange.status,
        "transport_error": exchange.transport_error,
        "abandoned_after_s": round(exchange.elapsed_s or 0.0, 2),
    }
    # Only a read timeout is the client leaving; an answer or a refused connection is not.
    cut_ok = exchange.status is None and "Timeout" in (exchange.transport_error or "")
    return watch, cut_ok, detail
