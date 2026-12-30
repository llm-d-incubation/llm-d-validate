import json
import threading

import pytest
import yaml

from llmdv.http.client import RecordingClient
from llmdv.instruments.header_echo import make_server
from tests.fakes import FakeFleet
from tests.test_suites_against_fake import run_suites, write_profile


@pytest.mark.parametrize("disposition", ["forwarded", "stripped", "rewritten"])
@pytest.mark.parametrize("defect", [None, "wrong", "stale", "unconfigured"])
def test_backend_contract(tmp_path, disposition, defect):
    with FakeFleet(header_probe_disposition=disposition, header_probe_defect=defect) as fleet:
        path = write_profile(tmp_path, fleet)
        raw = yaml.safe_load(path.read_text())
        raw["capabilities"] = {
            "header_probe": True,
            "header_rewrites": {"x-llmdv-example": "rewritten"},
        }
        raw["headers"] = {"x-llmdv-example": {"fake": disposition}}
        path.write_text(yaml.safe_dump(raw))
        code, records = run_suites(path, tmp_path / "run", "-k", "test_header_backend_disposition")
    assert code == (0 if defect is None else 1), records
    assert records[0]["outcome"] == ("pass" if defect is None else "fail"), records


def test_echo_backend_reports_only_allowlisted_headers():
    server = make_server("127.0.0.1", 0, ["x-llmdv-example"])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with RecordingClient(f"http://127.0.0.1:{server.server_port}") as client:
            response = client.post(
                "/v1/chat/completions",
                json_body={"model": "llmdv-header-probe"},
                headers={
                    "x-llmdv-probe-id": "a" * 32,
                    "x-llmdv-example": "visible",
                    "Authorization": "Bearer private-value",
                    "Cookie": "private-cookie",
                    "x-unlisted": "private-other",
                },
            )
        assert response.status == 200
        payload = response.response_body
        assert payload["llmdv_header_probe"]["headers"] == {"x-llmdv-example": "visible"}
        assert "private" not in json.dumps(payload)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize(
    "name", ["Authorization", "cookie", "x-api-key", "x-llmdv-probe-id", "bad:name"]
)
def test_credentials_cannot_be_allowlisted(name):
    with pytest.raises(ValueError, match="non-credential"):
        make_server("127.0.0.1", 0, [name])


def _post_to_echo(json_body, headers):
    server = make_server("127.0.0.1", 0, ["x-claude-code-session-id"])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with RecordingClient(f"http://127.0.0.1:{server.server_port}") as client:
            return client.post("/v1/chat/completions", json_body=json_body, headers=headers)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _probe_body(content):
    return {"model": "llmdv-header-probe", "messages": [{"role": "user", "content": content}]}


@pytest.mark.parametrize(
    "content",
    [
        "Reply with ok.\nllmdv-probe-id:" + "b" * 32,
        [
            {"type": "text", "text": "Reply with ok."},
            {"type": "text", "text": "llmdv-probe-id:" + "b" * 32},
        ],
    ],
)
def test_echo_reads_the_probe_id_from_the_prompt_when_the_header_was_dropped(content):
    """A gateway forwarding no client headers drops x-llmdv-probe-id; the prompt still arrives."""
    response = _post_to_echo(_probe_body(content), {"x-claude-code-session-id": "s1"})
    assert response.status == 200
    probe = response.response_body["llmdv_header_probe"]
    assert probe["probe_id"] == "b" * 32
    assert probe["headers"] == {"x-claude-code-session-id": "s1"}


def test_echo_prefers_the_probe_id_header():
    response = _post_to_echo(
        _probe_body("llmdv-probe-id:" + "b" * 32), {"x-llmdv-probe-id": "a" * 32}
    )
    assert response.status == 200
    assert response.response_body["llmdv_header_probe"]["probe_id"] == "a" * 32


@pytest.mark.parametrize(
    "content", ["no probe id here", "llmdv-probe-id:" + "z" * 32, "llmdv-probe-id:" + "a" * 31]
)
def test_echo_refuses_a_request_without_a_valid_probe_id(content):
    response = _post_to_echo(_probe_body(content), {})
    assert response.status == 400
