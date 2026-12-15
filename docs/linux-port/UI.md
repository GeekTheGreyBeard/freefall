# Linux UI

Owner: Grok. Code: `ui/linux/`. Branch: `linux/ui`.

The Linux window is the macOS menu-bar app, rebuilt for KDE Plasma on Wayland and usable on GNOME. The name and the drop stay Freefall. Colours come from `app/Sources/FreefallClient/UI/Theme.swift`. How to run it is `ui/linux/README.md`.

## What this process does

It connects to `freefall-linux --serve-ui` at `$XDG_RUNTIME_DIR/freefall/control.sock` and exchanges newline-delimited JSON. It draws the tray, the companion, onboarding, settings, confirmations, tasks, and the transcript.

It does not capture the screen, post input, open a portal, or keep an API key. Keys go out once through `secrets.set`. The field is cleared. `secrets.has` returns a boolean. The client trace replaces the value with `<redacted>` before it is stored. `$XDG_STATE_HOME/freefall/ui-state.json` remembers onboarding, contrast, and reduced motion only.

Until `freefall-linux --fake --serve-ui` exists, `python3 -m freefall_ui --fake` serves the same methods from `ui/linux/freefall_ui/fake_server.py`.

## Toolkit

Qt 6 via PySide6. KDE is a Qt desktop, so the tray, the system font, and per-monitor scale come from the same toolkit the shell uses. GTK 4 would look native on GNOME and would need GObject introspection packages that are not installed here. PySide6 wheels ship Qt and install with `pip` and no root. The reason is written out in `ui/linux/README.md`.

## Companion

`freefall_ui/shell.py` picks the strategy:

- **KDE, wlroots, and other Wayland compositors that advertise `zwlr_layer_shell_v1`.** One surface per `wl_output`. Layer overlay, namespace `ai.freefall.overlay`, anchored to all four edges, exclusive zone `-1`, keyboard `none` except `on_demand` while a confirmation pill is showing. An empty `wl_region` makes the surface click-through. The pill rectangle is the only input region. Buffer scale is the output scale. Pixels are premultiplied ARGB8888 in a `wl_shm` buffer.
- **GNOME.** GNOME Shell has no wlr-layer-shell. The shell choice ignores a layer-shell global if `XDG_CURRENT_DESKTOP` says GNOME, so a nested compositor cannot flip GNOME onto a protocol Shell will not show. Fallback: one frameless always-on-top transparent window per `QScreen` (`BypassWindowManagerHint`). A fullscreen GNOME window can cover it. Click-through is `WA_TransparentForMouseEvents`, cleared only while the pointer is over the pill. The pointer is polled, because a click-through window receives no motion.
- **X11, or Wayland without the protocol.** The same always-on-top window.

`pointer.cue` flies the drop. Hovering the drop or the pill pauses the flight and the confirmation countdown. `label` and `ink` draw on that surface. `say` is a bubble above the drop.

The layer-shell path is covered by opcode and strategy tests. This VM has no `WAYLAND_DISPLAY`, so the screenshots and the headless run use the always-on-top path. A Plasma session with layer-shell is the first live check.

## Onboarding

Same intent as `app/Sources/FreefallApp/OnboardingView.swift`, with the Linux portals from the control contract:

| Step | Portal kind sent as `permissions.request` |
|---|---|
| Microphone | `microphone` |
| Screen | `screencast` |
| Control (pointer and AT-SPI) | `remote_desktop`, then `accessibility` |
| Talk shortcut | `global_shortcuts` |
| Model and key | `secrets.set` / `settings.set` for provider and model |
| What leaves this computer | disclosure from `disclosure.py`; Private mode picks one app from `apps.list` |
| Dry run | `session.start` with `mode: dry-run` and the text `scroll down` |
| Say hi | Ctrl+Space, matching the Linux plan (macOS is ⌃Space) |

Providers match `BrainLaunch`: OpenRouter, OpenAI, Anthropic, Gemini, Local, ChatGPT plan, Demo. This window does not spawn `codex login`.

## Accessibility

Focus order is the widget order. Accessible names are set on the tray actions, the ask field, Talk, every onboarding control, and every settings row. Tests assert the ask field, Talk, Settings, and the first onboarding title.

Contrast: ink `#15171C` on white, and the dark palette's inverse, are checked at 4.5:1 or better. Primary buttons are `#C2410C` with white text. The drop stays `#FF6233`. Focus rings use ink, not canopy, because canopy on white is about 3:1.

Reduced motion skips the flight. Hover pauses it even when motion is on. Images enlarge on click and close on a second click, a click away, or Esc.

## Contract

`protocol/ui-control.v1.json` on `linux/integration` is the schema this window follows. The built-in fake speaks that schema. A few spots are worth a line from Savant; the UI does not block on them.

1. **`confirm.request` risk** is a number from 0 to 1. The pill says low (under 0.33), medium, or high. A word is still accepted. The schema has no `countdown_s`. The pill counts down from 8 seconds and pauses while the pointer is over it. `text` is required; `summary` is still read if a brain payload is forwarded under that name.
2. **`pointer.cue.display`** is a 1-based output index. `x` and `y` are global logical pixels, origin top-left, y down. A point that is not inside that output is treated as local to it. A screen name (`DP-1`) is also accepted. There is no `displays` method; geometry comes from Qt and from `wl_output`.
3. **`settings.set`** sends one of `provider`, `model`, `voice`, `shortcut`, `mode_default`, `private_default`, and the value is always a string. `private_default` comes back as a boolean (`"true"` / `"false"` on the way out). Buddy, follow-cursor, confirm-before-send, allow-drive, contrast, reduced motion, and the chosen private app stay in `ui-state.json`. They are not in the six keys. The private app is sent later as `session.start` `private_app`.
4. **`task` and `ink`** are passed through (`additionalProperties: true`). The UI reads `task_id` (stringified), `state`, `title`, `notes` (string or list), and ink `shape` / `params` / `color` / `ttl_ms`. Shapes drawn: `circle`, `rect`, `arrow`, `line`, `text`, `clear`, plus `highlight` and `label`.
5. **Modes** offered are `dry-run`, `background`, and `drive`. Guide is not sent.
6. **Socket path.** Same as `freefall-linux`: `$XDG_RUNTIME_DIR/freefall/control.sock`, or `/tmp/freefall-$USER/control.sock` when the runtime dir is unset. `FREEFALL_UI_SOCKET` is the daemon's override. `FREEFALL_CONTROL_SOCK` and `--socket` work too.
7. **Brain confirmations.** The real bridge currently sends `confirm.request` with `risk: null` and waits up to 60 seconds. The pill still counts 8 seconds (paused on hover) and replies `approved: false` when that runs out. A numeric risk from the fake (0–1) is shown as low, medium, or high.
8. **Double-Esc.** While a Freefall window is focused, Esc twice inside one second calls `session.stop`. A single Esc with a confirmation open replies `approved: false`. The shortcut that works from other apps belongs to the voice lane. Both should end in the same `state: stopped` event.
9. **Makefile.** Launching `freefall-ui` from `make` belongs to the build lane. This lane did not edit the Makefile.
