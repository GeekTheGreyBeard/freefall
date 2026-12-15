import json
import sys

import pytest

from freefall import cli, doctor_linux

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux doctor")


def test_json_contract(monkeypatch, capsys):
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-test")
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("OPENAI_API_KEY", "private fixture")
    monkeypatch.setattr(doctor_linux, "_probe", lambda *args: "")
    monkeypatch.setattr(doctor_linux, "_bus", lambda *args: "u 5" if args[-1] == "version" else "")
    assert cli.main(["doctor", "--json"]) == 0
    output = capsys.readouterr().out
    assert "private fixture" not in output
    payload = json.loads(output)
    assert list(payload) == ["checks"]
    rows = {r["id"]: r for r in payload["checks"]}
    assert len(rows) == len(payload["checks"])
    for row in rows.values():
        assert row.keys() - {"fix"} == {"id", "label", "status"}
        assert row["status"] in ("ok", "warn", "fail")
        assert row["status"] == "ok" or row["fix"]
    assert "wayland" in rows["session"]["label"]
    assert "v5" in rows["portal.ScreenCast"]["label"]
    assert rows["key.OPENAI_API_KEY"]["status"] == "ok"
    assert rows["pipewire"]["status"] == "fail"


def test_missing_tools(monkeypatch, capsys):
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", "")
    assert cli.main(["doctor"]) == 0
    output = capsys.readouterr().out
    assert "headless" in output and "at-spi2-core" in output
    assert "Keychain" not in output and "Freefall.app" not in output


def test_monitor_is_not_mic(monkeypatch):
    monkeypatch.setattr(doctor_linux, "_probe", lambda *args: "1 speaker.monitor driver")
    assert not doctor_linux._microphone()


def test_ui_schema(monkeypatch):
    from pathlib import Path

    import jsonschema

    from freefall.config import Config

    monkeypatch.setattr(doctor_linux, "_probe", lambda *args: "")
    path = Path(__file__).resolve().parents[1] / "protocol/ui-control.v1.json"
    schema = json.loads(path.read_text())["$defs"]["DoctorResult"]
    jsonschema.validate({"checks": doctor_linux.checks(Config())}, schema)


def test_piper_needs_voice_metadata_and_player(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    directory = tmp_path / ".local/share/freefall/piper"
    directory.mkdir(parents=True)
    tools = {"piper"}
    monkeypatch.setattr(doctor_linux.shutil, "which", lambda name: name if name in tools else None)
    (directory / "voice.onnx").touch()
    assert not doctor_linux._tts()
    (directory / "voice.onnx.json").touch()
    assert not doctor_linux._tts()
    tools.add("pw-play")
    assert doctor_linux._tts()


@pytest.mark.parametrize("reply, expected", [
    (None, "wallet status unknown"),
    ("aoao 0 0", "not found"),
    ('aoao 0 1 "/locked"', "(wallet)"),
])
def test_wallet_presence_is_distinct_from_probe_failure(monkeypatch, reply, expected):
    from types import SimpleNamespace

    monkeypatch.delenv("TEST_KEY", raising=False)
    monkeypatch.setattr(doctor_linux, "_probe", lambda *args: "")
    monkeypatch.setattr(doctor_linux, "_bus", lambda *args: "ao 0")
    result = SimpleNamespace(returncode=0, stdout=reply) if reply else None
    monkeypatch.setattr(doctor_linux.secrets, "_run", lambda argv: result)
    rows = doctor_linux.checks(SimpleNamespace(key_envs={"test": ["TEST_KEY"]}))
    assert expected in rows[-1]["label"]
    assert rows[-1]["status"] == ("ok" if expected == "(wallet)" else "warn")
