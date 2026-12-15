# Linux port: coordination

Coordinator: Tony. Lead and integrator: Savant. Plan: [PLAN.md](PLAN.md).
Machine: greydesk (KDE Plasma, Wayland). Project folder:
`/run/media/gtgb/GTGB-Files/Projects/freefall-linux` (main clone, branch `main`).
Worktrees: `.worktrees/<lane>` inside that folder. Logs: `.sprint/logs/<agent>.log`. Both are git-ignored locally.
Goal: as much of the PLAN.md acceptance checklist green as possible today (free SubQ window ends midnight PST =
1:00 AM MT Dec 16).

## Ground rules (everyone)

1. Work only in your own worktree and branch. Commit **by pathspec** (`git add <your files>`), never `git add -A`.
   Push only to your own lane branch on `origin` (the fork). Never push to `main`, never force-push, never open
   PRs or issues on upstream (walidboulanouar/freefall).
2. Stay inside this project folder. Never touch other projects on this machine (in particular
   `/run/media/gtgb/GTGB-Files/Projects/Pi-T3-Test`), other git checkouts, or other agents' worktrees.
3. No secrets in the repo, logs, prompts or status entries. Never print or echo an API key.
4. No `sudo`, no `apt`/system package installs. If you need a system package, write it under **Needs from Rodney**
   in your status entry and work around it (fakes, feature flags). User-level `cargo`, `uv`, `pip` in a venv are fine.
5. Real-desktop testing: this is Rodney's working desktop. Capture tests are fine. Live input injection only into a
   fixture window you launched (or a nested `kwin_wayland --virtual` / Xvfb session), short and bounded, never into
   other apps, never typing into terminals or browsers. Prefer dry run. Portal consent dialogs will appear for Rodney:
   say in your status entry when you trigger one.
6. Don't kill processes you didn't start. Kill only by exact PID.
7. Keep the existing macOS and Windows code and tests working (don't delete them; gate by platform).
8. New dependencies are pinned exactly (`=x.y.z` in Cargo.toml, exact pins in pyproject), Cargo.lock updated, `--locked` builds.
9. Small, frequent commits. Pull `origin/linux/integration` often (`git fetch && git merge origin/linux/integration`)
   to pick up the shared contracts.

## Lanes, owners, branches, file ownership

| Lane | Owner | Branch | Owns (may edit) | Reads only |
|---/---/---/---/---|
| Integration, platform abstraction, contracts | **Savant** (SubQ Savant 1.4 in Pi) | `linux/integration` | `src/freefall/platform.py` (new), every `sys.platform` branch in `src/freefall/{brain,live,server,safety,providers,mcp,types.py,instant.py}`, `src/freefall/cli.py` (except doctor section), `clients/core/**`, `clients/linux/src/lib.rs`, `clients/linux/src/main.rs`, `clients/linux/src/control.rs` (UI control socket server), `protocol/**` incl. new `protocol/ui-control.v1.json`, `clients/Cargo.toml`, `clients/Cargo.lock` (merge-resolves deps), `docs/linux-port/CONTRACTS.md` | everything |
| Screen capture | **Codex-1** | `linux/capture` | `clients/linux/src/capture/**` (portal ScreenCast + PipeWire, X11 XShm/XComposite), `clients/linux/src/display.rs`, `src/freefall/capture/linux.py`, `src/freefall/capture/displays_linux.py`, `tests/test_linux_capture*.py` | rest |
| Input injection + interrupt | **Codex-2** | `linux/input` | `clients/linux/src/input/**` (RemoteDesktop portal / libei, uinput, ydotool, XTest, keymap), `src/freefall/act/linux.py`, `src/freefall/act/interrupt_linux.py`, `tests/test_linux_input*.py` | rest |
| Accessibility + window/app detection | **Codex-3** | `linux/a11y` | `clients/linux/src/atspi.rs`, `clients/linux/src/atspi_dbus.rs`, `clients/linux/src/windows/**` (KWin / GNOME / X11 window lists), `src/freefall/act/atspi.py`, `tests/test_linux_atspi*.py`, fixture app `clients/linux/fixtures/**` | rest |
| Voice I/O, push-to-talk, double-Esc | **Codex-4** | `linux/voice` | `clients/linux/src/voice/**` (mic, GlobalShortcuts portal PTT, double-Esc), `src/freefall/audio/linux_tts.py`, Linux branches in `src/freefall/audio/{sources,voice}.py`, `tests/test_linux_voice*.py` | rest |
| Build, doctor, CI, secrets, packaging | **Codex-5** | `linux/build` | `Makefile` (Linux targets), `scripts/install-linux.sh`, doctor section of `src/freefall/cli.py` (functions named `doctor*`) + new `src/freefall/doctor_linux.py`, `src/freefall/secrets.py` (Keychain + Secret Service), `pyproject.toml` (Linux extras/classifiers), `.github/workflows/linux.yml`, `packaging/linux/**` (AppImage, Flatpak, .desktop), `tests/test_linux_doctor*.py`, `tests/test_secrets*.py` | rest |
| UI/UX | **Grok** (launched separately by Tony; no one else does UI work) | `linux/ui` | `ui/linux/**` (tray, companion overlay, onboarding, settings, permission flows), `docs/linux-port/UI.md` | rest |

Shared files: if you must touch a file you don't own (for example `clients/linux/Cargo.toml` to add your
dependency), keep the change minimal and additive, and say so in your status entry. `clients/linux/Cargo.toml` and
`clients/Cargo.lock` conflicts are resolved by Savant at merge time. `clients/linux/src/lib.rs` is Savant's: lanes expose
a constructor (below) and Savant wires it into `real_backends()`.

