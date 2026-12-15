"""Freefall Linux UI process.

The window talks only to freefall-linux --serve-ui. It does not capture the
screen, post input, or store API keys.
"""

from __future__ import annotations

import os
import sys
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from freefall_ui import __version__
from freefall_ui.dialogs import ConfirmDialog, DoctorWindow, Lightbox, TaskWindow, TranscriptWindow
from freefall_ui.fake_server import FakeServer
from freefall_ui.model import SessionModel
from freefall_ui.onboarding import Onboarding
from freefall_ui.overlay import OverlayController
from freefall_ui.popover import Popover
from freefall_ui.protocol import ControlClient, ProtocolError, default_socket_path
from freefall_ui.settings import SettingsWindow
from freefall_ui.widgets import apply_font, drop_pixmap, set_colors


class Bridge(QObject):
    arrived = Signal(str, dict)


class Controller:
    def __init__(self, path: str | None = None, fake: bool = False) -> None:
        self.fake: FakeServer | None = None
        self.path = path or str(default_socket_path())
        if fake:
            self.fake = FakeServer(self.path)
            self.fake.start()
        self.model = SessionModel()
        self.client = ControlClient(self.path)
        self.bridge = Bridge()
        self.bridge.arrived.connect(self._on_event)
        self.app = QApplication.instance() or QApplication(sys.argv)
        apply_font(self.app)
        dark = os.environ.get("FREEFALL_COLOR_SCHEME") == "dark"
        set_colors(dark)
        self.app.setApplicationName("Freefall")
        self.app.setQuitOnLastWindowClosed(False)
        self.popover = Popover(self.model)
        self.overlay = OverlayController(self.model)
        self.onboarding = Onboarding(self.model)
        self.settings = SettingsWindow(self.model)
        self.tasks = TaskWindow(self.model)
        self.transcript = TranscriptWindow(self.model)
        self.confirm = ConfirmDialog(self.model)
        self.doctor = DoctorWindow()
        self.lightbox = Lightbox()
        self._wire()
        self.tray = QSystemTrayIcon(QIcon(drop_pixmap("idle", 32)))
        self.tray.setToolTip("Freefall. Hold Ctrl+Space to talk.")
        menu = QMenu()
        menu.addAction("Show Freefall", self.show_popover)
        menu.addAction("Settings", self.settings.show)
        menu.addAction("Tasks", self.show_tasks)
        menu.addAction("Transcript", self.show_transcript)
        menu.addAction("Quit", self.app.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self._talk_down = False
        self._esc_filter = _EscFilter(self)
        self.app.installEventFilter(self._esc_filter)
        self._retry = QTimer()
        self._retry.setInterval(1000)
        self._retry.timeout.connect(self._try_connect)

    def _wire(self) -> None:
        self.popover.ask.returnPressed.connect(self.ask)
        self.popover.talk.pressed.connect(self.ptt_down)
        self.popover.talk.released.connect(self.ptt_up)
        self.popover.stop.clicked.connect(lambda: self.stop("button"))
        self.popover.settings_button.clicked.connect(self.settings.show)
        self.popover.tasks_button.clicked.connect(self.show_tasks)
        self.popover.transcript_button.clicked.connect(self.show_transcript)
        self.popover.doctor_button.clicked.connect(self.show_doctor)
        self.popover.live.clicked.connect(self.toggle_live)
        for mode, button in self.popover.mode_buttons.items():
            button.clicked.connect(lambda _checked=False, m=mode: self.set_mode(m))
        self.onboarding.on_permission = self.request_permission
        self.onboarding.on_provider = self.set_provider
        self.onboarding.on_secret = self.set_secret
        self.onboarding.on_capture = lambda value: self.set_setting("capture", value)
        self.onboarding.on_private_app = lambda value: self.set_setting("private_app", value)
        self.onboarding.on_demo = self.dry_run
        self.onboarding.on_finished = self._finish_onboarding
        self.onboarding.art.on_activated = lambda: self.open_zoom("mark")
        self.settings.on_setting = self.set_setting
        self.settings.on_secret = self.set_secret
        self.settings.on_permission = self.request_permission
        self.settings.on_zoom = self.open_zoom
        self.tasks.on_action = self.task_action
        self.confirm.on_answer = self.reply_confirm
        self.lightbox.on_close = self.model.zoom.click_away
        self.overlay.on_pill = self._pill

    def start(self) -> None:
        if self.tray.isSystemTrayAvailable():
            self.tray.show()
        self.overlay.start()
        if not self.model.onboarded:
            self.onboarding.show()
        else:
            self.show_popover()
        self._try_connect()
        self._retry.start()

    def _try_connect(self) -> None:
        if self.client._sock is not None:
            return
        try:
            self.client.connect()
        except OSError:
            self.model.detail = "Waiting for freefall-linux"
            self.popover.refresh()
            return
        self.client.on_event(lambda event: self.bridge.arrived.emit(event.event, event.data))
        try:
            hello = self.client.request(
                "hello",
                {"client": "freefall-ui", "version": __version__},
            )
            self.client.request("subscribe", {})
            self.model.brain = "up"
            self.model.detail = str(hello.get("session_type", ""))
            settings = self.client.request("settings.get", {})
            if isinstance(settings, dict):
                self.model.apply_settings(settings.get("settings") or {})
            apps = self.client.request("apps.list", {})
            self.model.apps = list((apps or {}).get("apps") or [])
            for account in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
                present = self.client.request("secrets.has", {"name": account})
                self.model.note_secret(account, bool((present or {}).get("present")))
        except ProtocolError as exc:
            self.model.error = exc.message
        self._refresh()

    def _on_event(self, event: str, data: dict) -> None:
        self.model.on_event(event, data, self.model.motion.t)
        if event == "confirm.request":
            self.confirm.refresh()
            self.confirm.show()
        if event == "state" and data.get("state") == "stopped":
            self.model.show_toast("Stopped.", self.model.motion.t)
        self._refresh()

    def _refresh(self) -> None:
        self.popover.refresh()
        self.tasks.refresh()
        self.transcript.refresh()
        self.confirm.refresh()
        self.tray.setIcon(QIcon(drop_pixmap(self.model.state, 32, self.model.increase_contrast)))
        word = self.model.state
        self.tray.setToolTip(f"Freefall: {word}. Hold Ctrl+Space to talk.")
        if self.onboarding.isVisible():
            self.onboarding.refresh()

    def show_popover(self) -> None:
        self.popover.show()
        self.popover.raise_()
        self.popover.activateWindow()
        self.popover.ask.setFocus()

    def show_tasks(self) -> None:
        self.tasks.refresh()
        self.tasks.show()

    def show_transcript(self) -> None:
        self.transcript.refresh()
        self.transcript.show()

    def show_doctor(self) -> None:
        try:
            result = self.client.request("doctor", {})
            self.doctor.show_checks((result or {}).get("checks") or [])
        except ProtocolError as exc:
            self.doctor.show_checks([{"status": "fail", "label": exc.message}])
        self.doctor.show()

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.popover.isVisible():
                self.popover.hide()
            else:
                self.show_popover()

    def ask(self) -> None:
        text = self.popover.ask.text().strip()
        self.popover.ask.clear()
        self.session_start(text or None)

    def session_start(self, text: str | None, mode: str | None = None) -> None:
        params = {"mode": mode or self.model.mode}
        if text:
            params["text"] = text
        if self.model.capture == "app" and self.model.private_app:
            params["private_app"] = self.model.private_app
        try:
            self.client.request("session.start", params)
        except ProtocolError as exc:
            self.model.error = exc.message
            self.model.state = "error"
            self._refresh()

    def dry_run(self) -> None:
        self.session_start("scroll down", "dry-run")

    def stop(self, _reason: str = "button") -> None:
        try:
            self.client.request("session.stop", {})
        except ProtocolError as exc:
            self.model.error = exc.message
        self.model.state = "stopped"
        self.model.stopped_flash_until = self.model.motion.t + 1.6
        self.model.show_toast("Stopped.", self.model.motion.t)
        self._refresh()

    def ptt_down(self) -> None:
        self.model.ptt = True
        self.model.state = "listening"
        self.model.show_toast("Listening. Release to send.", self.model.motion.t, 8)
        try:
            self.client.request("ptt.down", {})
        except ProtocolError as exc:
            self.model.error = exc.message
        self._refresh()

    def ptt_up(self) -> None:
        self.model.ptt = False
        try:
            self.client.request("ptt.up", {})
        except ProtocolError as exc:
            self.model.error = exc.message
        self._refresh()

    def toggle_live(self) -> None:
        self.model.live = not self.model.live
        try:
            self.client.request("live.start" if self.model.live else "live.stop", {})
        except ProtocolError as exc:
            self.model.error = exc.message
            self.model.live = not self.model.live
        self._refresh()

    def set_mode(self, mode: str) -> None:
        if mode == "drive" and not self.model.drive_allowed:
            self._refresh()
            return
        self.model.mode = mode
        self.set_setting("mode_default", mode)

    def set_provider(self, name: str, model: str) -> None:
        self.model.provider = name
        self.model.model_name = model
        self.set_setting("provider", name)
        self.set_setting("model", model)

    def set_setting(self, key: str, value) -> None:
        if key == "mode":
            key = "mode_default"
        if key not in ("provider", "model", "voice", "shortcut", "mode_default", "private_default"):
            self.model.apply_local(key, value)
            self.model.save_local()
            self._refresh()
            return
        wire = "true" if value is True else "false" if value is False else str(value)
        try:
            result = self.client.request("settings.set", {"key": key, "value": wire})
            if isinstance(result, dict) and result.get("settings"):
                self.model.apply_settings(result["settings"])
        except ProtocolError as exc:
            self.model.error = exc.message
        self._refresh()

    def set_secret(self, name: str, value: str) -> None:
        # value is sent once and then dropped. It is not written to ui-state.
        try:
            result = self.client.request("secrets.set", {"name": name, "value": value})
            present = bool((result or {}).get("present"))
            self.model.note_secret(name, present)
        except ProtocolError as exc:
            self.model.error = exc.message
        finally:
            del value
        self.model.save_local()
        self._refresh()

    def request_permission(self, kind: str) -> None:
        try:
            result = self.client.request("permissions.request", {"kind": kind})
            granted = bool((result or {}).get("granted"))
            self.model.permissions[kind] = granted
            self.model.permission_detail[kind] = str((result or {}).get("detail") or "")
            if kind == "remote_desktop":
                extra = self.client.request("permissions.request", {"kind": "accessibility"})
                self.model.permissions["accessibility"] = bool((extra or {}).get("granted"))
        except ProtocolError as exc:
            self.model.permissions[kind] = False
            self.model.permission_detail[kind] = exc.message
        self.onboarding._pending_kind = ""
        self._refresh()

    def task_action(self, task_id: str, action: str, title: str) -> None:
        try:
            self.client.request("task.action", {"task_id": task_id, "action": action, "title": title})
        except ProtocolError as exc:
            self.model.error = exc.message
        self._refresh()

    def reply_confirm(self, approved: bool) -> None:
        ident = self.model.clear_confirm()
        if not ident:
            self.confirm.hide()
            return
        try:
            self.client.request("confirm.reply", {"confirm_id": ident, "approved": approved})
        except ProtocolError as exc:
            self.model.error = exc.message
        self.confirm.hide()
        self._refresh()

    def _pill(self, action: str) -> None:
        if action == "approve":
            self.reply_confirm(True)
        elif action == "cancel":
            self.reply_confirm(False)
        elif action == "stop":
            self.stop("pill")

    def open_zoom(self, token: str) -> None:
        self.model.zoom.click_image(token)
        if self.model.zoom.open:
            self.lightbox.show_pixmap(drop_pixmap("idle", 280, self.model.increase_contrast))
        else:
            self.lightbox.close()

    def _finish_onboarding(self) -> None:
        self.model.onboarded = True
        self.model.save_local()
        self.set_setting("onboarded", True)
        self.onboarding.hide()
        self.show_popover()

    def note_escape(self) -> None:
        if self.model.confirm is not None:
            self.reply_confirm(False)
            return
        if self.model.note_escape(time.monotonic()):
            self.stop("double-esc")


class _EscFilter(QObject):
    def __init__(self, controller: Controller) -> None:
        super().__init__()
        self.controller = controller

    def eventFilter(self, _obj, event) -> bool:
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            if self.controller.lightbox.isVisible():
                self.controller.lightbox.close_zoom()
                return True
            self.controller.note_escape()
            return False
        return False


def run_headless(path: str | None = None) -> int:
    """Build the windows, drive the fake server, and exit."""
    os.environ.setdefault("XDG_STATE_HOME", "/tmp/freefall-ui-state")
    controller = Controller(path, fake=True)
    controller.model.onboarded = True
    controller.start()
    deadline = time.monotonic() + 5
    while controller.client._sock is None and time.monotonic() < deadline:
        controller.app.processEvents()
        time.sleep(0.02)
    if controller.client._sock is None:
        print("headless: control socket did not connect", file=sys.stderr)
        return 1
    for kind in ("microphone", "screencast", "remote_desktop", "global_shortcuts"):
        controller.request_permission(kind)
        controller.app.processEvents()
    controller.ptt_down()
    controller.ptt_up()
    controller.session_start("scroll down", "dry-run")
    controller.app.processEvents()
    controller.session_start("send the note", "drive")
    controller.model.drive_allowed = True
    controller.app.processEvents()
    if controller.model.confirm:
        controller.reply_confirm(False)
    controller.note_escape()
    controller.note_escape()
    for _ in range(20):
        controller.app.processEvents()
        time.sleep(0.01)
    secret = "sk-headless-not-a-real-key"
    if controller.fake is not None:
        controller.set_secret("OPENAI_API_KEY", secret)
    leaked = secret in repr(controller.client.trace) or (
        controller.fake is not None and secret in repr(controller.fake.secret_names)
    )
    ok = controller.model.state == "stopped" and not leaked
    controller.overlay.stop()
    if controller.fake is not None:
        controller.fake.stop()
    if not ok:
        print(
            f"headless: failed state={controller.model.state} error={controller.model.error} leaked={leaked}",
            file=sys.stderr,
        )
    print("headless: ok" if ok else "headless: failed", flush=True)
    return 0 if ok else 1
