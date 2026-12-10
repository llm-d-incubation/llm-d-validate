"""`llmdv preflight` runs verify's preflight alone: same checks, same exit codes, no case."""

from __future__ import annotations

from pathlib import Path

import pytest

from llmdv import preflight
from llmdv.cli.exit_codes import OK, PREFLIGHT, USAGE
from llmdv.cli.main import main
from llmdv.profile import loader
from tests.fakes import FakeFleet, profile_yaml


def _profile(tmp_path: Path, base_url: str, model: str | None = None) -> Path:
    path = tmp_path / "fake.yaml"
    path.write_text(profile_yaml(base_url, model) if model else profile_yaml(base_url))
    return path


@pytest.fixture(autouse=True)
def _in_tmp(tmp_path, monkeypatch):
    # verify writes ./runs by default; preflight must write nothing, and this is where it would.
    monkeypatch.chdir(tmp_path)


def test_a_ready_fleet_exits_0_and_sends_only_the_preflight_probes(tmp_path):
    with FakeFleet() as fleet:
        profile = _profile(tmp_path, fleet.base_url, fleet.model)
        expected = preflight.run(loader.load(profile))
        assert expected.ok
        probes = fleet.posts

        assert main(["preflight", "--profile", str(profile), "--pod-logs", "off"]) == OK
        # The same requests preflight.run sends, and not one case on top of them.
        assert fleet.posts == 2 * probes
    assert not (tmp_path / "runs").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["fake.yaml"]


def test_an_unreachable_ingress_exits_3(tmp_path, capsys):
    # Port 1 is reserved and nothing listens there.
    profile = _profile(tmp_path, "http://127.0.0.1:1")
    assert main(["preflight", "--profile", str(profile)]) == PREFLIGHT
    assert "reachability" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_an_unusable_remote_output_exits_3(tmp_path, capsys):
    with FakeFleet() as fleet:
        profile = _profile(tmp_path, fleet.base_url, fleet.model)
        code = main(
            ["preflight", "--profile", str(profile), "--remote-output", "pvc://results/run/"]
        )
    assert code == PREFLIGHT
    assert "--remote-output scheme 'pvc'" in capsys.readouterr().err


def test_a_writable_remote_output_passes(tmp_path):
    bucket = tmp_path / "bucket"
    bucket.mkdir()
    with FakeFleet() as fleet:
        profile = _profile(tmp_path, fleet.base_url, fleet.model)
        code = main(["preflight", "--profile", str(profile), "--remote-output", f"file://{bucket}"])
    assert code == OK


def test_an_unknown_ingress_is_a_usage_error(tmp_path, capsys):
    profile = _profile(tmp_path, "http://127.0.0.1:1")
    assert main(["preflight", "--profile", str(profile), "--ingress", "nope"]) == USAGE
    assert "--ingress 'nope' is not in profile 'fake'" in capsys.readouterr().err


def test_an_invalid_profile_is_a_usage_error(tmp_path):
    path = tmp_path / "broken.yaml"
    path.write_text("schema: llmdv.profile/1\nname: broken\n")
    assert main(["preflight", "--profile", str(path)]) == USAGE


def test_a_profile_without_a_default_test_set_can_still_be_checked(tmp_path):
    """Preflight selects no cases, so it must not ask for the test set a plain verify needs."""
    with FakeFleet() as fleet:
        path = tmp_path / "fake.yaml"
        path.write_text(
            profile_yaml(fleet.base_url, fleet.model).replace('test_sets: {default: ["*"]}\n', "")
        )
        assert main(["preflight", "--profile", str(path), "--pod-logs", "off"]) == OK