## Shared interface contract

### Rust (each lane's module exposes exactly this; Savant wires them)

```rust
// clients/linux/src/capture/mod.rs   (Codex-1)
pub fn new_capture(server: crate::display::DisplayServer) -> Result<Box<dyn freefall_client_core::backend::Capture>, String>;
// clients/linux/src/input/mod.rs     (Codex-2)
pub fn new_input(server: crate::display::DisplayServer, mode_hint: freefall_client_core::protocol::Mode)
    -> Result<Box<dyn freefall_client_core::backend::Input>, String>;
pub fn new_interrupt() -> Result<Box<dyn crate::control::Interrupt>, String>; // double-Esc + human-activity pause source
// clients/linux/src/atspi_dbus.rs    (Codex-3)
pub fn new_accessibility() -> Result<Box<dyn freefall_client_core::backend::Accessibility>, String>;
pub fn list_windows() -> Vec<freefall_client_core::privacy::WindowInfo>; // used by Capture::windows()
// clients/linux/src/voice/mod.rs     (Codex-4)
pub fn new_voice() -> Result<Box<dyn crate::control::Voice>, String>;   // mic PCM16 mono 16 kHz chunks, PTT events, TTS
```

Savant defines `crate::control::{Interrupt, Voice}` traits on `linux/integration` first (first hour), with fakes. Until
then lanes code against the signatures above and stub the trait locally behind `#[cfg(test)]`.
Every backend reports its `name()` / `observed.via` values from the existing protocol enums. Errors are plain-word
strings a user can act on ("The screen-sharing permission was denied in the KDE dialog").

### Python (brain stand-alone mode)

`src/freefall/platform.py` (Savant): `PLATFORM`, `primary_modifier()`, `unit()`, `os_label()`.
`act/backend.py` picks `act.linux.LinuxBackend` (Codex-2), `capture/backends.py` picks
`capture.linux.make_linux_backend()` (Codex-1), the same constructor shapes as the existing macOS/Windows ones.
`secrets.get(name) -> str | None`, `secrets.has(name) -> bool`, `secrets.set(name, value)` (Codex-5).

### UI control socket (Grok's only way to reach the backend), `protocol/ui-control.v1.json` (Savant)

- Transport: Unix socket `$XDG_RUNTIME_DIR/freefall/control.sock` (mode 0600), newline-delimited JSON. Started by
  `freefall-linux --serve-ui`; `freefall-linux --fake --serve-ui` serves the same API with fakes for UI development.
- Requests `{"id": "…", "method": "…", "params": {…}}` → response `{"id": "…", "ok": true, "result": {…}}` or `{"id","ok":false,"error":{"code","message"}}`.
- Events `{"event": "…", "data": {…}}` pushed after `subscribe`.

