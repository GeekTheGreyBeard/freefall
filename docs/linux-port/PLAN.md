# Freefall on Linux and Wayland: port plan

Status: Phase 1 plan, written 2026-12-15 by Tony (coordinator) for the same-day sprint.
Fork: https://github.com/GeekTheGreyBeard/freefall (MIT, upstream walidboulanouar/freefall).
Real test target: greydesk, Kubuntu, KDE Plasma 6 on Wayland (xdg-desktop-portal-kde exposes
ScreenCast, RemoteDesktop, GlobalShortcuts, InputCapture and Secret).

Read this with [COORDINATION.md](COORDINATION.md), which assigns the work.

## 1. What the code looks like today

Freefall is one brain and one client per OS, joined by a versioned WebSocket protocol.

| Part | Path | OS status |
|---/---/---|
| Brain (planner, providers, decision model, safety gate, executor protocol, server) | `src/freefall` | Mostly portable Python. OS branches are `sys.platform == "win32"` else macOS. |
| Wire contract | `protocol/freefall-protocol.v1.json` | OS-neutral. Checked by `tests/test_protocol_spec.py` and `clients/core/tests/spec.rs`. |
| macOS client + UI | `app/Sources` (Swift: menu-bar app, companion overlay, ⌃Space push-to-talk, ScreenCaptureKit, AX, Keychain) | macOS only. Reference for behavior, not code to port line by line. |
| Rust client core | `clients/core` (protocol, session, safety, privacy, runner, fakes) | OS-neutral. Defines the OS seams. |
| Windows client | `clients/windows` | Partial (UIA, process identity, windows). Good pattern to copy. |
| Linux client | `clients/linux` | Stub: `display.rs` (session detection + backend plan), `atspi.rs` (pure role mapping), `proc.rs` (/proc identity). `real_backends()` returns Err. |

### 1.1 The OS seams Linux must implement (Rust, `clients/core/src/backend.rs`)

```rust
trait Capture       { displays(); display_bounds(display); windows(); grab(display, &CapturePlan) -> Frame /* JPEG */ }
trait Accessibility { tree(target, region, frame) -> Vec<AxNode>; act(target, &AxElement, &AxAction) -> observed.via }
trait Input         { name(); post(&[PlannedEvent], Mode, Option<TargetBinding>) -> observed.via }
trait ProcessProbe  { start_time(pid) }                     // done: clients/linux/src/proc.rs
struct Backends { capture, ax, input, probe }               // clients/linux/src/lib.rs::real_backends() builds this
```

Rules the core already enforces and Linux must not weaken: dry-run is the default mode; Private mode binds
to pid + process start time and fails closed; accessibility reads only the bound target; protected
("password text") fields are never read; Esc twice stops everything; the brain listens on loopback only.

### 1.2 macOS-only code in the Python brain (`src/freefall`)

The brain can also run stand-alone (`freefall run`, `freefall doctor`, live mode) and then captures,
acts and listens itself. Every place below currently assumes "not Windows = macOS":

