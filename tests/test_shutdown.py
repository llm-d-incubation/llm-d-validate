"""Shutdown after a stop request: repeated signals, and a verify child that will not stop."""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from llmdv.cli import job_cmd, verify_cmd
from llmdv.cli.exit_codes import INTERRUPTED
from llmdv.cli.main import build_parser
from llmdv.output import remote
from llmdv.results.record import ResultRecord, ResultsWriter
from tests.fakes import only_run, profile_yaml

# A child that ignores SIGTERM, as a verify stuck in finalization does in effect.
IGNORES_SIGTERM = """
import signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
open(sys.argv[1], "w").close()
time.sleep(120)
"""

# A child that stops on SIGTERM, a little later, with verify's interrupted exit.
STOPS_ON_SIGTERM = """
import signal, sys, time
def stop(signum, frame):
    time.sleep(0.2)
    sys.exit(6)
signal.signal(signal.SIGTERM, stop)
open(sys.argv[1], "w").close()
time.sleep(120)
"""


@pytest.fixture(autouse=True)
def restore_signals():
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    yield
    for sig, handler in saved.items():
        signal.signal(sig, handler)
    verify_cmd._SIGNALLED.clear()


def job_args(budget: float, grace: float):
    args, _ = build_parser().parse_known_args(
        ["job", "--profile", "p.yaml", "--budget", str(budget), "--stop-grace", str(grace)]
    )
    args.remote_output = None
    return args


def fake_verify(monkeypatch, tmp_path: Path, script: str) -> None:
    """Make `_verify` start `script` instead of verify, and return once it is ready for signals."""
    popen = subprocess.Popen
    ready = tmp_path / "ready"

    def start(command):
        child = popen([sys.executable, "-c", script, str(ready)])  # noqa: S603 -- fixed script
        deadline = time.monotonic() + 30
        while not ready.exists():
            if child.poll() is not None or time.monotonic() > deadline:
                child.kill()
                pytest.fail("the fake verify did not start")
            time.sleep(0.01)
        return child

    monkeypatch.setattr(job_cmd.subprocess, "Popen", start)


class Signaller(threading.Thread):
    """Send SIGTERM to this process every `every` seconds until stopped, like a repeated stop."""

    def __init__(self, every: float):
        super().__init__(daemon=True)
        self.every = every
        self.first: float | None = None
        self.done = threading.Event()

    def run(self) -> None:
        while not self.done.is_set():
            if self.first is None:
                self.first = time.monotonic()
            os.kill(os.getpid(), signal.SIGTERM)
            self.done.wait(self.every)

    def stop(self) -> None:
        self.done.set()
        self.join()


def test_a_child_that_ignores_the_budget_stop_is_killed_after_the_grace(
    tmp_path, monkeypatch, caplog
):
    fake_verify(monkeypatch, tmp_path, IGNORES_SIGTERM)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="llmdv"):
        code = job_cmd._verify(job_args(budget=0.2, grace=0.5), tmp_path, [])

    assert code == 137
    assert time.monotonic() - started < 20
    assert "the run budget of 0s is spent; stopping the run" in caplog.text
    assert "verify did not stop within 0s of being asked to; killing it" in caplog.text


def test_repeated_signals_do_not_hold_the_grace_open(tmp_path, monkeypatch, caplog):
    """The grace runs from the first stop request; later ones are passed on, not restarted."""
    fake_verify(monkeypatch, tmp_path, IGNORES_SIGTERM)
    # A signal sent before `_verify` installs its handler must not stop the test process.
    signal.signal(signal.SIGTERM, lambda *a: None)
    signaller = Signaller(every=0.1)
    with caplog.at_level(logging.WARNING, logger="llmdv"):
        signaller.start()
        try:
            code = job_cmd._verify(job_args(budget=600, grace=1.0), tmp_path, [])
            finished = time.monotonic()
        finally:
            signaller.stop()

    assert code == 137
    # Ten signals a second for the whole wait; restarting the grace on each would never end it.
    assert finished - signaller.first < 15
    assert "killing it" in caplog.text
    assert "run budget" not in caplog.text


def test_a_child_that_stops_within_the_grace_keeps_its_exit_code(tmp_path, monkeypatch, caplog):
    fake_verify(monkeypatch, tmp_path, STOPS_ON_SIGTERM)
    signal.signal(signal.SIGTERM, lambda *a: None)
    signaller = Signaller(every=0.5)
    with caplog.at_level(logging.WARNING, logger="llmdv"):
        signaller.start()
        try:
            code = job_cmd._verify(job_args(budget=600, grace=60), tmp_path, [])
        finally:
            signaller.stop()

    assert code == INTERRUPTED
    assert "killing it" not in caplog.text


