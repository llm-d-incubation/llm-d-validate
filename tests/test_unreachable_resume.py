"""An ingress that stops answering mid-run is given up on, and `--resume` finishes the run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from llmdv.cli.compare_cmd import compare_run
from tests.fakes import SRC, FakeFleet, only_run, profile_yaml
from tests.fleet_fakes import (
    FLEET_CONFIG_YAML,
    LOGS_INGRESS_YAML,
    fake_kubectl,
    fleet_state,
    kubectl_calls,
)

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
    edit: Callable[[str], str] | None = None, kube: dict[str, str] | None = None,
):  # fmt: skip
    profile = tmp_path / "fake.yaml"
    port = fleet.base_url.rsplit(":", 1)[1]
    text = profile_yaml(f"http://fleet.test:{port}", fleet.model)
    if timeouts:
        text = text.replace("    health_path: /health\n", f"    health_path: /health\n{timeouts}\n")
    if model_env is not None:
        text = text.replace("model:\n", "model:\n  public_id_env: RESUME_MODEL\n", 1)
    profile.write_text(edit(text) if edit else text)
    args = [
        "verify", "--profile", str(profile), "--local-output", str(tmp_path / name),
        "--pod-logs", "off", "-m", "openai_chat", *extra,
    ]  # fmt: skip
    env = {
        "PYTHONPATH": str(SRC),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "NO_PROXY": "127.0.0.1,localhost",
        "DIE_AFTER": str(die_after),
        "BACK_AFTER": str(back_after),
    }
    for key in ("SYSTEMROOT", "SystemRoot", "COMSPEC", "ComSpec", "TEMP", "TMP"):
        if key in os.environ:
            env[key] = os.environ[key]
    if model_env is not None:
        env["RESUME_MODEL"] = model_env
    env.update(kube or {})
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


def _outcome(tmp_path: Path, name: str) -> dict:
    return json.loads((only_run(tmp_path / name) / "outcome.json").read_text())


def _given_up(records: list[dict]) -> list[dict]:
    return [r for r in records if "stopped answering" in (r["reason"] or "")]


def test_an_ingress_that_stops_answering_is_given_up_on_and_resume_finishes(tmp_path):
    with FakeFleet() as fleet:
        broken = _verify(tmp_path, fleet, "broken", die_after=HEALTHY_LOOKUPS)
        assert broken.returncode == 6, broken.stderr
        first = _records(tmp_path, "broken")
        assert _given_up(first)
        outcome = _outcome(tmp_path, "broken")
        assert outcome["verification"]["class"] == "interrupted"
        assert [entry["ingress"] for entry in outcome["unreachable"]] == ["fake"]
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
    resumed_outcome = _outcome(tmp_path, "resumed")
    carried = {
        r["nodeid"]
        for r in second
        if r.get("carried_from") == first[0]["run_id"]
        and r["run_id"] == resumed_outcome["run_id"]
        and r["run_id"] != first[0]["run_id"]
    }
    assert carried == passed
    assert resumed_outcome["resumed"] == {"from": first[0]["run_id"], "carried": len(passed)}
    broken_summary = (only_run(tmp_path / "broken") / "summary.md").read_text(encoding="utf-8")
    assert "## unreachable ingress" in broken_summary
    assert "'fake' stopped answering" in broken_summary
    resumed_summary = (only_run(tmp_path / "resumed") / "summary.md").read_text(encoding="utf-8")
    assert f"resumed: from {first[0]['run_id']} ({len(passed)} case(s) carried)" in resumed_summary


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


def test_mixed_transport_errors_and_strike_reset(monkeypatch):
    from types import SimpleNamespace

    from llmdv import plugin, preflight
    from llmdv.http.client import Exchange

    monkeypatch.setattr(preflight, "is_local", lambda _: False)
    monkeypatch.setattr(plugin, "_answers_again", lambda _: False)
    ingress = SimpleNamespace(id="remote", base_url="https://fleet.test:8000")
    cfg = SimpleNamespace(_llmdv_strikes={}, _llmdv_unreachable={})

    # Mixed error sequence:
    # 1. ConnectError        -> strike 1
    # 2. ConnectTimeout      -> strike 2
    # 3. ReadError           -> resets to 0 (server was reached; request may have caused drop)
    # 4. ConnectTimeout      -> strike 1
    # 5. RemoteProtocolError -> resets to 0
    # 6. HTTP 503            -> resets to 0
    # 7. ConnectError        -> strike 1
    # 8. ConnectTimeout      -> strike 2
    # 9. ConnectError        -> strike 3 -> probe fails -> marked unreachable
    sequence = [
        (
            "c1",
            Exchange(
                "POST", "/v1/chat", connection_failed=True, transport_error="ConnectError: DNS"
            ),
        ),
        (
            "c2",
            Exchange(
                "POST",
                "/v1/chat",
                connection_failed=True,
                transport_error="ConnectTimeout: timed out",
            ),
        ),
        (
            "c3",
            Exchange(
                "POST", "/v1/chat", connection_failed=True, transport_error="ReadError: reset"
            ),
        ),
        (
            "c4",
            Exchange(
                "POST",
                "/v1/chat",
                connection_failed=True,
                transport_error="ConnectTimeout: timed out",
            ),
        ),
        (
            "c5",
            Exchange(
                "POST",
                "/v1/chat",
                connection_failed=True,
                transport_error="RemoteProtocolError: eof",
            ),
        ),
        ("c6", Exchange("POST", "/v1/chat", status=503)),
        (
            "c7",
            Exchange(
                "POST", "/v1/chat", connection_failed=True, transport_error="ConnectError: refused"
            ),
        ),
        (
            "c8",
            Exchange(
                "POST",
                "/v1/chat",
                connection_failed=True,
                transport_error="ConnectTimeout: timed out",
            ),
        ),
        (
            "c9",
            Exchange(
                "POST", "/v1/chat", connection_failed=True, transport_error="ConnectError: DNS"
            ),
        ),
    ]
    observed = []
    for case_id, ex in sequence:
        state = {"clients": [SimpleNamespace(exchanges=[ex])]}
        plugin._count_unreachable(cfg, state, ingress, failed=True, case=case_id)
        observed.append((case_id, cfg._llmdv_strikes.get("remote", 0), "unreachable" in state))

    assert observed == [
        ("c1", 1, False),
        ("c2", 2, False),
        ("c3", 0, False),
        ("c4", 1, False),
        ("c5", 0, False),
        ("c6", 0, False),
        ("c7", 1, False),
        ("c8", 2, False),
        ("c9", 3, True),
    ]
    assert cfg._llmdv_unreachable == {"remote": "c9"}


def test_prior_fleet_failure_with_unreachable_ingress_still_exits_6(tmp_path):
    with FakeFleet(abort_finish_reason=True) as fleet:
        result = _verify(tmp_path, fleet, "broken", die_after=HEALTHY_LOOKUPS + 1)
    assert result.returncode == 6, result.stderr
    records = _records(tmp_path, "broken")
    assert any(r["outcome"] == "fail" and not r.get("unreachable") for r in records)
    outcome = _outcome(tmp_path, "broken")
    assert outcome["verification"]["class"] == "interrupted"
    assert [entry["ingress"] for entry in outcome["unreachable"]] == ["fake"]
    assert outcome["unreachable"][0]["cases_before"] >= 1


def test_multi_ingress_continues_other_ingress_when_one_stops_answering(tmp_path):
    with FakeFleet() as dead_fleet, FakeFleet() as healthy_fleet:
        dead_port = dead_fleet.base_url.rsplit(":", 1)[1]
        healthy_port = healthy_fleet.base_url.rsplit(":", 1)[1]
        text_dead = profile_yaml(f"http://fleet.test:{dead_port}", dead_fleet.model)
        text_healthy = profile_yaml(f"http://127.0.0.1:{healthy_port}", healthy_fleet.model)
        # Build a two-ingress profile with `dead` (fleet.test) and `healthy` (127.0.0.1).
        combined = text_dead.replace("  - id: fake\n", "  - id: dead\n").replace(
            "x-request-id: {fake: ignored}",
            "x-request-id: {dead: ignored, healthy: ignored}",
        )
        # Extract the healthy ingress block and splice it in before `headers:`.
        _, healthy_rest = text_healthy.split("ingresses:\n", 1)
        healthy_block = healthy_rest.split("headers:\n", 1)[0].replace(
            "  - id: fake\n", "  - id: healthy\n"
        )
        combined = combined.replace("headers:\n", healthy_block + "headers:\n")
        profile = tmp_path / "two.yaml"
        profile.write_text(combined, encoding="utf-8")

        args = [
            "verify", "--profile", str(profile), "--local-output", str(tmp_path / "multi"),
            "--pod-logs", "off", "-m", "openai_chat",
        ]  # fmt: skip
        env = {
            "PYTHONPATH": str(SRC),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "NO_PROXY": "127.0.0.1,localhost",
            "DIE_AFTER": str(HEALTHY_LOOKUPS),
            "BACK_AFTER": "0",
        }
        for key in ("SYSTEMROOT", "SystemRoot", "COMSPEC", "ComSpec", "TEMP", "TMP"):
            if key in os.environ:
                env[key] = os.environ[key]
        res = subprocess.run(  # noqa: S603 - fixed interpreter and args
            [sys.executable, "-c", CHILD, *args],
            capture_output=True,
            text=True,
            cwd=SRC.parent,
            env=env,
        )
    assert res.returncode == 6, res.stderr
    records = _records(tmp_path, "multi")
    dead_skipped = [r for r in records if r["ingress"] == "dead" and r.get("unreachable")]
    healthy_passed = [r for r in records if r["ingress"] == "healthy" and r["outcome"] == "pass"]
    assert dead_skipped
    assert healthy_passed
    assert not [r for r in records if r["ingress"] == "healthy" and r.get("unreachable")]
    assert [e["ingress"] for e in _outcome(tmp_path, "multi")["unreachable"]] == ["dead"]


def test_resume_finishes_after_hard_kill(tmp_path):
    """A run hard-killed mid-way keeps resume.key and results.jsonl, and --resume finishes it."""
    with FakeFleet(delay_s=0.05) as fleet:
        port = fleet.base_url.rsplit(":", 1)[1]
        profile = tmp_path / "fake.yaml"
        profile.write_text(profile_yaml(f"http://fleet.test:{port}", fleet.model))
        killed_root = tmp_path / "killed"
        args = [
            "verify", "--profile", str(profile), "--local-output", str(killed_root),
            "--pod-logs", "off", "-m", "openai_chat",
        ]  # fmt: skip
        env = {
            "PYTHONPATH": str(SRC),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "NO_PROXY": "127.0.0.1,localhost",
            "DIE_AFTER": str(NEVER_DIES),
            "BACK_AFTER": "0",
        }
        for key in ("SYSTEMROOT", "SystemRoot", "COMSPEC", "ComSpec", "TEMP", "TMP"):
            if key in os.environ:
                env[key] = os.environ[key]
        proc = subprocess.Popen(  # noqa: S603 - fixed interpreter and args
            [sys.executable, "-c", CHILD, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=SRC.parent,
            env=env,
        )
        run_dir: Path | None = None
        passed_before: list[dict] = []
        deadline = time.monotonic() + 30
        try:
            while time.monotonic() < deadline and proc.poll() is None:
                found = list(killed_root.glob("*/results.jsonl"))
                if found:
                    run_dir = found[0].parent
                    rows = []
                    for line in found[0].read_text(encoding="utf-8").splitlines():
                        try:
                            rows.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
                    passed_before = [r for r in rows if r["outcome"] == "pass"]
                    if len(passed_before) >= 2 and (run_dir / "resume.key").is_file():
                        break
                time.sleep(0.05)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate(timeout=10)

        assert proc.returncode != 0
        assert run_dir is not None
        assert (run_dir / "resume.key").is_file()
        assert (
            json.loads((run_dir / "outcome.json").read_text(encoding="utf-8"))["finished"] is None
        )
        assert passed_before

        resumed = _verify(
            tmp_path, fleet, "resumed", die_after=NEVER_DIES,
            extra=("--resume", str(run_dir)),
        )  # fmt: skip
        assert resumed.returncode == 0, resumed.stderr

    second = _records(tmp_path, "resumed")
    assert not [r for r in second if r["outcome"] in ("fail", "error")]
    assert len(second) > len(passed_before)
    resumed_outcome = _outcome(tmp_path, "resumed")
    carried = {
        r["nodeid"]
        for r in second
        if r.get("carried_from") == passed_before[0]["run_id"]
        and r["run_id"] == resumed_outcome["run_id"]
        and r["run_id"] != passed_before[0]["run_id"]
    }
    assert {r["nodeid"] for r in passed_before}.issubset(carried)
    assert resumed_outcome["resumed"] == {
        "from": passed_before[0]["run_id"],
        "carried": len(carried),
    }


def test_job_compare_with_resume_reports_regression_under_new_run_id(tmp_path):
    """Carried rows get the new run_id so `job --compare --resume` compares against the baseline."""
    import pytest

    from tests.fakes import FakeS3, FakeSlack, s3_env

    pytest.importorskip("boto3", reason="the s3 extra is not installed")
    store_uri = "s3://results/nightly"
    profile = tmp_path / "fake.yaml"

    def _run_job(fleet: FakeFleet, store: FakeS3, slack: FakeSlack, work: Path, extra=()):
        profile.write_text(profile_yaml(fleet.base_url, fleet.model), encoding="utf-8")
        args = [
            "job", "--profile", str(profile), "--work-dir", str(work),
            "--remote-output", store_uri, "--pod-logs", "off",
            "-k", "test_chat_basic", *extra,
        ]  # fmt: skip
        env = {
            "PYTHONPATH": str(SRC),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "NO_PROXY": "127.0.0.1,localhost",
            "LLMDV_NOTIFY_WEBHOOK": f"{slack.base_url}/services/x",
            **s3_env(store),
        }
        for key in ("SYSTEMROOT", "SystemRoot", "COMSPEC", "ComSpec", "TEMP", "TMP"):
            if key in os.environ:
                env[key] = os.environ[key]
        return subprocess.run(  # noqa: S603 - fixed interpreter and args
            [sys.executable, "-m", "llmdv.cli.main", *args],
            capture_output=True,
            text=True,
            cwd=SRC.parent,
            env=env,
        )

    # First run: healthy baseline published to store.
    with FakeFleet() as healthy, FakeS3() as store, FakeSlack() as slack:
        first_work = tmp_path / "work1"
        first = _run_job(healthy, store, slack, first_work)
        assert first.returncode == 0, first.stderr
        baseline_dir = next(first_work.glob("*/outcome.json")).parent
        baseline_id = json.loads((baseline_dir / "outcome.json").read_text())["run_id"]

        # Partial earlier run carrying only test_chat_basic (pass) so the second run carries it
        # and executes test_chat_max_tokens against the defective fleet.
        partial = tmp_path / "partial"
        partial.mkdir()
        (partial / "resume.key").write_text((baseline_dir / "resume.key").read_text())
        (partial / "outcome.json").write_text((baseline_dir / "outcome.json").read_text())
        baseline_rows = [
            json.loads(line)
            for line in (baseline_dir / "results.jsonl").read_text().splitlines()
            if line.strip()
        ]
        carried_rows = [
            r
            for r in baseline_rows
            if "test_chat_basic_parses_with_pinned_openai_sdk" not in r["nodeid"]
        ]
        assert carried_rows and len(carried_rows) < len(baseline_rows)
        (partial / "results.jsonl").write_text(
            "\n".join(json.dumps(r) for r in carried_rows) + "\n",
            encoding="utf-8",
        )

        # Second run: same address, defective fleet, --compare --resume partial.
        healthy.abort_finish_reason = True
        second_work = tmp_path / "work2"
        second = _run_job(
            healthy, store, slack, second_work, extra=("--compare", "--resume", str(partial))
        )
        assert second.returncode == 1, second.stderr

    new_dir = next(second_work.glob("*/outcome.json")).parent
    new_outcome = json.loads((new_dir / "outcome.json").read_text())
    assert new_outcome["run_id"] != baseline_id
    assert (new_dir / "comparison.json").is_file()
    assert (new_dir / "comparison.md").is_file()
    comparison_md = (new_dir / "comparison.md").read_text(encoding="utf-8")
    assert "no new regressions" not in comparison_md.lower()
    assert new_outcome["resumed"] == {"from": baseline_id, "carried": len(carried_rows)}
    published_comparisons = [
        k for k in store.order if k.endswith(f"/{new_outcome['run_id']}/comparison.md")
    ]
    assert published_comparisons
    assert (
        f"resumed from {baseline_id}: {len(carried_rows)} case(s) carried"
        in slack.received[-1]["text"]
    )


# --------------------------------------------- resume: live state, log window, chains, compare

KUBE_EXTRA = ("-m", "openai_chat or fleet or contract")


def _fleet_checks(text: str) -> str:
    """Add the config rules and forbidden log signatures of the kubectl double to a profile."""
    cache_reuse = "  cache_reuse: {min_ratio: 0.5, single_replica: true, block_size: 64}\n"
    text = text.replace("capabilities:\n", "capabilities:\n" + cache_reuse, 1)
    text = text.replace(
        "    health_path: /health\n", "    health_path: /health" + LOGS_INGRESS_YAML
    )
    return text + FLEET_CONFIG_YAML


def _since(kube: dict[str, str]) -> set[str]:
    return {
        word for call in kubectl_calls(kube) for word in call if word.startswith("--since-time=")
    }


def _case(records: list[dict], case_id: str) -> list[dict]:
    found = [r for r in records if r["case_id"] == case_id]
    assert found, f"no {case_id} rows"
    return found


def test_resume_reruns_cases_that_read_live_cluster_state(tmp_path):
    with FakeFleet() as fleet:
        kube = fake_kubectl(tmp_path / "bin", fleet_state())
        _verify(
            tmp_path, fleet, "healthy", NEVER_DIES, extra=KUBE_EXTRA,
            edit=_fleet_checks, kube=kube,
        )  # fmt: skip
        first = _records(tmp_path, "healthy")
        assert {r["outcome"] for r in _case(first, "config.settings")} == {"pass"}

        kube = fake_kubectl(tmp_path / "bin", fleet_state(("dev_mode",)))
        resumed = _verify(
            tmp_path, fleet, "resumed", NEVER_DIES,
            extra=(*KUBE_EXTRA, "--resume", str(only_run(tmp_path / "healthy"))),
            edit=_fleet_checks, kube=kube,
        )  # fmt: skip

    assert resumed.returncode == 1, resumed.stderr
    second = _records(tmp_path, "resumed")
    assert "fail" in {r["outcome"] for r in _case(second, "config.settings")}
    live = [r for r in second if r["case_id"].split(".")[0] in ("config", "contract", "logs")]
    assert live and not [r for r in live if r.get("carried_from")]


def test_an_unreachable_ingress_does_not_skip_the_log_scan(tmp_path):
    with FakeFleet() as fleet:
        kube = fake_kubectl(tmp_path / "bin", fleet_state(("validation_stack",)))
        broken = _verify(
            tmp_path, fleet, "broken", HEALTHY_LOOKUPS, extra=KUBE_EXTRA,
            edit=_fleet_checks, kube=kube,
        )  # fmt: skip

    assert broken.returncode == 6, broken.stderr
    records = _records(tmp_path, "broken")
    logs = {r["variant"]: r["outcome"] for r in _case(records, "logs.signatures")}
    assert logs["app=engine/vllm"] == "fail", logs
    assert not _given_up(_case(records, "config.settings"))


def test_chained_resumes_keep_the_first_log_window_and_the_original_run_id(tmp_path):
    with FakeFleet() as fleet:
        names = ("first", "second", "third")
        windows = []
        for index, name in enumerate(names):
            if index:
                time.sleep(1.1)  # the window has one-second resolution
            kube = fake_kubectl(tmp_path / "bin", fleet_state())
            resume = ("--resume", str(only_run(tmp_path / names[index - 1]))) if index else ()
            result = _verify(
                tmp_path, fleet, name, NEVER_DIES, extra=(*KUBE_EXTRA, *resume),
                edit=_fleet_checks, kube=kube,
            )  # fmt: skip
            assert (only_run(tmp_path / name) / "results.jsonl").is_file(), result.stderr
            windows.append(_since(kube))

    assert windows[0] and windows[1] == windows[0] and windows[2] == windows[0]
    first_id = _outcome(tmp_path, "first")["run_id"]
    third = _records(tmp_path, "third")
    assert {r["carried_from"] for r in third if r.get("carried_from")} == {first_id}
    assert _outcome(tmp_path, "third")["resumed"]["from"] == first_id


def test_automatic_baseline_skips_a_run_that_gave_up_on_an_ingress(tmp_path):
    store = (tmp_path / "store").as_uri()
    publish = ("--remote-output", store)
    with FakeFleet() as fleet:
        healthy = _verify(tmp_path, fleet, "healthy", NEVER_DIES, extra=publish)
        time.sleep(1.1)  # run ids sort by their one-second timestamp
        outage = _verify(tmp_path, fleet, "outage", HEALTHY_LOOKUPS, extra=publish)
        assert outage.returncode == 6, outage.stderr
        time.sleep(1.1)
        fleet.abort_finish_reason = True
        resumed = _verify(
            tmp_path, fleet, "resumed", NEVER_DIES,
            extra=("--resume", str(only_run(tmp_path / "outage"))),
        )  # fmt: skip
        assert resumed.returncode == 1, (healthy.stderr, resumed.stderr)

    code, text = compare_run(only_run(tmp_path / "resumed"), store, "fake")
    data = json.loads((only_run(tmp_path / "resumed") / "comparison.json").read_text("utf-8"))
    assert code == 1, text
    assert _outcome(tmp_path, "healthy")["run_id"] in json.dumps(data), text
    assert _outcome(tmp_path, "outage")["run_id"] not in json.dumps(data), text
