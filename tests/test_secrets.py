from types import SimpleNamespace

import pytest

from freefall import secrets


def test_wallet_transport(monkeypatch, capsys):
    monkeypatch.setattr(secrets.sys, "platform", "linux")
    calls = []
    value = "fixture only"

    def run(argv, **kwargs):
        calls.append(argv)
        assert value not in " ".join(argv)
        assert argv[-4:] == ["service", "ai.freefall.app", "account", "TEST_KEY"]
        if "store" in argv:
            assert kwargs["input"] == value
        return SimpleNamespace(returncode=0, stdout='aoao 0 1 "/locked"' if "SearchItems" in argv else value)

    monkeypatch.setattr(secrets.subprocess, "run", run)
    secrets.set("TEST_KEY", value)
    assert secrets.has("TEST_KEY")
    assert "SearchItems" in calls[-1]
    assert secrets.get("TEST_KEY") == value
    assert value not in "".join(capsys.readouterr())


def test_wallet_errors_are_private(monkeypatch):
    monkeypatch.setattr(secrets.sys, "platform", "linux")
    monkeypatch.setattr(secrets, "_run", lambda *a: None)
    assert not secrets.has("TEST_KEY")
    assert secrets.get("TEST_KEY") is None
    with pytest.raises(RuntimeError) as error:
        secrets.set("TEST_KEY", "fixture only")
    assert "fixture only" not in str(error.value)
    with pytest.raises(ValueError):
        secrets.set("--option", "fixture only")


def test_mac_read(monkeypatch):
    monkeypatch.setattr(secrets.sys, "platform", "darwin")
    def run(argv):
        assert argv[:2] == ["/usr/bin/security", "find-generic-password"]
        assert argv[-1] == "-w"
        return SimpleNamespace(returncode=0, stdout="fixture\n")
    monkeypatch.setattr(secrets, "_run", run)
    assert secrets.get("TEST_KEY") == "fixture"