| Method | Params | Result |
|---/---/---|
| `hello` | `{client, version}` | `{backend_version, session_type: wayland/x11, capabilities[]}` |
| `subscribe` | `{events[]?}` | `{}` |
| `status` | – | `{state, mode, private_target?, brain: up/down, provider}` |
| `doctor` | – | `{checks:[{id, label, status: ok/warn/fail, fix?}]}` (from `freefall doctor --json`) |
| `permissions.request` | `{kind: screencast/remote_desktop/global_shortcuts/accessibility/microphone}` | `{granted, detail}` (triggers the portal dialog) |
| `session.start` | `{text?, mode: dry-run/background/drive, private_app?}` | `{session_id}` |
| `session.stop` | – | `{}` (same effect as double Esc) |
| `ptt.down` / `ptt.up` | – | `{}` (UI-driven push-to-talk; the global shortcut also works without the UI) |
| `live.start` / `live.stop` | – | `{}` |
| `confirm.reply` | `{confirm_id, approved}` | `{}` |
| `task.action` | `{task_id, action: activate/dismiss/finish}` | `{}` |
| `settings.get` / `settings.set` | `{key?, value?}` (provider, model, voice, shortcut, mode default, private default) | `{settings}` |
| `secrets.set` / `secrets.has` | `{name, value?}` | `{present}` (values never returned) |
| `apps.list` | – | `{apps:[{pid, name, title}]}` for the Private-mode picker |

| Event | Data |
|---/---|
| `state` | `{state: idle/listening/thinking/acting/paused/stopped/error, detail?}` |
| `transcript` | `{text, final}` |
| `say` | `{text}` |
| `label` | `{text}` (from `computer.label.updated`) |
| `pointer.cue` | `{display, x, y, label?, kind: point/click/type/drag}` in global logical px, for the companion overlay |
| `ink` | the brain's `ink.draw` payload |
| `confirm.request` | `{confirm_id, text, risk}` |
| `task` | `task.updated` payload |
| `permission.needed` | `{kind, why}` |
| `error` | `{code, message}` |

The UI never reads the screen, posts input, or holds API keys in its own storage; it calls these methods.

## Merge flow

