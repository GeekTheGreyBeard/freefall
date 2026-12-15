"""How the companion overlay is shown on each desktop.

KDE Plasma and wlroots compositors advertise zwlr_layer_shell_v1. The
overlay uses that: one surface per output, anchored to every edge, layer
overlay, namespace ai.freefall.overlay, keyboard interactivity none, and
an empty input region so clicks pass through except over the confirmation
pill.

GNOME Shell does not implement wlr-layer-shell. There the same overlay is
an always-on-top transparent window per monitor. A fullscreen GNOME window
can cover it. X11 uses that same fallback.
"""

from __future__ import annotations

import os

LAYER_NAMESPACE = "ai.freefall.overlay"
LAYER_OVERLAY = 3  # zwlr_layer_shell_v1.layer.overlay
ANCHOR_ALL = 1 | 2 | 4 | 8  # top | bottom | left | right
KEYBOARD_NONE = 0
KEYBOARD_ON_DEMAND = 2
EXCLUSIVE_ZONE_OVERLAY = -1


def desktop_kind(env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    blob = " ".join(
        env.get(key, "")
        for key in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
    ).lower()
    if "gnome" in blob:
        return "gnome"
    if "kde" in blob or "plasma" in blob:
        return "kde"
    if any(name in blob for name in ("sway", "hyprland", "river", "wayfire", "labwc", "niri")):
        return "wlroots"
    if env.get("WAYLAND_DISPLAY"):
        return "wayland-other"
    if env.get("DISPLAY"):
        return "x11"
    return "unknown"


def choose_shell(kind: str, layer_shell_advertised: bool) -> str:
    """Return ``wlr-layer-shell`` or ``always-on-top``."""
    if kind == "gnome":
        return "always-on-top"
    if layer_shell_advertised and kind in {"kde", "wlroots", "wayland-other"}:
        return "wlr-layer-shell"
    return "always-on-top"


def shell_reason(kind: str, strategy: str) -> str:
    if strategy == "wlr-layer-shell":
        return "Using wlr-layer-shell (overlay layer, click-through, one surface per monitor)."
    if kind == "gnome":
        return (
            "GNOME Shell has no wlr-layer-shell. The companion is an always-on-top "
            "transparent window on each monitor. A fullscreen window can cover it."
        )
    return (
        "wlr-layer-shell is not available. The companion is an always-on-top "
        "transparent window on each monitor."
    )
