import sys

import pytest
from PIL import Image

if not sys.platform.startswith("linux"):
    pytest.skip("Linux capture", allow_module_level=True)

from freefall.capture import backends, displays, displays_linux, linux


def test_wayland_wins_over_xwayland(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-test")
    assert isinstance(backends.make_backend(), linux.WaylandBackend)
    for prefer, exclude in [("auto", ["private"]), ("mss", None), ("sck", None)]:
        with pytest.raises(backends.CaptureError):
            backends.make_backend(prefer, exclude)
    monkeypatch.delenv("WAYLAND_DISPLAY")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert isinstance(backends.make_backend(), backends.MSSBackend)


def test_layout(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setattr(displays_linux, "layout", lambda: [(0, 0, 4, 2, 2), (-2, 1, 2, 4, 1)])
    primary, left = displays.list_displays()
    assert primary.is_main and primary.scale == 2 and left.x == -2
    canvas = linux.compose([-2, 0, 6, 5], [[0, 0, 4, 2], [-2, 1, 2, 4]],
                           [Image.new("RGB", (8, 4), "red"), Image.new("RGB", (2, 4), "blue")])
    assert canvas.getpixel((0, 0)) == (0, 0, 0)
    assert canvas.getpixel((1, 4)) == (0, 0, 255)
    assert canvas.getpixel((5, 1)) == (255, 0, 0)


def test_private_identity_and_coverage():
    props = {"position": (10, 20), "size": (30, 40)}
    rect = [10, 20, 30, 40]
    private = {"pid": 1, "keep": [rect]}
    for pid in (None, 2):
        with pytest.raises(RuntimeError):
            linux.validate([(1, dict(props, pid=pid))], private)
    assert linux.validate([(1, dict(props, pid=1))], private) == [rect]
    with pytest.raises(RuntimeError):
        linux.validate([(1, props)], {"required": [rect, [0, 0, 10, 10]]})


def test_restore_rotation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    linux.token("monitor", "first")
    linux.token("other", "untouched")
    linux.token("monitor", "second")
    assert linux.token("monitor") == "second"
    assert linux.token("other") == "untouched"
    assert (tmp_path / "freefall/portal-tokens.json").stat().st_mode & 0o777 == 0o600
