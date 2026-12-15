"""Newline-delimited JSON client for the Freefall UI control socket.

Requests: {"id", "method", "params"}
Responses: {"id", "ok", "result"} or {"id", "ok": false, "error": {"code", "message"}}
Events: {"event", "data"} after subscribe.

The socket is $XDG_RUNTIME_DIR/freefall/control.sock (mode 0600).
FREEFALL_UI_SOCKET is the daemon's override; FREEFALL_CONTROL_SOCK is
accepted too. When XDG_RUNTIME_DIR is unset, both sides use
/tmp/freefall-$USER/control.sock.
"""

from __future__ import annotations

import json
import os
import queue
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


class ProtocolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Event:
    event: str
    data: dict[str, Any]


def default_socket_path() -> Path:
    for key in ("FREEFALL_UI_SOCKET", "FREEFALL_CONTROL_SOCK"):
        override = os.environ.get(key)
        if override:
            return Path(override)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / "freefall" / "control.sock"
    user = os.environ.get("USER") or "user"
    return Path(f"/tmp/freefall-{user}") / "control.sock"


def scrub(text: str) -> str:
    """Hide token-shaped strings before they reach a label or a log line."""
    import re

    return re.sub(
        r"(sk-[A-Za-z0-9_\-]{8,}|key-[A-Za-z0-9_\-]{8,}|AIza[0-9A-Za-z_\-]{10,})",
        "[redacted]",
        text or "",
    )


def _redact_params(method: str, params: dict[str, Any] | None) -> dict[str, Any]:
    shown = dict(params or {})
    if method == "secrets.set" and "value" in shown:
        shown["value"] = "<redacted>"
    return shown


class ControlClient:
    """One connection to freefall-linux --serve-ui."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_socket_path()
        self.trace: list[tuple[str, dict[str, Any]]] = []
        self._sock: socket.socket | None = None
        self._buf = b""
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._pending: dict[str, queue.Queue] = {}
        self._events: queue.Queue[Event] = queue.Queue()
        self._handlers: list[Callable[[Event], None]] = []
        self._seq = 0
        self._thread: threading.Thread | None = None
        self._closed = False

    def connect(self, timeout: float = 5.0) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(str(self.path))
        sock.settimeout(None)
        self._sock = sock
        self._closed = False
        self._thread = threading.Thread(target=self._read_loop, name="freefall-ui-control", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._closed = True
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        with self._lock:
            for pending in self._pending.values():
                pending.put(ProtocolError("closed", "The control connection closed."))

    def on_event(self, handler: Callable[[Event], None]) -> None:
        self._handlers.append(handler)

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 5.0) -> Any:
        if self._sock is None:
            raise ProtocolError("not_connected", "Not connected to freefall-linux.")
        with self._lock:
            self._seq += 1
            ident = str(self._seq)
            box: queue.Queue = queue.Queue(maxsize=1)
            self._pending[ident] = box
        self.trace.append((method, _redact_params(method, params)))
        payload = {"id": ident, "method": method, "params": params or {}}
        self._send(payload)
        try:
            item = box.get(timeout=timeout)
        except queue.Empty as exc:
            with self._lock:
                self._pending.pop(ident, None)
            raise ProtocolError("timeout", f"{method} did not answer.") from exc
        if isinstance(item, Exception):
            raise item
        return item

    def next_event(self, timeout: float | None = None) -> Event | None:
        try:
            return self._events.get(timeout=timeout)
        except queue.Empty:
            return None

    def drain(self, timeout: float = 0.2) -> list[Event]:
        found: list[Event] = []
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            event = self.next_event(remaining)
            if event is None:
                break
            found.append(event)
        return found

    def _send(self, payload: dict[str, Any]) -> None:
        data = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        with self._write_lock:
            sock = self._sock
            if sock is None:
                raise ProtocolError("not_connected", "Not connected to freefall-linux.")
            sock.sendall(data)

    def _read_loop(self) -> None:
        sock = self._sock
        if sock is None:
            return
        while not self._closed:
            try:
                chunk = sock.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            self._buf += chunk
            while b"\n" in self._buf:
                line, self._buf = self._buf.split(b"\n", 1)
                if not line.strip():
                    continue
                try:
                    message = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if not isinstance(message, dict):
                    continue
                self._dispatch(message)
        self.close()

    def _dispatch(self, message: dict[str, Any]) -> None:
        if "event" in message and "id" not in message:
            data = message.get("data") or {}
            if not isinstance(data, dict):
                data = {"value": data}
            if isinstance(data.get("message"), str):
                data = dict(data)
                data["message"] = scrub(data["message"])
            event = Event(str(message.get("event")), data)
            self._events.put(event)
            for handler in list(self._handlers):
                try:
                    handler(event)
                except Exception:
                    continue
            return
        ident = str(message.get("id", ""))
        with self._lock:
            box = self._pending.pop(ident, None)
        if box is None:
            return
        if message.get("ok") is True:
            box.put(message.get("result"))
            return
        error = message.get("error") or {}
        code = str(error.get("code") or "error")
        text = scrub(str(error.get("message") or "The request failed."))
        box.put(ProtocolError(code, text))