| Area | Files | Linux work |
|---/---/---|
| Input backend selection | `act/backend.py`, `act/quartz.py`, `act/interrupt.py`, `act/keys.py`, `act/mapping.py`, `act/ax.py` | Add `act/linux.py` (portal/libei, then uinput/ydotool, then XTest) and `act/interrupt_linux.py` (double-Esc + real-activity pause). Key names: cmd→ctrl/super mapping. |
| Capture | `capture/backends.py`, `capture/displays.py` | `capture/linux.py`: portal ScreenCast + PipeWire; X11 via mss/XShm fallback; displays via portal stream metadata / KScreen / xrandr. |
| Prompts and wording | `brain/prompt.py`, `live/agent.py`, `providers/gemini_computer_use.py`, `safety/gate.py` | A `_LINUX_PROMPT` ("Linux desktop", ctrl shortcuts, px units); Linux deny/confirm combos in the safety gate (e.g. ctrl+alt+del, super+L, ctrl+alt+F1..F12). |
| Server / CLI / doctor | `server/__init__.py`, `cli.py`, `mcp/__init__.py`, `types.py`, `instant.py` | Linux branches: `ss -ltnp` instead of lsof, doctor checks for portals/PipeWire/AT-SPI/uinput, data dir under XDG. |
| Secrets | `cli.py` (`/usr/bin/security find-generic-password`) | Secret Service (libsecret / `secret-tool` / the Secret portal), KWallet via Secret Service on KDE. Same service name `ai.freefall.app`, account = env var name. Never print values. |
| Audio | `audio/sources.py`, `audio/voice.py`, `audio/stt.py` | Mic through PipeWire/Pulse (sounddevice works on PipeWire's ALSA/Pulse layer); local TTS through piper, fallback espeak-ng, fallback the provider's voice. |
| Packaging deps | `pyproject.toml` | Linux-only extras with exact pins (e.g. dbus-next or jeepney, sounddevice); classifier "Operating System :: POSIX :: Linux". |

**Design decision:** introduce one platform switch, `src/freefall/platform.py`, exposing
`PLATFORM in {"macos", "windows", "linux"}` plus helpers (`primary_modifier()`, `unit()`, `os_label()`).
Every `sys.platform == "win32"` branch moves to it, so Linux is never mistaken for macOS. Savant owns this file.

## 2. Target stack (Wayland first, X11 fallback)

| Seam | Wayland (primary, KDE + GNOME) | X11 fallback | Last resort |
|---/---/---/---|
| Full-screen capture | xdg-desktop-portal **ScreenCast** (monitor source, `persist_mode=2` restore token) → PipeWire stream → JPEG | XShm / root window via x11rb | `spectacle -b -n -o` one-shot (KDE, diagnostics only) |
| Private-mode capture | ScreenCast **window** source (compositor sends one window only) | XComposite per window, `_NET_WM_PID` + /proc start time | none (fail closed) |
| Drive-mode input | **RemoteDesktop** portal (NotifyPointerMotionAbsolute on the ScreenCast stream, NotifyKeyboardKeycode), or **libei** via ConnectToEIS | XTest via x11rb | uinput (/dev/uinput, user is in group `input`) or `ydotool` (ydotoold is active on greydesk) |
| Background-mode input | AT-SPI actions (Action.DoAction, EditableText, Component.GrabFocus) | same | none |
| Accessibility (AX replacement) | **AT-SPI2 over D-Bus** (zbus / atspi crate), target app only, by pid of the D-Bus connection | same | none |
| Window/app detection | AT-SPI applications + pid; KWin scripting / `org.kde.KWin` on KDE; GNOME Shell introspect where allowed | `_NET_CLIENT_LIST`, `_NET_ACTIVE_WINDOW` | none |
| Push-to-talk | **GlobalShortcuts** portal (default ⌃Space, user can rebind in System Settings) | XGrabKey | evdev read-only via InputCapture is **not** used |
| Double-Esc stop | GlobalShortcuts binding + RemoteDesktop/libei session teardown | XInput2 raw events | evdev read on `/dev/input` (group input) |
| Real-activity pause | libei receiver / InputCapture is out of scope; use evdev read-only on keyboards/mice to detect human input and pause | XInput2 raw | — |
| Overlay | **wlr-layer-shell** (KDE: LayerShellQt; GNOME has no layer-shell → fallback always-on-top transparent window) | override-redirect ARGB window | tray-only |
| Tray | StatusNotifierItem (KDE native; GNOME needs AppIndicator extension) | same | — |
| Mic | PipeWire (via Pulse/ALSA compat; `sounddevice` in Python, `cpal` in Rust) | Pulse | WAV file input |
| TTS | **piper** (local, neural), espeak-ng fallback, provider voice when configured | — | text only |
| Secrets | Secret Service D-Bus (KWallet on KDE, gnome-keyring on GNOME), via `secret-tool`/libsecret or the Secret portal | — | env vars (doctor warns) |

Portal sessions show KDE's own consent dialogs the first time. Restore tokens are stored (not secrets, but
per-user state) in `$XDG_STATE_HOME/freefall/portal-tokens.json` so later runs do not re-prompt.

