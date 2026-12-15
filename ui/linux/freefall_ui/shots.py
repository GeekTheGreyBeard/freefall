"""Render the tray, overlay, onboarding, and settings to PNG files."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from freefall_ui.dialogs import ConfirmDialog, Lightbox, TaskWindow, TranscriptWindow
from freefall_ui.geometry import Display
from freefall_ui.model import SessionModel
from freefall_ui.onboarding import Onboarding
from freefall_ui.overlay import shot_overlay
from freefall_ui.popover import Popover
from freefall_ui.settings import PANES, SettingsWindow
from freefall_ui.theme import STATES, STATE_WORD
from freefall_ui.widgets import apply_font, drop_pixmap, set_colors


def _app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    apply_font(app)
    set_colors(False)
    return app


def _save(image: QImage, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(path))


def _grab(widget: QWidget) -> QImage:
    widget.show()
    QApplication.processEvents()
    pixmap = widget.grab()
    widget.hide()
    return pixmap.toImage()


def _backdrop(widget_paint, width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#E6E8EE"))
    painter = QPainter(image)
    widget_paint(painter)
    painter.end()
    return image


def _demo_model() -> SessionModel:
    model = SessionModel()
    model.motion.reduce = True
    model.onboarded = True
    model.provider = "Demo"
    model.model_name = "demo"
    model.brain = "up"
    model.apps = [
        {"pid": 1, "name": "kate", "title": "Notes — Kate"},
        {"pid": 2, "name": "org.kde.dolphin", "title": "Home — Dolphin"},
    ]
    model.on_event("task", {"task_id": "1", "state": "active", "title": "Scroll the page", "notes": ["scroll down", "nothing clicked"]}, 0)
    model.on_event("task", {"task_id": "0", "state": "done", "title": "Open Kate", "notes": []}, 0)
    model.on_event("transcript", {"text": "scroll down", "final": True}, 0)
    model.on_event("say", {"text": "Dry run. Nothing was clicked."}, 0)
    model.on_event("label", {"text": "Would scroll"}, 0)
    model.on_event(
        "pointer.cue",
        {"display": 1, "x": 640, "y": 320, "label": "page", "kind": "point"},
        0,
    )
    model.on_event(
        "ink",
        {"shape": "circle", "params": {"x": 620, "y": 300, "w": 48, "h": 48}, "color": "#FF6233", "ttl_ms": 60000},
        0,
    )
    model.buddy = (640, 320)
    model.flight_to = (640, 320)
    model.flight_duration = 0
    model.state = "acting"
    return model


def render_shots(directory: str) -> int:
    _app()
    root = Path(directory)
    model = _demo_model()

    strip = QWidget()
    strip.setFixedSize(760, 120)
    layout = QVBoxLayout(strip)
    row = QWidget()
    from PySide6.QtWidgets import QHBoxLayout

    icons = QHBoxLayout(row)
    for state in STATES:
        cell = QWidget()
        col = QVBoxLayout(cell)
        label = QLabel()
        label.setPixmap(drop_pixmap(state, 48))
        label.setAccessibleName(STATE_WORD[state])
        name = QLabel(STATE_WORD[state])
        name.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        col.addWidget(label, alignment=Qt.AlignmentFlag.AlignHCenter)
        col.addWidget(name)
        icons.addWidget(cell)
    layout.addWidget(row)
    strip.setStyleSheet("background: white;")
    _save(_grab(strip), root / "tray-states.png")

    popover = Popover(model)
    _save(_grab(popover), root / "tray-menu.png")

    display = Display("DP-1", 0, 0, 960, 540, 1)
    overlay = shot_overlay(model, display)

    def paint_overlay(painter: QPainter) -> None:
        overlay._paint(painter, display)

    _save(_backdrop(paint_overlay, display.width, display.height), root / "overlay.png")

    listening = _demo_model()
    listening.state = "listening"
    listening.ptt = True
    listening.show_toast("Listening. Release to send.", 0, 100)
    listening.buddy = (480, 260)
    listening.flight_duration = 0
    listen_overlay = shot_overlay(listening, display)

    def paint_listen(painter: QPainter) -> None:
        listen_overlay._paint(painter, display)

    _save(_backdrop(paint_listen, display.width, display.height), root / "overlay-listening.png")

    stopped = _demo_model()
    stopped.state = "stopped"
    stopped.stopped_flash_until = 100
    stopped.show_toast("Stopped.", 0, 100)
    stopped.buddy = (480, 260)
    stopped.flight_duration = 0
    stop_overlay = shot_overlay(stopped, display)

    def paint_stop(painter: QPainter) -> None:
        stop_overlay._paint(painter, display)

    _save(_backdrop(paint_stop, display.width, display.height), root / "overlay-stopped.png")

    confirm_model = _demo_model()
    confirm_model.on_event(
        "confirm.request",
        {"confirm_id": "c1", "text": "Press Return (send this)", "risk": "high", "countdown_s": 8},
        0,
    )
    confirm_model.motion.t = 1
    confirm_model.buddy = (644, 324)
    confirm_model.flight_duration = 0
    confirm_overlay = shot_overlay(confirm_model, display)

    def paint_confirm(painter: QPainter) -> None:
        confirm_overlay._paint(painter, display)

    _save(_backdrop(paint_confirm, display.width, display.height), root / "overlay-confirm.png")

    dialog = ConfirmDialog(confirm_model)
    dialog.refresh()
    _save(_grab(dialog), root / "confirm-dialog.png")

    onboard = Onboarding(model)
    for page in (
        "microphone",
        "screen",
        "control",
        "shortcuts",
        "model",
        "share",
        "dry-run",
        "say-hi",
    ):
        model.page = page
        if page == "share":
            model.provider = "OpenRouter"
            model.model_name = "google/gemini-3.1-flash-lite"
            model.note_secret("OPENROUTER_API_KEY", True)
        onboard.refresh()
        _save(_grab(onboard), root / f"onboarding-{page}.png")

    settings = SettingsWindow(model)
    for index, name in enumerate(PANES):
        settings.nav.setCurrentRow(index)
        QApplication.processEvents()
        _save(_grab(settings), root / f"settings-{name.lower()}.png")

    tasks = TaskWindow(model)
    _save(_grab(tasks), root / "tasks.png")
    transcript = TranscriptWindow(model)
    _save(_grab(transcript), root / "transcript.png")

    light = Lightbox()
    light.show_pixmap(drop_pixmap("acting", 280))
    _save(_grab(light), root / "lightbox.png")

    # A second monitor, scaled, to show the cue landing on the right screen.
    wide = Display("DP-2", 1920, 0, 800, 450, 2)
    other = _demo_model()
    other.on_event("pointer.cue", {"display": 2, "x": 200, "y": 160, "label": "field", "kind": "click"}, 0)
    other.buddy = (200, 160)
    other.flight_duration = 0
    other.state = "acting"
    second = shot_overlay(other, Display("DP-2", 0, 0, 800, 450, 2))

    def paint_second(painter: QPainter) -> None:
        second._paint(painter, Display("DP-2", 0, 0, 800, 450, 2))

    _save(_backdrop(paint_second, 800, 450), root / "overlay-scaled-display.png")
    _ = wide
    _ = QRectF
    _ = QFont
    return 0
