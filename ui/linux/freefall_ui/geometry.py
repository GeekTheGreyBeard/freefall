"""Monitor geometry, cue placement, flight, and click-through regions.

pointer.cue coordinates are global logical pixels (origin at the top-left
of the virtual desktop, y down). `display` is a 1-based output index, per
protocol/ui-control.v1.json. A screen name (DP-1, the QScreen name) is also
accepted so a cue can name the output it was aimed at. A point that falls
inside the chosen display is global; otherwise it is local to that display.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Display:
    name: str
    x: int
    y: int
    width: int
    height: int
    scale: float = 1.0

    def contains_global(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height

    def local(self, x: float, y: float) -> tuple[float, float]:
        return x - self.x, y - self.y


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height

    def clip(self, width: float, height: float) -> Rect | None:
        x0 = max(0.0, self.x)
        y0 = max(0.0, self.y)
        x1 = min(width, self.x + self.width)
        y1 = min(height, self.y + self.height)
        if x1 <= x0 or y1 <= y0:
            return None
        return Rect(x0, y0, x1 - x0, y1 - y0)


@dataclass(frozen=True)
class Cue:
    display: str
    x: float
    y: float
    label: str = ""
    kind: str = "point"


def buffer_size(width: int, height: int, scale: float) -> tuple[int, int]:
    factor = max(1, int(round(scale)))
    return width * factor, height * factor


def _resolve_display(displays: list[Display], name: str) -> Display | None:
    for display in displays:
        if display.name == name:
            return display
    # Schema: display is an integer >= 1, counting outputs from the left.
    if name.isdigit():
        index = int(name)
        if 1 <= index <= len(displays):
            return displays[index - 1]
    return None


def place_cue(displays: list[Display], cue: Cue) -> tuple[Display, float, float] | None:
    """Return the display and local logical point for a cue."""
    if not displays:
        return None
    named = _resolve_display(displays, str(cue.display))
    if named and named.contains_global(cue.x, cue.y):
        return named, *named.local(cue.x, cue.y)
    if named and 0 <= cue.x < named.width and 0 <= cue.y < named.height:
        return named, cue.x, cue.y
    for display in displays:
        if display.contains_global(cue.x, cue.y):
            return display, *display.local(cue.x, cue.y)
    target = named or displays[0]
    lx = min(max(0.0, cue.x - target.x), max(0, target.width - 1))
    ly = min(max(0.0, cue.y - target.y), max(0, target.height - 1))
    return target, lx, ly


def input_region(width: float, height: float, pill: Rect | None) -> list[Rect]:
    """Rects that accept clicks, in surface-local logical pixels.

    An empty list is a click-through surface (wl_region with no adds, or
    WA_TransparentForMouseEvents on the fallback window).
    """
    if pill is None:
        return []
    clipped = pill.clip(width, height)
    return [clipped] if clipped else []


def flight_duration(distance: float) -> float:
    return min(max(distance / 900.0, 0.55), 1.2)


def flight_point(start: tuple[float, float], end: tuple[float, float], u: float) -> tuple[float, float]:
    """Position along the companion's arc. u is 0 at the start and 1 at the landing."""
    u = min(1.0, max(0.0, u))
    eased = u * u * (3 - 2 * u)
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    distance = math.hypot(dx, dy)
    lift = math.sin(u * math.pi) * min(distance * 0.22, 110.0)
    return start[0] + dx * eased, start[1] + dy * eased - lift


def smoothstep(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)
