"""An ingress that stops answering mid-run is given up on, and `--resume` finishes the run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.fakes import SRC, FakeFleet, only_run, profile_yaml

# Resolve fleet.test to the fake, failing lookups number DIE_AFTER+1 up to BACK_AFTER (or for
# ever), and probe without waiting.
CHILD = """
import os, socket, sys
real, seen = socket.getaddrinfo, [0]
die_after, back_after = int(os.environ["DIE_AFTER"]), int(os.environ["BACK_AFTER"])
def lookup(host, *args, **kwargs):
    if host in ("fleet.test", b"fleet.test"):
        seen[0] += 1
        if seen[0] > die_after and (not back_after or seen[0] <= back_after):
            raise socket.gaierror(8, "nodename nor servname provided, or not known")
        host = "127.0.0.1"
    return real(host, *args, **kwargs)
socket.getaddrinfo = lookup
from llmdv import plugin
plugin.UNREACHABLE_WAIT_S = 0
from llmdv.cli.main import main
sys.exit(main(sys.argv[1:]))
"""
NEVER_DIES = 10**9
HEALTHY_LOOKUPS = 6  # preflight and the first cases


def _verify(
    tmp_path: Path, fleet: FakeFleet, name: str, die_after: int,
    back_after: int = 0, extra: tuple[str, ...] = (), timeouts: str = "",
    model_env: str | None = None,
):  # fmt: skip
    profile = tmp_path / "fake.yaml"
    port = fleet.base_url.rsplit(":", 1)[1]
    text = profile_yaml(f"http://fleet.test:{port}", fleet.model)
    if timeouts:
        text = text.replace("    health_path: /health\n", f"    health_path: /health\n{timeouts}\n")
    if model_env is not None:
        text = text.replace("model:\n", "model:\n  public_id_env: RESUME_MODEL\n", 1)
    profile.write_text(text)
    args = [
        "verify", "--profile", str(profile), "--local-output", str(tmp_path / name),
        "--pod-logs", "off", "-m", "openai_chat", *extra,
    ]  # fmt: skip
    env = {
        "PYTHONPATH": str(SRC),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "DIE_AFTER": str(die_after),
        "BACK_AFTER": str(back_after),
    }
    if model_env is not None:
        env["RESUME_MODEL"] = model_env
    return subprocess.run(  # noqa: S603 - fixed interpreter and args
        [sys.executable, "-c", CHILD, *args],
        capture_output=True,
        text=True,
        cwd=SRC.parent,
        env=env,
    )


def _records(tmp_path: Path, name: str) -> list[dict]:
    lines = (only_run(tmp_path / name) / "results.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def _given_up(records: list[dict]) -> list[dict]:
    return [r for r in records if "stopped answering" in (r["reason"] or "")]


def test_an_ingress_that_stops_answering_is_given_up_on_and_resume_finishes(tmp_path):
    with FakeFleet() as fleet:
        broken = _verify(tmp_path, fleet, "broken", die_after=HEALTHY_LOOKUPS)
        assert broken.returncode == 1, broken.stderr
        first = _records(tmp_path, "broken")
        assert _given_up(first)
        passed = {r["nodeid"] for r in first if r["outcome"] == "pass"}
        assert passed

        resumed = _verify(
            tmp_path, fleet, "resumed", die_after=NEVER_DIES,
            extra=("--resume", str(only_run(tmp_path / "broken"))),
        )  # fmt: skip
        assert resumed.returncode == 0, resumed.stderr

    second = _records(tmp_path, "resumed")
    assert sorted(r["nodeid"] for r in second) == sorted(r["nodeid"] for r in first)
    assert not [r for r in second if r["outcome"] in ("fail", "error")]
    carried = {r["nodeid"] for r in second if r["run_id"] == first[0]["run_id"]}
    assert carried == passed


def test_a_short_blip_does_not_give_up(tmp_path):
    # Three cases fail to connect, the first probe fails too, and the second one answers.
    with FakeFleet() as fleet:
        _verify(tmp_path, fleet, "run", HEALTHY_LOOKUPS, back_after=HEALTHY_LOOKUPS + 4)
    records = _records(tmp_path, "run")
    assert [r for r in records if r["outcome"] == "fail"]
    assert not _given_up(records)


def test_resume_with_nothing_left_to_run_succeeds(tmp_path):
    with FakeFleet() as fleet:
        _verify(tmp_path, fleet, "clean", die_after=NEVER_DIES, extra=("-k", "test_chat_basic"))
        again = _verify(
            tmp_path, fleet, "again", die_after=NEVER_DIES,
            extra=("-k", "test_chat_basic", "--resume", str(only_run(tmp_path / "clean"))),
        )  # fmt: skip
    assert again.returncode == 0, again.stderr
    assert {r["outcome"] for r in _records(tmp_path, "again")} == {"pass"}


def test_a_server_that_was_reached_is_never_given_up_on(tmp_path):
    # Every generation times out after the connection was made: that stays the fleet's to answer.
    with FakeFleet(delay_s=1.0) as fleet:
        _verify(
            tmp_path, fleet, "slow", die_after=NEVER_DIES,
            timeouts="    timeouts: {connect: 5, request: 0.3, stream_idle: 0.3}",
        )  # fmt: skip
    records = _records(tmp_path, "slow")
    assert len([r for r in records if r["outcome"] == "fail"]) >= 3
    assert not _given_up(records)


def test_reproduce_script_of_a_resumed_run_reruns_everything(tmp_path):
    with FakeFleet() as fleet:
        _verify(tmp_path, fleet, "clean", die_after=NEVER_DIES)
        _verify(
            tmp_path, fleet, "again", die_after=NEVER_DIES,
            extra=("--resume", str(only_run(tmp_path / "clean"))),
        )  # fmt: skip
    script = (only_run(tmp_path / "again") / "reproduce.sh").read_text()
    assert "llmdv verify" in script
    assert "--resume" not in script


def test_resume_refuses_a_run_against_another_address(tmp_path):
    # Both fleets stay up, so that they cannot be given the same port.
    with FakeFleet() as fleet, FakeFleet() as other:
        _verify(tmp_path, fleet, "clean", die_after=NEVER_DIES)
        refused = _verify(
            tmp_path, other, "other", die_after=NEVER_DIES,
            extra=("--resume", str(only_run(tmp_path / "clean"))),
        )  # fmt: skip
    assert refused.returncode == 2, refused.stderr
    assert "different llmdv version, profile or endpoint" in refused.stdout + refused.stderr


def test_resume_refuses_a_run_for_another_model(tmp_path):
    # The profile file is the same both times; only the variable naming the model changes.
    # Preflight is off because a gateway that serves both models would pass it.
    with FakeFleet() as fleet:
        _verify(tmp_path, fleet, "clean", die_after=NEVER_DIES, model_env="")
        refused = _verify(
            tmp_path, fleet, "other", die_after=NEVER_DIES, model_env="another-model",
            extra=("--skip-preflight", "--resume", str(only_run(tmp_path / "clean"))),
        )  # fmt: skip
    assert refused.returncode == 2, refused.stdout + refused.stderr
    assert "different model" in refused.stdout + refused.stderr
