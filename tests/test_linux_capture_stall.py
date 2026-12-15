"""Opt-in real PipeWire check. Use an isolated XDG_STATE_HOME with a monitor grant."""
import os
from pathlib import Path
import subprocess
import sys
from unittest import skipUnless


def check_stalled_monitor(idle):
    import runpy
    import time

    capture = runpy.run_path("src/freefall/capture/linux.py")
    assert capture["token"]("screencast-monitor"), "Requires a saved monitor grant"
    monitors = runpy.run_path("src/freefall/capture/displays_linux.py")["layout"]()
    tiles = [list(row[:4]) for row in monitors]
    x, y = min(r[0] for r in tiles), min(r[1] for r in tiles)
    bounds = [x, y, max(r[0] + r[2] for r in tiles) - x, max(r[1] + r[3] for r in tiles) - y]
    request = {"region": bounds, "required": tiles}
    portal = capture["Portal"](False)
    closed = []
    try:
        assert portal.grab(request).size == tuple(bounds[2:])
        # Simulate a static desktop without stopping the actual PipeWire connection.
        sink = portal.pipes[0][0].get_by_name("frames")
        gst = portal.gst
        sink.get_static_pad("sink").add_probe(
            gst.PadProbeType.BUFFER, lambda *_: gst.PadProbeReturn.DROP)
        while sink.emit("try-pull-sample", 0) is not None:
            pass

        def revoke():
            closed.append(time.monotonic())
            portal.bus.call_sync(capture["BUS"], portal.handle, "org.freedesktop.portal.Session",
                                 "Close", None, None, 0, 2000, None)
            return False

        start = time.monotonic()
        portal.glib.timeout_add(100, revoke)
        try:
            if idle:
                # Hold the client pipe open without sending a second request.
                read_fd, write_fd = os.pipe()
                with os.fdopen(read_fd, "rb") as reader, os.fdopen(write_fd, "wb"):
                    capture["wait_for_request"](portal, reader)
            else:
                portal.grab(request)
        except RuntimeError as exc:
            assert closed and "stopped" in str(exc), str(exc)
            elapsed = time.monotonic() - closed[0]
            state = "Idle" if idle else "Stalled"
            print(f"{state} monitor refused {elapsed:.3f}s after Close request", flush=True)
            assert time.monotonic() - start < 1
        else:
            raise AssertionError("Unexpected frame from stalled stream")
    finally:
        if not closed:
            portal.close()
        else:
            for pipe, fd in portal.pipes:
                pipe.set_state(portal.gst.State.NULL)
                os.close(fd)


@skipUnless(sys.platform == "linux" and os.getenv("FREEFALL_TEST_MONITOR_STALL") == "1",
            "requires a live portal and a saved monitor grant")
def test_stalled_monitor():
    subprocess.run(["/usr/bin/python3", "-I", str(Path(__file__).resolve())],
                   check=True, timeout=80)


if __name__ == "__main__":
    check_stalled_monitor(False)
    check_stalled_monitor(True)