Lanes push to their branch. Savant merges lane branches into `linux/integration` (merge commits, no rebases of
others' branches), runs `make test-brain` + `cargo test --locked --manifest-path clients/Cargo.toml`, and records the result
below. `main` is updated only by Tony with Rodney's go.

## Needs from Rodney

(Agents append requests here in their status entries; Tony collects them.)

- System packages proposed (not installed): `libpipewire-0.3-dev libspa-0.2-dev libei-dev espeak-ng`; optional `wtype kdotool`.

## Status log (append-only)

Add entries at the bottom only. Never edit or delete earlier entries. Format:
`### YYYY-MM-DD HH:MM MT — <agent> — <lane>` then bullets: done (with commit SHAs), testing evidence, next, blockers,
Needs from Rodney. Commit status entries on your own branch with your work; Savant carries them into integration.

### 2026-12-15 — Tony — coordination
- Forked to GeekTheGreyBeard/freefall, wrote PLAN.md and this file on `main`, created lane branches
  `linux/integration linux/capture linux/input linux/a11y linux/voice linux/build linux/ui`.
- Started Savant and Codex-1..5 on greydesk. Grok (UI) is launched separately on `linux/ui`.

### 2026-12-15 07:50 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: first-hour contracts on `linux/integration`: `clients/linux/src/control.rs` defines
  `Interrupt` (start / stop_requested / user_activity / stop) and `Voice` (start / poll_ptt /
  read_audio / speak / stop) with `FakeInterrupt` and `FakeVoice`; module stubs with the agreed
  constructor signatures: `capture/mod.rs`, `input/mod.rs`, `atspi_dbus.rs`, `voice/mod.rs`
  (each returns `Err("... not built yet")`, `list_windows()` returns empty); `docs/linux-port/CONTRACTS.md`;
  `protocol/ui-control.v1.json` (JSON Schema 2020-12 for the UI control socket).
- Test evidence: `cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux` →
  5 passed (control fakes, display, atspi role mapping, proc); `python3 -c "json.load(...)"` on the
  ui-control schema → ok.
- Next: `src/freefall/platform.py` and moving the Python `sys.platform` branches onto it; then the
  `--serve-ui` / `--fake --serve-ui` control socket server.
- Blockers: none.
- Needs from Rodney: none new.

### 2026-12-15 07:49 MT — Codex-1 — Screen capture
- Done f36c489. Python stand-alone Linux capture, logical layout and shared Gio/GStreamer worker. Minimal Linux selectors in shared capture/backends.py and displays.py.
- Evidence in .sprint-evidence/ on capture worktree. .venv/bin/python -m pytest tests/test_linux_capture.py (4 passed, python.log), xvfb-run mss grab (512x410, mss.log), bash .sprint-evidence/run (portal.log). Triggered KDE monitor consent around 07:48 MT. KScreen four monitors, portal one 4080x2160 stream without position. Initial geometry refusal fixed. Restored in 0.04s without second prompt and grabbed 4080x2160. Isolated XDG state, no tokens or desktop images committed.
- Next Rust adapter, X11 and private checks. Blockers: private source identity needs compositor verification.
- Needs from Rodney: libpipewire-0.3-dev and libspa-0.2-dev absent for native bindings. Installed system Python Gio, Gst with pipewiresrc and Pillow suffice for the feature-backed worker.

### 2026-12-15 07:52 MT — Codex-1 — Screen capture
- Done e9b72ba (Savant contract merged). Added shared clients/linux/Cargo.toml exact x11rb and jpeg-encoder pins, workspace serde_json and clients/Cargo.lock. Default portal-pipewire feature embeds the same Gio/GStreamer worker, no native PipeWire build dependencies. Display 1 = full logical desktop.
- Evidence under .sprint-evidence/. cargo test --manifest-path clients/Cargo.toml -p freefall-linux --locked --lib capture::portal::desktop -- --ignored --nocapture with isolated XDG_STATE_HOME restored the grant, two 4080x2160 JPEGs (rust-portal.log). Same test command under xvfb-run -a with capture::x11::fixture passed XShm, XComposite target color, owner, close refusal (x11.log). --no-default-features passed (no-default.log).
- Next strengthen lifecycle and ownership tests. Blockers: KDE window-only picker triggered around 07:49 MT, no grant (private.log). Portal must supply trustworthy window identity, and integration atspi_dbus::list_windows is still a stub. A4 private Wayland pending.
- Needs from Rodney: window selection for an agreed fixture retry. No new packages.

### 2026-12-15 07:54 MT — Codex-1 — Screen capture
- Done f36c489, e9b72ba, 1e9696e on linux/capture. Monitor capture and restore verified. X11 private now pins window IDs, latches failure and checks XRes credentials. Denied picker does not loop. Spectacle is an explicit size diagnostic only.
- Evidence in capture/.sprint-evidence/ locally. cargo test --locked --manifest-path clients/Cargo.toml passed 47 with two live tests ignored (workspace.log). Ran both separately with --ignored --nocapture as above. rust-final.log shows two 4080x2160 frames. x11-occluded.log verifies XShm blue occluder, red XComposite target, false PID rejection, closure and no full fallback. --no-default-features passed (no-default-final.log). .venv/bin/python -m pytest tests/test_linux_capture.py tests/test_safety_tasks_capture.py passed 24 (python-final.log), including simulated private stop. Stand-alone make_backend().grab for each list_displays() entry returned both 1920x1080 and both 1080x1920 monitors (standalone.log).
- Next: verify KDE private ownership and stop with a selected fixture after a grant and live window list. Blockers: A4 partial. Private picker ended without grant. A private stream lacking trusted PID and geometry is refused. Integration a7a8df0 still has an empty window list. No DONE marker.
- Needs from Rodney: consent to retry with a fixture and select it in KDE. Savant / Codex-3 need to provide live list_windows and coordinate a trusted compositor window mapping if portal metadata omits PID. Package the system Python Gio, Gst (pipewiresrc, videoconvert, appsink), Pillow and kscreen-doctor runtime.

### 2026-12-15 07:58 MT — Codex-1 — Screen capture
- Done f871332, 65041cb. Default portal-pipewire uses real GStreamer pipewiresrc and libpipewire 1.6.2. Request errors on disconnect where supported, latch stream loss and allow keepalive only for monitors with disconnect reporting. Added opt-in KDE private fixture test.
- A4 evidence in capture/.sprint-evidence/ locally. rust-pw2.log shows two 4080x2160 JPEGs from the default Rust client capture test using the saved grant. disconnect2.log shows mapped libpipewire-0.3.so.0.1602.0, another frame after six seconds and refusal after portal closure. No new picker triggered. workspace-pw2.log 47 passed, no-default-pw.log 6 passed, x11-pw.log isolated Xvfb fixture passed. python-pw2.log 28 passed, live picker skipped. GTK fixture startup under isolated Xvfb passed (gtk-fixture.log).
- Next run FREEFALL_TEST_WINDOW_PICKER=1 .venv/bin/python -m pytest -s tests/test_linux_capture_window.py with Rodney present. Blockers: A4 private Wayland still pending verified PID, geometry and close behavior. Fetched integration a7a8df0 still returns an empty list_windows. No DONE marker.
- Needs from Rodney: select Freefall Capture Fixture during a coordinated KDE picker run. No new packages.

### 2026-12-15 08:20 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: `src/freefall/platform.py` (PLATFORM, primary_modifier, unit, os_label, desktop_label) and
  every `sys.platform` branch in my lane moved onto it: `brain/prompt.py` (new Linux planner prompt),
  `live/agent.py`, `providers/gemini_computer_use.py`, `safety/gate.py` (Linux deny text for
  shutdown/disk commands, confirm combos for ctrl+alt+del, super+L, ctrl+alt+F1..F12,
  ctrl+alt+backspace, shift+delete, Linux safe combos), `server/__init__.py`, `mcp/__init__.py`,
  `instant.py` (zoom shortcut) and the non-doctor branches of `cli.py` (display unit, AX chain,
  `--no-tap`, bench live, `ss -ltnp` port hint). `types.py` had no platform branch. Doctor
  functions are left to Codex-5.
- Also: existing cross-platform tests updated to the new Linux semantics (`test_gemini_providers`,
  `test_protocol_spec`, `test_server`, `test_safety_tasks_capture`, `test_instant`,
  `test_coordinates`, `test_windows_policy`) and the ChatGPT test fixture made umask-002 safe
  (group-writable temp dirs were untrusted on this machine). New `tests/test_platform.py`.
- Test evidence: `.venv` (uv, Python 3.12.13) + `pytest -p no:cacheprovider` on greydesk:
  **566 passed, 13 skipped**; `cargo test --locked --manifest-path clients/Cargo.toml`: all suites ok.
- Next: `--serve-ui` / `--fake --serve-ui` control socket per `protocol/ui-control.v1.json`, then
  `real_backends()` wiring.
- Blockers: none.
- Needs from Rodney: none new.

### 2026-12-15 08:00 MT — Codex-1 — Screen capture
- Merged integration 7189af0 in 771ce7d. Done 8ac5b2b. Restore grants only for monitors so private selections cannot carry across app instances. Check for closure before PipeWire setup and again before releasing the encoded JPEG.
- A4 evidence in capture/.sprint-evidence/. Real default Rust monitor test restored two 4080x2160 frames (monitor4.log). Live pipewiresrc mapped libpipewire 1.6.2, delivered after six seconds and refused after session close (disconnect3.log). Locked workspace 47 passed, two ignored (workspace4.log). Ran both separately including isolated dbus-run-session + Xvfb private fixture (x114.log). Python capture and safety 32 passed, one opt-in skip (python4.log).
- Triggered KDE window-only picker at 07:59 MT before 8ac5b2b. No grant within 60 seconds (window-retry.log). No private pixels read. A4 private Wayland still blocked on fixture selection, trusted PID and geometry, and live list_windows (stub on 7189af0). No DONE marker.
- Next / Needs from Rodney: coordinate a live retry with Rodney selecting only Freefall Capture Fixture to verify metadata and stop on closure. No package requests.

### 2026-12-15 08:03 MT — Codex-1 — Screen capture
- Done 7ce2cef. Re-fetched and merged origin/linux/integration (already current at 7189af0). Worker checks for revocation every 50 ms while waiting for buffers, stops on bus loss and shares one five-second sample deadline across monitors.
- A4 evidence in capture/.sprint-evidence/. Default Rust capture restored two 4080x2160 JPEGs (monitor5.log). Real pipewiresrc mapped libpipewire 1.6.2, delivered after six seconds and refused after close (disconnect5.log). FREEFALL_TEST_MONITOR_STALL=1 with isolated saved grant, pytest -s tests/test_linux_capture*.py tests/test_safety_tasks_capture.py passed 36, skipped live window picker (stall6.log). With buffers deliberately dropped on the actual monitor pipeline, capture refused 55 ms after Close. No new picker triggered.
- Locked cargo workspace 47 passed, two ignored (workspace5.log). Ran both separately including private X11 fixture under isolated XDG_RUNTIME_DIR, dbus-run-session and Xvfb (x115.log).
- Next / blockers: A4 private Wayland remains unverified. Integration still has a stub list_windows. Need trusted selected window PID, geometry and closure proof. No DONE marker.
- Needs from Rodney: coordinate selection of Freefall Capture Fixture for the opt-in KDE window test. No packages needed.

### 2026-12-15 08:05 MT — Codex-1 — Screen capture
- Pushed 6824b32. Capture stops if the portal loses its D-Bus name, even with a connected bus and no Session.Closed signal. Fetched and merged origin/linux/integration, already current at 7189af0.
- A4 evidence in capture/.sprint-evidence/. Default Rust monitor test restored two 4080x2160 JPEGs (monitor6.log). Real PipeWire stalled capture refused 54 ms after Close. Python capture and safety tests passed 37, skipped the KDE window picker (python6.log). New isolated dbus-run-session test used simulated portal replies and real name acquisition and loss. No new picker triggered.
- Locked Cargo workspace passed 47, two ignored (workspace6.log). Both passed separately, including X11 private capture under isolated XDG_RUNTIME_DIR, dbus-run-session and Xvfb (x116.log).
- Next and blockers for A4 are KDE private window PID, geometry and closure verification. Integration still has a stub list_windows. No DONE marker.
- Needs from Rodney — select only Freefall Capture Fixture during a coordinated KDE window picker run. No new packages.

### 2026-12-15 08:08 MT — Codex-1 — Screen capture
- Done 2688bf6. Fetched and merged origin/linux/integration, already current at 7189af0. Rust passes process start ticks to the ScreenCast worker. Private capture checks the target before consent, during pending requests, while waiting for buffers and before JPEG delivery. Exited but unreaped processes are refused.
- A4 evidence under capture/.sprint-evidence/. Default Rust monitor test restored two 4080x2160 JPEGs (monitor8.log). Real pipewiresrc loaded libpipewire 1.6.2, delivered after six seconds and stopped after Close (disconnect7.log). Python capture and safety 39 passed, live window picker skipped (python8.log). Stalled real monitor refused 58 ms after Close. Isolated GLib test stopped a simulated picker on real child exit.
- Locked Cargo workspace 47 passed, two ignored (workspace8.log). Both passed separately including private X11 fixture under isolated XDG_RUNTIME_DIR, dbus-run-session and Xvfb (x118.log). No new picker triggered.
- Next and blockers for A4 — integrated list_windows still returns no windows. Verify selected KDE window PID, bounds and close behavior with the live fixture. No DONE marker.
- Needs from Rodney — select only Freefall Capture Fixture during a coordinated KDE picker run. No packages needed.

### 2026-12-15 08:10 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: the UI control socket server (`clients/linux/src/control/ui.rs`, a submodule of
  `control.rs` so the traits stay portable to non-Unix builds): `freefall-linux --serve-ui` and
  `--fake --serve-ui`, Unix socket at `$XDG_RUNTIME_DIR/freefall/control.sock` (0700 dir, 0600
  socket, `FREEFALL_UI_SOCKET` overrides for tests), newline-delimited JSON per
  `protocol/ui-control.v1.json`. All methods are handled (hello, subscribe, status, doctor,
  permissions.request, session.start/stop, ptt.down/up, live.start/stop, confirm.reply,
  task.action, settings.get/set persisted under XDG config, secrets.has/set through
  `secret-tool` with values never returned, apps.list), and events are bridged from the brain
  (`say`, `label`, `task`, `ink`, `confirm.request`, `pointer.cue` from command targets,
  `live.*` → `state`, plus `state`, `transcript`, `error`, `permission.needed`).
  `--fake` runs a scripted session so the UI can be built without a screen or model.
