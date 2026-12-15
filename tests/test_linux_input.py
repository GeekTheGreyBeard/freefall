"""Linux input tests. The only real injection target is a new, private Xvfb."""
from __future__ import annotations

import os
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from freefall.act.backend import make_input_backend
from freefall.act.events import OSEvent
from freefall.act.interrupt import UserInputMonitor
from freefall.act.linux import LinuxBackend
from freefall.safety.killswitch import KillSwitch

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")


def test_backend_is_lazy(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("opened an input device")

    monkeypatch.setattr(subprocess, "Popen", unexpected)
    dry = make_input_backend(False)
    dry.post(OSEvent("key_down", key="cmd"))
    assert len(dry.posted) == 1
    backend = make_input_backend(True)
    assert isinstance(backend, LinuxBackend)
    backend.close()
    with pytest.raises(RuntimeError, match="ended"):
        backend.post(OSEvent("key_up", key="cmd"))


def test_missing_helper_is_reported_without_killing_dry_run(monkeypatch):
    from freefall.act import interrupt_linux

    def missing(mode):
        raise RuntimeError("missing helper")

    monkeypatch.setattr(interrupt_linux, "_open", missing)
    switch = KillSwitch()
    monitor = UserInputMonitor(switch).start()
    monitor.stop()
    assert "missing helper" in monitor.error
    assert not switch.stopped


def test_monitor_edges(monkeypatch):
    from freefall.act import interrupt_linux

    def fake(mode):
        assert mode == "--monitor"
        return subprocess.Popen(
            [sys.executable, "-c", "print('activity'); print('stop')"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
        )

    monkeypatch.setattr(interrupt_linux, "_open", fake)
    switch = KillSwitch()
    calls = []
    monitor = UserInputMonitor(switch, calls.append, lambda: calls.append("stop")).start()
    monitor._thread.join(timeout=1)
    monitor.stop()
    assert not monitor.error
    assert switch.stopped
    assert calls == ["activity", "stop"]


@pytest.fixture
def isolated_x11(monkeypatch):
    binary = Path(__file__).resolve().parents[1] / "clients/target/debug/freefall-input"
    if not binary.exists() or not shutil.which("Xvfb"):
        pytest.skip("build freefall-input and install Xvfb for the fixture")
    from freefall.act import linux

    monkeypatch.setattr(linux, "_helper", lambda: str(binary))
    with subprocess.Popen(
        ["Xvfb", "-displayfd", "1", "-nolisten", "tcp", "-screen", "0", "640x480x24"],
        stdout=subprocess.PIPE,
    ) as xvfb:
        try:
            assert select.select([xvfb.stdout], [], [], 3)[0]
            number = xvfb.stdout.readline().strip()
            assert number.isdigit() and xvfb.poll() is None
            screen = ":" + number.decode()
            assert screen != os.getenv("DISPLAY")
            monkeypatch.setenv("DISPLAY", screen)
            monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
            monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
            yield screen
        finally:
            xvfb.terminate()
            xvfb.wait(timeout=2)


def test_xtest_fixture(isolated_x11):
    tk = pytest.importorskip("tkinter")
    root = tk.Tk(screenName=isolated_x11)
    root.geometry("300x100+10+10")
    entry = tk.Entry(root)
    entry.pack(fill="both", expand=True)
    clicked = []
    entry.bind("<ButtonPress-1>", lambda e: clicked.append(True))
    root.update()
    entry.focus_force()
    root.update()
    backend = make_input_backend(True)
    monitor = UserInputMonitor(KillSwitch()).start()
    try:
        assert not monitor.error
        for kind in ["mouse_move", "mouse_down", "mouse_up"]:
            backend.post(OSEvent(kind, x=50, y=50))
            root.update()
        backend.post(OSEvent("unicode", text="Hello!"))
        root.update()
        assert clicked == [True]
        assert entry.get() == "Hello!"
        time.sleep(0.08)
        assert not monitor.killswitch.stopped and not monitor.user_events
    finally:
        backend.close()
        monitor.stop()
        root.destroy()
