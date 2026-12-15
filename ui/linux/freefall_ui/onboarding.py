"""First-run window. One step per permission, then the model, what leaves
this computer, a dry run, and the talk shortcut.

Linux permissions are the desktop portals: microphone, ScreenCast,
RemoteDesktop (plus AT-SPI), and GlobalShortcuts. The portal dialog itself
is shown by the backend when the UI calls permissions.request.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from freefall_ui.disclosure import MODE_NOTE, PRIVATE_HINT, PROVIDERS, TALK_SHORTCUT, provider_named
from freefall_ui.model import ONBOARDING_PAGES, SessionModel
from freefall_ui.widgets import Field, LinkButton, PrimaryButton, SecondaryButton, colors, paint_drop


COPY = {
    "microphone": (
        "Let Freefall hear you",
        "Freefall hears you while you hold the talk keys, and all the time in Live mode. Your voice goes to the model you pick. Your desktop will ask for the microphone.",
        "Allow microphone",
        "microphone",
    ),
    "screen": (
        "Let Freefall see your screen",
        "While it is running, Freefall streams your whole screen to the model you pick, so it can see what you see and where to click. Your desktop will ask to share the screen (ScreenCast).",
        "Allow screen sharing",
        "screencast",
    ),
    "control": (
        "Let Freefall use your apps",
        "Remote control lets Freefall press buttons and type for you, and stop the moment you touch the mouse or keyboard. Your desktop will ask for remote control (RemoteDesktop). Accessibility (AT-SPI) lets it press controls without moving the pointer.",
        "Allow remote control",
        "remote_desktop",
    ),
    "shortcuts": (
        "Let Freefall hear the talk keys",
        f"The talk shortcut is {TALK_SHORTCUT}. Esc twice stops everything. Your desktop will ask to register those global shortcuts. You can rebind them in System Settings.",
        "Allow shortcuts",
        "global_shortcuts",
    ),
    "model": ("Pick a model", "Any provider works. Your key is saved in the Secret Service (KWallet on KDE, the keyring on GNOME) and is handed only to the brain Freefall starts on this computer. This window never keeps the key.", "", ""),
    "share": ("What leaves your computer", "", "", ""),
    "dry-run": (
        "Try a dry run",
        "Freefall looks at your screen and plans its steps. Dry run: it draws where it would act and clicks nothing.",
        "",
        "",
    ),
    "say-hi": ("Say hi", f"Hold {TALK_SHORTCUT} and say hello. Let go when you are done.", "", ""),
}


class Art(QWidget):
    def __init__(self, model: SessionModel) -> None:
        super().__init__()
        self.model = model
        self.on_activated = None
        self.setFixedHeight(168)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Freefall mark")
        self.setAccessibleDescription("Select to enlarge the mark. Select again, or click away, to close it.")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if callable(self.on_activated):
            self.on_activated()
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            if callable(self.on_activated):
                self.on_activated()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        stops = colors()["altitude"]
        gradient = QLinearGradient(0, 0, 0, self.height())
        for index, stop in enumerate(stops):
            gradient.setColorAt(index / (len(stops) - 1), QColor(stop))
        painter.fillRect(self.rect(), gradient)
        state = {
            "microphone": "listening",
            "screen": "idle",
            "control": "acting",
            "shortcuts": "listening",
            "model": "thinking",
            "share": "idle",
            "dry-run": "acting",
            "say-hi": "listening",
        }.get(self.model.page, "idle")
        paint_drop(painter, QRectF(self.width() / 2 - 36, self.height() / 2 - 36, 72, 72), state)
        painter.end()


class Onboarding(QWidget):
    def __init__(self, model: SessionModel) -> None:
        super().__init__()
        self.model = model
        self.setWindowTitle("Freefall")
        self.setAccessibleName("Freefall setup")
        self.setFixedSize(540, 520)
        self._pending_kind = ""
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.art = Art(model)
        root.addWidget(self.art)
        body = QVBoxLayout()
        body.setContentsMargins(32, 16, 32, 20)
        self.progress = QLabel()
        self.progress.setAccessibleName("Progress")
        self.title = QLabel()
        self.title.setFont(QFont("Inter", 18, QFont.Weight.DemiBold))
        self.title.setWordWrap(True)
        self.copy = QLabel()
        self.copy.setWordWrap(True)
        self.copy.setAccessibleDescription("Setup explanation")
        body.addWidget(self.progress)
        body.addWidget(self.title)
        body.addWidget(self.copy)
        self.stack = QVBoxLayout()
        body.addLayout(self.stack)
        body.addStretch(1)
        root.addLayout(body, 1)
        self._rows: list[QWidget] = []
        self.refresh()

    def refresh(self) -> None:
        self._discard(self.stack)
        page = self.model.page
        index = ONBOARDING_PAGES.index(page) + 1
        self.progress.setText(f"Step {index} of {len(ONBOARDING_PAGES)}")
        self.progress.setAccessibleName(f"Step {index} of {len(ONBOARDING_PAGES)}")
        title, body, _button, _kind = COPY[page]
        self.title.setText(title)
        self.title.setAccessibleName(title)
        self.copy.setText(body)
        self.art.update()
        if page in {"microphone", "screen", "control", "shortcuts"}:
            self._permission(page)
        elif page == "model":
            self._model()
        elif page == "share":
            self._share()
        elif page == "dry-run":
            self._dry_run()
        else:
            self._say_hi()
        c = colors()
        self.setStyleSheet(f"background: {c['surface']}; color: {c['ink']};")
        self.copy.setStyleSheet(f"color: {c['ink2']}; background: transparent;")
        self.progress.setStyleSheet(f"color: {c['ink3']}; background: transparent;")
        self.title.setStyleSheet(f"color: {c['ink']}; background: transparent;")
        self.art.update()

    def _discard(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            child = item.layout()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
            elif child is not None:
                self._discard(child)

    def _permission(self, page: str) -> None:
        _title, _body, button, kind = COPY[page]
        row = QHBoxLayout()
        allow = PrimaryButton(button, button)
        skip = SecondaryButton("Not now", "Not now")
        allow.clicked.connect(lambda _checked=False, k=kind: self.request_permission(k))
        skip.clicked.connect(self.skip)
        row.addWidget(allow)
        row.addWidget(skip)
        row.addStretch(1)
        self.stack.addLayout(row)
        granted = self.model.permissions.get(kind)
        if page == "control":
            granted = granted and self.model.permissions.get("accessibility", False)
        detail = self.model.permission_detail.get(kind, "")
        if granted:
            status = "Done"
        elif self._pending_kind == kind:
            status = "Waiting for the desktop dialog"
        else:
            status = detail or "Not granted yet"
        label = QLabel(status)
        label.setAccessibleName(status)
        label.setStyleSheet(f"color: {colors()['ink2']};")
        self.stack.addWidget(label)
        if granted:
            nxt = PrimaryButton("Next", "Next")
            nxt.clicked.connect(self.advance)
            self.stack.addWidget(nxt, alignment=Qt.AlignmentFlag.AlignLeft)

    def _model(self) -> None:
        row = QHBoxLayout()
        self.provider = QComboBox()
        self.provider.setAccessibleName("Provider")
        for item in PROVIDERS:
            self.provider.addItem(item["name"])
        names = [item["name"] for item in PROVIDERS]
        if self.model.provider in names:
            self.provider.setCurrentIndex(names.index(self.model.provider))
        self.provider.currentTextChanged.connect(self._provider_changed)
        self.model_field = Field("Model", accessible="Model")
        self.model_field.setText(self.model.model_name)
        row.addWidget(self.provider)
        row.addWidget(self.model_field, 1)
        self.stack.addLayout(row)
        spec = provider_named(self.provider.currentText())
        self.key_field = Field(f"Paste your {spec['name']} key", secret=True, accessible=f"{spec['name']} key")
        self.key_status = QLabel("")
        self.key_status.setStyleSheet(f"color: {colors()['ink2']};")
        if spec["key"]:
            self.stack.addWidget(self.key_field)
            keys = QHBoxLayout()
            save = SecondaryButton("Save key", "Save key")
            save.clicked.connect(self.save_key)
            keys.addWidget(save)
            keys.addStretch(1)
            self.stack.addLayout(keys)
            if spec["key"] in self.model.secret_names:
                self.key_status.setText(f"{spec['key']} saved in the Secret Service")
            self.stack.addWidget(self.key_status)
        hint = QLabel(spec["hint"])
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {colors()['ink3']};")
        self.stack.addWidget(hint)
        actions = QHBoxLayout()
        cont = PrimaryButton("Continue", "Continue")
        cont.clicked.connect(self.advance)
        demo = LinkButton("Use the Demo model", "Use the Demo model")
        demo.clicked.connect(self.use_demo)
        actions.addWidget(cont)
        actions.addWidget(demo)
        actions.addStretch(1)
        self.stack.addLayout(actions)

    def _provider_changed(self, name: str) -> None:
        spec = provider_named(name)
        self.model.provider = spec["name"]
        self.model.model_name = spec["model"]
        self.model_field.setText(spec["model"])
        self.on_provider(spec["name"], spec["model"])

    def _share(self) -> None:
        text = QLabel(self.model.disclosure_text())
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        text.setAccessibleName("What leaves your computer")
        self.stack.addWidget(text)
        extra = self.model.disclosure_new_line()
        if extra:
            line = QLabel(extra)
            line.setWordWrap(True)
            self.stack.addWidget(line)
        hint = QLabel(PRIVATE_HINT if self.model.capture != "app" else self.model.private_app or "Pick an app")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {colors()['ink2']};")
        self.stack.addWidget(hint)
        if self.model.capture == "app":
            self.app_picker = QComboBox()
            self.app_picker.setAccessibleName("App to share in Private mode")
            self.app_picker.addItem("Pick an app", "")
            for app in self.model.apps:
                self.app_picker.addItem(app.get("title") or app.get("name") or "", app.get("name") or "")
            self.app_picker.currentIndexChanged.connect(self._pick_app)
            self.stack.addWidget(self.app_picker)
        actions = QHBoxLayout()
        understand = PrimaryButton("I understand", "I understand")
        understand.clicked.connect(self.accept_share)
        if self.model.capture == "app" and not self.model.private_app:
            understand.setEnabled(False)
        toggle = LinkButton(
            "Share the whole screen" if self.model.capture == "app" else "Use Private mode instead",
            "Change what is shared",
        )
        toggle.clicked.connect(self.toggle_private)
        actions.addWidget(understand)
        actions.addWidget(toggle)
        actions.addStretch(1)
        self.stack.addLayout(actions)

    def _pick_app(self, index: int) -> None:
        self.model.private_app = self.app_picker.itemData(index) or ""
        self.on_private_app(self.model.private_app)

    def _dry_run(self) -> None:
        note = QLabel(self.model.demo_note or MODE_NOTE["dry-run"])
        note.setWordWrap(True)
        note.setAccessibleName("Dry run result")
        self.stack.addWidget(note)
        row = QHBoxLayout()
        run = PrimaryButton("Run a dry run", "Run a dry run")
        run.clicked.connect(self.run_demo)
        skip = LinkButton("Skip", "Skip dry run")
        skip.clicked.connect(self.advance)
        if self.model.demo_note:
            cont = PrimaryButton("Continue", "Continue")
            cont.clicked.connect(self.advance)
            row.addWidget(cont)
        row.addWidget(run)
        row.addWidget(skip)
        row.addStretch(1)
        self.stack.addLayout(row)

    def _say_hi(self) -> None:
        caps = QLabel(f"Ctrl  +  Space     Esc Esc stops everything")
        caps.setAccessibleName("Your talk shortcut: hold Ctrl and Space. Esc twice stops everything. Works in any app.")
        lit = self.model.state == "listening"
        caps.setStyleSheet(
            f"border: 2px solid {colors()['canopy'] if lit else colors()['ink']}; border-radius: 8px; padding: 8px;"
        )
        self.stack.addWidget(caps)
        row = QHBoxLayout()
        start = PrimaryButton("Start using Freefall", "Start using Freefall")
        start.clicked.connect(self.finish)
        skip = LinkButton("Skip for now", "Skip for now")
        skip.clicked.connect(self.finish)
        row.addWidget(start)
        row.addWidget(skip)
        row.addStretch(1)
        self.stack.addLayout(row)

    def request_permission(self, kind: str) -> None:
        self._pending_kind = kind
        self.on_permission(kind)

    def skip(self) -> None:
        self.advance()

    def advance(self) -> None:
        self.model.next_page()
        self.refresh()

    def use_demo(self) -> None:
        self.model.provider = "Demo"
        self.model.model_name = "demo"
        self.on_provider("Demo", "demo")
        self.refresh()

    def save_key(self) -> None:
        spec = provider_named(self.model.provider)
        value = self.key_field.text()
        self.key_field.clear()
        if spec["key"] and value:
            self.on_secret(spec["key"], value)

    def accept_share(self) -> None:
        self.model.accept_disclosure()
        self.advance()

    def toggle_private(self) -> None:
        self.model.capture = "screen" if self.model.capture == "app" else "app"
        self.on_capture(self.model.capture)
        self.refresh()

    def run_demo(self) -> None:
        self.model.demo_note = "Planning on your screen"
        self.on_demo()
        self.refresh()

    def finish(self) -> None:
        self.model.onboarded = True
        self.model.save_local()
        self.on_finished()

    # Hooks the application replaces.
    def on_permission(self, kind: str) -> None:
        pass

    def on_provider(self, name: str, model: str) -> None:
        pass

    def on_secret(self, name: str, value: str) -> None:
        pass

    def on_private_app(self, name: str) -> None:
        pass

    def on_capture(self, capture: str) -> None:
        pass

    def on_demo(self) -> None:
        pass

    def on_finished(self) -> None:
        self.close()
