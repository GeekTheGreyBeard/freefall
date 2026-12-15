"""Smoke-test a real GTK window and X11 capture inside CI's private Xvfb."""
import ctypes as c
import os

import mss

from freefall.doctor_linux import _atspi, _session

if _session() != "x11" or os.environ.get("GDK_BACKEND") != "x11":
    raise SystemExit("Expected the isolated X11 test session")

# Use the runner's GTK runtime without adding PyGObject to the brain.
gtk = c.CDLL("libgtk-3.so.0")
gtk.gtk_init(None, None)
gtk.gtk_window_new.restype = c.c_void_p
window = c.c_void_p(gtk.gtk_window_new(0))
gtk.gtk_window_set_title(window, b"Freefall Xvfb fixture")
gtk.gtk_window_set_default_size(window, 320, 160)
with mss.MSS() as capture:
    before = capture.grab(capture.monitors[0]).rgb
    gtk.gtk_widget_show_all(window)
    for _ in range(100):
        gtk.gtk_main_iteration_do(0)
        if capture.grab(capture.monitors[0]).rgb != before:
            break
    else:
        raise SystemExit("GTK window did not change the Xvfb frame")
    gtk.gtk_widget_destroy(window)
if not _atspi():
    raise SystemExit("AT-SPI bus is unavailable")
print("GTK window changed the X11 frame and the AT-SPI bus responded")