- Core extensions it needed (my lane): `BrainEvent::Ink` (the `ink.draw` payload was dropped),
  `ConfirmHook` in `ClientConfig` (the UI answers confirmations instead of auto-deny), and
  `Client::task_action` / `Client::stop`.
- Also: `real_backends()` now asks each lane constructor and reports every missing seam in plain
  words (no more "not built yet" placeholder); `main.rs` routes `--serve-ui`.
- Test evidence: `cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux`:
  10 passed. End-to-end smoke on greydesk in fake mode (real Unix socket, real binary):
  `.sprint-evidence/ui-control-smoke.log` (hello, subscribe, status, apps.list, settings.get,
  secrets.has/set/has, doctor, session.start, then state/say/label/pointer.cue/task/ink/
  confirm.request events, confirm.reply, session.stop). No portal dialog was triggered.
- Next: merge lanes as they land; wire `real_backends()` per seam; keep `make test-brain` and the
  Rust workspace green.
- Blockers: none.
- Needs from Rodney: none new.

### 2026-12-15 08:11 MT — Codex-1 — Screen capture
- Done 409fb9d. The worker checks for revocation and target exit between requests. The private GTK test destroys the window while keeping its owner alive. Merged integration 9a874b1 in 15aa886, preserved both status histories and the existing lockfile, and dropped the redundant Linux-only serde_json declaration now provided by integration.
- A4 local evidence in capture/.sprint-evidence/. Locked workspace 52 passed, two ignored (workspace10.log). Both passed separately, restored two 4080x2160 JPEGs (monitor10.log) and isolated X11 private fixture (x1110.log). Real libpipewire 1.6.2 delivered again after six seconds and refused after Close (disconnect9.log).
- Python capture and safety 40 passed, one live picker skipped (python10.log). Real monitor revocation detected in 55 ms stalled and 104 ms idle. GTK fixture window destroyed with process still alive under isolated Xvfb (gtk9.log). No new picker triggered.
- Next and blockers — A4 private Wayland needs a verified PID, geometry and window closure on KDE. Integration list_windows still returns an empty vector. No DONE marker.
- Needs from Rodney — select only Freefall Capture Fixture during a coordinated KDE picker test. No packages needed.

