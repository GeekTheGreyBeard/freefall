"""The one place in the brain that names the operating system.

Every OS branch goes through this module (PLAN.md section 1.2), so Linux is
never mistaken for macOS. Import ``PLATFORM`` or the helpers; do not compare
``sys.platform`` anywhere else in ``src/freefall``.

macOS behavior stays exactly as it was; Windows keeps its existing branches;
Linux gets its own path instead of the macOS fallback.
"""
from __future__ import annotations

import sys

MACOS = "macos"
WINDOWS = "windows"
LINUX = "linux"


def _detect(name: str) -> str:
    """Map a ``sys.platform`` value to one of the three supported platforms."""
    if name == "win32":
        return WINDOWS
    if name.startswith("linux"):
        return LINUX
    if name == "darwin":
        return MACOS
    # Other POSIX systems follow the Linux path (D-Bus, XDG, evdev), which is
    # far closer to them than the macOS one.
    return LINUX


PLATFORM = _detect(sys.platform)


def primary_modifier() -> str:
    """The command modifier of the OS: cmd on macOS, ctrl on Windows and Linux."""
    return "cmd" if PLATFORM == MACOS else "ctrl"


def unit() -> str:
    """The display unit: points on macOS, pixels on Windows and Linux."""
    return "pt" if PLATFORM == MACOS else "px"


def os_label() -> str:
    """Short OS name for user-facing text."""
    return {MACOS: "macOS", WINDOWS: "Windows", LINUX: "Linux"}[PLATFORM]


def desktop_label() -> str:
    """How prompts name the user's computer: "Mac", "Windows PC", "Linux desktop"."""
    return {MACOS: "Mac", WINDOWS: "Windows PC", LINUX: "Linux desktop"}[PLATFORM]
