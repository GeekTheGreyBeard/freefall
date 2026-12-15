"""Read-only Linux desktop checks for the terminal and ui-control.v1."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import secrets


def _probe(*args: str) -> str:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=2)
        return p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def _bus(*args):
    return _probe("busctl", "--user", "--timeout=1s", *args)


def _session():
    kind = os.getenv("XDG_SESSION_TYPE", "").lower()
    if kind == "wayland" or os.getenv("WAYLAND_DISPLAY"):
        return "wayland"
    if kind == "x11" or os.getenv("DISPLAY"):
        return "x11"
    return "headless"


def _atspi():
    address = _bus("call", "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress")
    if not address.startswith('s "unix:'):
        return False
    return bool(_probe("busctl", "--address=" + address[3:-1], "--timeout=1s", "call",
                       "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetId"))


def _microphone():
    sources = _probe("pactl", "list", "short", "sources")
    if sources:
        return any(len(fields := line.split()) >= 2 and not fields[1].endswith(".monitor")
                   for line in sources.splitlines())
    return '"Audio/Source"' in _probe("pw-dump")


def _tts():
    if shutil.which("espeak-ng"):
        return True
    # Match the voice backend's supported layouts and playback requirements.
    root = Path.home() / ".local/share/freefall/piper"
    binary = shutil.which("piper") or any(
        path.is_file() and os.access(path, os.X_OK)
        for path in (root / "piper", root / "bin/piper", root / "piper/piper")
    )
    model = any(path.with_suffix(".onnx.json").is_file() for path in root.glob("*.onnx"))
    return bool(binary and model and any(shutil.which(cmd) for cmd in ("pw-play", "paplay", "aplay")))


def checks(cfg):
    rows = []

    def check(code, label, ok, fix, severity="warn"):
        row = dict(id=code, label=label, status="ok" if ok else severity)
        if not ok:
            row["fix"] = fix
        rows.append(row)

    session = _session()
    check("session", f"Desktop session: {session}", session != "headless",
          "Run Freefall from your graphical desktop.", "fail")
    for interface in ("ScreenCast", "RemoteDesktop", "GlobalShortcuts", "InputCapture", "Secret"):
        version = _bus("get-property", "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                       "org.freedesktop.portal." + interface, "version")
        match = re.fullmatch(r"u ([1-9][0-9]*)", version)
        label = f"{interface} portal" + (f" v{match[1]}" if match else " unavailable")
        check("portal." + interface, label, match,
              "Install xdg-desktop-portal and your desktop backend (KDE uses xdg-desktop-portal-kde), then sign in again.",
              "fail" if session == "wayland" and interface == "ScreenCast" else "warn")

    pipewire = _probe("pw-cli", "info", "0") or (
        _probe("systemctl", "--user", "is-active", "pipewire") == "active"
    )
    check("pipewire", "PipeWire running", pipewire, "Start PipeWire with systemctl --user start pipewire.",
          "fail" if session == "wayland" else "warn")
    check("atspi", "AT-SPI bus connection", _atspi(),
          "Check that at-spi2-core is installed, then sign out and back in to restart accessibility services.")
    check("toolkit", "Toolkit accessibility enabled",
          _probe("gsettings", "get", "org.gnome.desktop.interface", "toolkit-accessibility") == "true",
          "Run gsettings set org.gnome.desktop.interface toolkit-accessibility true and reopen the target app.")
    check("uinput", "/dev/uinput writable", os.access("/dev/uinput", os.W_OK),
          "Use the RemoteDesktop portal instead of the optional input device.")
    check("microphone", "Microphone source present", _microphone(),
          "Connect a microphone and select it in Sound settings. Check that pipewire-pulse is running.")
    check("tts", "Local speech output", _tts(),
          "Install espeak-ng or set up Piper with a voice in ~/.local/share/freefall/piper.")
    wallet = _bus("get-property", "org.freedesktop.secrets", "/org/freedesktop/secrets",
                  "org.freedesktop.Secret.Service", "Collections").startswith("ao ")
    check("secret_service", "Secret Service reachable", wallet,
          "Start KWallet or GNOME Keyring and enable Secret Service. Environment keys also work.")
    check("secret_tool", "Secret Service client", os.access("/usr/bin/secret-tool", os.X_OK),
          "Install libsecret-tools to save and retrieve keys.")
    for name in dict.fromkeys(n for names in cfg.key_envs.values() for n in names):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue
        source = "environment" if os.getenv(name, "").strip() else ""
        if not source:
            saved = secrets.presence(name) if wallet else None
            if saved is None:
                check("key." + name, name + " not set here, wallet status unknown", False,
                      "Check Secret Service and busctl, or set this name in your environment.")
                continue
            if saved:
                source = "wallet"
        check("key." + name, name + (f" ({source})" if source else " not found"), source,
              "Only needed for this provider. Save it in Settings or set it in your environment.")
    return rows


def report(cfg, as_json, pings=()):
    rows = checks(cfg)
    for index, success in enumerate(pings):
        rows.append(dict(id=f"ping.{index}", label=f"Provider request {index + 1}",
                         status="ok" if success else "fail"))
    if as_json:
        print(json.dumps({"checks": rows}))
    else:
        for row in rows:
            print(f"{row['status']:4}  {row['label']}")
            if "fix" in row:
                print("      " + row["fix"])
    return 0
