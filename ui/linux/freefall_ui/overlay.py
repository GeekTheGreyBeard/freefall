"""Companion overlay: one surface per monitor, click-through except the pill.

On KDE (and other compositors with zwlr_layer_shell_v1) the pixels are
presented on a layer-shell surface. Everywhere else, including GNOME, each
monitor gets an always-on-top transparent window. Pointer position is polled,
because a click-through window does not receive motion events.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from freefall_ui.geometry import Display, Rect, input_region, place_cue
from freefall_ui.layer_shell import LayerSession
from freefall_ui.model import SessionModel
from freefall_ui.shell import choose_shell, desktop_kind, shell_reason
from freefall_ui.widgets import breath, colors, listening_rings, paint_drop, qcolor


class OverlayWindow(QWidget):
    def __init__(self, model: SessionModel, display: Display) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.BypassWindowManagerHint)
        self.model = model
        self.display = display
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAccessibleName("Freefall companion")
        self.setGeometry(display.x, display.y, display.width, display.height)
        self.pill = Rect(0, 0, 0, 0)
        self.pill_buttons: list[tuple[Rect, str]] = []
        self._clickable = False

    def set_clickable(self, on: bool) -> None:
        if on == self._clickable:
            return
        self._clickable = on
        # Changing window flags would hide the surface. The attribute alone
        # lets clicks through, and the pill takes them while the pointer is over it.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not on)
        if on:
            self.setFocus(Qt.FocusReason.OtherFocusReason)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint(painter, self.display)
        painter.end()

    def _paint(self, painter: QPainter, display: Display) -> None:
        model = self.model
        if not model.show_buddy:
            self.pill = Rect(0, 0, 0, 0)
            self.pill_buttons = []
            return
        now = model.motion.t
        self._paint_ink(painter, display, now)
        if model.cue is not None:
            placed = place_cue([display], model.cue)
        else:
            placed = None
        if placed is None and (model.buddy[0] < display.x or model.buddy[0] >= display.x + display.width):
            # Still draw a stopped/listening toast on the first display.
            if display.x == 0 or True:
                self._paint_toast(painter, display, now)
            self.pill = Rect(0, 0, 0, 0)
            return
        tip_x, tip_y = model.buddy_at(now)
        local_x, local_y = tip_x - display.x, tip_y - display.y
        if not (-40 <= local_x <= display.width + 40 and -40 <= local_y <= display.height + 40):
            self._paint_toast(painter, display, now)
            self.pill = Rect(0, 0, 0, 0)
            self.pill_buttons = []
            return
        self._paint_buddy(painter, local_x, local_y, now)
        self._paint_bubble(painter, local_x, local_y, display)
        self._paint_pill(painter, local_x, local_y, display)
        self._paint_toast(painter, display, now)

    def _paint_ink(self, painter: QPainter, display: Display, now: float) -> None:
        for ink in self.model.ink:
            if ink.until <= now:
                continue
            color = QColor(ink.color)
            color.setAlpha(220)
            pen = QPen(color, 2.5)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            x, y = ink.x - display.x, ink.y - display.y
            if ink.shape == "circle":
                painter.drawEllipse(QRectF(x, y, ink.w or 36, ink.h or 36))
            elif ink.shape in ("rect", "highlight"):
                painter.drawRoundedRect(QRectF(x, y, ink.w, ink.h), 6, 6)
            elif ink.shape in ("arrow", "line"):
                x2 = (ink.x2 if ink.x2 is not None else ink.x + ink.w) - display.x
                y2 = (ink.y2 if ink.y2 is not None else ink.y + ink.h) - display.y
                painter.drawLine(QPoint(int(x), int(y)), QPoint(int(x2), int(y2)))
                if ink.shape == "arrow":
                    painter.setBrush(color)
                    painter.drawEllipse(QRectF(x2 - 4, y2 - 4, 8, 8))
            elif ink.shape in ("text", "label") and ink.text:
                painter.setPen(qcolor("ink"))
                painter.drawText(QRectF(x, y, 240, 28), ink.text)

    def _paint_buddy(self, painter: QPainter, x: float, y: float, now: float) -> None:
        state = self.model.state
        scale = 1 + (0.035 * breath(now) if not self.model.motion.reduce else 0)
        if state == "listening" and not self.model.motion.reduce:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(qcolor("canopy"), 1.6))
            for ring_scale, alpha in listening_rings(now):
                color = qcolor("canopy")
                color.setAlpha(int(255 * alpha))
                painter.setPen(QPen(color, 1.5))
                d = 22 * ring_scale
                painter.drawEllipse(QRectF(x + 13 - d / 2, y + 13 - d / 2, d, d))
        size = 28 * scale
        paint_drop(
            painter,
            QRectF(x + 14 - size / 2, y + 14 - size / 2, size, size),
            state,
            self.model.increase_contrast,
        )

    def _paint_bubble(self, painter: QPainter, x: float, y: float, display: Display) -> None:
        text = self.model.say
        if not text:
            return
        flip = x + 280 > display.width
        width, height = 240, 64
        bx = x - width - 12 if flip else x + 36
        by = y - 10
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor("surface"))
        painter.drawRoundedRect(QRectF(bx, by, width, height), 14, 14)
        painter.setPen(QPen(qcolor("ink"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(bx, by, width, height), 14, 14)
        painter.setPen(qcolor("ink"))
        font = QFont("Inter")
        font.setPixelSize(13)
        painter.setFont(font)
        painter.drawText(QRectF(bx + 12, by + 8, width - 24, height - 16), Qt.TextFlag.TextWordWrap, text)

    def _paint_pill(self, painter: QPainter, x: float, y: float, display: Display) -> None:
        confirm = self.model.confirm
        if confirm is None and not (self.model.label and self.model.state not in ("idle", "stopped")):
            self.pill = Rect(0, 0, 0, 0)
            self.pill_buttons = []
            return
        if confirm is not None:
            label = confirm.text
            extra = f"  {max(0, int(confirm.remaining(self.model.motion.t)))}s"
            if confirm.risk:
                extra = f"  {confirm.risk}{extra}"
            buttons = [("Allow", "approve"), ("Cancel", "cancel")]
        else:
            label = self.model.label
            extra = ""
            buttons = [("Stop", "stop")]
        font = QFont("Inter")
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        text = label + extra
        text_w = painter.fontMetrics().horizontalAdvance(text) + 16
        button_w = 72
        width = min(display.width - 24, text_w + 12 + len(buttons) * (button_w + 6))
        height = 32
        px = min(max(8, x + 14 - width / 2), display.width - width - 8)
        py = min(y + 36, display.height - height - 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor("surface"))
        painter.drawRoundedRect(QRectF(px, py, width, height), 16, 16)
        painter.setPen(QPen(qcolor("focus") if self.model.increase_contrast else qcolor("ink"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(px, py, width, height), 16, 16)
        painter.setPen(qcolor("ink"))
        painter.drawText(QRectF(px + 12, py, text_w, height), Qt.AlignmentFlag.AlignVCenter, text)
        self.pill_buttons = []
        cursor = px + 12 + text_w
        for title, action in buttons:
            rect = Rect(cursor, py + 4, button_w, height - 8)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor("button") if action == "approve" else qcolor("sunken"))
            painter.drawRoundedRect(QRectF(rect.x, rect.y, rect.width, rect.height), 6, 6)
            painter.setPen(qcolor("on_button") if action == "approve" else qcolor("ink"))
            painter.drawText(QRectF(rect.x, rect.y, rect.width, rect.height), Qt.AlignmentFlag.AlignCenter, title)
            self.pill_buttons.append((rect, action))
            cursor += button_w + 6
        self.pill = Rect(px, py, cursor - px, height)
        self.setAccessibleName(f"Freefall, {text}")

    def _paint_toast(self, painter: QPainter, display: Display, now: float) -> None:
        text = ""
        if now < self.model.stopped_flash_until:
            text = "Stopped"
        elif self.model.toast_visible(now):
            text = self.model.toast_visible(now)
        if not text:
            return
        font = QFont("Inter")
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(text) + 28
        rect = QRectF((display.width - width) / 2, 28, width, 32)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor("ink"))
        painter.drawRoundedRect(rect, 16, 16)
        painter.setPen(qcolor("surface"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def mousePressEvent(self, event) -> None:
        local = event.position()
        for rect, action in self.pill_buttons:
            if rect.contains(local.x(), local.y()):
                self.pill_activated(action)
                event.accept()
                return
        event.ignore()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.model.confirm:
            self.pill_activated("approve")
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.model.confirm:
            self.pill_activated("cancel")
            event.accept()
            return
        super().keyPressEvent(event)

    def pill_activated(self, action: str) -> None:
        """Replaced by the controller."""


class OverlayController:
    def __init__(self, model: SessionModel) -> None:
        self.model = model
        self.windows: list[OverlayWindow] = []
        self.layer = LayerSession()
        self.strategy = "always-on-top"
        self.reason = ""
        self._timer = QTimer()
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._last_hover = False

    def start(self, use_layer_shell: bool = True) -> None:
        kind = desktop_kind()
        advertised = False
        if use_layer_shell and kind != "gnome":
            advertised = self.layer.connect()
            if advertised:
                try:
                    self.layer.map_outputs()
                except Exception:
                    advertised = False
                    self.layer.close()
        self.strategy = choose_shell(kind, advertised and self.layer.connected)
        if self.strategy != "wlr-layer-shell":
            self.layer.close()
        self.reason = shell_reason(kind, self.strategy)
        self.canvas = OverlayWindow(self.model, Display("DP-1", 0, 0, 1280, 720, 1))
        self.rebuild()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        for window in self.windows:
            window.close()
        self.windows.clear()
        self.layer.close()

    def displays(self) -> list[Display]:
        screens = QGuiApplication.screens() or []
        found: list[Display] = []
        for index, screen in enumerate(screens):
            geo = screen.geometry()
            found.append(
                Display(
                    name=screen.name() or f"DP-{index + 1}",
                    x=geo.x(),
                    y=geo.y(),
                    width=max(1, geo.width()),
                    height=max(1, geo.height()),
                    scale=float(screen.devicePixelRatio() or 1),
                )
            )
        if not found:
            found.append(Display("DP-1", 0, 0, 1280, 720, 1))
        return found

    def rebuild(self) -> None:
        for window in self.windows:
            window.close()
        self.windows = []
        if self.strategy == "wlr-layer-shell" and self.layer.connected:
            return
        for display in self.displays():
            window = OverlayWindow(self.model, display)
            window.pill_activated = self._pill
            window.show()
            self.windows.append(window)

    def _tick(self) -> None:
        point = QCursor_pos()
        hover = self._pointer_over_motion(point)
        now_before = self.model.motion.t
        self.model.hover(hover, now_before)
        if not hover:
            self.model.motion.advance(0.033)
        for window in self.windows:
            window.update()
            over_pill = window.pill.width > 0 and window.pill.contains(
                point.x() - window.display.x, point.y() - window.display.y
            )
            window.set_clickable(over_pill)
        if self.strategy == "wlr-layer-shell":
            try:
                self._present_layer(point)
            except Exception:
                self.strategy = "always-on-top"
                self.reason = shell_reason(desktop_kind(), self.strategy)
                self.layer.close()
                self.rebuild()
        timed_out = self.model.tick_confirm(self.model.motion.t)
        if timed_out:
            self._pill("cancel")

    def _pointer_over_motion(self, point: QPoint) -> bool:
        x, y = self.model.buddy_at(self.model.motion.t)
        if abs(point.x() - x) < 48 and abs(point.y() - y) < 48:
            return True
        for window in self.windows:
            local_x = point.x() - window.display.x
            local_y = point.y() - window.display.y
            if window.pill.width > 0 and window.pill.contains(local_x, local_y):
                return True
        return False

    def _present_layer(self, point: QPoint) -> None:
        from PySide6.QtGui import QImage

        for state in self.layer.outputs:
            logical_w = state.size[0] or state.width or 1280
            logical_h = state.size[1] or state.height or 720
            scale = max(1, state.scale)
            image = QImage(logical_w * scale, logical_h * scale, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            painter.scale(scale, scale)
            display = Display(state.name, state.x, state.y, logical_w, logical_h, scale)
            self.canvas.display = display
            self.canvas._paint(painter, display)
            painter.end()
            raw = bytes(image.constBits()) if hasattr(image, "constBits") else bytes(image.bits())
            from freefall_ui.layer_shell import premultiply_argb

            stride = image.bytesPerLine()
            pixels = premultiply_argb(raw, image.width(), image.height(), stride)
            self.layer.present(state.name, bytes(pixels), logical_w, logical_h, scale)
            local_x = point.x() - display.x
            local_y = point.y() - display.y
            pill = self.canvas.pill if self.canvas.pill.width and self.canvas.pill.contains(local_x, local_y) else None
            region = input_region(logical_w, logical_h, pill)
            self.layer.set_click_target(state.name, region[0] if region else None, (logical_w, logical_h))

    def _pill(self, action: str) -> None:
        self.on_pill(action)

    def on_pill(self, action: str) -> None:
        """Replaced by the application."""


def QCursor_pos() -> QPoint:
    from PySide6.QtGui import QCursor

    return QCursor.pos()


def shot_overlay(model: SessionModel, display: Display) -> OverlayWindow:
    """An overlay widget for screenshots, without a live timer."""
    window = OverlayWindow(model, display)
    window.resize(display.width, display.height)
    window.setWindowFlags(Qt.WindowType.Widget)
    return window
