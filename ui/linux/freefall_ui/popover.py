"""The tray popover: ask, mode, the task that is running, and recent work."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from freefall_ui.disclosure import MODE_NOTE, MODES, TALK_SHORTCUT, indicator
from freefall_ui.model import SessionModel
from freefall_ui.theme import STATE_WORD
from freefall_ui.widgets import Field, LinkButton, PrimaryButton, colors, drop_pixmap, qcolor


class Popover(QWidget):
    def __init__(self, model: SessionModel) -> None:
        super().__init__()
        self.model = model
        self.setAccessibleName("Freefall")
        self.setFixedWidth(360)
        self.setObjectName("freefall-popover")
        self._build()
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 10)
        root.setSpacing(8)
        header = QHBoxLayout()
        self.mark = QLabel()
        self.mark.setPixmap(drop_pixmap(self.model.state, 22))
        self.mark.setAccessibleName("Freefall")
        title = QLabel("Freefall")
        title.setFont(QFont("Inter", 11, QFont.Weight.DemiBold))
        title.setAccessibleName("Freefall")
        self.status = QLabel("Ready")
        self.status.setAccessibleName("Status")
        header.addWidget(self.mark)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.status)
        root.addLayout(header)

        self.sending = QLabel("")
        self.sending.setWordWrap(True)
        self.sending.setAccessibleName("What leaves this computer")
        root.addWidget(self.sending)

        ask_row = QHBoxLayout()
        self.talk = QPushButton()
        self.talk.setIcon(QIcon(drop_pixmap("listening", 22)))
        self.talk.setIconSize(QSize(22, 22))
        self.talk.setFixedSize(36, 36)
        self.talk.setAccessibleName("Talk")
        self.talk.setAccessibleDescription(f"Hold {TALK_SHORTCUT} to talk from any app. Press and hold this button too.")
        self.talk.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.ask = Field("Ask Freefall to do something", accessible="Ask Freefall to do something")
        ask_row.addWidget(self.talk)
        ask_row.addWidget(self.ask, 1)
        root.addLayout(ask_row)

        hint = QLabel(f"Hold {TALK_SHORTCUT} to talk from any app")
        hint.setAccessibleName(f"Talk shortcut: hold Ctrl and Space, from any app")
        root.addWidget(hint)
        self.hint = hint

        live_row = QHBoxLayout()
        self.live = QPushButton("Live off")
        self.live.setCheckable(True)
        self.live.setAccessibleName("Live mode")
        self.live.setAccessibleDescription("Talk while Freefall watches and acts.")
        self.live.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        live_row.addWidget(self.live)
        live_row.addStretch(1)
        root.addLayout(live_row)

        modes = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        self.mode_buttons: dict[str, QPushButton] = {}
        for mode in MODES:
            button = QPushButton({"dry-run": "Dry-run", "background": "Background", "drive": "Drive"}[mode])
            button.setCheckable(True)
            button.setAccessibleName(button.text())
            button.setAccessibleDescription(MODE_NOTE[mode])
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.mode_group.addButton(button)
            self.mode_buttons[mode] = button
            modes.addWidget(button)
        root.addLayout(modes)
        self.mode_note = QLabel(MODE_NOTE["dry-run"])
        self.mode_note.setWordWrap(True)
        root.addWidget(self.mode_note)

        self.now_title = QLabel("Now")
        self.now_title.setFont(QFont("Inter", 10, QFont.Weight.DemiBold))
        self.now_body = QLabel("Nothing running.")
        self.now_body.setWordWrap(True)
        self.now_body.setAccessibleName("Current task")
        self.stop = PrimaryButton("Stop", "Stop task")
        root.addWidget(self.now_title)
        root.addWidget(self.now_body)
        root.addWidget(self.stop, alignment=Qt.AlignmentFlag.AlignLeft)

        self.recent = QLabel("Nothing yet. Ask for something above.")
        self.recent.setWordWrap(True)
        self.recent.setAccessibleName("Recent tasks")
        root.addWidget(QLabel("Recent"))
        root.addWidget(self.recent)

        footer = QHBoxLayout()
        self.tasks_button = LinkButton("Tasks", "Tasks")
        self.transcript_button = LinkButton("Transcript", "Transcript")
        self.settings_button = LinkButton("Settings", "Settings")
        self.doctor_button = LinkButton("Check setup", "Check setup")
        footer.addWidget(self.tasks_button)
        footer.addWidget(self.transcript_button)
        footer.addWidget(self.settings_button)
        footer.addWidget(self.doctor_button)
        root.addLayout(footer)
        self._apply_colors()

    def _apply_colors(self) -> None:
        c = colors()
        self.setStyleSheet(
            f"""
            QWidget#freefall-popover {{ background: {c['surface']}; color: {c['ink']}; }}
            QLabel {{ color: {c['ink']}; }}
            QPushButton {{ color: {c['ink']}; background: {c['sunken']}; border: 1px solid {c['focus']}; border-radius: 7px; padding: 4px 8px; }}
            QPushButton:focus {{ border: 2px solid {c['focus']}; }}
            QPushButton:checked {{ background: {c['surface']}; font-weight: 600; }}
            """
        )
        self.hint.setStyleSheet(f"color: {c['ink2']};")
        self.sending.setStyleSheet(f"color: {c['ink2']};")
        self.mode_note.setStyleSheet(f"color: {c['ink2']};")

    def refresh(self) -> None:
        state = self.model.state if self.model.state in STATE_WORD else "idle"
        word = STATE_WORD[state]
        if self.model.detail and state != "idle":
            word = f"{word}"
        self.status.setText(word)
        self.status.setAccessibleName(f"Status: {word}")
        self.mark.setPixmap(drop_pixmap(state, 22, self.model.increase_contrast))
        names = self.model.current_recipients()
        active = state not in ("idle", "stopped")
        self.sending.setText(indicator(self.model.capture, self.model.private_app, names, active))
        listening = self.model.ptt or state == "listening"
        self.talk.setAccessibleName("Stop listening" if listening else "Talk")
        self.talk.setIcon(QIcon(drop_pixmap("listening" if listening else "idle", 22, self.model.increase_contrast)))
        for mode, button in self.mode_buttons.items():
            button.setChecked(mode == self.model.mode)
            if mode == "drive" and not self.model.drive_allowed:
                button.setEnabled(False)
                button.setAccessibleDescription("Turn on Allow Drive mode in Settings first. " + MODE_NOTE[mode])
            else:
                button.setEnabled(True)
        self.mode_note.setText(MODE_NOTE.get(self.model.mode, ""))
        self.live.setChecked(self.model.live)
        self.live.setText("Live on" if self.model.live else "Live off")
        task = self.model.active_task()
        if task:
            steps = "\n".join(f"• {note}" for note in task.notes) if task.notes else ""
            self.now_body.setText(f"{task.title}\n{steps}".strip())
            self.stop.setVisible(True)
        else:
            self.now_body.setText("Nothing running.")
            self.stop.setVisible(False)
        recent = [item for item in self.model.tasks if item.state != "active"][:3]
        if recent:
            self.recent.setText("\n".join(f"{item.title} ({item.state})" for item in recent))
        else:
            self.recent.setText("Nothing yet. Ask for something above.")
        if self.model.error:
            self.sending.setText(self.model.error)
