"""Opt-in portal wire test on Linux with readable evdev and system dbus-python.

Run with /usr/bin/python3 tests/test_linux_input_portal.py after a debug build.
The fixture owns the portal name only on a fresh private session bus.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys


def fixture(deny):
    import dbus
    import dbus.service as service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    desktop = "/org/freedesktop/portal/desktop"
    remote = "org.freedesktop.portal.RemoteDesktop"
    cast = "org.freedesktop.portal.ScreenCast"
    name = service.BusName("org.freedesktop.portal.Desktop", bus, do_not_queue=True)
    received = []
    objects = []

    class Request(service.Object):
        @service.signal("org.freedesktop.portal.Request", signature="ua{sv}")
        def Response(self, result, details):
            pass

    class Session(service.Object):
        @service.method("org.freedesktop.portal.Session", in_signature="", out_signature="")
        def Close(self):
            received.append("closed")

    def path(sender, kind, token):
        return f"{desktop}/{kind}/{sender[1:].replace('.', '_')}/{token}"

    def respond(sender, options, details=None, denied=False):
        handle = path(sender, "request", options["handle_token"])
        req = Request(name, handle)
        objects.append(req)
        GLib.idle_add(req.Response, int(denied), details or {})
        return dbus.ObjectPath(handle)

    class Portal(service.Object):
        @service.method("org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v")
        def Get(self, interface, prop):
            assert prop == "version"
            return dbus.UInt32(2 if interface == remote else 4)

        @service.method(remote, in_signature="a{sv}", out_signature="o", sender_keyword="sender")
        def CreateSession(self, opts, sender=None):
            self.session = path(sender, "session", opts["session_handle_token"])
            objects.append(Session(name, self.session))
            return respond(sender, opts, {"session_handle": self.session})

        @service.method(remote, in_signature="oa{sv}", out_signature="o", sender_keyword="sender")
        def SelectDevices(self, session, opts, sender=None):
            assert session == self.session and opts["types"] == 3
            return respond(sender, opts)

        @service.method(cast, in_signature="oa{sv}", out_signature="o", sender_keyword="sender")
        def SelectSources(self, session, opts, sender=None):
            assert session == self.session and opts["types"] == 1
            return respond(sender, opts)

        @service.method(remote, in_signature="osa{sv}", out_signature="o", sender_keyword="sender")
        def Start(self, session, window, opts, sender=None):
            assert session == self.session
            props = {"position": dbus.Struct((-800, 20), signature="ii"),
                     "size": dbus.Struct((800, 600), signature="ii")}
            streams = dbus.Array([(dbus.UInt32(72), props)], signature="(ua{sv})")
            return respond(sender, opts, {"devices": dbus.UInt32(3), "streams": streams}, deny)

        @service.method(remote, in_signature="oa{sv}udd", out_signature="")
        def NotifyPointerMotionAbsolute(self, session, opts, node, x, y):
            assert session == self.session
            received.append(("move", node, x, y))

        @service.method(remote, in_signature="oa{sv}iu", out_signature="")
        def NotifyPointerButton(self, session, opts, button, state):
            assert session == self.session
            received.append(("button", button, state))

        @service.method(remote, in_signature="oa{sv}iu", out_signature="")
        def NotifyKeyboardKeysym(self, session, opts, key, state):
            assert session == self.session
            received.append(("symbol", key, state))

        @service.method(remote, in_signature="oa{sv}iu", out_signature="")
        def NotifyKeyboardKeycode(self, session, opts, key, state):
            assert session == self.session
            received.append(("key", key, state))

    objects.append(Portal(name, desktop))
    events = [dict(kind="mouse_move", x=-700.5, y=40)]
    if not deny:
        events.extend([dict(kind="mouse_down", button="left"), dict(kind="mouse_up", button="left"),
                       dict(kind="key_down", key="cmd"), dict(kind="key_up", key="cmd"),
                       dict(kind="unicode", text="λ")])
    binary = Path(__file__).resolve().parents[1] / "clients/target/debug/freefall-input"
    loop = GLib.MainLoop()
    with subprocess.Popen(
        [binary, "--drive"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        env=dict(os.environ, XDG_SESSION_TYPE="wayland", FREEFALL_INPUT_BACKEND="portal"),
    ) as proc:
        proc.stdin.write("".join(json.dumps(event) + "\n" for event in events))
        proc.stdin.close()

        def poll():
            if proc.poll() is None:
                return True
            loop.quit()
            return False

        GLib.timeout_add(10, poll)
        GLib.timeout_add_seconds(6, loop.quit)
        loop.run()
        if proc.poll() is None:
            proc.kill()
            raise RuntimeError("Timed out waiting for private portal")
        replies = proc.stdout.read().splitlines()
        assert proc.returncode == 0 and replies[0] == "ready", replies
        if deny:
            assert replies[1].startswith("error") and received == ["closed"], (replies, received)
        else:
            assert replies[1:] == ["ok"] * len(events), replies
            assert received == [("move", 72, 99.5, 20), ("button", 272, 1), ("button", 272, 0),
                                ("key", 29, 1), ("key", 29, 0), ("symbol", 0x010003BB, 1),
                                ("symbol", 0x010003BB, 0), "closed"], received
    print("PASS private D-Bus portal", "denial" if deny else "grant")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for result in ("grant", "deny"):
            subprocess.run(["dbus-run-session", "--", sys.executable, __file__, result], check=True)
    elif os.environ.get("DBUS_SESSION_BUS_ADDRESS", "").startswith("unix:path=/tmp/dbus-"):
        fixture(sys.argv[1] == "deny")
    else:
        raise SystemExit("Run without arguments to create a private bus")
