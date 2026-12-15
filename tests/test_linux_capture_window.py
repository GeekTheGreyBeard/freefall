"""Opt-in KDE window picker check. Run from the project root with
FREEFALL_TEST_WINDOW_PICKER=1 python -m pytest -s tests/test_linux_capture_window.py
and select only "Freefall Capture Fixture". No desktop images are saved.
"""
import os
from pathlib import Path
import subprocess
import sys
from unittest import skipUnless

# GTK runs independently so the test can destroy just the shared window
# while the portal session and PipeWire consumer are still alive.
FIXTURE = """
import sys
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
window = Gtk.Window(title="Freefall Capture Fixture")
window.set_default_size(460, 240)
window.add(Gtk.Label(label="Select this window for Freefall capture"))
def close_window(*_):
    window.destroy()
    print("closed", flush=True)
    return False

GLib.io_add_watch(sys.stdin, GLib.IO_IN, close_window)
window.show_all()
GLib.timeout_add_seconds(90, Gtk.main_quit)
print("ready", flush=True)
Gtk.main()
"""


def check_window():
    import runpy
    import time

    capture = runpy.run_path("src/freefall/capture/linux.py")
    env = dict(os.environ, NO_AT_BRIDGE="1", GTK_A11Y="none", GDK_BACKEND="wayland")
    with subprocess.Popen(["/usr/bin/python3", "-I", "-c", FIXTURE], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        portal = None
        try:
            assert child.stdout.readline().strip() == "ready"
            stat = Path(f"/proc/{child.pid}/stat").read_bytes()
            binding = (child.pid, int(stat.rsplit(b")", 1)[1].split()[19]))
            portal = capture["Portal"](True, binding)
            _, props = portal.streams[0]
            print("Window metadata keys", sorted(props), flush=True)
            assert props.get("pid") == child.pid, "No verified fixture PID"
            assert "position" in props and "size" in props, "No window geometry"
            rect = [*props["position"], *props["size"]]
            request = {"pid": child.pid, "region": rect, "keep": [rect]}
            assert portal.grab(request).size == tuple(rect[2:])
            # Keep the process alive to rule out the /proc exit guard.
            child.stdin.write("close\n")
            child.stdin.flush()
            assert child.stdout.readline().strip() == "closed"
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    portal.alive()
                except RuntimeError:
                    break
                time.sleep(0.05)
            else:
                raise AssertionError("Window stream remained open after window closure")
            try:
                portal.grab(request)
            except RuntimeError:
                assert child.poll() is None
                return
            raise AssertionError("A frame escaped after window closure")
        finally:
            if child.poll() is None:
                child.terminate()
            if portal:
                portal.close()


@skipUnless(sys.platform == "linux" and os.getenv("FREEFALL_TEST_WINDOW_PICKER") == "1",
            "requires a user selection in KDE")
def test_live_window(tmp_path):
    subprocess.run(["/usr/bin/python3", "-I", str(Path(__file__).resolve())],
                   check=True, timeout=110, env=dict(os.environ, XDG_STATE_HOME=str(tmp_path)))


if __name__ == "__main__":
    check_window()
