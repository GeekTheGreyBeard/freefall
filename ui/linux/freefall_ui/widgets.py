"""Shared Freefall controls: the Drop, buttons, fields, and the image lightbox."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QSize
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QLineEdit, QPushButton, QWidget

from freefall_ui.theme import LIGHT, palette, state_dot

_COLORS = dict(LIGHT)


def colors() -> dict[str, str]:
    return _COLORS


def set_colors(dark: bool) -> dict[str, str]:
    global _COLORS
    _COLORS = dict(palette(dark))
    return _COLORS


def qcolor(key: str, alpha: int | None = None) -> QColor:
    color = QColor(_COLORS[key])
    if alpha is not None:
        color.setAlpha(alpha)
    return color


def apply_font(widget) -> None:
    font = QFont("Inter")
    font.setPixelSize(13)
    if not font.exactMatch():
        font = QFont()
        font.setPixelSize(13)
    widget.setFont(font)


def drop_path(origin: QPointF, size: float) -> QPainterPath:
    """Teardrop with the hotspot at the top-left tip, matching the macOS Drop."""
    k = size / 28.0
    ox, oy = origin.x(), origin.y()
    circle = QPainterPath()
    circle.addEllipse(QRectF(ox + 7 * k, oy + 7 * k, 18 * k, 18 * k))
    cone = QPainterPath()
    cone.moveTo(ox + 3 * k, oy + 3 * k)
    cone.lineTo(ox + 18.43 * k, oy + 7.34 * k)
    cone.lineTo(ox + 7.34 * k, oy + 18.43 * k)
    cone.closeSubpath()
    return circle.united(cone)


def paint_drop(painter: QPainter, rect: QRectF, state: str, contrast: bool = False) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = drop_path(rect.topLeft(), rect.width())
    if state in ("paused",):
        stops = (_COLORS["hold"], _COLORS["hold"], _COLORS["hold_deep"])
    elif state == "error":
        stops = (_COLORS["cutaway"], _COLORS["cutaway"], _COLORS["cutaway"])
    elif state == "stopped":
        stops = (_COLORS["ink2"], _COLORS["ink2"], _COLORS["ink"])
    else:
        stops = (_COLORS["canopy_hi"], _COLORS["canopy"], _COLORS["canopy_deep"])
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0, QColor(stops[0]))
    gradient.setColorAt(0.55, QColor(stops[1]))
    gradient.setColorAt(1, QColor(stops[2]))
    painter.fillPath(path, gradient)
    pen = QPen(QColor(255, 255, 255, 230), max(1.0, rect.width() / 18))
    painter.strokePath(path, pen)
    if contrast:
        painter.strokePath(path, QPen(qcolor("ink"), max(1.6, rect.width() / 14)))
    painter.setPen(QColor("white"))
    font = QFont("Inter")
    font.setPixelSize(max(8, int(rect.width() * 0.36)))
    font.setWeight(QFont.Weight.Bold)
    painter.setFont(font)
    if state == "paused":
        bar_w = rect.width() * 0.08
        bar_h = rect.width() * 0.26
        cx, cy = rect.center().x(), rect.center().y() + rect.width() * 0.04
        painter.setBrush(QColor("white"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(cx - bar_w * 1.6, cy - bar_h / 2, bar_w, bar_h), 1, 1)
        painter.drawRoundedRect(QRectF(cx + bar_w * 0.6, cy - bar_h / 2, bar_w, bar_h), 1, 1)
    elif state == "error":
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "!")
    elif state == "stopped":
        painter.setBrush(QColor("white"))
        painter.setPen(Qt.PenStyle.NoPen)
        side = rect.width() * 0.22
        painter.drawRoundedRect(QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2 + 1, side, side), 1, 1)
    elif state == "listening":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(_COLORS["canopy"]), max(1.2, rect.width() / 22)))
        ring = rect.adjusted(rect.width() * 0.08, rect.width() * 0.08, -rect.width() * 0.08, -rect.width() * 0.08)
        painter.drawEllipse(ring)
    painter.restore()


def drop_pixmap(state: str, size: int = 64, contrast: bool = False) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    paint_drop(painter, QRectF(1, 1, size - 2, size - 2), state, contrast)
    painter.end()
    return pixmap


class PrimaryButton(QPushButton):
    def __init__(self, text: str, accessible: str | None = None) -> None:
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(accessible or text)
        self.setFixedHeight(28)
        self.setMinimumWidth(self.sizeHint().width())

    def sizeHint(self) -> QSize:
        width = QFontMetrics(self.font()).horizontalAdvance(self.text()) + 28
        return QSize(max(88, width), 28)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if not self.isEnabled():
            fill = qcolor("button_disabled")
            text = qcolor("ink2")
        elif self.isDown():
            fill = qcolor("button_pressed")
            text = qcolor("on_button")
        else:
            fill = qcolor("button")
            text = qcolor("on_button")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 7, 7)
        painter.setPen(text)
        font = QFont("Inter", 10)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        if self.hasFocus():
            painter.setPen(QPen(qcolor("focus"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -2, -2), 8, 8)
        painter.end()


class SecondaryButton(QPushButton):
    def __init__(self, text: str, accessible: str | None = None) -> None:
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(accessible or text)
        self.setFixedHeight(28)

    def sizeHint(self) -> QSize:
        width = QFontMetrics(self.font()).horizontalAdvance(self.text()) + 28
        return QSize(max(72, width), 28)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor("surface"))
        painter.drawRoundedRect(rect, 7, 7)
        painter.setPen(QPen(qcolor("ink"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 7, 7)
        painter.setPen(qcolor("ink") if self.isEnabled() else qcolor("ink3"))
        font = QFont("Inter")
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        if self.hasFocus():
            painter.setPen(QPen(qcolor("focus"), 2))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -2, -2), 8, 8)
        painter.end()


class LinkButton(QPushButton):
    def __init__(self, text: str, accessible: str | None = None) -> None:
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(accessible or text)
        self.setFlat(True)
        self.setFixedHeight(28)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setPen(qcolor("ink2"))
        font = QFont("Inter")
        font.setPixelSize(12)
        if self.hasFocus():
            font.setUnderline(True)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self.hasFocus():
            painter.setPen(QPen(qcolor("focus"), 2))
            painter.drawLine(4, self.height() - 3, self.width() - 4, self.height() - 3)
        painter.end()


class Field(QLineEdit):
    def __init__(self, placeholder: str = "", secret: bool = False, accessible: str = "") -> None:
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setAccessibleName(accessible or placeholder or "Text field")
        self.setFixedHeight(32)
        self.setFont(QFont("Inter", 10))
        if secret:
            self.setEchoMode(QLineEdit.EchoMode.Password)
        line = "#C5C8D0" if _COLORS["surface"] == "#FFFFFF" else "#4A4E5A"
        self.setStyleSheet(
            f"""
            QLineEdit {{
                background: {_COLORS['sunken']};
                color: {_COLORS['ink']};
                border: 1px solid {line};
                border-radius: 8px;
                padding: 4px 8px;
            }}
            QLineEdit:focus {{
                border: 2px solid {_COLORS['focus']};
            }}
            """
        )


class ZoomableImage(QWidget):
    """A pixmap that enlarges on click and closes on another click or a click away."""

    def __init__(self, pixmap: QPixmap, token: str, description: str) -> None:
        super().__init__()
        self.pixmap = pixmap
        self.token = token
        self.description = description
        self.setFixedSize(pixmap.size())
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(description)
        self.setAccessibleDescription("Activate to enlarge. Activate again, or press Escape, to close.")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom = None

    def bind(self, zoom) -> None:
        self._zoom = zoom

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self.pixmap)
        if self.hasFocus():
            painter.setPen(QPen(qcolor("focus"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
        painter.end()

    def mousePressEvent(self, event) -> None:
        if self._zoom is not None:
            self._zoom.click_image(self.token)
        self.activated()
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self._zoom is not None:
                self._zoom.click_image(self.token)
            self.activated()
            event.accept()
            return
        super().keyPressEvent(event)

    def activated(self) -> None:
        """Replaced by the window that owns the lightbox."""


def listening_rings(phase: float) -> list[tuple[float, float]]:
    """Scale and opacity of the two listening rings. phase is seconds."""
    pulse = 0.5 + 0.5 * math.sin(phase * 3.2)
    return [(1.15 + pulse * 0.25, 0.45), (1.45 + pulse * 0.2, 0.2)]


def breath(phase: float) -> float:
    return 0.5 + 0.5 * math.sin(phase * (2 * math.pi / 3.6))
