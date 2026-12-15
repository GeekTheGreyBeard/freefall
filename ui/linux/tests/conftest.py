import os
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("XDG_STATE_HOME", tempfile.mkdtemp(prefix="freefall-ui-state-"))
os.environ.pop("WAYLAND_DISPLAY", None)
