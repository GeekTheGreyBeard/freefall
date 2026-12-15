"""The one platform switch: detection, modifiers, units, labels, Linux variants."""
from __future__ import annotations

from freefall import platform as p


def test_detects_the_three_supported_platforms():
    assert p._detect("darwin") == "macos"
    assert p._detect("win32") == "windows"
    assert p._detect("linux") == "linux"
    assert p._detect("linux2") == "linux"
    # Other POSIX systems follow the Linux path, never the macOS one.
    assert p._detect("freebsd14") == "linux"


def test_helpers_match_the_platform(monkeypatch):
    for name, modifier, unit, label, desktop in [
        ("macos", "cmd", "pt", "macOS", "Mac"),
        ("windows", "ctrl", "px", "Windows", "Windows PC"),
        ("linux", "ctrl", "px", "Linux", "Linux desktop"),
    ]:
        monkeypatch.setattr(p, "PLATFORM", name)
        assert p.primary_modifier() == modifier
        assert p.unit() == unit
        assert p.os_label() == label
        assert p.desktop_label() == desktop


def test_linux_planner_prompt_is_not_the_mac_prompt(monkeypatch):
    from freefall.brain import prompt

    monkeypatch.setattr(prompt, "PLATFORM", "linux")
    text = prompt._platform_prompt()
    assert "Linux" in text
    assert "macOS" not in text
    assert "ctrl+l" in text


def test_linux_system_shortcuts_confirm_and_safe_ones_do_not(monkeypatch):
    from freefall.safety import gate

    monkeypatch.setattr(gate, "PLATFORM", "linux")
    for combo in ({"cmd", "l"}, {"control", "option", "forwarddelete"},
                  {"control", "option", "delete"}, {"control", "option", "f5"}):
        assert any(c <= combo for c in gate.LINUX_CONFIRM_COMBOS), combo
    assert {"control", "l"} in gate.LINUX_SAFE_COMBOS
    assert not any(c <= {"control", "l"} for c in gate.LINUX_CONFIRM_COMBOS)


def test_linux_deny_text_catches_system_destruction():
    from freefall.safety.gate import LINUX_DENY_TEXT

    assert LINUX_DENY_TEXT.search("shutdown now")
    assert LINUX_DENY_TEXT.search("mkfs.ext4 /dev/sda1")
    assert LINUX_DENY_TEXT.search("dd if=/dev/zero of=/dev/sda")
    assert not LINUX_DENY_TEXT.search("ls -la")
