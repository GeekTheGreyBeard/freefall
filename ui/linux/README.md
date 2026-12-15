# Freefall on Linux

Tray, companion overlay, onboarding, settings, confirmations, tasks, and transcript for Freefall on Linux. Wayland first (KDE Plasma), with a GNOME fallback.

This window talks only to `freefall-linux --serve-ui` over a Unix socket. The messages are `protocol/ui-control.v1.json`. It does not capture the screen, inject input, or store API keys.

## Toolkit

Qt 6, through [PySide6 6.8.2](https://doc.qt.io/qtforpython-6/).

KDE Plasma is a Qt desktop. A Qt window uses the system font, honour system scale, and sits next to the Plasma tray (StatusNotifierItem via `QSystemTrayIcon`). The companion needs per-monitor geometry, device-pixel ratio, and an always-on-top transparent window. Qt already has those.

GTK 4 plus libadwaita would look native on GNOME and foreign on Plasma. On this port the primary desktop is KDE. GTK 4's library is often present, but the introspection data and pkg-config files required to drive it from Python are not, and installing them needs a system package. PySide6 wheels ship their own Qt and install with `pip` and no root.

`pywayland` is used only to bind `zwlr_layer_shell_v1` when the compositor advertises it. The widgets themselves stay Qt.

## Run it on KDE Plasma (Wayland)

From a Plasma Wayland session, with the backend already serving the control socket:

```bash
python3 -m pip install --user -r ui/linux/requirements.txt
cd ui/linux
python3 -m freefall_ui
```

The socket is `$XDG_RUNTIME_DIR/freefall/control.sock` (mode 0600). `FREEFALL_UI_SOCKET` (the name `freefall-linux` reads), `FREEFALL_CONTROL_SOCK`, or `--socket PATH` overrides it. If `XDG_RUNTIME_DIR` is unset, both sides use `/tmp/freefall-$USER/control.sock`.

Start the real backend with `freefall-linux --serve-ui`. Until that binary exists, use the fake that ships in this directory. It speaks the same newline-delimited JSON API:

```bash
cd ui/linux
python3 -m freefall_ui --fake
```

`--fake` listens on the socket above and answers with scripted screen, voice, and permission results. Nothing is captured and no key is stored. `python3 -m freefall_ui.fake_server` runs the fake alone, for another client.

A desktop entry lives at `share/ai.freefall.tray.desktop`. The icon is `share/freefall.svg`. Copy the icon to `~/.local/share/icons/hicolor/scalable/apps/freefall.svg` if the launcher should show it. Packaging (AppImage, Flatpak, the installed `.desktop`) belongs to the build lane.

### What you should see

- A tray icon. States are idle (Ready), listening, thinking, acting, paused, stopped, and error. Left-click opens the menu: ask field, Live, mode (Dry-run, Background, Drive), the current task, recent tasks, and links to Tasks, Transcript, Settings, and Check setup.
- Hold the tray's Talk button, or hold Ctrl+Space when a Freefall window is focused, to talk. Letting go sends `ptt.up`. The global shortcut that works from other apps is the voice backend's; this window shows the listening state either way.
- Esc twice within one second, while a Freefall window is focused and no confirmation is open, calls `session.stop`. The companion shows Stopped. The global double-Esc (any app) is the voice lane.
- The orange drop flies to `pointer.cue` targets and draws labels and ink. Hovering the drop or a confirmation pill freezes the flight and the countdown. Click an image to enlarge it; click it again, click away, or press Esc to close it.

Dry-run is the default. Drive stays off until Settings → Safety allows it.

## Overlay

| Desktop | How the companion is drawn |
|---|---|
| KDE Plasma, Sway, Hyprland, and other compositors that advertise `zwlr_layer_shell_v1` | One layer-shell surface per output. Layer `overlay`, namespace `ai.freefall.overlay`, anchored to every edge, exclusive zone `-1`, keyboard interactivity `none` (or `on_demand` while a confirmation pill is up). The input region is empty, so clicks pass through, except a rectangle over the pill. Buffer scale follows the output scale. |
| GNOME Shell | GNOME does not implement wlr-layer-shell, even when a nested compositor might advertise it. The companion is a frameless, always-on-top, transparent window on each monitor (`BypassWindowManagerHint`). A fullscreen GNOME window can cover it. Click-through uses `WA_TransparentForMouseEvents`, turned off only while the pointer is over the pill. The pointer is polled, because a click-through window does not get motion events. |
| X11, or Wayland without layer-shell | The same always-on-top window. |

Coordinates in `pointer.cue` are logical pixels, y down. `display` is a screen name (`DP-1`) or a 0-based index. A point that falls inside a screen is treated as virtual-desktop coordinates. Otherwise it is local to the named screen. There is no `displays` method; geometry comes from Qt and, on layer-shell, from `wl_output`.

## Onboarding

The first launch walks the same ideas as the macOS setup in `app/Sources`:

1. Microphone
2. Screen (ScreenCast portal)
3. Control of the pointer (RemoteDesktop portal, and AT-SPI)
4. Talk shortcut (GlobalShortcuts portal, Ctrl+Space)
5. Model and key. The key is sent once with `secrets.set` and cleared from the field. It is never shown again. `secrets.has` only reports whether a name is present.
6. What leaves this computer, including Private mode (one app, fail-closed)
7. A dry-run demo
8. Say hi, then the tray

Portal dialogs are raised by the backend when this window calls `permissions.request`. This window never asks the portals itself.

Later launches go straight to the tray. Settings → Check setup opens the steps again.

## Settings, confirmations, tasks, transcript

Settings follows the macOS sidebar: General, Voice, Models, Safety, Shortcuts, Privacy, About. Contrast and reduced motion are saved locally in `$XDG_STATE_HOME/freefall/ui-state.json` (default `~/.local/state/freefall/ui-state.json`). That file holds no keys.

A `confirm.request` opens a pill on the companion and a dialog. Return or Allow sends `confirm.reply` with `approved: true`. Esc, Cancel, or the countdown sends `approved: false`. Hovering pauses the countdown.

Tasks and the transcript are their own windows, fed by `task` and `transcript` events.

## Accessibility

- Every control has an accessible name. The tray menu, onboarding, and settings are keyboard reachable (Tab, arrows, Return, Esc).
- Body text is ink on white (or the dark palette's inverse). The contrast ratio is at least 4.5:1, and the tests check it. Primary buttons use `#C2410C` with white text so the label clears WCAG AA. The companion drop keeps the upstream canopy `#FF6233`. Focus rings use the ink colour, not the canopy, because canopy on white is about 3:1.
- Motion (the flight, the listening breath, the confirmation countdown) pauses while the pointer is over the drop or the pill. Settings can reduce motion all the time.
- Click an image to enlarge it. Click the same image, click away, or press Esc to close it.

## Tests and a headless run

```bash
cd ui/linux
python3 -m pytest tests -q
python3 -m freefall_ui --headless
python3 -m freefall_ui --shots /tmp/freefall-ui-shots
```

`pytest` covers the protocol client against the fake server (including that a `secrets.set` value is redacted on the trace and never stored), cue placement, scale, the click-through input region, the GNOME shell choice, contrast, disclosure copy, double-Esc, and the layer-shell opcodes.

`--headless` drives onboarding grants, push-to-talk, a dry-run, a drive confirmation, double-Esc, and a secret round-trip on the offscreen Qt platform, then exits 0. `--shots` writes PNGs of the tray menu, the overlay, each onboarding step, and each settings page.

Qt's GUI library needs `libEGL.so.1` (`libegl1`). A normal Plasma install already has it. A minimal VM may not; that is an environment gap, not a missing Freefall dependency.

## Layout

| Path | Role |
|---|---|
| `freefall_ui/protocol.py` | Socket client |
| `freefall_ui/fake_server.py` | Stand-in for `freefall-linux --fake --serve-ui` |
| `freefall_ui/app.py` | Tray, windows, and the event bridge |
| `freefall_ui/overlay.py` | Companion, including the layer-shell present path |
| `freefall_ui/shell.py` | KDE layer-shell vs GNOME always-on-top |
| `freefall_ui/onboarding.py` | First-run steps |
| `freefall_ui/settings.py` | Settings |
| `freefall_ui/disclosure.py` | "What leaves your computer" |
| `docs/linux-port/UI.md` | Design notes and contract questions |
