"""UI state. No screen capture, no input injection, no key values."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from freefall_ui.disclosure import Consent, first_run, new_recipients_line, provider_named, recipients
from freefall_ui.geometry import Cue, flight_duration, flight_point
from freefall_ui.protocol import scrub


def ui_state_path() -> Path:
    root = os.environ.get("XDG_STATE_HOME")
    base = Path(root) if root else Path.home() / ".local" / "state"
    return base / "freefall" / "ui-state.json"


# Keys the control socket accepts (protocol/ui-control.v1.json). Values on
# the wire are strings. private_default comes back as a boolean.
DAEMON_SETTINGS = ("provider", "model", "voice", "shortcut", "mode_default", "private_default")

# Chrome the schema does not carry. Kept in ui-state.json, never sent as secrets.
LOCAL_SETTINGS = (
    "confirm_risky",
    "drive_allowed",
    "show_buddy",
    "follow_cursor",
    "voice_on",
    "capture",
    "private_app",
)


def risk_label(value: Any) -> str:
    """Schema risk is a number from 0 to 1. A word is accepted too."""
    if isinstance(value, bool) or value is None or value == "":
        return ""
    if isinstance(value, (int, float)):
        if value >= 0.66:
            return "high"
        if value >= 0.33:
            return "medium"
        return "low"
    text = str(value).strip()
    try:
        return risk_label(float(text))
    except ValueError:
        return text


@dataclass
class TranscriptLine:
    text: str
    final: bool
    who: str = "you"  # you | freefall


@dataclass
class Task:
    task_id: str
    state: str
    title: str
    notes: list[str] = field(default_factory=list)
    updated: float = 0.0


@dataclass
class Confirm:
    confirm_id: str
    text: str
    risk: str
    total: float
    start: float
    paused_for: float = 0.0
    hover_start: float | None = None

    def remaining(self, now: float) -> float:
        extra = 0.0 if self.hover_start is None else now - self.hover_start
        return max(0.0, self.total - (now - self.start - self.paused_for - extra))


@dataclass
class Ink:
    shape: str
    x: float
    y: float
    w: float
    h: float
    x2: float | None
    y2: float | None
    text: str
    color: str
    until: float


@dataclass
class ImageZoom:
    """Click an image to enlarge it. Another click, or a click away, closes it."""

    open: bool = False
    token: str = ""

    def click_image(self, token: str) -> None:
        if self.open and self.token == token:
            self.open = False
            self.token = ""
            return
        self.open = True
        self.token = token

    def click_away(self) -> None:
        self.open = False
        self.token = ""


class MotionClock:
    """Animation time. Hover and the reduce-motion setting pause it."""

    def __init__(self) -> None:
        self.t = 0.0
        self.paused = False
        self.reduce = False

    def advance(self, dt: float) -> None:
        if self.paused or self.reduce:
            return
        if dt > 0:
            self.t += dt


ONBOARDING_PAGES = (
    "microphone",
    "screen",
    "control",
    "shortcuts",
    "model",
    "share",
    "dry-run",
    "say-hi",
)


class SessionModel:
    def __init__(self) -> None:
        self.state = "idle"
        self.detail = ""
        self.mode = "dry-run"
        self.provider = "Demo"
        self.model_name = "demo"
        self.voice = "piper"
        self.shortcut = "Ctrl+Space"
        self.capture = "screen"
        self.private_app = ""
        self.confirm_risky = True
        self.drive_allowed = False
        self.show_buddy = True
        self.follow_cursor = True
        self.voice_on = True
        self.live = False
        self.brain = "down"
        self.provider_spec = "Demo:demo"
        self.onboarded = False
        self.page = "microphone"
        self.secret_names: set[str] = set()
        self.transcript: list[TranscriptLine] = []
        self.tasks: list[Task] = []
        self.confirm: Confirm | None = None
        self.ink: list[Ink] = []
        self.label = ""
        self.say = ""
        self.say_at = 0.0
        self.cue: Cue | None = None
        self.buddy = (80.0, 80.0)
        self.flight_from = (80.0, 80.0)
        self.flight_to = (80.0, 80.0)
        self.flight_start = 0.0
        self.flight_duration = 0.0
        self.toast = ""
        self.toast_until = 0.0
        self.last_esc: float | None = None
        self.stopped_flash_until = 0.0
        self.ptt = False
        self.zoom = ImageZoom()
        self.motion = MotionClock()
        self.apps: list[dict[str, Any]] = []
        self.permissions: dict[str, bool] = {}
        self.permission_detail: dict[str, str] = {}
        self.error = ""
        self.demo_note = ""
        self.consent = Consent()
        self.accepted_names: list[str] = []
        self.increase_contrast = os.environ.get("FREEFALL_CONTRAST") == "1"
        self.motion.reduce = os.environ.get("FREEFALL_REDUCE_MOTION") == "1"
        self.load_local()

    def load_local(self) -> None:
        path = ui_state_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(data, dict):
            self.onboarded = bool(data.get("onboarded", self.onboarded))
            self.increase_contrast = bool(data.get("increase_contrast", self.increase_contrast))
            if "reduce_motion" in data:
                self.motion.reduce = bool(data["reduce_motion"])
            if "confirm_risky" in data:
                self.confirm_risky = bool(data["confirm_risky"])
            if "drive_allowed" in data:
                self.drive_allowed = bool(data["drive_allowed"])
            if "show_buddy" in data:
                self.show_buddy = bool(data["show_buddy"])
            if "follow_cursor" in data:
                self.follow_cursor = bool(data["follow_cursor"])
            if "voice_on" in data:
                self.voice_on = bool(data["voice_on"])
            if "capture" in data and data["capture"]:
                self.capture = str(data["capture"])
            if "private_app" in data:
                self.private_app = str(data.get("private_app") or "")
            stored = data.get("consent")
            if isinstance(stored, list):
                self.consent = Consent(set(str(item) for item in stored))

    def save_local(self) -> None:
        path = ui_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "onboarded": self.onboarded,
            "increase_contrast": self.increase_contrast,
            "reduce_motion": self.motion.reduce,
            "consent": sorted(self.consent.accepted or []),
            "confirm_risky": self.confirm_risky,
            "drive_allowed": self.drive_allowed,
            "show_buddy": self.show_buddy,
            "follow_cursor": self.follow_cursor,
            "voice_on": self.voice_on,
            "capture": self.capture,
            "private_app": self.private_app,
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def current_recipients(self) -> list[str]:
        live = "gemini-live:gemini" if self.live else None
        openai = "OPENAI_API_KEY" in self.secret_names and self.provider != "OpenAI"
        return recipients(self.provider, self.model_name, live, openai_key=openai or self.provider == "OpenAI" and "OPENAI_API_KEY" in self.secret_names)

    def disclosure_text(self) -> str:
        return first_run(self.current_recipients())

    def disclosure_new_line(self) -> str | None:
        return new_recipients_line(self.consent.unaccepted(self.current_recipients()) if self.consent.accepted is not None else [])

    def accept_disclosure(self) -> None:
        names = self.current_recipients()
        self.consent.accept(names)
        self.accepted_names = names
        self.save_local()

    def apply_settings(self, settings: dict[str, Any]) -> None:
        if "provider" in settings and settings["provider"]:
            self.provider = str(settings["provider"])
        if "model" in settings and settings["model"]:
            self.model_name = str(settings["model"])
        if "voice" in settings and settings["voice"]:
            self.voice = str(settings["voice"])
        if "shortcut" in settings and settings["shortcut"]:
            self.shortcut = str(settings["shortcut"])
        mode = settings.get("mode_default") or settings.get("mode")
        if mode:
            self.mode = str(mode)
        if "private_default" in settings:
            flag = settings["private_default"]
            if flag in (True, "true", "1", "yes"):
                self.capture = "app"
        if "private_app" in settings:
            self.private_app = str(settings.get("private_app") or "")
        if "capture" in settings and settings["capture"]:
            self.capture = str(settings["capture"])
        if "confirm_risky" in settings:
            self.confirm_risky = bool(settings["confirm_risky"])
        if "drive_allowed" in settings:
            self.drive_allowed = bool(settings["drive_allowed"])
        if "show_buddy" in settings:
            self.show_buddy = bool(settings["show_buddy"])
        if "follow_cursor" in settings:
            self.follow_cursor = bool(settings["follow_cursor"])
        if "voice_on" in settings:
            self.voice_on = bool(settings["voice_on"])
        if "onboarded" in settings:
            self.onboarded = bool(settings["onboarded"])

    def apply_local(self, key: str, value: Any) -> None:
        """Settings the control schema does not carry. Saved in ui-state.json."""
        if key == "confirm_risky":
            self.confirm_risky = bool(value)
        elif key == "drive_allowed":
            self.drive_allowed = bool(value)
        elif key == "show_buddy":
            self.show_buddy = bool(value)
        elif key == "follow_cursor":
            self.follow_cursor = bool(value)
        elif key == "voice_on":
            self.voice_on = bool(value)
        elif key == "capture":
            self.capture = str(value or "screen")
        elif key == "private_app":
            self.private_app = str(value or "")

    def note_secret(self, name: str, present: bool) -> None:
        if present:
            self.secret_names.add(name)
        else:
            self.secret_names.discard(name)

    def has_key_for_provider(self) -> bool:
        account = provider_named(self.provider)["key"]
        if not account:
            return True
        return account in self.secret_names

    def set_page(self, page: str) -> None:
        if page in ONBOARDING_PAGES:
            self.page = page

    def next_page(self) -> str:
        index = ONBOARDING_PAGES.index(self.page)
        if index + 1 < len(ONBOARDING_PAGES):
            self.page = ONBOARDING_PAGES[index + 1]
        return self.page

    def note_escape(self, now: float) -> bool:
        """True when Esc arrives twice within one second."""
        if self.last_esc is not None and now - self.last_esc <= 1.0:
            self.last_esc = None
            return True
        self.last_esc = now
        return False

    def show_toast(self, text: str, now: float, seconds: float = 2.4) -> None:
        self.toast = scrub(text)
        self.toast_until = now + seconds

    def toast_visible(self, now: float) -> str:
        if now <= self.toast_until and self.toast:
            return self.toast
        return ""

    def on_event(self, event: str, data: dict[str, Any], now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        if event == "state":
            self.state = str(data.get("state") or "idle")
            self.detail = scrub(str(data.get("detail") or ""))
            if self.state == "listening":
                self.show_toast("Listening. Release to send.", now, 8)
            elif self.state == "stopped":
                self.stopped_flash_until = now + 1.6
                self.show_toast("Stopped.", now, 1.6)
                self.ptt = False
            elif self.state == "error":
                self.error = self.detail or self.error
        elif event == "transcript":
            text = scrub(str(data.get("text") or ""))
            final = bool(data.get("final"))
            if self.transcript and not self.transcript[-1].final and self.transcript[-1].who == "you":
                self.transcript[-1] = TranscriptLine(text, final, "you")
            else:
                self.transcript.append(TranscriptLine(text, final, "you"))
        elif event == "say":
            self.say = scrub(str(data.get("text") or ""))
            self.say_at = now
            if self.say:
                self.transcript.append(TranscriptLine(self.say, True, "freefall"))
        elif event == "label":
            self.label = scrub(str(data.get("text") or ""))
        elif event == "pointer.cue":
            self.cue = Cue(
                display=str(data.get("display") or ""),
                x=float(data.get("x") or 0),
                y=float(data.get("y") or 0),
                label=scrub(str(data.get("label") or "")),
                kind=str(data.get("kind") or "point"),
            )
            self.fly_to(self.cue.x, self.cue.y, now)
        elif event == "ink":
            self._ink(data, now)
        elif event == "confirm.request":
            text = scrub(str(data.get("text") or data.get("summary") or "Confirm this step"))
            risk = risk_label(data.get("risk"))
            # The schema has no countdown. Eight seconds, paused while hovered.
            total = float(data.get("countdown_s") or 8)
            self.confirm = Confirm(
                confirm_id=str(data.get("confirm_id") or ""),
                text=text,
                risk=risk,
                total=total,
                start=now,
            )
            self.state = "paused"
            self.detail = "Waiting for you"
        elif event == "task":
            self._task(data, now)
        elif event == "permission.needed":
            kind = str(data.get("kind") or "")
            self.permissions[kind] = False
            self.permission_detail[kind] = scrub(str(data.get("why") or ""))
            self.show_toast(self.permission_detail[kind] or f"Freefall needs {kind}.", now, 4)
        elif event == "error":
            self.state = "error"
            self.error = scrub(str(data.get("message") or data.get("code") or "Something went wrong."))
            self.detail = self.error

    def fly_to(self, x: float, y: float, now: float) -> None:
        self.flight_from = self.buddy_at(now)
        self.flight_to = (x, y)
        self.flight_start = now
        distance = ((self.flight_to[0] - self.flight_from[0]) ** 2 + (self.flight_to[1] - self.flight_from[1]) ** 2) ** 0.5
        self.flight_duration = 0.01 if self.motion.reduce else flight_duration(distance)

    def buddy_at(self, now: float) -> tuple[float, float]:
        if self.flight_duration <= 0:
            return self.buddy
        elapsed = now - self.flight_start
        # Hover pauses the motion clock; callers pass a frozen `now` in that case.
        u = min(1.0, max(0.0, elapsed / self.flight_duration))
        point = flight_point(self.flight_from, self.flight_to, u)
        if u >= 1:
            self.buddy = self.flight_to
            self.flight_duration = 0
        return point

    def hover(self, hovering: bool, now: float) -> None:
        self.motion.paused = hovering
        if self.confirm is None:
            return
        if hovering and self.confirm.hover_start is None:
            self.confirm.hover_start = now
        elif not hovering and self.confirm.hover_start is not None:
            self.confirm.paused_for += now - self.confirm.hover_start
            self.confirm.hover_start = None

    def tick_confirm(self, now: float) -> str | None:
        """Return a confirm id that timed out and should be denied."""
        if self.confirm is None:
            return None
        if self.confirm.remaining(now) > 0:
            return None
        ident = self.confirm.confirm_id
        self.confirm = None
        return ident

    def clear_confirm(self) -> str | None:
        if self.confirm is None:
            return None
        ident = self.confirm.confirm_id
        self.confirm = None
        return ident

    def _ink(self, data: dict[str, Any], now: float) -> None:
        shape = str(data.get("shape") or "")
        if shape == "clear":
            self.ink.clear()
            return
        params = data.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        ttl = float(data.get("ttl_ms") or 4000) / 1000.0
        x = float(params.get("x") or 0)
        y = float(params.get("y") or 0)
        w = float(params.get("w") or params.get("width") or 0)
        h = float(params.get("h") or params.get("height") or 0)
        x2 = params.get("x2")
        y2 = params.get("y2")
        self.ink.append(
            Ink(
                shape=shape,
                x=x,
                y=y,
                w=w,
                h=h,
                x2=float(x2) if x2 is not None else None,
                y2=float(y2) if y2 is not None else None,
                text=scrub(str(params.get("text") or "")),
                color=str(data.get("color") or "#FF6233"),
                until=now + ttl,
            )
        )
        self.ink = [item for item in self.ink if item.until > now]

    def _task(self, data: dict[str, Any], now: float) -> None:
        task_id = str(data.get("task_id") or "")
        notes = data.get("notes") or []
        if isinstance(notes, str):
            notes = [notes]
        notes = [scrub(str(item)) for item in notes]
        title = scrub(str(data.get("title") or ""))
        state = str(data.get("state") or "active")
        for task in self.tasks:
            if task.task_id == task_id:
                task.state = state
                task.title = title or task.title
                task.notes = notes or task.notes
                task.updated = now
                return
        self.tasks.insert(0, Task(task_id, state, title, notes, now))

    def active_task(self) -> Task | None:
        for task in self.tasks:
            if task.state == "active":
                return task
        return None
