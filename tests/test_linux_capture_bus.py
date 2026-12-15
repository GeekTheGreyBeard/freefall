"""Exercise portal disappearance on a private bus without touching desktop services."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest import skipUnless


def check_owner_loss():
    import runpy
    from unittest.mock import Mock

    from gi.repository import Gio, GLib

    capture = runpy.run_path("src/freefall/capture/linux.py")
    portal_type = capture["Portal"]
    flags = Gio.DBusConnectionFlags
    service = Gio.DBusConnection.new_for_address_sync(
        os.environ["DBUS_SESSION_BUS_ADDRESS"],
        flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)

    def acquire():
        reply = service.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "RequestName", GLib.Variant("(su)", (capture["BUS"], 4)), None, 0, 2000, None)
        assert reply.unpack() == (1,)
        return {"session_handle": "/session"}

    # A pending picker may never deliver Response. Exercise the real GLib
    # target watch with a child that exits while the request is outstanding.
    pending = portal_type.__new__(portal_type)
    pending.glib = GLib
    pending.bus = Mock()
    pending.bus.get_unique_name.return_value = ":1.23"
    pending.closed = False
    with subprocess.Popen([sys.executable, "-I", "-c", "import sys; sys.stdin.read()"],
                          stdin=subprocess.PIPE) as child:
        stat = Path(f"/proc/{child.pid}/stat").read_bytes()
        pending.binding = (child.pid, int(stat.rsplit(b")", 1)[1].split()[19]))
        assert pending.check_target()

        def start(*args):
            # Mirror the registered request path, but never answer the picker.
            path = pending.bus.signal_subscribe.call_args.args[3]
            GLib.idle_add(child.stdin.close)
            return GLib.Variant("(o)", (path,))

        pending.bus.call_sync.side_effect = start
        try:
            pending.request("Start", "(osa{sv})", ("/session", ""), {})
        except RuntimeError as exc:
            assert "stopped" in str(exc) and pending.closed
        else:
            raise AssertionError("Picker survived target exit")
        pending.bus.signal_unsubscribe.assert_called_once()
        assert pending.pending_loop is None
        print("Pending picker stopped on child exit", flush=True)

    # Simulate activation at CreateSession. Name ownership and loss are real.
    responses = iter([acquire, lambda: {}, lambda: {"streams": [(7, {"source_type": 2})]}])
    portal_type.request = lambda *_: next(responses)()
    portal = portal_type(True)
    portal.alive()
    service.close_sync(None)
    loop = GLib.MainLoop()
    portal.pending_loop = loop
    GLib.timeout_add(2000, loop.quit)
    loop.run()
    assert portal.closed and not portal.bus.is_closed()
    portal.connect = Mock()
    portal.streams = [(7, {"pid": 42, "position": (0, 0), "size": (1, 1)})]
    rect = [0, 0, 1, 1]
    try:
        portal.grab({"pid": 42, "region": rect, "keep": [rect]})
    except RuntimeError as exc:
        assert "stopped" in str(exc)
    else:
        raise AssertionError("Portal loss did not stop capture")
    portal.connect.assert_not_called()


@skipUnless(sys.platform == "linux" and shutil.which("dbus-run-session")
            and Path("/usr/bin/python3").exists(), "requires Linux with D-Bus and system Python")
def test_private_portal_owner_loss(tmp_path):
    python = ["/usr/bin/python3", "-I"]
    if subprocess.run([*python, "-c", "import gi; gi.require_version('Gst', '1.0')"]).returncode:
        import pytest
        pytest.skip("requires system Gio and GStreamer")
    subprocess.run(["dbus-run-session", "--", *python, str(Path(__file__).resolve())],
                   env=dict(os.environ, XDG_RUNTIME_DIR=str(tmp_path)), check=True, timeout=10)


if __name__ == "__main__":
    check_owner_loss()
