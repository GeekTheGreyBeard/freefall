import sys

import pytest
from PIL import Image

if not sys.platform.startswith("linux"):
    pytest.skip("Linux capture", allow_module_level=True)

from freefall.capture import backends, displays, displays_linux, linux


def test_wayland_wins_over_xwayland(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-test")
    assert isinstance(backends.make_backend(), linux.WaylandBackend)
    for prefer, exclude in [("auto", ["private"]), ("mss", None), ("sck", None)]:
        with pytest.raises(backends.CaptureError):
            backends.make_backend(prefer, exclude)
    monkeypatch.delenv("WAYLAND_DISPLAY")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert isinstance(backends.make_backend(), backends.MSSBackend)


def test_layout(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(displays_linux, "layout", lambda: [(0, 0, 4, 2, 2), (-2, 1, 2, 4, 1)])
    primary, left = displays.list_displays()
    assert primary.is_main and primary.scale == 2 and left.x == -2
    canvas = linux.compose([-2, 0, 6, 5], [[0, 0, 4, 2], [-2, 1, 2, 4]],
                           [Image.new("RGB", (8, 4), "red"), Image.new("RGB", (2, 4), "blue")])
    assert canvas.getpixel((0, 0)) == (0, 0, 0)
    assert canvas.getpixel((1, 4)) == (0, 0, 255)
    assert canvas.getpixel((5, 1)) == (255, 0, 0)


def test_private_identity_and_coverage():
    props = {"position": (10, 20), "size": (30, 40)}
    rect = [10, 20, 30, 40]
    private = {"pid": 1, "keep": [rect]}
    for pid in (None, 2):
        with pytest.raises(RuntimeError):
            linux.validate([(1, dict(props, pid=pid))], private)
    assert linux.validate([(1, dict(props, pid=1))], private) == [rect]
    with pytest.raises(RuntimeError):
        linux.validate([(1, props)], {"required": [rect, [0, 0, 10, 10]]})


def test_restore_rotation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    linux.token("monitor", "first")
    linux.token("other", "untouched")
    linux.token("monitor", "second")
    assert linux.token("monitor") == "second"
    assert linux.token("other") == "untouched"
    assert (tmp_path / "freefall/portal-tokens.json").stat().st_mode & 0o777 == 0o600


def test_kde_unified_stream_and_lost_session():
    desktop = [-100, 0, 400, 300]
    request = {"region": [0, 0, 300, 300], "desktop": desktop, "required": [[0, 0, 300, 300]]}
    assert linux.validate([(4, {"size": (400, 300)})], request) == [desktop]
    with pytest.raises(RuntimeError):
        linux.validate([(4, {"size": (100, 300)})], request)


def test_denial_does_not_reopen_picker(monkeypatch):
    calls = []

    def denied(*args, **kwargs):
        calls.append(1)
        raise OSError("denied")

    monkeypatch.setattr(linux.subprocess, "Popen", denied)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(displays_linux, "layout", lambda: [(0, 0, 10, 10, 1)])
    backend = backends.make_backend()
    for _ in range(2):
        with pytest.raises(backends.CaptureError, match="denied"):
            backend.grab(displays.list_displays()[0], 100)
    assert len(calls) == 1


def test_private_stream_closure_and_padding():
    from unittest.mock import Mock

    portal = linux.Portal.__new__(linux.Portal)
    portal.closed = False
    portal.bus = Mock()
    portal.bus.is_closed.return_value = False
    portal.glib = Mock()
    portal.glib.MainContext.default.return_value.pending.return_value = False
    portal.gst = Mock(SECOND=1, MessageType=Mock(ERROR=1, EOS=2))
    portal.streams = [(7, {"pid": 9, "position": (1, 1), "size": (1, 1)})]
    pipe = Mock()
    pipe.get_bus.return_value.pop_filtered.return_value = None
    sample = pipe.get_by_name.return_value.emit.return_value
    sample.get_caps.return_value.get_structure.return_value.get_value.return_value = 1
    sample.get_buffer.return_value.extract_dup.return_value = bytes([255, 0, 0, 0])
    portal.pipes = [(pipe, 0)]
    request = {"region": [0, 0, 3, 3], "pid": 9, "keep": [[1, 1, 1, 1]]}
    image = portal.grab(request)
    assert image.getpixel((1, 1)) == (255, 0, 0)
    assert image.getpixel((0, 0)) == (0, 0, 0)
    portal.on_close()
    with pytest.raises(RuntimeError, match="stopped"):
        portal.grab(request)
    assert pipe.get_by_name.return_value.emit.call_count == 1


@pytest.mark.parametrize("private,disconnect,repeat", [
    (True, True, False), (False, True, True), (False, False, False),
])
def test_pipewire_disconnect_policy(private, disconnect, repeat):
    from unittest.mock import Mock

    source = Mock()
    source.find_property.side_effect = lambda name: name != "on-disconnect" or disconnect
    linux.configure_source(source, private)
    expected = {"on-disconnect": "error"} if disconnect else {}
    if repeat:
        expected["keepalive-time"] = 250
    assert dict(call.args for call in source.set_property.call_args_list) == expected


def test_disconnect_during_sample_discards_frame():
    from unittest.mock import Mock

    portal = linux.Portal.__new__(linux.Portal)
    portal.closed = False
    portal.bus = Mock()
    portal.bus.is_closed.return_value = False
    portal.glib = Mock()
    portal.glib.MainContext.default.return_value.pending.return_value = False
    portal.gst = Mock(SECOND=1, MessageType=Mock(ERROR=1, EOS=2))
    portal.streams = [(7, {"size": (1, 1)})]
    pipe = Mock()
    pipe.get_bus.return_value.pop_filtered.side_effect = [None, object()]
    sample = pipe.get_by_name.return_value.emit.return_value
    sample.get_caps.return_value.get_structure.return_value.get_value.return_value = 1
    sample.get_buffer.return_value.extract_dup.return_value = bytes(4)
    portal.pipes = [(pipe, 0)]
    for _ in range(2):
        with pytest.raises(RuntimeError, match="stopped"):
            portal.grab({"region": [0, 0, 1, 1]})
    assert pipe.get_by_name.return_value.emit.call_count == 1


@pytest.mark.parametrize("private", [True, False])
def test_only_monitor_grants_are_restored_and_rotated(monkeypatch, private):
    from unittest.mock import Mock, call

    gi = Mock()
    gi.repository.GLib.Variant.side_effect = lambda kind, value: value
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", gi.repository)
    token = Mock(return_value="old")
    monkeypatch.setattr(linux, "token", token)
    request = Mock(side_effect=[
        {"session_handle": "/session"}, {},
        {"streams": [(7, {"source_type": 2 if private else 1})], "restore_token": "new"},
    ])
    monkeypatch.setattr(linux.Portal, "request", request)
    linux.Portal(private)
    options = request.call_args_list[1].args[-1]
    if private:
        token.assert_not_called()
        assert options == {"types": 2, "multiple": False, "persist_mode": 0}
    else:
        assert options["restore_token"] == "old" and options["persist_mode"] == 2
        assert token.call_args_list == [call("screencast-monitor"), call("screencast-monitor", "new")]


def test_closed_before_first_frame_never_connects():
    from unittest.mock import Mock

    portal = linux.Portal.__new__(linux.Portal)
    portal.glib = Mock()
    portal.glib.MainContext.default.return_value.pending.return_value = False
    portal.streams = [(7, {"size": (1, 1)})]
    portal.pipes = []
    portal.connect = Mock()
    portal.on_close()
    with pytest.raises(RuntimeError, match="stopped"):
        portal.grab({"region": [0, 0, 1, 1]})
    portal.connect.assert_not_called()


def test_closure_during_encoding_withholds_jpeg(monkeypatch, capsys):
    import io
    from unittest.mock import Mock

    portal = Mock()
    portal.binding = (42, 100)
    portal.grab.return_value = Image.new("RGB", (1, 1))
    portal.alive.side_effect = RuntimeError("Screen sharing stopped")
    monkeypatch.setattr(linux, "Portal", lambda private, binding: portal)
    monkeypatch.setattr(sys, "stdin", Mock(buffer=io.BytesIO(b'{"pid": 42, "start_time": 100}\n')))
    linux.worker()
    assert capsys.readouterr().out == "error Screen sharing stopped\n"
    portal.close.assert_called_once()


@pytest.mark.parametrize("loss", ["session", "bus", "timeout"])
def test_stalled_stream_checks_for_revocation(monkeypatch, loss):
    from unittest.mock import Mock

    portal = linux.Portal.__new__(linux.Portal)
    portal.closed = False
    portal.bus = Mock()
    portal.bus.is_closed.return_value = False
    portal.glib = Mock()
    portal.glib.MainContext.default.return_value.pending.return_value = False
    portal.gst = Mock(SECOND=1_000_000_000, MessageType=Mock(ERROR=1, EOS=2))
    portal.streams = [(7, {"pid": 9, "position": (0, 0), "size": (1, 1)})]
    pipe = Mock()
    pipe.get_bus.return_value.pop_filtered.return_value = None
    portal.pipes = [(pipe, 0)]
    clock = Mock(return_value=0)
    monkeypatch.setattr(linux, "time", Mock(monotonic=clock))

    def stalled(signal, timeout):
        assert signal == "try-pull-sample" and timeout == 50_000_000
        if loss == "session":
            portal.on_close()
        elif loss == "bus":
            portal.bus.is_closed.return_value = True
        else:
            clock.return_value = 5

    sink = pipe.get_by_name.return_value
    sink.emit.side_effect = stalled
    with pytest.raises(RuntimeError, match="No PipeWire frame" if loss == "timeout" else "stopped"):
        portal.grab({"region": [0, 0, 1, 1], "pid": 9, "keep": [[0, 0, 1, 1]]})
    assert sink.emit.call_count == 1


def test_target_exit_stops_pending_picker_and_stalled_stream():
    import os
    from pathlib import Path
    import subprocess
    from unittest.mock import Mock

    # Leave the child unreaped until after the check. PID and start time
    # still match, but a queued frame must no longer be delivered.
    with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                          stdin=subprocess.PIPE) as child:
        ticks = int(Path(f"/proc/{child.pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[19])
        portal = linux.Portal.__new__(linux.Portal)
        portal.binding = (child.pid, ticks)
        portal.closed = False
        portal.pending_loop = Mock()
        assert portal.check_target()
        assert not linux.target_alive(child.pid, ticks + 1)
        child.stdin.close()
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        assert not portal.check_target()
        portal.pending_loop.quit.assert_called_once()
        assert portal.closed
    assert not linux.target_alive(child.pid, ticks)


def test_private_worker_rejects_changed_process_before_grab(monkeypatch, capsys):
    import io
    from unittest.mock import Mock

    portal = Mock(binding=(42, 99))
    monkeypatch.setattr(linux, "Portal", lambda private, binding: portal)
    monkeypatch.setattr(sys, "stdin", Mock(buffer=io.BytesIO(b'{"pid": 42, "start_time": 100}\n')))
    linux.worker()
    assert capsys.readouterr().out == "error Capture scope changed\n"
    portal.grab.assert_not_called()


def test_idle_worker_stops_on_target_exit_without_another_request():
    import os
    from pathlib import Path
    import subprocess
    import threading
    from unittest.mock import Mock

    portal = linux.Portal.__new__(linux.Portal)
    portal.glib = Mock()
    portal.glib.MainContext.default.return_value.pending.return_value = False
    portal.closed = False
    with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                          stdin=subprocess.PIPE) as child:
        ticks = int(Path(f"/proc/{child.pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[19])
        portal.binding = (child.pid, ticks)
        assert portal.check_target()
        child.stdin.close()
        child.wait(timeout=2)

    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as reader, os.fdopen(write_fd, "wb") as writer:
        # Wake a broken worker with EOF so the regression cannot hang CI.
        watchdog = threading.Timer(2, writer.close)
        watchdog.start()
        try:
            with pytest.raises(RuntimeError, match="stopped"):
                linux.wait_for_request(portal, reader)
            assert portal.closed
        finally:
            watchdog.cancel()
            watchdog.join()
