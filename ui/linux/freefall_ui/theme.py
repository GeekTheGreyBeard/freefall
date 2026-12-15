"""Freefall colour and type tokens, shared with the macOS app.

Button fill is a deeper canopy than the companion so white label text
clears WCAG AA. The companion keeps the upstream canopy.
"""

from __future__ import annotations

LIGHT = {
    "canopy": "#FF6233",
    "canopy_hi": "#FF8F61",
    "canopy_deep": "#E34A1C",
    "button": "#C2410C",
    "button_pressed": "#9A3412",
    "button_disabled": "#F3D2C4",
    "sky": "#5E9BFF",
    "hold": "#F2A600",
    "hold_deep": "#D48A00",
    "cutaway": "#E3365A",
    "landed": "#1FA971",
    "ink": "#15171C",
    "ink2": "#5A606C",
    "ink3": "#8C919C",
    "surface": "#FFFFFF",
    "sunken": "#F2F3F5",
    "scrim": "#15171C",
    "focus": "#15171C",
    "on_button": "#FFFFFF",
    "altitude": ("#8DB3EC", "#C9D3EA", "#F6C9A8", "#F4A27C"),
}

DARK = {
    "canopy": "#FF7246",
    "canopy_hi": "#FF9C73",
    "canopy_deep": "#F0582B",
    "button": "#C2410C",
    "button_pressed": "#9A3412",
    "button_disabled": "#3A2A26",
    "sky": "#7EAFFF",
    "hold": "#FFBB2E",
    "hold_deep": "#E8A010",
    "cutaway": "#FF5577",
    "landed": "#38C98B",
    "ink": "#F3F4F7",
    "ink2": "#A4A9B5",
    "ink3": "#6D7380",
    "surface": "#1D1F26",
    "sunken": "#15171C",
    "scrim": "#000000",
    "focus": "#F3F4F7",
    "on_button": "#FFFFFF",
    "altitude": ("#243656", "#3A3E55", "#6A4638", "#8A4E38"),
}

# Tray and companion states. "acting" is the Linux name for the macOS "working" buddy.
STATES = ("idle", "listening", "thinking", "acting", "paused", "stopped", "error")

STATE_WORD = {
    "idle": "Ready",
    "listening": "Listening",
    "thinking": "Thinking",
    "acting": "Acting",
    "paused": "Paused",
    "stopped": "Stopped",
    "error": "Error",
}


def palette(dark: bool = False) -> dict[str, str]:
    return DARK if dark else LIGHT


def _channel(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.removeprefix("#")
    if len(h) != 6:
        raise ValueError(f"expected RRGGBB, got {hex_color}")
    return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    r, g, b = (_linear(c) for c in _channel(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(foreground: str, background: str) -> float:
    lighter = max(relative_luminance(foreground), relative_luminance(background))
    darker = min(relative_luminance(foreground), relative_luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def state_dot(state: str, colors: dict[str, str] | None = None) -> str:
    colors = colors or LIGHT
    if state in ("paused",):
        return colors["hold"]
    if state == "error":
        return colors["cutaway"]
    if state == "stopped":
        return colors["ink2"]
    if state == "idle":
        return colors["landed"]
    return colors["canopy"]
