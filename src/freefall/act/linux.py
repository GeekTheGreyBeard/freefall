"""Drive input via the same guarded Linux driver as the native client."""
from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path

from .events import OSEvent


def _helper() -> str:
    installed = shutil.which("freefall-input")
    if installed:
        return installed
    target = Path(__file__).resolve().parents[3] / "clients" / "target"
    for profile in ("release", "debug"):
        binary = target / profile / "freefall-input"
        if os.access(binary, os.X_OK):
            return str(binary)
    raise RuntimeError("Build freefall-input with cargo build --locked --manifest-path clients/Cargo.toml -p freefall-linux")


def _reply(process: subprocess.Popen, timeout: float) -> str:
    if not select.select([process.stdout], [], [], timeout)[0]:
        raise RuntimeError("Linux input helper timed out")
    line = process.stdout.readline().decode("utf-8").strip()
    if not line:
        raise RuntimeError("Linux input helper stopped")
    return line


def _close(process: subprocess.Popen) -> None:
    try:
        process.stdin.close()
    except BrokenPipeError:
        pass
    try:
        process.wait(timeout=0.2)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    process.stdout.close()


def _open(mode: str) -> subprocess.Popen:
    process = subprocess.Popen(
        [_helper(), mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=False,
        bufsize=0,
    )
    try:
        reply = _reply(process, 1.5)
        if reply != "ready":
            raise RuntimeError(reply.removeprefix("error "))
    except BaseException:
        _close(process)
        raise
    return process


class LinuxBackend:
    name = "hid-events"

    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None
        self._closed = False

    def post(self, event: OSEvent) -> None:
        if self._closed:
            raise RuntimeError("Linux drive session ended")
        if self._process is None:
            self._process = _open("--drive")
        try:
            self._process.stdin.write((json.dumps(asdict(event), allow_nan=False) + "\n").encode("utf-8"))
            reply = _reply(self._process, 60)
        except BaseException:
            self.close()
            raise
        if reply != "ok":
            raise RuntimeError(reply.removeprefix("error "))

    def close(self) -> None:
        self._closed = True
        if self._process is not None:
            _close(self._process)
            self._process = None

    def __del__(self) -> None:
        self.close()