### 2026-12-15 08:13 MT — Codex-1 — Screen capture
- Done 972c5e5. Fetched and merged origin/linux/integration, already current at 9a874b1. Disabled appsink waiting for queued frames at EOS so idle workers detect stream loss before serving another frame.
- A4 evidence in capture/.sprint-evidence/. Real GStreamer synthetic source on an isolated bus reproduced the old failure (eos-control11.log) and passed with the fix. Python capture and safety 41 passed, live window picker skipped (python11.log). Real monitor revocation detected in 54 ms stalled and 104 ms idle.
- Locked Cargo workspace 52 passed, two ignored (workspace11.log). Both passed separately, restored two 4080x2160 JPEGs (monitor11.log) and private X11 under isolated XDG_RUNTIME_DIR, dbus-run-session and Xvfb (x1111.log). Real libpipewire 1.6.2 delivered after six seconds and refused after Close (disconnect11.log). No new picker triggered.
- Next and blockers — verify private KDE window PID, geometry and closure. Integration list_windows still returns no windows. No DONE marker.
- Needs from Rodney — select only Freefall Capture Fixture during a coordinated KDE window test. No packages needed.

### 2026-12-15 08:15 MT — Codex-1 — Screen capture
- Done c470d59. Rust checks process state and start ticks together for Private frames. X11 rechecks all selected windows after JPEG encoding. Fetched and merged origin/linux/integration, already current at 9a874b1.
- Local evidence in capture/.sprint-evidence/. An exited, unreaped child passed the old ownership check (zombie-control12.log). Regression now passes. Locked Cargo workspace 53 passed, two ignored (workspace12.log). Both passed separately, including isolated Xvfb with private runtime and D-Bus (x1112.log) and two restored 4080x2160 KDE JPEGs (monitor12.log). No-default Linux library 12 passed, one ignored (no-default12.log).
- Real pipewiresrc loaded libpipewire 1.6.2, delivered again after six seconds and refused after Close (disconnect12.log). Python capture and safety 41 passed, one supervised picker skipped. Stalled and idle monitor revocation took 55 ms and 104 ms (python12.log). No new picker triggered.
- Capture pass ready for integration. A4 remains partial pending supervised KDE private selection, trusted PID and bounds, and closure with the app still running. Savant should merge the window list from linux/a11y (87cd562) before integrated testing. Current integration returns an empty list. Private capture refuses unverified sources.
- Needs from Rodney — select only Freefall Capture Fixture during a coordinated FREEFALL_TEST_WINDOW_PICKER=1 .venv/bin/python -m pytest -s tests/test_linux_capture_window.py run. No packages needed.
