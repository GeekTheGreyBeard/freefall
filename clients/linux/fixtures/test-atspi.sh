#!/bin/sh
# CI requirements: at-spi2-core, python3-gi, gir1.2-gtk-3.0, xvfb, xauth, dbus.
set -eu
cd "$(dirname "$0")/../.."
# A second at-spi-bus-launcher must never reuse the desktop socket.
exec /usr/bin/python3 - <<'PY'
import os
import subprocess
import tempfile

with tempfile.TemporaryDirectory(dir=os.getcwd(), prefix=".ax") as runtime:
    env = os.environ.copy()
    for key in ("WAYLAND_DISPLAY", "AT_SPI_BUS_ADDRESS", "DBUS_SESSION_BUS_ADDRESS",
                "DBUS_STARTER_ADDRESS", "DBUS_STARTER_BUS_TYPE"):
        env.pop(key, None)
    env.update(XDG_RUNTIME_DIR=runtime, XDG_SESSION_TYPE="x11", GDK_BACKEND="x11", NO_AT_BRIDGE="0")
    subprocess.run(["dbus-run-session", "--", "xvfb-run", "-a", "cargo", "test",
                    "--locked", "-p", "freefall-linux", "--lib", "_fixture",
                    "--", "--ignored", "--nocapture", "--test-threads=1"], env=env, check=True)
PY
