import json
import socket
import threading
from pathlib import Path

import pytest

from freefall_ui.fake_server import FakeServer
from freefall_ui.protocol import ControlClient, ProtocolError, default_socket_path, scrub


def test_socket_path_matches_the_daemon(monkeypatch):
    monkeypatch.delenv("FREEFALL_UI_SOCKET", raising=False)
    monkeypatch.delenv("FREEFALL_CONTROL_SOCK", raising=False)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setenv("USER", "ada")
    assert default_socket_path() == Path("/tmp/freefall-ada/control.sock")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    assert default_socket_path() == Path("/run/user/1000/freefall/control.sock")
    monkeypatch.setenv("FREEFALL_CONTROL_SOCK", "/tmp/from-control.sock")
    monkeypatch.setenv("FREEFALL_UI_SOCKET", "/tmp/from-ui.sock")
    assert default_socket_path() == Path("/tmp/from-ui.sock")


def test_roundtrip_and_events(tmp_path):
    server = FakeServer(tmp_path / "control.sock")
    server.start()
    client = ControlClient(server.path)
    try:
        client.connect()
        hello = client.request("hello", {"client": "freefall-ui", "version": "0.1.0"})
        assert hello["backend_version"] == "fake-0.1.0"
        assert hello["session_type"] in {"wayland", "x11"}
        assert "capture" in hello["capabilities"]
        client.request("subscribe", {})
        events = client.drain(0.4)
        assert any(event.event == "state" and event.data["state"] == "idle" for event in events)
        status = client.request("status")
        assert status["brain"] == "up"
        doctor = client.request("doctor")
        assert doctor["checks"][0]["status"] == "ok"
        granted = client.request("permissions.request", {"kind": "screencast"})
        assert granted["granted"] is True
        with pytest.raises(ProtocolError) as caught:
            client.request("permissions.request", {"kind": "camera"})
        assert caught.value.code == "bad_request"
        started = client.request("session.start", {"text": "scroll down", "mode": "dry-run"})
        assert started["session_id"]
        burst = client.drain(0.4)
        names = {event.event for event in burst}
        assert {"state", "pointer.cue", "ink", "label", "say", "task"} <= names
        client.request("ptt.down")
        client.request("ptt.up")
        speech = client.drain(0.4)
        finals = [event.data["text"] for event in speech if event.event == "transcript" and event.data.get("final")]
        assert "scroll down" in finals
        client.request("session.stop")
        stopped = client.drain(0.4)
        assert any(event.data.get("state") == "stopped" for event in stopped if event.event == "state")
    finally:
        client.close()
        server.stop()


def test_secrets_are_not_stored_or_traced(tmp_path):
    server = FakeServer(tmp_path / "control.sock")
    server.start()
    client = ControlClient(server.path)
    secret = "sk-test-not-a-real-key"
    try:
        client.connect()
        result = client.request("secrets.set", {"name": "OPENAI_API_KEY", "value": secret})
        assert result == {"present": True}
        assert client.request("secrets.has", {"name": "OPENAI_API_KEY"}) == {"present": True}
        assert secret not in server.secret_names
        assert secret not in repr(server.settings)
        assert all(secret not in repr(params) for _method, params in client.trace)
        saved = [params for method, params in client.trace if method == "secrets.set"]
        assert saved[0]["value"] == "<redacted>"
        empty = client.request("secrets.set", {"name": "OPENAI_API_KEY", "value": ""})
        assert empty == {"present": False}
    finally:
        client.close()
        server.stop()


def test_settings_and_apps_and_confirm(tmp_path):
    server = FakeServer(tmp_path / "control.sock")
    server.start()
    client = ControlClient(server.path)
    try:
        client.connect()
        client.request("permissions.request", {"kind": "screencast"})
        client.request("settings.set", {"key": "mode_default", "value": "background"})
        got = client.request("settings.get", {})
        assert got["settings"]["mode_default"] == "background"
        client.request("settings.set", {"key": "private_default", "value": "true"})
        got = client.request("settings.get", {})
        assert got["settings"]["private_default"] is True
        with pytest.raises(ProtocolError):
            client.request("settings.set", {"key": "confirm_risky", "value": "true"})
        apps = client.request("apps.list")
        assert any(app["name"] == "kate" for app in apps["apps"])
        client.request("session.start", {"text": "send the note", "mode": "drive"})
        events = client.drain(0.4)
        confirm = next(event for event in events if event.event == "confirm.request")
        client.request("confirm.reply", {"confirm_id": confirm.data["confirm_id"], "approved": False})
        client.request("task.action", {"task_id": "1", "action": "finish", "title": "send the note"})
        with pytest.raises(ProtocolError):
            client.request("nope", {})
    finally:
        client.close()
        server.stop()


def test_malformed_line_is_skipped_and_timeout(tmp_path):
    path = tmp_path / "raw.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)
    client = ControlClient(path)
    client.connect(timeout=2)
    conn, _ = listener.accept()

    def serve():
        line = b""
        while b"\n" not in line:
            line += conn.recv(4096)
        message = json.loads(line.decode())
        conn.sendall(b"this is not json\n")
        body = json.dumps({"id": message["id"], "ok": True, "result": {"backend_version": "raw"}}) + "\n"
        conn.sendall(body.encode())

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert client.request("hello", {}, timeout=2)["backend_version"] == "raw"
    thread.join(2)
    # A second request against a socket that stays quiet times out.
    with pytest.raises(ProtocolError) as caught:
        client.request("status", {}, timeout=0.2)
    assert caught.value.code == "timeout"
    client.close()
    conn.close()
    listener.close()


def test_scrub_hides_token_shapes():
    assert "sk-" not in scrub("failed with sk-abcdefghijklmnop")
    assert "[redacted]" in scrub("AIzaSyDUMMYKEYVALUE12")
