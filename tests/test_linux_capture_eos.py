"""Real GStreamer source and sink with synthetic pixels. No portal or desktop needed."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest import skipUnless


def check_queued_frame():
    import runpy
    import time

    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gio, GLib, Gst

    Gst.init(None)
    capture = runpy.run_path("src/freefall/capture/linux.py")
    portal = object.__new__(capture["Portal"])
    portal.closed = False
    portal.gst = Gst
    portal.glib = GLib
    portal.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    pid = os.getpid()
    ticks = int(Path("/proc/self/stat").read_bytes().rsplit(b")", 1)[1].split()[19])
    portal.binding = (pid, ticks)
    rect = [0, 0, 16, 16]
    portal.streams = [(7, {"pid": pid, "position": rect[:2], "size": rect[2:]})]
    pipe = Gst.parse_launch("videotestsrc num-buffers=1 ! video/x-raw,format=RGB,width=16,height=16 ! "
                            + capture["FRAME_SINK"])
    portal.pipes = [(pipe, None)]
    try:
        pipe.set_state(Gst.State.PLAYING)
        assert pipe.get_state(Gst.SECOND)[1] == Gst.State.PLAYING
        # A client that isn't requesting frames must still notice the end
        # of the source, even while the owner process is alive.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                portal.alive()
            except RuntimeError:
                break
            time.sleep(0.01)
        assert portal.closed, "Queued sample hid EOS from the idle worker"
        assert capture["target_alive"](*portal.binding)
        try:
            portal.grab({"pid": pid, "region": rect, "keep": [rect]})
        except RuntimeError as exc:
            assert "stopped" in str(exc)
        else:
            raise AssertionError("Delivered a frame after EOS")
        assert pipe.get_by_name("frames").emit("try-pull-sample", 0) is not None
        print("Idle worker refused queued GStreamer sample after EOS", flush=True)
    finally:
        pipe.set_state(Gst.State.NULL)


@skipUnless(sys.platform == "linux" and shutil.which("dbus-run-session")
            and Path("/usr/bin/python3").exists(), "requires Linux with D-Bus and system Python")
def test_queued_frame_at_eos(tmp_path):
    python = ["/usr/bin/python3", "-I"]
    probe = """import gi, PIL
gi.require_version('Gst', '1.0')
from gi.repository import Gst
Gst.init(None)
assert all(Gst.ElementFactory.find(name) for name in ('videotestsrc', 'appsink'))
"""
    if subprocess.run([*python, "-c", probe]).returncode:
        import pytest
        pytest.skip("requires system Pillow, GStreamer, videotestsrc and appsink")
    subprocess.run(["dbus-run-session", "--", *python, str(Path(__file__).resolve())],
                   env=dict(os.environ, XDG_RUNTIME_DIR=str(tmp_path)), check=True, timeout=10)


if __name__ == "__main__":
    check_queued_frame()
