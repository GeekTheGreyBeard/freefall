#!/usr/bin/env bash
# End-to-end dry run through the UI control socket with real X11 backends in
# an isolated Xvfb + D-Bus session and a real brain using the demo model.
# Nothing touches the user's desktop and nothing is injected (dry-run).
set -u
cd "$(dirname "$0")/.."
rm -rf /tmp/ff-e2e
timeout 120 dbus-run-session -- xvfb-run -a bash -c '
export XDG_SESSION_TYPE=x11
unset WAYLAND_DISPLAY
export FREEFALL_UI_SOCKET=/tmp/ff-e2e/control.sock
.venv/bin/freefall serve --port 18766 --provider fake:demo --decider local > .sprint-evidence/e2e-brain.log 2>&1 &
BRAIN=$!
sleep 2
clients/target/debug/freefall-linux --serve-ui --brain ws://127.0.0.1:18766/v1/session --exit-after 60 > .sprint-evidence/e2e-ui.log 2>&1 &
UI=$!
sleep 1
.venv/bin/python .sprint-evidence/ui-e2e.py
RC=$?
kill $UI $BRAIN 2>/dev/null
exit $RC
'
