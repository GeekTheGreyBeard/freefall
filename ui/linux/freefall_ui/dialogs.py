"""Tasks, transcript, confirmation, doctor, and the image lightbox."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from freefall_ui.model import SessionModel
from freefall_ui.widgets import LinkButton, PrimaryButton, SecondaryButton, colors, drop_pixmap, qcolor


class TaskWindow(QWidget):
    def __init__(self, model: SessionModel) -> None:
        super().__init__()
        self.model = model
        self.setWindowTitle("Freefall tasks")
        self.setAccessibleName("Tasks")
        self.setFixedSize(640, 420)
        root = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setAccessibleName("Task list")
        root.addWidget(self.list)
        row = QHBoxLayout()
        self.activate = SecondaryButton("Activate", "Activate task")
        self.finish = PrimaryButton("Finish", "Finish task")
        self.dismiss = SecondaryButton("Dismiss", "Dismiss task")
        self.activate.clicked.connect(lambda: self._act("activate"))
        self.finish.clicked.connect(lambda: self._act("finish"))
        self.dismiss.clicked.connect(lambda: self._act("dismiss"))
        row.addWidget(self.activate)
        row.addWidget(self.finish)
        row.addWidget(self.dismiss)
        row.addStretch(1)
        root.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        for task in self.model.tasks:
            notes = "; ".join(task.notes)
            item = QListWidgetItem(f"{task.title} — {task.state}" + (f" — {notes}" if notes else ""))
            item.setData(Qt.ItemDataRole.UserRole, task.task_id)
            item.setData(Qt.ItemDataRole.UserRole + 1, task.title)
            self.list.addItem(item)
        if self.list.count() == 0:
            self.list.addItem("No tasks yet")

    def _act(self, action: str) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        task_id = item.data(Qt.ItemDataRole.UserRole)
        title = item.data(Qt.ItemDataRole.UserRole + 1) or ""
        if task_id:
            self.on_action(str(task_id), action, str(title))

    def on_action(self, task_id: str, action: str, title: str) -> None:
        pass


class TranscriptWindow(QWidget):
    def __init__(self, model: SessionModel) -> None:
        super().__init__()
        self.model = model
        self.setWindowTitle("Freefall transcript")
        self.setAccessibleName("Transcript")
        self.setFixedSize(520, 420)
        root = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setAccessibleName("Transcript lines")
        root.addWidget(self.list)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        for line in self.model.transcript:
            who = "Freefall" if line.who == "freefall" else "You"
            suffix = "" if line.final else " …"
            item = QListWidgetItem(f"{who}: {line.text}{suffix}")
            self.list.addItem(item)
        if self.list.count() == 0:
            self.list.addItem("Nothing said yet. Hold Ctrl+Space and talk.")


class ConfirmDialog(QWidget):
    def __init__(self, model: SessionModel) -> None:
        super().__init__()
        self.model = model
        self.setWindowTitle("Freefall")
        self.setAccessibleName("Confirm")
        self.setFixedSize(420, 180)
        root = QVBoxLayout(self)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        self.text.setAccessibleName("Confirmation")
        root.addWidget(self.text)
        row = QHBoxLayout()
        self.allow = PrimaryButton("Allow", "Allow")
        self.cancel = SecondaryButton("Cancel", "Cancel")
        self.allow.clicked.connect(lambda: self.answer(True))
        self.cancel.clicked.connect(lambda: self.answer(False))
        row.addWidget(self.allow)
        row.addWidget(self.cancel)
        row.addStretch(1)
        root.addLayout(row)
        self.setStyleSheet(f"background: {colors()['surface']}; color: {colors()['ink']};")

    def refresh(self) -> None:
        confirm = self.model.confirm
        if confirm is None:
            self.text.setText("")
            return
        risk = f" ({confirm.risk})" if confirm.risk else ""
        left = max(0, int(confirm.remaining(self.model.motion.t)))
        self.text.setText(f"{confirm.text}{risk}\n{left} seconds. Hover pauses the countdown. Esc cancels. Return allows.")
        self.text.setAccessibleName(self.text.text())

    def answer(self, approved: bool) -> None:
        self.on_answer(approved)

    def on_answer(self, approved: bool) -> None:
        pass


class DoctorWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Freefall setup check")
        self.setAccessibleName("Setup check")
        self.setFixedSize(520, 360)
        root = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setAccessibleName("Setup checks")
        root.addWidget(self.list)

    def show_checks(self, checks: list[dict]) -> None:
        self.list.clear()
        for check in checks:
            status = check.get("status", "")
            label = check.get("label", check.get("id", ""))
            fix = check.get("fix") or ""
            text = f"{status}: {label}"
            if fix:
                text += f" — {fix}"
            item = QListWidgetItem(text)
            self.list.addItem(item)


class Lightbox(QWidget):
    """Enlarged image. A click on it, or a click on the dim area, closes it."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Freefall")
        self.setAccessibleName("Enlarged image. Click or press Escape to close.")
        self.setFixedSize(640, 480)
        self.pixmap = QPixmap()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def show_pixmap(self, pixmap: QPixmap) -> None:
        self.pixmap = pixmap
        self.show()
        self.raise_()
        self.setFocus()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(21, 23, 28, 210))
        if not self.pixmap.isNull():
            scaled = self.pixmap.scaled(420, 420, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        painter.setPen(qcolor("surface"))
        painter.drawText(16, self.height() - 24, "Click to close")
        painter.end()

    def mousePressEvent(self, event) -> None:
        self.close_zoom()
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_zoom()
            event.accept()
            return
        super().keyPressEvent(event)

    def close_zoom(self) -> None:
        self.on_close()
        self.close()

    def on_close(self) -> None:
        pass
