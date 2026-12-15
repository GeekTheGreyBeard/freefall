"""Provider credentials in the desktop wallet. Never pass values on argv."""
from __future__ import annotations

import os
import re
import subprocess

from .platform import PLATFORM

SERVICE = "ai.freefall.app"
_TOOL = "/usr/bin/secret-tool"


def _validate(name: str) -> None:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("Expected an environment variable name")


def _run(argv, value=None):
    try:
        return subprocess.run(argv, input=value, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def _attributes(name):
    return ["service", SERVICE, "account", name]


def _service():
    return os.environ.get("FREEFALL_KEYCHAIN_SERVICE") or SERVICE


def _find(name):
    return ["/usr/bin/security", "find-generic-password", "-s", _service(), "-a", name]


def keychain_present(name, run=_run):
    """Metadata only. Preserve the doctor's distinction between absent and unknown."""
    _validate(name)
    result = run(_find(name))
    return None if result is None else result.returncode == 0


def get(name: str) -> str | None:
    _validate(name)
    if PLATFORM == "macos":
        result = _run([*_find(name), "-w"])
    elif PLATFORM == "linux":
        result = _run([_TOOL, "lookup", *_attributes(name)])
    else:
        return None
    if result and result.returncode == 0:
        return result.stdout.removesuffix("\n") or None
    return None


def presence(name: str) -> bool | None:
    """Search metadata without reading passwords or unlocking the wallet."""
    _validate(name)
    if PLATFORM == "macos":
        return keychain_present(name)
    if PLATFORM != "linux":
        return False
    result = _run(["busctl", "--user", "--timeout=1s", "call", "org.freedesktop.secrets",
                   "/org/freedesktop/secrets", "org.freedesktop.Secret.Service",
                   "SearchItems", "a{ss}", "2", *_attributes(name)])
    # SearchItems returns two object-path arrays (unlocked, locked).
    if not result or result.returncode != 0:
        return None
    response = result.stdout.strip()
    if response == "aoao 0 0":
        return False
    if response.startswith("aoao ") and '"/' in response:
        return True
    return None


def has(name: str) -> bool:
    return presence(name) is True


def _mac_store(name, value):
    # Use Security.framework directly so the password never appears in ps.
    import ctypes as c

    api = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    service, account, password = _service().encode(), name.encode(), value.encode()
    item = c.c_void_p()
    attrs = (None, len(service), service, len(account), account)
    status = api.SecKeychainFindGenericPassword(*attrs, None, None, c.byref(item))
    if status == -25300:  # errSecItemNotFound
        return api.SecKeychainAddGenericPassword(*attrs, len(password), password, None) == 0
    if status:
        return False
    try:
        return api.SecKeychainItemModifyAttributesAndData(item, None, len(password), password) == 0
    finally:
        c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation").CFRelease(item)


def set(name: str, value: str) -> None:
    _validate(name)
    if not value or any(ch in value for ch in "\r\n\0"):
        raise ValueError("Expected a nonempty single-line credential")
    if PLATFORM == "linux":
        result = _run([_TOOL, "store", "--label=Freefall " + name, *_attributes(name)], value)
        if result and result.returncode == 0:
            return
    elif PLATFORM == "macos" and _mac_store(name, value):
        return
    raise RuntimeError("Could not save the key. Check that your desktop wallet is unlocked.")