def test_the_stop_grace_reads_its_environment_variable(monkeypatch):
    monkeypatch.setenv("LLMDV_STOP_GRACE", "12")
    args, _ = build_parser().parse_known_args(["job", "--profile", "p.yaml"])
    assert args.stop_grace == 12


def test_only_the_first_signal_interrupts_verify():
    verify_cmd._SIGNALLED.clear()
    with pytest.raises(KeyboardInterrupt):
        verify_cmd._interrupt(signal.SIGINT, None)
    # A second Ctrl-C while the run unwinds returns, so recording what finished goes on.
    verify_cmd._interrupt(signal.SIGINT, None)
    verify_cmd._interrupt(signal.SIGTERM, None)


def test_a_second_ctrl_c_cuts_neither_log_collection_nor_publication(tmp_path, monkeypatch):
    profile = tmp_path / "profile.yaml"
    profile.write_text(profile_yaml("http://127.0.0.1:9", "fake"))
    root = tmp_path / "runs"
    archive = tmp_path / "archive"
    args = build_parser().parse_args(
        [
            "verify", "--profile", str(profile), "--local-output", str(root),
            "--pod-logs", "off", "--skip-preflight", "--remote-output", archive.as_uri(),
        ]
    )  # fmt: skip
    args.pytest_args = []
    monkeypatch.setattr(verify_cmd.log_setup, "configure", lambda **kwargs: None)
    monkeypatch.setattr(verify_cmd.log_setup, "close_run_log", lambda: None)
    reached: list[str] = []

    def run_pytest(argv, **kwargs):
        run_dir = Path(argv[argv.index("--llmdv-run-dir") + 1])
        writer = ResultsWriter(run_dir / "results.jsonl")
        writer.append(
            ResultRecord(
                run_id=argv[argv.index("--llmdv-run-id") + 1],
                nodeid="test_pass",
                outcome="pass",
                profile="fake",
                case_id="fake.pass",
                ingress="fake",
            )
        )
        writer.close()
        # The first Ctrl-C, which pytest catches and reports as an interrupted session.
        try:
            os.kill(os.getpid(), signal.SIGINT)
        except KeyboardInterrupt:
            return 2
        pytest.fail("the first Ctrl-C did not interrupt the run")

    def collect_logs(*args, **kwargs):
        os.kill(os.getpid(), signal.SIGINT)
        reached.append("collection")

    deliver = remote.deliver

    def deliver_after_signals(*args, **kwargs):
        os.kill(os.getpid(), signal.SIGINT)
        os.kill(os.getpid(), signal.SIGTERM)
        reached.append("publication")
        return deliver(*args, **kwargs)

    monkeypatch.setattr(verify_cmd, "_run_pytest", run_pytest)
    monkeypatch.setattr(verify_cmd, "_collect_logs", collect_logs)
    monkeypatch.setattr(verify_cmd, "deliver", deliver_after_signals)

    assert verify_cmd.cmd_verify(args) == INTERRUPTED
    assert reached == ["collection", "publication"]
    outcome = json.loads((only_run(root) / "outcome.json").read_text())
    assert outcome["verification"]["class"] == "interrupted"
    assert outcome["verification"]["counts"] == {"pass": 1}
    assert outcome["publication"]["status"] == "published"
    assert (archive / "fake" / outcome["run_id"] / "MANIFEST.json").is_file()


# A child that takes about a second to stop after SIGTERM, like verify finishing its stop.
STOPS_SLOWLY_ON_SIGTERM = """
import signal, sys, time
def stop(signum, frame):
    time.sleep(1.0)
    sys.exit(6)
signal.signal(signal.SIGTERM, stop)
open(sys.argv[1], "w").close()
time.sleep(120)
"""


def test_a_signal_just_before_the_budget_ends_still_gets_the_grace(tmp_path, monkeypatch, caplog):
    """The deadline computed before the wait is the budget's; the signal starts the grace."""
    fake_verify(monkeypatch, tmp_path, STOPS_SLOWLY_ON_SIGTERM)
    signal.signal(signal.SIGTERM, lambda *a: None)

    def stop_soon() -> None:
        time.sleep(1.8)
        os.kill(os.getpid(), signal.SIGTERM)

    sender = threading.Thread(target=stop_soon, daemon=True)
    with caplog.at_level(logging.WARNING, logger="llmdv"):
        sender.start()
        code = job_cmd._verify(job_args(budget=2, grace=60), tmp_path, [])
        sender.join()

    assert code == INTERRUPTED
    assert "killing it" not in caplog.text
