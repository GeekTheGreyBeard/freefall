"""Settings. Keys are written with secrets.set and never shown again."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from freefall_ui.disclosure import PROVIDERS, TALK_SHORTCUT, provider_named
from freefall_ui.model import SessionModel
from freefall_ui.widgets import Field, SecondaryButton, ZoomableImage, colors, drop_pixmap


PANES = ("General", "Voice", "Models", "Safety", "Shortcuts", "Privacy", "About")


class SettingsWindow(QWidget):
    def __init__(self, model: SessionModel) -> None:
        super().__init__()
        self.model = model
        self.setWindowTitle("Freefall Settings")
        self.setAccessibleName("Freefall Settings")
        self.setFixedSize(700, 520)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.nav = QListWidget()
        self.nav.setFixedWidth(170)
        self.nav.setAccessibleName("Settings sections")
        for name in PANES:
            item = QListWidgetItem(name)
            self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._show)
        self.stack = QStackedWidget()
        root.addWidget(self.nav)
        root.addWidget(self.stack, 1)
        self._pages = [self._general(), self._voice(), self._models(), self._safety(), self._shortcuts(), self._privacy(), self._about()]
        for page in self._pages:
            self.stack.addWidget(page)
        self.nav.setCurrentRow(0)
        self.setStyleSheet(f"background: {colors()['surface']}; color: {colors()['ink']};")

    def _page(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(20, 16, 20, 16)
        heading = QLabel(title)
        heading.setFont(QFont("Inter", 14, QFont.Weight.DemiBold))
        heading.setAccessibleName(title)
        layout.addWidget(heading)
        return widget, layout

    def _show(self, row: int) -> None:
        self.stack.setCurrentIndex(row)

    def _general(self) -> QWidget:
        widget, layout = self._page("General")
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.setAccessibleName("Input mode")
        self.mode.addItems(["Dry-run", "Background", "Drive"])
        self.mode.setCurrentIndex({"dry-run": 0, "background": 1, "drive": 2}.get(self.model.mode, 0))
        self.mode.currentIndexChanged.connect(self._mode)
        form.addRow("Input mode", self.mode)
        self.buddy = QCheckBox("Show the buddy")
        self.buddy.setChecked(self.model.show_buddy)
        self.buddy.setAccessibleName("Show the buddy")
        self.buddy.toggled.connect(lambda on: self.change("show_buddy", on))
        self.follow = QCheckBox("Follow my cursor when idle")
        self.follow.setChecked(self.model.follow_cursor)
        self.follow.setAccessibleName("Follow my cursor when idle")
        self.follow.toggled.connect(lambda on: self.change("follow_cursor", on))
        form.addRow("", self.buddy)
        form.addRow("", self.follow)
        layout.addLayout(form)
        layout.addStretch(1)
        return widget

    def _mode(self, index: int) -> None:
        mode = ("dry-run", "background", "drive")[index]
        if mode == "drive" and not self.model.drive_allowed:
            self.mode.setCurrentIndex({"dry-run": 0, "background": 1, "drive": 2}[self.model.mode])
            return
        self.model.mode = mode
        self.change("mode_default", mode)

    def _voice(self) -> QWidget:
        widget, layout = self._page("Voice")
        self.speak = QCheckBox("Speak replies")
        self.speak.setChecked(self.model.voice_on)
        self.speak.setAccessibleName("Speak replies")
        self.speak.toggled.connect(lambda on: self.change("voice_on", on))
        layout.addWidget(self.speak)
        self.engine = QComboBox()
        self.engine.setAccessibleName("Voice engine")
        self.engine.addItems(["piper", "espeak-ng", "provider"])
        if self.model.voice in ("piper", "espeak-ng", "provider"):
            self.engine.setCurrentText(self.model.voice)
        self.engine.currentTextChanged.connect(lambda text: self.change("voice", text))
        layout.addWidget(QLabel("Spoken on this computer with piper or espeak-ng. A provider voice sends the reply text to that provider."))
        layout.addWidget(self.engine)
        note = QLabel("The microphone opens while you hold the talk keys, and stays open while Live is on.")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return widget

    def _models(self) -> QWidget:
        widget, layout = self._page("Models")
        row = QHBoxLayout()
        self.provider = QComboBox()
        self.provider.setAccessibleName("Provider")
        for item in PROVIDERS:
            self.provider.addItem(item["name"])
        names = [item["name"] for item in PROVIDERS]
        if self.model.provider in names:
            self.provider.setCurrentIndex(names.index(self.model.provider))
        self.provider.currentTextChanged.connect(self._provider)
        self.model_field = Field("Model", accessible="Model")
        self.model_field.setText(self.model.model_name)
        self.model_field.editingFinished.connect(self._model_edited)
        row.addWidget(self.provider)
        row.addWidget(self.model_field, 1)
        layout.addLayout(row)
        self.key_account = QComboBox()
        self.key_account.setAccessibleName("Key")
        for item in PROVIDERS:
            if item["key"]:
                self.key_account.addItem(item["key"])
        self.key_field = Field("Paste the key", secret=True, accessible="API key")
        self.key_status = QLabel("")
        self.key_status.setWordWrap(True)
        save = SecondaryButton("Save key", "Save key")
        save.clicked.connect(self._save_key)
        layout.addWidget(self.key_account)
        layout.addWidget(self.key_field)
        layout.addWidget(save, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.key_status)
        note = QLabel(
            "Keys stay in the Secret Service. Freefall hands the selected model's key only to the brain it starts on this computer. The key is never written to this window's files or logs."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        self._refresh_key_status()
        return widget

    def _provider(self, name: str) -> None:
        spec = provider_named(name)
        self.model.provider = spec["name"]
        self.model.model_name = spec["model"]
        self.model_field.setText(spec["model"])
        self.change("provider", spec["name"])
        self.change("model", spec["model"])

    def _model_edited(self) -> None:
        self.model.model_name = self.model_field.text().strip() or self.model.model_name
        self.change("model", self.model.model_name)

    def _save_key(self) -> None:
        name = self.key_account.currentText()
        value = self.key_field.text()
        self.key_field.clear()
        if name and value:
            self.on_secret(name, value)

    def _refresh_key_status(self) -> None:
        name = self.key_account.currentText() if hasattr(self, "key_account") else ""
        if name and name in self.model.secret_names:
            self.key_status.setText(f"{name} saved in the Secret Service")
        elif name:
            self.key_status.setText(f"{name} is not saved yet")

    def _safety(self) -> QWidget:
        widget, layout = self._page("Safety")
        self.confirm = QCheckBox("Ask before sending, deleting, paying or entering a password")
        self.confirm.setChecked(self.model.confirm_risky)
        self.confirm.setAccessibleName("Ask before risky steps")
        self.confirm.toggled.connect(lambda on: self.change("confirm_risky", on))
        self.drive = QCheckBox("Allow Drive mode")
        self.drive.setChecked(self.model.drive_allowed)
        self.drive.setAccessibleName("Allow Drive mode")
        self.drive.setAccessibleDescription("Drive uses your real mouse and keyboard. Press Esc twice to stop.")
        self.drive.toggled.connect(lambda on: self.change("drive_allowed", on))
        layout.addWidget(self.confirm)
        layout.addWidget(self.drive)
        layout.addWidget(QLabel("Stop: Esc twice, always on."))
        self.contrast = QCheckBox("Increase contrast")
        self.contrast.setChecked(self.model.increase_contrast)
        self.contrast.setAccessibleName("Increase contrast")
        self.contrast.toggled.connect(self._contrast)
        self.motion = QCheckBox("Reduce motion")
        self.motion.setChecked(self.model.motion.reduce)
        self.motion.setAccessibleName("Reduce motion")
        self.motion.toggled.connect(self._motion)
        layout.addWidget(self.contrast)
        layout.addWidget(self.motion)
        layout.addStretch(1)
        return widget

    def _contrast(self, on: bool) -> None:
        self.model.increase_contrast = on
        self.model.save_local()

    def _motion(self, on: bool) -> None:
        self.model.motion.reduce = on
        self.model.save_local()

    def _shortcuts(self) -> QWidget:
        widget, layout = self._page("Shortcuts")
        form = QFormLayout()
        talk = QLabel(self.model.shortcut or TALK_SHORTCUT)
        talk.setAccessibleName(f"Push to talk {TALK_SHORTCUT}")
        form.addRow("Push to talk", talk)
        form.addRow("Stop everything", QLabel("Esc Esc"))
        form.addRow("Confirm / cancel", QLabel("Return / Esc"))
        layout.addLayout(form)
        note = QLabel("The global binding is registered through the GlobalShortcuts portal. Rebind it in System Settings. Holding the Talk button in the menu does the same thing.")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return widget

    def _privacy(self) -> QWidget:
        widget, layout = self._page("Privacy")
        self.capture = QComboBox()
        self.capture.setAccessibleName("Share")
        self.capture.addItem("Whole screen", "screen")
        self.capture.addItem("Private mode: one app", "app")
        self.capture.setCurrentIndex(1 if self.model.capture == "app" else 0)
        self.capture.currentIndexChanged.connect(self._capture)
        self.apps = QComboBox()
        self.apps.setAccessibleName("App to share")
        self._fill_apps()
        layout.addWidget(self.capture)
        layout.addWidget(self.apps)
        self.privacy_text = QLabel("")
        self.privacy_text.setWordWrap(True)
        layout.addWidget(self.privacy_text)
        perms = QLabel("Permissions are the desktop portals: ScreenCast, RemoteDesktop, GlobalShortcuts, microphone, and AT-SPI.")
        perms.setWordWrap(True)
        layout.addWidget(perms)
        for kind, label in (
            ("screencast", "Screen sharing"),
            ("remote_desktop", "Remote control"),
            ("global_shortcuts", "Shortcuts"),
            ("accessibility", "Accessibility"),
            ("microphone", "Microphone"),
        ):
            row = QHBoxLayout()
            state = "Granted" if self.model.permissions.get(kind) else "Not granted"
            text = QLabel(f"{label}: {state}")
            text.setAccessibleName(f"{label} {state}")
            button = SecondaryButton("Allow", f"Allow {label}")
            button.clicked.connect(lambda _checked=False, k=kind: self.on_permission(k))
            row.addWidget(text, 1)
            row.addWidget(button)
            layout.addLayout(row)
        layout.addStretch(1)
        self._refresh_privacy()
        return widget

    def _fill_apps(self) -> None:
        self.apps.clear()
        self.apps.addItem("Pick an app", "")
        for app in self.model.apps:
            self.apps.addItem(app.get("title") or app.get("name") or "", app.get("name") or "")

    def _capture(self, _index: int) -> None:
        self.model.capture = self.capture.currentData()
        self.change("capture", self.model.capture)
        self.change("private_default", "true" if self.model.capture == "app" else "false")
        self._refresh_privacy()

    def _refresh_privacy(self) -> None:
        from freefall_ui.disclosure import indicator

        self.privacy_text.setText(indicator(self.model.capture, self.model.private_app, self.model.current_recipients(), False))

    def _about(self) -> QWidget:
        widget, layout = self._page("About")
        row = QHBoxLayout()
        mark = ZoomableImage(drop_pixmap("idle", 64), "about-mark", "Freefall mark. Activate to enlarge.")
        mark.bind(self.model.zoom)
        mark.activated = lambda: self.on_zoom("about-mark")
        row.addWidget(mark)
        text = QVBoxLayout()
        text.addWidget(QLabel("Freefall"))
        text.addWidget(QLabel("Open source, model-agnostic. Linux companion."))
        row.addLayout(text)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        return widget

    def change(self, key: str, value) -> None:
        self.on_setting(key, value)

    def on_setting(self, key: str, value) -> None:
        pass

    def on_secret(self, name: str, value: str) -> None:
        pass

    def on_permission(self, kind: str) -> None:
        pass

    def on_zoom(self, token: str) -> None:
        pass
