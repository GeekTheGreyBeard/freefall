"""A stand-in for `freefall-linux --fake --serve-ui`.

Same newline-delimited JSON API. Secret values are dropped after a
non-empty check and are never stored, logged, or returned.
"""

from __future__ import annotations

import json
import os
import socket
import threading
from pathlib import Path
from typing import Any

from freefall_ui.protocol import default_socket_path

PERMISSIONS = (
    "screencast",
    "remote_desktop",
    "global_shortcuts",
    "accessibility",
    "microphone",
)

# The six keys in protocol/ui-control.v1.json. private_default is a bool
# in the result; settings.set sends it as the string "true" or "false".
SETTING_KEYS = ("provider", "model", "voice", "shortcut", "mode_default", "private_default")

DEFAULT_SETTINGS = {
    "provider": "Demo",
    "model": "demo",
    "voice": "piper",
    "shortcut": "Ctrl+Space",
    "mode_default": "dry-run",
    "private_default": False,
}


class FakeServer:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_socket_path()
        self.settings = dict(DEFAULT_SETTINGS)
        self.secret_names: set[str] = set()
        self.granted: set[str] = set()
        self.state = "idle"
        self.mode = "dry-run"
        self.session_id: str | None = None
        self.live = False
        self._seq = 0
        self._sock: socket.socket | None = None
        self._client: socket.socket | None = None
        self._write_lock = threading.Lock()
        self._stop = threading.Event()

    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        if self.path.exists():
            self.path.unlink()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(self.path))
        os.chmod(self.path, 0o600)
        sock.listen(1)
        sock.settimeout(0.2)
        self._sock = sock
        threading.Thread(target=self._accept_loop, name="freefall-fake-ui", daemon=True).start()

    def serve_forever(self) -> None:
        self.start()
        self._stop.wait()

    def stop(self) -> None:
        self._stop.set()
        for sock in (self._client, self._sock):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        try:
            if self.path.exists():
                self.path.unlink()
        except OSError:
            pass

    def push(self, event: str, data: dict[str, Any] | None = None) -> None:
        self._send({"event": event, "data": data or {}})

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                client, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self._client = client
            threading.Thread(target=self._client_loop, args=(client,), daemon=True).start()

    def _client_loop(self, client: socket.socket) -> None:
        buf = b""
        try:
            while not self._stop.is_set():
                chunk = client.recv(65536)
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    try:
                        message = json.loads(line.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if isinstance(message, dict):
                        self._handle(message)
        except OSError:
            return

    def _send(self, payload: dict[str, Any]) -> None:
        client = self._client
        if client is None:
            return
        data = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        with self._write_lock:
            try:
                client.sendall(data)
            except OSError:
                pass

    def _ok(self, ident: str, result: dict[str, Any] | None = None) -> None:
        self._send({"id": ident, "ok": True, "result": result or {}})

    def _err(self, ident: str, code: str, message: str) -> None:
        self._send({"id": ident, "ok": False, "error": {"code": code, "message": message}})

    def _handle(self, message: dict[str, Any]) -> None:
        ident = str(message.get("id") or "")
        method = str(message.get("method") or "")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        handler = {
            "hello": self._hello,
            "subscribe": self._subscribe,
            "status": self._status,
            "doctor": self._doctor,
            "permissions.request": self._permissions,
            "session.start": self._session_start,
            "session.stop": self._session_stop,
            "ptt.down": self._ptt_down,
            "ptt.up": self._ptt_up,
            "live.start": self._live_start,
            "live.stop": self._live_stop,
            "confirm.reply": self._confirm_reply,
            "task.action": self._task_action,
            "settings.get": self._settings_get,
            "settings.set": self._settings_set,
            "secrets.set": self._secrets_set,
            "secrets.has": self._secrets_has,
            "apps.list": self._apps,
        }.get(method)
        if handler is None:
            self._err(ident, "unknown_method", f"Unknown method {method}.")
            return
        handler(ident, params)

    def _hello(self, ident: str, _params: dict[str, Any]) -> None:
        self._ok(
            ident,
            {
                "backend_version": "fake-0.1.0",
                "session_type": "wayland" if os.environ.get("WAYLAND_DISPLAY") or not os.environ.get("DISPLAY") else "x11",
                "capabilities": ["capture", "input", "accessibility", "voice", "interrupt", "live", "private"],
            },
        )

    def _subscribe(self, ident: str, _params: dict[str, Any]) -> None:
        self._ok(ident, {})
        self.push("state", {"state": self.state})

    def _status(self, ident: str, _params: dict[str, Any]) -> None:
        self._ok(
            ident,
            {
                "state": self.state,
                "mode": self.mode,
                "private_target": self.settings.get("private_app") or None,
                "brain": "up",
                "provider": f"{self.settings.get('provider', 'Demo')}:{self.settings.get('model', 'demo')}",
            },
        )

    def _doctor(self, ident: str, _params: dict[str, Any]) -> None:
        self._ok(
            ident,
            {
                "checks": [
                    {"id": "session", "label": "Wayland session", "status": "ok"},
                    {"id": "socket", "label": "UI control socket", "status": "ok"},
                    {
                        "id": "portal",
                        "label": "ScreenCast, RemoteDesktop and GlobalShortcuts",
                        "status": "warn",
                        "fix": "On a KDE session these open as system dialogs the first time.",
                    },
                    {"id": "secrets", "label": "Secret Service", "status": "warn", "fix": "This fake keeps names only, in memory."},
                ]
            },
        )

    def _permissions(self, ident: str, params: dict[str, Any]) -> None:
        kind = str(params.get("kind") or "")
        if kind not in PERMISSIONS:
            self._err(ident, "bad_request", f"Unknown permission {kind}.")
            return
        self.granted.add(kind)
        detail = {
            "screencast": "ScreenCast granted. On KDE this is the screen-sharing dialog.",
            "remote_desktop": "RemoteDesktop granted. On KDE this is the remote-control dialog.",
            "global_shortcuts": "GlobalShortcuts granted. Rebind Ctrl+Space and Esc Esc in System Settings.",
            "accessibility": "AT-SPI access granted for the target app.",
            "microphone": "Microphone granted.",
        }[kind]
        self._ok(ident, {"granted": True, "detail": detail})

    def _session_start(self, ident: str, params: dict[str, Any]) -> None:
        mode = str(params.get("mode") or self.settings.get("mode_default") or "dry-run")
        if mode not in {"dry-run", "background", "drive"}:
            self._err(ident, "bad_request", "Mode is dry-run, background, or drive.")
            return
        if "screencast" not in self.granted:
            self.push("permission.needed", {"kind": "screencast", "why": "Freefall needs the screen to plan."})
            self._err(ident, "permission_denied", "Screen sharing is not granted yet.")
            return
        text = str(params.get("text") or "scroll down")
        self.mode = mode
        self._seq += 1
        self.session_id = f"s{self._seq}"
        self.state = "thinking"
        self._ok(ident, {"session_id": self.session_id})
        self.push("state", {"state": "thinking", "detail": "Planning"})
        self.push("state", {"state": "acting", "detail": "Dry run" if mode == "dry-run" else "Acting"})
        self.push("label", {"text": "Would scroll" if mode == "dry-run" else text})
        self.push(
            "pointer.cue",
            {"display": 1, "x": 640, "y": 360, "label": "page", "kind": "point"},
        )
        self.push(
            "ink",
            {"shape": "circle", "params": {"x": 620, "y": 340, "w": 40, "h": 40}, "color": "#FF6233", "ttl_ms": 6000},
        )
        self.push(
            "task",
            {"task_id": self.session_id, "state": "active", "title": text, "notes": ["scroll down", "nothing clicked"]},
        )
        if mode == "dry-run":
            self.push("say", {"text": "Dry run. Nothing was clicked."})
        if mode == "drive" or text.lower().startswith("send"):
            self.push(
                "confirm.request",
                {"confirm_id": f"c{self._seq}", "text": "Press Return (send this)", "risk": 0.9},
            )
            self.push("state", {"state": "paused", "detail": "Waiting for you"})

    def _session_stop(self, ident: str, _params: dict[str, Any]) -> None:
        self.state = "stopped"
        self.session_id = None
        self._ok(ident, {})
        self.push("state", {"state": "stopped", "detail": "Stopped"})
        self.push("say", {"text": "Stopped."})

    def _ptt_down(self, ident: str, _params: dict[str, Any]) -> None:
        self.state = "listening"
        self._ok(ident, {})
        self.push("state", {"state": "listening", "detail": "Listening"})
        self.push("transcript", {"text": "scroll", "final": False})

    def _ptt_up(self, ident: str, _params: dict[str, Any]) -> None:
        self._ok(ident, {})
        self.push("transcript", {"text": "scroll down", "final": True})
        self.push("state", {"state": "thinking"})

    def _live_start(self, ident: str, _params: dict[str, Any]) -> None:
        self.live = True
        self._ok(ident, {})
        self.push("state", {"state": "listening", "detail": "Live"})

    def _live_stop(self, ident: str, _params: dict[str, Any]) -> None:
        self.live = False
        self.state = "idle"
        self._ok(ident, {})
        self.push("state", {"state": "idle"})

    def _confirm_reply(self, ident: str, params: dict[str, Any]) -> None:
        approved = bool(params.get("approved"))
        self._ok(ident, {})
        self.state = "acting" if approved else "idle"
        self.push("state", {"state": self.state, "detail": "Approved" if approved else "Cancelled"})

    def _task_action(self, ident: str, params: dict[str, Any]) -> None:
        action = str(params.get("action") or "")
        if action not in {"activate", "dismiss", "finish"}:
            self._err(ident, "bad_request", "Action is activate, dismiss, or finish.")
            return
        task_id = params.get("task_id", "")
        state = {"activate": "active", "dismiss": "stopped", "finish": "done"}[action]
        self._ok(ident, {})
        self.push("task", {"task_id": task_id, "state": state, "title": str(params.get("title") or "Task"), "notes": []})

    def _settings_get(self, ident: str, params: dict[str, Any]) -> None:
        key = params.get("key")
        if key:
            if key not in SETTING_KEYS:
                self._err(ident, "bad_request", "Unknown setting.")
                return
            self._ok(ident, {"settings": {str(key): self.settings.get(str(key))}})
            return
        self._ok(ident, {"settings": dict(self.settings)})

    def _settings_set(self, ident: str, params: dict[str, Any]) -> None:
        key = str(params.get("key") or "")
        value = params.get("value")
        if key not in SETTING_KEYS or not isinstance(value, str):
            self._err(ident, "bad_request", "settings.set takes one known key and a string value.")
            return
        if key == "mode_default":
            if value not in {"dry-run", "background", "drive"}:
                self._err(ident, "bad_request", "mode_default is dry-run, background, or drive.")
                return
            self.mode = value
            self.settings[key] = value
        elif key == "private_default":
            self.settings[key] = value.lower() in {"1", "true", "yes"}
        else:
            self.settings[key] = value
        self._ok(ident, {"settings": dict(self.settings)})

    def _secrets_set(self, ident: str, params: dict[str, Any]) -> None:
        name = str(params.get("name") or "")
        value = params.get("value")
        if not name:
            self._err(ident, "bad_request", "A secret needs a name.")
            return
        # Keep the name only. The value is not stored.
        if isinstance(value, str) and value:
            self.secret_names.add(name)
            present = True
        else:
            self.secret_names.discard(name)
            present = False
        del value
        self._ok(ident, {"present": present})

    def _secrets_has(self, ident: str, params: dict[str, Any]) -> None:
        name = str(params.get("name") or "")
        self._ok(ident, {"present": name in self.secret_names})

    def _apps(self, ident: str, _params: dict[str, Any]) -> None:
        self._ok(
            ident,
            {
                "apps": [
                    {"pid": 4100, "name": "kate", "title": "Notes — Kate"},
                    {"pid": 4202, "name": "org.kde.dolphin", "title": "Home — Dolphin"},
                    {"pid": 4310, "name": "firefox", "title": "Firefox"},
                ]
            },
        )


def main() -> None:
    server = FakeServer()
    print(f"Freefall fake UI server listening on {server.path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.stop()


if __name__ == "__main__":
    main()
