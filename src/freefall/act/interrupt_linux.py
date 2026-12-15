"""Forward anonymous takeover and double-Escape edges to the brain."""
from __future__ import annotations

import select
import threading

from .linux import _close, _open


def run_hook(monitor) -> None:
    stopping = threading.Event()
    monitor._loop = stopping
    process = None
    try:
        process = _open("--monitor")
        monitor._ready.set()
        while not stopping.is_set():
            # One line per edge. No individual key codes cross the pipe.
            if not select.select([process.stdout], [], [], 0.025)[0]:
                continue
            edge = process.stdout.readline().decode("utf-8").strip()
            if edge == "stop":
                monitor.killswitch.trigger("Esc pressed twice or Linux input monitor lost")
                if monitor.on_kill:
                    monitor.on_kill()
                return
            if edge != "activity":
                raise RuntimeError("Linux input monitor disconnected")
            monitor.handle("activity", None, False)
    except Exception as exc:
        monitor.error = f"Linux input monitor failed: {exc}"
        if monitor._ready.is_set() and not stopping.is_set():
            monitor.killswitch.trigger(monitor.error)
    finally:
        monitor._ready.set()
        if process is not None:
            _close(process)


def stop_hook(monitor) -> None:
    if monitor._loop is not None:
        monitor._loop.set()
    if monitor._thread and monitor._thread is not threading.current_thread():
        monitor._thread.join(timeout=0.6)