New pinned Rust deps (exact `=x.y.z`, Cargo.lock updated, Linux-only target section): zbus, ashpd
(portal client), pipewire (+ libspa), x11rb, atspi (or raw zbus proxies), image/jpeg-encoder, reis (libei) if used.
System build deps this needs on Kubuntu (NOT installed yet; must be approved by Rodney first):
`libpipewire-0.3-dev libspa-0.2-dev libei-dev`, plus runtime `espeak-ng` and piper (user-level binary + voice in
`~/.local/share/freefall/piper`). Already present: `clang libdbus-1-dev libatspi2.0-dev libxkbcommon-dev pkg-config xvfb at-spi2-core libei1 libsecret-tools`.

## 3. How the pieces run on Linux

```
freefall-tray (UI, Grok)  ──control socket (JSON lines, ui-control.v1)──▶  freefall-linux (Rust client daemon)
        │ overlay, tray, onboarding, settings                                  │ capture / AT-SPI / input / voice
        │                                                                      └──ws://127.0.0.1:8765/v1/session──▶ freefall brain (Python)
```

- `freefall-linux --serve-ui` starts the brain (as the macOS app does via BrainProcess), opens the control socket,
  and owns the session. `freefall-linux --fake --serve-ui` runs everything with fakes, so the UI can be built
  without a real screen or model.
- The UI never talks to the brain directly and never posts input itself.

## 4. Packaging

1. `make linux`: venv for the brain (uv, Python 3.12 pinned via `uv venv --python 3.12`; greydesk's system Python is
   3.14) + `cargo build --release --locked -p freefall-linux` + UI build.
2. `make doctor` on Linux: session type, portal interfaces present and versions, PipeWire running, AT-SPI bus
   reachable and `toolkit-accessibility` enabled, /dev/uinput access, mic present, TTS available, Secret Service
   reachable, keys present (names only). Plain-word fixes like the macOS doctor. `--json` for the UI.
3. Packages: AppImage first (brain venv + Rust binary + UI), Flatpak manifest second (portals fit Flatpak well;
   needs `--talk-name=org.a11y.Bus`, `--socket=wayland`, `--socket=pulseaudio`, `--device=all` only if uinput fallback is
   kept). A `.desktop` file and autostart entry. No release is published in this sprint.
4. CI: GitHub Actions `ubuntu-latest` job: Python tests, `cargo test --locked` for the workspace, and a headless
   integration job (Xvfb + at-spi2-core + a GTK fixture app) for the X11 path.

## 5. Acceptance checklist (KDE Plasma Wayland, greydesk)

Each item records who verified it, the commit, and the evidence (log path or screenshot) in COORDINATION.md.

- [ ] A1 `make test-brain` and `make test-clients` pass on Linux (no macOS-only imports at module load).
- [ ] A2 `make doctor` on greydesk reports every Linux check with a plain-word result and no false macOS advice.
- [ ] A3 `make demo` (fake model, dry run) works on Linux.
- [ ] A4 Capture: full-screen frame from the ScreenCast portal across greydesk's multi-monitor layout (~4080 px wide), correct
      scaling, restore token avoids a second prompt. Private mode captures only the chosen window and stops when it closes.
- [ ] A5 AT-SPI: `ax.elements` for a Qt app (Kate or Dolphin) and a GTK app; password fields never listed.
- [ ] A6 Input: drive mode clicks and types into a **fixture window** via RemoteDesktop/libei; fallback uinput works when
      the portal is denied; background mode presses a button through AT-SPI without moving the pointer.
- [ ] A7 Safety: double Esc stops a running plan within 300 ms; real mouse/keyboard activity pauses injection.
- [ ] A8 Voice: hold the push-to-talk shortcut (GlobalShortcuts), speak, release → transcript; `say` is spoken by piper
      or espeak-ng.
- [ ] A9 Secrets: a provider key saved and read through Secret Service (KWallet); never printed or logged.
- [ ] A10 UI: tray icon, companion overlay over all windows (layer-shell), onboarding walks the portal permissions,
      settings persist. (Grok lane.)
- [ ] A11 End to end: "open Kate and type hello" in dry run, then in drive mode on the fixture, with the overlay showing
      the plan and a confirmation pill for risky steps.
- [ ] A12 AppImage builds and launches on greydesk (not published).

## 6. Out of scope for the sprint

Publishing releases, upstream PRs, signing, GNOME-specific polish beyond "does not crash", and any change to the
macOS app beyond keeping its tests green.
