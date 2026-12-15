"""Logical monitor geometry. KScreen already accounts for rotation and scaling."""
import ctypes
import json
import os
import subprocess


def wayland():
    return os.getenv("XDG_SESSION_TYPE", "").lower() == "wayland" or bool(os.getenv("WAYLAND_DISPLAY"))


def layout():
    result = subprocess.run(["kscreen-doctor", "-j"], check=True, timeout=5,
                            capture_output=True, text=True)
    outputs = sorted(json.loads(result.stdout)["outputs"], key=lambda o: o.get("priority") or 999)
    rows = [(o["pos"]["x"], o["pos"]["y"], o["size"]["width"], o["size"]["height"], o["scale"])
            for o in outputs if o["enabled"] and o["connected"]]
    if not rows or any(min(w, h, scale) <= 0 for _, _, w, h, scale in rows):
        raise RuntimeError("KScreen reported no usable desktop")
    return rows


def list_displays():
    from ..types import DisplayGeometry

    if wayland():
        try:
            rows = layout()
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
            raise RuntimeError("Cannot read Wayland display geometry. Check kscreen-doctor -j.") from exc
    else:
        import mss

        with mss.MSS() as sct:
            rows = [(m["left"], m["top"], m["width"], m["height"], 1) for m in sct.monitors[1:]]
    return [DisplayGeometry(i, x, y, w, h, scale, i == 1)
            for i, (x, y, w, h, scale) in enumerate(rows, 1)]


def cursor_position():
    # Wayland has no global cursor API. XWayland can provide a best effort
    # position. Fall back to the primary display when it is unavailable.
    if os.getenv("DISPLAY"):
        x = ctypes.CDLL("libX11.so.6")
        ptr, integer, xid = ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong
        x.XOpenDisplay.restype = ptr
        x.XDefaultRootWindow.restype = xid
        conn = ptr(x.XOpenDisplay(None))
        if conn:
            try:
                out = [xid(), xid(), integer(), integer(), integer(), integer(), ctypes.c_uint()]
                if x.XQueryPointer(conn, xid(x.XDefaultRootWindow(conn)), *map(ctypes.byref, out)):
                    return float(out[2].value), float(out[3].value)
            finally:
                x.XCloseDisplay(conn)
    main = list_displays()[0]
    return main.x, main.y


if __name__ == "__main__":
    print(json.dumps(layout()))
