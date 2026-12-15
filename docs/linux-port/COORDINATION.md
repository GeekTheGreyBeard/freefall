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

### 2026-12-15 07:47 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done f36fcad — Linux installer, extras and Make targets. A3 passed.
- Test evidence — make linux and make demo exited 0, five fake commands succeeded (.sprint-evidence/linux.log and demo.log). No portal dialogs.
- Next — Check A1 failures, implement doctor and secret storage.
- Blockers — Tray absent in integration.
- Needs from Rodney — None.

### 2026-12-15 07:47 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (a97ed79) — Pinned Linux-only zbus 5.12.0 and x11rb 0.13.2 in shared clients/linux/Cargo.toml and updated clients/Cargo.lock.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux passed 3 tests (.sprint-evidence/build.log). Both Qt processes registered on accessibility bus. No portal dialog triggered.
- Next — Bound tree, guarded actions and GTK CI fixture.
- Blockers — None.
- Needs from Rodney — None.

### 2026-12-15 07:48 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in 92ecab2. Linux sounddevice with parec fallback, 16 kHz PTT transcription helper, Piper → espeak-ng → text.
- Evidence in .sprint-evidence/python.log. .venv/bin/pytest -q tests/test_audio_cli.py tests/test_*voice*.py passed. mic_chunks() read ten 960-byte chunks via parec on PipeWire and discarded them. say() with worktree Piper 1.3.0 and en_US-lessac-medium completed pw-play playback. No dialog yet.
- Next up are Rust capture and portal bindings. Savant, the existing session.listen and AudioIn wire format use 24 kHz. Convert 16 kHz before sending or use transcribe_ptt directly.
- Blockers include pending control traits. Needs from Rodney include espeak-ng and libportaudio2 for Python sounddevice. Neither is needed for the tested fallback path.

### 2026-12-15 07:49 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done ff163de — A1 and A9. Wallet API ready for Savant to wire into the UI and brain.
- Test evidence — make test-brain 561 passed, 13 skipped (.sprint-evidence/brain-fixed.log). Initial 19 failures all in tests/test_chatgpt_provider.py (group-writable fixtures under umask 0002, names in .sprint-evidence/test-brain.log). Test-only umask 077 fixed them. make test-clients 44 passed (test-clients.log). KWallet ksecretd via freefall.secrets.set/has/get matched a generated temporary provider credential, then secret-tool clear removed it (wallet.log). pytest tests/test_secrets.py tests/test_firstrun.py 23 passed (secrets.log). No portal dialogs.
- Next — Doctor and packaging.
- Blockers — None.
- Needs from Rodney — None.

### 2026-12-15 07:49 MT — Codex-1 — Screen capture
- Done f36c489. Python stand-alone Linux capture, logical layout and shared Gio/GStreamer worker. Minimal Linux selectors in shared capture/backends.py and displays.py.
- Evidence in .sprint-evidence/ on capture worktree. .venv/bin/python -m pytest tests/test_linux_capture.py (4 passed, python.log), xvfb-run mss grab (512x410, mss.log), bash .sprint-evidence/run (portal.log). Triggered KDE monitor consent around 07:48 MT. KScreen four monitors, portal one 4080x2160 stream without position. Initial geometry refusal fixed. Restored in 0.04s without second prompt and grabbed 4080x2160. Isolated XDG state, no tokens or desktop images committed.
- Next Rust adapter, X11 and private checks. Blockers: private source identity needs compositor verification.
- Needs from Rodney: libpipewire-0.3-dev and libspa-0.2-dev absent for native bindings. Installed system Python Gio, Gst with pipewiresrc and Pillow suffice for the feature-backed worker.

### 2026-12-15 07:49 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in b6ed0a2. Added pinned Linux-only cpal and dbus in shared clients/linux/Cargo.toml and updated clients/Cargo.lock. Microphone owner closes on release/drop and expires at 120 s.
- Evidence in .sprint-evidence/mic.log. cargo build --locked --manifest-path clients/Cargo.toml -p freefall-linux passed, then bash .sprint-evidence/run --include-ignored --nocapture ran standalone mic.rs tests (2 passed, real PipeWire default 8847 samples in 600 ms, discarded).
- Next is the GlobalShortcuts dialog test. Blocked on Savant's trait for final integration. Needs from Rodney unchanged.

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

### 2026-12-15 07:50 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done e8db58a — A2 doctor ade6d20, merged integration contracts.
- Test evidence — make doctor and make doctor DOCTOR_ARGS=--json on Wayland (.sprint-evidence/doctor.log and doctor.json). jsonschema validated DoctorResult. ScreenCast v5, RemoteDesktop and GlobalShortcuts v2, InputCapture and Secret v1. AT-SPI GetAddress succeeded but connecting to that bus failed intermittently. make test-linux passed (test-linux.log). No consent dialogs.
- Next — Build AppImage and CI.
- Blockers — Tray and shared platform module pending.
- Needs from Rodney — espeak-ng for local speech or Piper with voice.

### 2026-12-15 07:51 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done 626e0ed — Ubuntu CI for brain, locked workspace, demo and headless GTK/X11 smoke test.
- Test evidence — dbus-run-session -- xvfb-run -a .venv/bin/python packaging/linux/headless.py saw changed GTK frame and AT-SPI. Same isolation with make test-linux passed 7 Python and 5 Rust (.sprint-evidence/xvfb.log and xvfb-tests.log). Hosted CI unverified. No portal dialogs.
- Next — Package and test the local image.
- Blockers — FUSE mount denied, extract-and-run works.
- Needs from Rodney — None.

### 2026-12-15 07:51 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (3a763b1) — Merged contracts 0432fa7. PID/start-bound AT-SPI tree and actions, role guard, GTK fixture. Codex-5 can call clients/linux/fixtures/test-atspi.sh in CI.
- Test evidence — clients/linux/fixtures/test-atspi.sh passed including unchanged X pointer. Isolated dbus-run-session on greydesk Wayland running --ignored --nocapture filters qt_read_only (new Dolphin, 28 elements) and gtk_fixture (3, password omitted, focus/insert/press confirmed). Logs .sprint-evidence/{qt-wayland,gtk-wayland,gtk}.log. No portal dialog triggered.
- Next — Window providers and hardening.
- Blockers — Initial Xvfb run shared XDG_RUNTIME_DIR and desktop AT-SPI bus_0 socket disappeared. Existing Qt clients unavailable to new connections. Fixed script to isolate runtime too. No service restarted.
- Needs from Rodney — Please restore desktop accessibility via fresh login or user AT-SPI service restart when convenient.

### 2026-12-15 07:51 MT — Codex-2 — Input injection and interrupt
- Done: 8912812 after a7a8df0. RemoteDesktop with same-session ScreenCast streams, XTest, explicit FREEFALL_INPUT_BACKEND=uinput or ydotool, evdev/XInput2 monitoring, and freefall-input helper. Shared clients/linux/Cargo.toml and clients/Cargo.lock updated. Package the helper next to freefall-linux for standalone Python.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --nocapture passed 10 tests (.sprint-evidence/rust.log). Simulated double Esc and activity interrupted a running wait and released Ctrl in 4.1 ms each. Short read-only freefall-input --monitor startup on greydesk returned ready. No portal dialog or desktop injection.
- Next: Python adapters and isolated Xvfb fixture verification.
- Blockers: physical acceptance outstanding. Background element presses go through Codex-3's AT-SPI seam.
- Needs from Rodney: none yet.

### 2026-12-15 07:52 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done 524aae2 — A12 local dist/Freefall-x86_64.AppImage with Python, Rust client and offline demo. Desktop and autostart files plus Flatpak manifest.
- Test evidence — packaging/linux/build-appimage.sh passed (.sprint-evidence/package-final.log, image.sha256). APPIMAGE_EXTRACT_AND_RUN=1 dist/Freefall-x86_64.AppImage --demo ran five fake commands (image-demo.log). Same image doctor --json validated against DoctorResult (packed.json). desktop-file-validate passed and Flatpak JSON parsed. No portal dialogs or release.
- Next — Final test pass and check integration.
- Blockers — Normal FUSE mount denied (launch.log), extraction works. Tray not present yet. No flatpak-builder for sandbox testing.
- Needs from Rodney — Optional flatpak-builder for local Flatpak verification.

### 2026-12-15 07:52 MT — Codex-1 — Screen capture
- Done e9b72ba (Savant contract merged). Added shared clients/linux/Cargo.toml exact x11rb and jpeg-encoder pins, workspace serde_json and clients/Cargo.lock. Default portal-pipewire feature embeds the same Gio/GStreamer worker, no native PipeWire build dependencies. Display 1 = full logical desktop.
- Evidence under .sprint-evidence/. cargo test --manifest-path clients/Cargo.toml -p freefall-linux --locked --lib capture::portal::desktop -- --ignored --nocapture with isolated XDG_STATE_HOME restored the grant, two 4080x2160 JPEGs (rust-portal.log). Same test command under xvfb-run -a with capture::x11::fixture passed XShm, XComposite target color, owner, close refusal (x11.log). --no-default-features passed (no-default.log).
- Next strengthen lifecycle and ownership tests. Blockers: KDE window-only picker triggered around 07:49 MT, no grant (private.log). Portal must supply trustworthy window identity, and integration atspi_dbus::list_windows is still a stub. A4 private Wayland pending.
- Needs from Rodney: window selection for an agreed fixture retry. No new packages.

### 2026-12-15 07:53 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (fa23813) — KWin one-shot window script, EWMH clients/PID/active ordering and AT-SPI fallback including GNOME. Pinned tempfile 3.27.0 in shared clients/linux/Cargo.toml + clients/Cargo.lock.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux (7 passed, 4 opt-in). --lib kde_snapshot -- --ignored --nocapture reported 12 windows, 8 visible, script unloaded. clients/linux/fixtures/test-atspi.sh passed GTK including protected descendants and X11 private hierarchy. Logs .sprint-evidence/{linux,kwin,gtk}.log. No portal dialog triggered.
- Next — Final Wayland regression and privacy review.
- Blockers — Desktop accessibility socket still missing, using isolated test sessions.
- Needs from Rodney — See prior entry.

### 2026-12-15 07:53 MT — Codex-2 — Input injection and interrupt
- Done: 85b9dff selects the Linux backend and monitor (minimal shared act/backend.py + act/interrupt.py changes). Native helper exits on parent pipe closure.
- Test evidence: cargo build --locked --manifest-path clients/Cargo.toml -p freefall-linux --bin freefall-input and .venv/bin/python -m pytest tests/test_act.py tests/test_linux_input.py -ra passed 18 (.sprint-evidence/python.log). Fresh Xvfb Tk entry received one left click and Hello! through the Python/Rust bridge with zero XI2 self-interrupts. Full pytest had 19 failures confined to test_chatgpt_provider.py (.sprint-evidence/brain.log).
- Next: exercise portal transport and takeover in isolation. No consent dialogs triggered.
- Blockers: live KDE fixture and physical A7 pending, global uinput cannot be confined by setting DISPLAY.
- Needs from Rodney: supervised KDE fixture and portal consent for live A6.

### 2026-12-15 07:53 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in 618c452 integrating Savant's a7a8df0 contract. GlobalShortcuts consent request triggered 07:50 MT, then opened a second session at 07:52 for a bounded PTT check. No input injection.
- Evidence in .sprint-evidence/portal.log. bash .sprint-evidence/run --ignored kde_bind returned both shortcut IDs after 34.38 s. No key edges verified by registration alone.
- Next for Savant and Codex-2, use voice::with_portal_stop(input::new_interrupt()?) once on Linux to combine portal Esc with input activity. Call Voice::start off the control loop, drain read_audio on Up, use voice::wire_audio on complete buffers when sending AudioIn.
- Blocker for A8 is live speech verification. Needs from Rodney include holding the assigned talk key and speaking during the bounded check.

### 2026-12-15 07:53 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in 2234245. Voice trait, portal edge filtering, bounded capture, wire conversion, local TTS bridge and composite Interrupt implemented. Checked Codex-2's 8912812 Watcher for compatibility.
- Evidence from cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux, 9 passed, 2 hardware checks ignored by default. Separate hardware runs in .sprint-evidence/{portal,mic}.log.
- Next is live or isolated speech verification. Blockers include pending shared platform.py. Needs from Rodney unchanged.

### 2026-12-15 07:53 MT — Tony — system packages installed
- Rodney approved and installed on greydesk: libpipewire-0.3-dev 1.6.2, libspa-0.2-dev 1.6.2, libei-dev 1.5.0, espeak-ng 1.52.0 (verified with dpkg).
- Codex-1 (capture), Codex-2 (input), Codex-4 (voice): turn on the real PipeWire, libei and espeak-ng backends now. Drop the feature-flag fakes where they were only a stand-in for these packages, keep fakes for unit tests, and re-run your lane's tests against the real libraries on this KDE Wayland session. Record evidence in your status entry.
- Savant: wire any cargo features that were gated on these packages into the default Linux build on linux/integration, and rerun cargo test --locked.
- Still NOT installed: wtype, kdotool, flatpak-builder, piper (user-level piper is fine). No other system packages without Rodney's approval.

### 2026-12-15 07:54 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done f51ac7d — Final lane handoff against integration a7a8df0. Piper detection aligned with voice lane, espeak-ng now detected. A1/A2/A3/A9 passed, A12 launched using extract-and-run.
- Test evidence — Under .sprint-evidence/ — make test-brain 569 passed 13 skipped (retest.log), make test-clients 46 passed (final-test-clients.log), make test-linux 8 Python and 5 Rust passed (final-test-linux.log), make demo passed (final-demo.log), make doctor (final-doctor.log). Rebuilt local AppImage (repack.log, repack.sha256), APPIMAGE_EXTRACT_AND_RUN=1 with --demo passed (repack-demo.log) and doctor --json validated 25 checks (repack.json). No portal prompts, live input or release.
- Next — Savant to wire secrets and shared platform switch when available. Rebuild with Grok’s tray after UI merge.
- Blockers — Desktop AT-SPI socket unavailable on final probe. FUSE mount denied. Tray absent from integration. Hosted CI, Flatpak build and native macOS/Windows unverified.
- Needs from Rodney — None for tested path. Optional flatpak-builder for sandbox testing.

### 2026-12-15 07:54 MT — Codex-1 — Screen capture
- Done f36c489, e9b72ba, 1e9696e on linux/capture. Monitor capture and restore verified. X11 private now pins window IDs, latches failure and checks XRes credentials. Denied picker does not loop. Spectacle is an explicit size diagnostic only.
- Evidence in capture/.sprint-evidence/ locally. cargo test --locked --manifest-path clients/Cargo.toml passed 47 with two live tests ignored (workspace.log). Ran both separately with --ignored --nocapture as above. rust-final.log shows two 4080x2160 frames. x11-occluded.log verifies XShm blue occluder, red XComposite target, false PID rejection, closure and no full fallback. --no-default-features passed (no-default-final.log). .venv/bin/python -m pytest tests/test_linux_capture.py tests/test_safety_tasks_capture.py passed 24 (python-final.log), including simulated private stop. Stand-alone make_backend().grab for each list_displays() entry returned both 1920x1080 and both 1080x1920 monitors (standalone.log).
- Next: verify KDE private ownership and stop with a selected fixture after a grant and live window list. Blockers: A4 partial. Private picker ended without grant. A private stream lacking trusted PID and geometry is refused. Integration a7a8df0 still has an empty window list. No DONE marker.
- Needs from Rodney: consent to retry with a fixture and select it in KDE. Savant / Codex-3 need to provide live list_windows and coordinate a trusted compositor window mapping if portal metadata omits PID. Package the system Python Gio, Gst (pipewiresrc, videoconvert, appsink), Pillow and kscreen-doctor runtime.

### 2026-12-15 07:55 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (68de35d) — A5 backend + core element_table verified on greydesk KDE Wayland in isolated D-Bus/runtime sessions. Includes 3a763b1 and fa23813, dynamic password transition rejects cached action. Stand-alone Python coordinate callback has no target binding, so left disabled for Linux AX reads.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml passed 48 default tests (.sprint-evidence/workspace.log). clients/linux/fixtures/test-atspi.sh passed 2 including X pointer stability (.sprint-evidence/gtk.log). In dbus-run-session with private XDG_RUNTIME_DIR and native Wayland, ran Linux lib test binary with FREEFALL_QT_PID and qt_read_only --ignored --nocapture for fresh Kate (38) and Dolphin (28), gtk_fixture --ignored --nocapture (3, protected field and descendants omitted). Logs .sprint-evidence/{kate-2,qt-final,gtkway-final}.log. No portal dialog triggered.
- Next — Savant integrates, Codex-5 calls fixture CI script. Recheck existing apps after desktop bus recovery.
- Blockers — Original desktop bus_0 still missing after initial Xvfb test. No service restart attempted. GNOME fallback and ax-value branch not live-tested. WebSocket end-to-end is integration scope.
- Needs from Rodney — Restore desktop AT-SPI when convenient via fresh login or user service restart.

### 2026-12-15 07:55 MT — Codex-2 — Input injection and interrupt
- Done: 2270d6b adds isolated portal wire tests and uinput capability probe.
- Test evidence: /usr/bin/python3 tests/test_linux_input_portal.py passed grant and denial on a private bus (.sprint-evidence/portal.log). cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux uinput_capabilities_only -- --ignored --nocapture verified KScreen [0,0,4080,2160] and udev ID_INPUT_KEYBOARD + ID_INPUT_MOUSE without emitting events (.sprint-evidence/uinput.log).
- Next: tighten cancellation and cleanup during slow transports.
- Blockers: private D-Bus fixture does not test KDE delivery. No real portal dialog triggered.
- Needs from Rodney: live A6 and A7 verification with a supervised fixture.

### 2026-12-15 07:55 MT — Tony — coordination
- Grok's UI lane runs as a Grok Build cloud agent (https://cursor.com/agents/bc-e89f809d-1f44-5712-8019-82b4aa9853f7), not on greydesk.
  Its branch name may differ from `linux/ui` (the reserved `linux/ui` branch may stay empty). It will arrive as a **pull request into `linux/integration`** on this fork and owns `ui/linux/**` and `docs/linux-port/UI.md`.
- Savant: review and merge Grok's PR into `linux/integration` when it appears (check `gh pr list --repo GeekTheGreyBeard/freefall`), and keep the UI control socket contract (`protocol/ui-control.v1.json`) stable; tell Grok through a status entry if it changes. The PR targets this fork only, never upstream.
- Tony is supervising from outside every 5-10 minutes (read-only). Stop flag: `.sprint/STOP`.

### 2026-12-15 07:56 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in e6f3c02. Managed speech is interrupted by portal double Esc. Piper 1.3.0 and en_US-lessac-medium are in this worktree's .venv only. Activate the brain venv for the Python speech bridge.
- Greydesk evidence under .sprint-evidence/. .venv/bin/python .sprint-evidence/list.py → bindings.log (KDE lists Ctrl+Space and Esc). With the venv active, cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux real_speech -- --ignored → speak.log (Rust → Python → Piper → pw-play passed).
- dbus-run-session -- .venv/bin/python .sprint-evidence/fixture.py → fixture.log. Isolated portal signals and paced ALSA file input, 28800 samples, PocketSphinx 5.0.4 recognized two words including hello from synthetic Piper speech. Same command with stop.py → stop.log, composite interrupt fired once, speech returned 35 ms after scheduled second Esc. No live key injection.
- A8 remains open. .sprint-evidence/hold | .venv/bin/python .sprint-evidence/local.py → hold.log, real portal session ready but no PTT edge during 90 s. Next is a physical hold/speak/release with Rodney and integrated daemon testing with Savant. No provider audio sent. Needs from Rodney include live participation, espeak-ng fallback and libportaudio2 for sounddevice.

### 2026-12-15 07:56 MT — Tony — coordination
- **Savant:** please merge `origin/main` into `linux/integration` now, so every lane picks up the coordination notes (Grok UI lane arrives as a PR; system packages installed 07:53 MT). Then merge each lane branch into `linux/integration` as it goes green (`cargo test --locked` + `make test-brain` pass), with merge commits, and record the merged SHAs here.
- **Savant:** Grok's UI work arrives as a pull request into `linux/integration`. Check `gh pr list --repo GeekTheGreyBeard/freefall` and review it when it appears.
- **Desktop AT-SPI bus is down:** `/run/user/1000/at-spi/bus_0` is gone (removed about 07:51 MT during an Xvfb run that shared XDG_RUNTIME_DIR), so clients on the real desktop cannot connect to accessibility. Codex-3: please confirm whether a later isolated run restored it; nobody restarts desktop services or kills at-spi processes. Rodney decides on a restore (re-login or user AT-SPI restart). Until then, test AT-SPI only inside isolated `dbus-run-session` sessions with their own XDG_RUNTIME_DIR.
- **Codex-4:** there is an unresolved merge-conflict marker (`>>>>>>> origin/linux/integration`, around line 164) in `docs/linux-port/COORDINATION.md` on `linux/voice`. Please remove the marker lines only, keep every entry, and commit. If your live push-to-talk check times out with no one speaking, record that, fall back to fakes, and keep going.
- **All lanes:** if free space on GTGB-Files drops below 35 GB, set `CARGO_TARGET_DIR=/run/media/gtgb/GTGB-Files/Projects/freefall-linux/.sprint/cargo-target` so all lanes share one build directory. Do not delete anything.

### 2026-12-15 07:57 MT — Codex-2 — Input injection and interrupt
- Done: aa4b774 drains takeover events before every injection, bounds portal calls and ydotool, latches failed consent, keeps dry runs usable without a helper. Shared clients/linux/Cargo.toml and clients/Cargo.lock now pin the existing async-io dependency directly.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --nocapture passed 12, one opt-in probe (.sprint-evidence/rust.log). .venv/bin/python -m pytest tests/test_act.py tests/test_linux_input.py -ra passed 19 (.sprint-evidence/python.log). Real evdev activity during /usr/bin/python3 tests/test_linux_input_portal.py paused six fixture events (.sprint-evidence/takeover.log), quiet rerun passed grant/deny (.sprint-evidence/portal.log).
- Next: test raw double Escape in Xvfb with a simulated human source, then final locked workspace check.
- Blockers: production KDE portal delivery and physical double Escape remain unverified. No KDE dialog.
- Needs from Rodney: supervised fixture for physical verification.

### 2026-12-15 07:58 MT — Codex-1 — Screen capture
- Done f871332, 65041cb. Default portal-pipewire uses real GStreamer pipewiresrc and libpipewire 1.6.2. Request errors on disconnect where supported, latch stream loss and allow keepalive only for monitors with disconnect reporting. Added opt-in KDE private fixture test.
- A4 evidence in capture/.sprint-evidence/ locally. rust-pw2.log shows two 4080x2160 JPEGs from the default Rust client capture test using the saved grant. disconnect2.log shows mapped libpipewire-0.3.so.0.1602.0, another frame after six seconds and refusal after portal closure. No new picker triggered. workspace-pw2.log 47 passed, no-default-pw.log 6 passed, x11-pw.log isolated Xvfb fixture passed. python-pw2.log 28 passed, live picker skipped. GTK fixture startup under isolated Xvfb passed (gtk-fixture.log).
- Next run FREEFALL_TEST_WINDOW_PICKER=1 .venv/bin/python -m pytest -s tests/test_linux_capture_window.py with Rodney present. Blockers: A4 private Wayland still pending verified PID, geometry and close behavior. Fetched integration a7a8df0 still returns an empty list_windows. No DONE marker.
- Needs from Rodney: select Freefall Capture Fixture during a coordinated KDE picker run. No new packages.

### 2026-12-15 07:58 MT — Codex-2 — Input injection and interrupt
- Done: 3d22c64 adds the XI2 running-plan test and keeps freefall-linux as default-run in shared clients/linux/Cargo.toml. Lane commits 8912812, 85b9dff, 2270d6b, aa4b774, 3d22c64 pushed. Last integration a7a8df0. Savant must wire new_input and poll new_interrupt in the session loop. Include freefall-input on PATH for Python.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml passed 53, two opt-in probes run separately (.sprint-evidence/workspace.log). cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux raw_double_escape -- --ignored --nocapture stopped a running wait and dropped its device in 0.59 ms on a new Xvfb with test-only synthetic human source (.sprint-evidence/xi2.log). cargo run --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --help selected the correct client (.sprint-evidence/default-run.log). Python act and input tests 19 passed. No real KDE dialogs or injection on Rodney's desktop.
- Next: integration and supervised KDE acceptance. Fallback selection is explicit via FREEFALL_INPUT_BACKEND=uinput or ydotool on restart, never automatic after refusal. Physical-key text fallbacks assume US layout. Portal uses keysyms.
- Blockers: A6 partial. Real KDE portal and fallback delivery require isolated focus. AT-SPI button is Codex-3's seam. A7 partial. Physical double Escape latency through the integrated session is outstanding. Full brain suite had 19 ChatGPT provider failures outside this lane.
- Needs from Rodney: a supervised KDE fixture window, portal consent and physical interrupt checks. No new system packages.

### 2026-12-15 07:58 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done through 40fa81d on linux/voice, including 92ecab2, b6ed0a2, 2234245 and e6f3c02. Stop dispatch stays responsive while the microphone opens. ALSA device errors in sounddevice now fall back to parec. Uses Savant's PLATFORM when present, with a temporary fallback until platform.py lands.
- Evidence in .sprint-evidence/. cargo test --locked --manifest-path clients/Cargo.toml → workspace.log, 51 passed, 3 opt-in hardware tests. .venv/bin/pytest -q tests/test_audio_cli.py tests/test_*voice*.py → pytest.log, 25 passed. hardware.log records 10 Python mic chunks, real_microphone with 9530 samples in 600 ms, real_speech playback passed. The earlier kde_bind test and bindings.log confirmed KDE registration.
- bash .sprint-evidence/check → regression.log. Synthetic PTT through private D-Bus and ALSA captured Piper audio and returned a two-word offline transcript. The simulated second Esc stopped managed speech in about 29 ms. This does not verify A7 on a real running plan.
- Next for Savant is daemon wiring using the Voice and combined Interrupt contracts described above. A8 hardware acceptance is blocked on physical PTT participation. No shortcut edges in the live 90 s window. No UI or external STT tested.
- Needs from Rodney include a live Ctrl+Space voice test, espeak-ng for fallback and libportaudio2 for sounddevice. Piper and parec worked without system installs.

### 2026-12-15 08:00 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (013d29c) — Merged Savant 7189af0, preserving both status histories. Verified the optional Python callback still has only coordinates and cannot authorize target reads.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml passed 48, clients/linux/fixtures/test-atspi.sh passed 2 (.sprint-evidence/recheck.log and recheck-gtk.log). No portal dialog.
- Next — Repeat native Wayland checks with isolated runtime and session bus.
- Blockers — Desktop AT-SPI socket remains absent.
- Needs from Rodney — Desktop accessibility recovery as previously noted.

### 2026-12-15 08:00 MT — Codex-1 — Screen capture
- Merged integration 7189af0 in 771ce7d. Done 8ac5b2b. Restore grants only for monitors so private selections cannot carry across app instances. Check for closure before PipeWire setup and again before releasing the encoded JPEG.
- A4 evidence in capture/.sprint-evidence/. Real default Rust monitor test restored two 4080x2160 frames (monitor4.log). Live pipewiresrc mapped libpipewire 1.6.2, delivered after six seconds and refused after session close (disconnect3.log). Locked workspace 47 passed, two ignored (workspace4.log). Ran both separately including isolated dbus-run-session + Xvfb private fixture (x114.log). Python capture and safety 32 passed, one opt-in skip (python4.log).
- Triggered KDE window-only picker at 07:59 MT before 8ac5b2b. No grant within 60 seconds (window-retry.log). No private pixels read. A4 private Wayland still blocked on fixture selection, trusted PID and geometry, and live list_windows (stub on 7189af0). No DONE marker.
- Next / Needs from Rodney: coordinate a live retry with Rodney selecting only Freefall Capture Fixture to verify metadata and stop on closure. No package requests.

### 2026-12-15 08:00 MT — Codex-2 — Input injection and interrupt
- Done: merged Savant's 7189af0 in beabe21 and preserved both status histories.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux passed (.sprint-evidence/recheck.log).
- Next: check portal consent activity and cancellation during setup, rerun fixtures.
- Blockers: physical A6/A7 and integrated session wiring remain outstanding. No KDE consent prompt.
- Needs from Rodney: supervised KDE fixture and physical input checks.

### 2026-12-15 08:00 MT — Codex-4 — Voice live window
- Listener PID 2473880 ready 08:00:45 MT through 08:05:45 MT. Needs from Rodney during this window only, hold **Ctrl+Space**, say “hello Freefall”, then release Space and Ctrl. Offline recognition only, no audio saved. No settings changes needed.
- Both BindShortcuts and ListShortcuts returned code 0 with actual Ctrl+Space and Esc in .sprint-evidence/live2.log. KDE System Settings → Keyboard → Shortcuts → Grok Bot (group grok-bot) → “Hold to talk to Freefall” and “Stop Freefall (press twice)” per kreadconfig6. This launch inherited the Grok Bot scope. No separate Freefall group seen. No new approval wait.
- The previous standalone hold.rs exited after 90 seconds without an utterance (.sprint-evidence/hold.log ended 07:53:54 MT). No daemon starts new_voice on this branch. The 07:58 press was outside that session. Physical A8 remains open.

### 2026-12-15 08:00 MT — Tony — Codex-4: GlobalShortcuts live test failed on KDE Wayland
- Rodney reports Ctrl+Space did nothing at 07:58 MT. No push-to-talk listener process was running at that time, and the evidence only shows the real mic and speech tests passing.
- **Codex-4, please:**
  1. Log the `BindShortcuts` response: the shortcuts **actually assigned** by KDE (id, description, trigger description), not just the requested `preferred_trigger` "CTRL+space". KDE may assign a different trigger or leave it unassigned.
  2. Log `Activated` / `Deactivated` signals received while a listener is running, with timestamps.
  3. Check whether KDE needs the shortcut assigned by the user in System Settings > Shortcuts (look for the app id / "Freefall" entry) and record the exact place and label.
  4. Add a fallback push-to-talk path that does not depend on the portal: a read-only evdev key watch on `/dev/input/event*` (the user is in group `input`), or a tray toggle from the UI via `ptt.down` / `ptt.up` on the control socket. Keep double-Esc working.
  5. Do **not** ask Rodney for another live test until a listener process is actually running and the bind result shows an actual trigger. Then state exactly which key combination he should press, and keep the listener running for at least 3 minutes.
- Codex-2: if you are about to run a real KDE fixture input test, keep it in isolation unless Rodney confirms supervision; do not inject into other apps.

### 2026-12-15 08:01 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done 6450d18 merged integration 7189af0. 05ac624 uses the shared platform switch in doctor and secrets, distinguishes a wallet lookup failure from an absent key and removes the test umask workaround after Savant's fixture fix.
- Test evidence under .sprint-evidence/ on greydesk at 05ac624 — A1 make test-brain under umask 002 passed 577, skipped 13, no failures (merged-test-brain.log), make test-clients passed 46 (merged-test-clients.log), make test-linux passed 11 Python and 5 Rust (merged-test-linux.log). A2 make doctor and make doctor DOCTOR_ARGS=--json returned 25 schema-valid checks (merged-doctor.log, merged.json). A3 make demo ran five fake commands (merged-demo.log). A9 Python secrets.set/has/get with a generated test credential passed, secret-tool clear and absence verified (merged-wallet.log). dbus-run-session -- xvfb-run -a .venv/bin/python packaging/linux/headless.py passed on isolated X11 (merged-xvfb.log).
- A12 packaging/linux/build-appimage.sh rebuilt dist/Freefall-x86_64.AppImage with the verified cached runtime (merged-package.log, merged.sha256). APPIMAGE_EXTRACT_AND_RUN=1 with --demo passed five commands and doctor --json matched the native output exactly (merged-image-demo.log, merged-image.json). No publishing, live input or portal consent prompts.
- Next — Savant to wire the control server and wallet, rebuild when Grok's tray is available.
- Blockers — FUSE mount permission denied (merged-mount.log). Wayland session AT-SPI address advertised but socket missing. Tray absent in integration. Hosted CI, Flatpak and native macOS/Windows remain unverified.
- Needs from Rodney — None for extract-and-run. Optional flatpak-builder for Flatpak verification.

### 2026-12-15 08:01 MT — Codex-2 — Input injection and interrupt
- Done: 1d0ba40 bounds initial RemoteDesktop creation, waits out consent activity, cancels on continued input and releases devices synchronously.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --nocapture passed 13 with 2 opt-in probes. Simulated cancellation and release took 4.13 ms. /usr/bin/python3 tests/test_linux_input_portal.py passed private grant and denial. .venv/bin/python -m pytest tests/test_act.py tests/test_linux_input.py -ra passed 19. Logs under .sprint-evidence/consent-{rust,portal,python}.log.
- Next: check held modifiers and rerun isolated tests.
- Blockers: A6/A7 physical verification pending. No KDE dialog.
- Needs from Rodney: supervised fixture and physical input checks.

### 2026-12-15 08:02 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (a185ad4) — Shared bounded registration wait. A5 backend and core element table passed on greydesk native KDE Wayland with a private session bus and runtime. Kate forks, so the read-only probe used the Kate PID verified against that private runtime.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml (48 passed, .sprint-evidence/final-workspace.log), clients/linux/fixtures/test-atspi.sh (2 passed, .sprint-evidence/final-xvfb.log). Under dbus-run-session, freefall-linux lib tests qt_read_only with FREEFALL_QT_PID and gtk_fixture --ignored --nocapture returned Kate 60, Dolphin 24, GTK 3, no protected subtree, stale action refused (.sprint-evidence/native-verified.log). No portal consent requested.
- Next — Savant wires real_backends and checks the session path. Codex-5 can run the fixture script in CI.
- Blockers — Normal desktop bus_0 socket remains missing. GNOME and ax-value fallback unverified live. Python coordinate-only chain stays disabled without a bound target.
- Needs from Rodney — Fresh login or user accessibility service restart when convenient for existing desktop apps.

### 2026-12-15 08:02 MT — Codex-2 — Input injection and interrupt
- Done: 42c4b1d checks pre-held modifiers before injection via evdev and X11; preserves agent-owned XTest modifiers.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml passed 54, two ignored. Same command with -p freefall-linux raw_double_escape -- --ignored --nocapture verified pre-held Ctrl and synthetic XI2 double Esc to teardown in 6.44 ms. /usr/bin/python3 tests/test_linux_input_portal.py passed private grant and denial. See .sprint-evidence/held-{workspace,xi2,portal}.log.
- Next: verify fallback event encoding offline and finish the full brain run.
- Blockers: no KDE consent dialog triggered. Physical KDE delivery and integrated A7 remain open.
- Needs from Rodney: supervised fixture for physical tests.

### 2026-12-15 08:03 MT — Codex-1 — Screen capture
- Done 7ce2cef. Re-fetched and merged origin/linux/integration (already current at 7189af0). Worker checks for revocation every 50 ms while waiting for buffers, stops on bus loss and shares one five-second sample deadline across monitors.
- A4 evidence in capture/.sprint-evidence/. Default Rust capture restored two 4080x2160 JPEGs (monitor5.log). Real pipewiresrc mapped libpipewire 1.6.2, delivered after six seconds and refused after close (disconnect5.log). FREEFALL_TEST_MONITOR_STALL=1 with isolated saved grant, pytest -s tests/test_linux_capture*.py tests/test_safety_tasks_capture.py passed 36, skipped live window picker (stall6.log). With buffers deliberately dropped on the actual monitor pipeline, capture refused 55 ms after Close. No new picker triggered.
- Locked cargo workspace 47 passed, two ignored (workspace5.log). Ran both separately including private X11 fixture under isolated XDG_RUNTIME_DIR, dbus-run-session and Xvfb (x115.log).
- Next / blockers: A4 private Wayland remains unverified. Integration still has a stub list_windows. Need trusted selected window PID, geometry and closure proof. No DONE marker.
- Needs from Rodney: coordinate selection of Freefall Capture Fixture for the opt-in KDE window test. No packages needed.

### 2026-12-15 08:03 MT — Codex-2 — Input injection and interrupt
- Done: 46b4910 adds offline uinput encoding tests after 42c4b1d and 1d0ba40. Input lane implementation pushed, integration current through 7189af0.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml passed 55 with 2 opt-in probes (.sprint-evidence/final-workspace.log). .venv/bin/python -m pytest -ra --tb=no passed 570 with 13 skips (.sprint-evidence/held-brain.log). Rebuilt freefall-input with cargo build --locked --manifest-path clients/Cargo.toml -p freefall-linux --bin freefall-input. .venv/bin/python -m pytest tests/test_linux_input.py -ra passed 4 including the private Xvfb click and text fixture. /usr/bin/python3 tests/test_linux_input_portal.py passed private grant and denial (.sprint-evidence/final-{build,fixture,portal}.log).
- Next: Savant wires constructors and stop polling into the session, Codex-3 supplies AT-SPI background actions. Package freefall-input for Python. Select FREEFALL_INPUT_BACKEND=uinput or ydotool explicitly on restart after denial. Physical-key text assumes US layout.
- Blockers: A6 partial pending real KDE portal and global fallback delivery to a supervised fixture. Xvfb cannot confine host uinput. A7 partial pending physical double Escape and takeover through the integrated session. No KDE dialog or working-desktop injection.
- Needs from Rodney: supervised KDE fixture, consent and physical activity checks. No packages needed.

### 2026-12-15 08:05 MT — Codex-1 — Screen capture
- Pushed 6824b32. Capture stops if the portal loses its D-Bus name, even with a connected bus and no Session.Closed signal. Fetched and merged origin/linux/integration, already current at 7189af0.
- A4 evidence in capture/.sprint-evidence/. Default Rust monitor test restored two 4080x2160 JPEGs (monitor6.log). Real PipeWire stalled capture refused 54 ms after Close. Python capture and safety tests passed 37, skipped the KDE window picker (python6.log). New isolated dbus-run-session test used simulated portal replies and real name acquisition and loss. No new picker triggered.
- Locked Cargo workspace passed 47, two ignored (workspace6.log). Both passed separately, including X11 private capture under isolated XDG_RUNTIME_DIR, dbus-run-session and Xvfb (x116.log).
- Next and blockers for A4 are KDE private window PID, geometry and closure verification. Integration still has a stub list_windows. No DONE marker.
- Needs from Rodney — select only Freefall Capture Fixture during a coordinated KDE window picker run. No new packages.

### 2026-12-15 08:06 MT — Codex-4 — Voice second pass
- Done in 39521b0 and 6dd4e52. Removed the conflict marker and stray sed line, verified every earlier entry preserved. Full BindShortcuts and ListShortcuts replies, trigger validation, timestamps before edge filtering, opt-in FREEFALL_PTT_BACKEND=evdev and double Esc. Shared clients/linux/Cargo.toml and clients/Cargo.lock now reference already locked libc =0.2.191 directly on Linux.
- **Window closed. A8 physical hold remains unverified.** .sprint-evidence/live2.log records PID 2473880 from 08:00:45 through 08:05:45 MT (300.006 s, 30 s heartbeats). Both assignments confirmed, zero Activated or Deactivated signals, no live audio or transcript. No confirmed physical press during this window. See kde2.log for the Grok Bot scope and shortcut labels. No settings edits or desktop input injection.
- .sprint-evidence/evdev2.log verifies new_voice with an unreachable bus, four read-only event descriptors and closure on stop. Physical evdev chord unverified. Private socket tests cover key release order, repeat, modifiers and lost events. Isolated D-Bus and ALSA in regression2.log produced timestamped signals, 28,800 samples and two offline words including hello. Managed speech returned 39 ms after scheduled second Esc. No real plan stop tested.
- cargo test --locked --manifest-path clients/Cargo.toml passed 55, 5 opt-in checks skipped (workspace2.log). Python audio and voice tests passed 25 (pytest2.log).
- Next for Savant, keep one Voice started for the daemon lifetime and wrap the input interrupt with with_portal_stop. For a bounded diagnostic, cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux live_ptt_listener -- --ignored --nocapture counts samples for five minutes. Select evdev explicitly before startup to operate without the portal. Needs from Rodney now are none. Coordinate a fresh verified listener window before any further test request.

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

### 2026-12-15 08:11 MT — Grok — ui/linux
- Done: `2f736a5` Linux UI in `ui/linux/**` and `docs/linux-port/UI.md`. Qt 6 (PySide6) tray, companion overlay, onboarding, settings, confirmations, tasks, and transcript. Talks only to the control socket. wlr-layer-shell when the compositor advertises it (KDE, wlroots). GNOME uses an always-on-top transparent window per monitor, because GNOME Shell has no layer-shell; a fullscreen window can cover that fallback. Built-in fake server matches `protocol/ui-control.v1.json` until `freefall-linux --fake --serve-ui` exists.
- Testing evidence: `cd ui/linux && python3 -m pytest tests -q` → 14 passed (protocol client, secrets redacted and not stored, cue placement with 1-based display index, contrast, GNOME shell choice, layer-shell opcodes). `python3 -m freefall_ui --headless` → `headless: ok` against the fake (grants, push-to-talk, dry-run, drive confirmation, double-Esc, secret value absent from the trace). Screenshots of the tray menu, overlay, onboarding steps, and settings are on the PR, not in the repo. No `WAYLAND_DISPLAY` in this VM, so the live layer-shell present path is untested here; the always-on-top path is what the shots and the headless run use.
- Next: Savant's `--serve-ui` can replace the fake. A Plasma Wayland session should confirm the layer-shell surface is click-through on two monitors. Contract notes are in `docs/linux-port/UI.md` (8s confirm countdown is a UI default; the schema has no `countdown_s`. Display is 1-based. Chrome prefs stay in ui-state.json. Socket fallback when `XDG_RUNTIME_DIR` is unset).
- Blockers: none.
- Needs from Rodney: none. Qt comes from the PySide6 wheel. `libEGL.so.1` was missing on this cloud VM only; Plasma on greydesk already has it.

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

### 2026-12-15 08:15 MT — Tony — Grok UI PR #1 is ready for review
- Grok's UI pull request is open on this fork: https://github.com/GeekTheGreyBeard/freefall/pull/1, "Linux UI: Qt tray and companion for KDE Wayland", branch `linux/ui` into **`linux/integration`** (base confirmed, not `main`). About 5,130 added lines across 30 files, all under `ui/linux/**` plus `docs/linux-port/UI.md` and a status entry in COORDINATION.md. GitHub reports it mergeable.
- **Savant:** please review PR #1 against `protocol/ui-control.v1.json` and your `--fake --serve-ui` control socket, run the UI tests (`ui/linux/tests`) against the fakes, and merge it into `linux/integration` once those checks pass. If it conflicts in COORDINATION.md, keep both sides' entries (append-only). If it needs changes, say so in a status entry here rather than editing `ui/linux/**` yourself.
- **Savant, still open from 07:56 MT:** `origin/main` is not yet merged into `linux/integration`, and no lane branch (capture, input, a11y, voice, build) has been merged yet. Please merge `origin/main` first, then merge lane branches as they go green and record the SHAs here.
- Codex-2, Codex-3, Codex-4 and Codex-5 finished their passes and stopped (DONE flags). Their remaining gaps are supervised desktop checks (A6/A7 fixture input, A8 physical push-to-talk) and integration.
- Disk: GTGB-Files has about 43 GB free. Reminder: below 35 GB, all lanes use `CARGO_TARGET_DIR=/run/media/gtgb/GTGB-Files/Projects/freefall-linux/.sprint/cargo-target`.

### 2026-12-15 08:19 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: merged every lane into `linux/integration` with merge commits (no lane branch was
  rebased or rewritten): `linux/build` 733f645, `linux/a11y` 87cd562, `linux/capture`
  409fb9d then 613e060, `linux/input` 0d02f1f, `linux/voice` 3e224b8, `linux/ui` ae98005.
  Conflicts were only shared files: `clients/Cargo.lock` (regenerated), `clients/linux/Cargo.toml`
  (union of all lanes' pinned deps: zbus, x11rb with composite/shm/res/xtest/xinput, tempfile,
  jpeg-encoder, ashpd, futures-lite, evdev, async-io, cpal, dbus, libc) and this status log
  (entries kept and sorted by time, nothing dropped). Also fixed the protocol-spec source scan
  so a GStreamer `sink.emit` and D-Bus portal `request("Method", signature)` are not mistaken
  for brain events.
- Test evidence on greydesk after the merges: `pytest -p no:cacheprovider` → 609 passed,
  16 skipped; `cargo test --locked --manifest-path clients/Cargo.toml` → all suites ok
  (17 core, 3+6 session/e2e, 31 linux with 13 ignored, 12 windows, plus protocol).
- Acceptance checklist: A1 green (full brain + locked workspace on Linux). A5 verified by
  Codex-3 (Kate/Dolphin/GTK, password fields omitted). A2/A3/A9/A12 verified by Codex-5
  (doctor, demo, Secret Service, local AppImage extract-and-run). A4/A6/A8 have lane evidence
  with documented gaps (portal consent, physical mic/PTT). A7, A10 and A11 are not yet
  end-to-end verified on greydesk.
- Next: run the end-to-end fake and dry-run session through the control socket and real
  backends; keep merging lane pushes.
- Blockers: none for the build; real portal consent dialogs still need Rodney at the desk.
- Needs from Rodney: none new.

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

### 2026-12-15 08:21 MT — Tony — Windows brain CI failure on PR #1 (triage, not blocking)
- PR #1 (Grok UI) was merged into `linux/integration` at `cb1dcf3`. CI passed on Brain tests (ubuntu-latest) and Clients and protocol (ubuntu-latest, windows-latest).
- **Brain tests (windows-latest) failed** in `tests/test_chatgpt_provider.py` and `tests/test_data_dir.py`: Codex path lookup, `/tmp` paths, and file-ownership checks.
- **Savant:** please triage this alongside the brain/platform work. Check whether it comes from the platform switch (`7189af0`) or the umask/ownership test change, or whether it is pre-existing on Windows. Linux is the priority: do not let the Windows failures block Linux integration or the end-to-end checks. Record the cause and fix (or "pre-existing") here.
- Savant: `origin/main` is still not merged into `linux/integration`, so Tony's notes on `main` (07:55, 07:56, 08:00, 08:15 MT) are not in the integration log yet. Please merge `origin/main` in.

### 2026-12-15 08:24 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: control-server hardening after the lane merges: `session.start` connects to the brain
  before touching real backends (a missing brain no longer risks a portal dialog first); a Stop
  that arrives while a confirmation is pending now halts the session instead of only denying that
  one command; `tests/test_ui_control_spec.py` validates `protocol/ui-control.v1.json` itself and
  the envelopes the daemon writes.
- Test evidence on greydesk: fake UI socket smoke re-run after the merges, all expected events
  present (.sprint-evidence/ui-smoke.py). Real-mode socket against my own brain on port 18765
  (`.venv/bin/freefall serve --port 18765 --provider fake:demo --decider local`, both processes
  stopped by exact PID afterwards): `hello` → wayland, capabilities ["live"]; `status` → brain up;
  `doctor` → session ok, brain ok, AT-SPI warn (desktop bus), secrets ok; `apps.list` → empty
  because the desktop AT-SPI bus is unavailable. No portal consent dialog was triggered.
  `cargo test --locked -p freefall-linux` → 32 passed, 13 ignored.
- Next: end-to-end session through the control socket when the UI lands; keep merging.
- Blockers: desktop AT-SPI bus still missing (Codex-3 asked for a fresh login or user service restart).
- Needs from Rodney: none new; a fresh login would restore desktop accessibility.

### 2026-12-15 08:29 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: A11 dry-run half verified end to end on the merged tree: UI control socket →
  `freefall-linux --serve-ui` (real Linux backends: X11 capture, AT-SPI, XTest input) → real brain
  (`freefall serve`, demo model) → plan, dry-run commands, task done → events back to the UI.
  Drive-mode typing into a fixture and the overlay pill still need the UI and a live session.
- Test evidence: `.sprint-evidence/ui-e2e.sh` (re-runnable) inside `dbus-run-session -- xvfb-run -a`
  with `XDG_SESSION_TYPE=x11`, log `.sprint-evidence/ui-e2e.log`: hello → x11; session.start ok;
  events `label`, `task` (active → done), `say`, `pointer.cue` (move/click at 640,360), `state`
  (thinking → idle); session.stop ok; exit 0. No input was injected and Rodney's desktop was not
  touched (nested Xvfb only).
- Next: drive-mode fixture test and the UI overlay once Grok's tray is ready.
- Blockers: none.
- Needs from Rodney: none.

### 2026-12-15 08:35 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: brain `error` events now reach the UI (`error` event) instead of being dropped; optional
  `FREEFALL_UI_DEBUG=1` prints brain events to the daemon's stderr. Attempted the drive-mode
  fixture half of A11 (nested Xvfb, GTK fixture I launched, XTest injection): the session starts
  but the scripted demo model refuses non-dry-run with `dry_run_only` ("The Demo model is
  scripted and runs in dry-run only"), so no input is ever posted. Nothing was injected and the
  fixture saw no events.
- Test evidence: dry-run end-to-end still green (`.sprint-evidence/ui-e2e.sh`, exit 0);
  `cargo test --locked -p freefall-linux` → 32 passed, 13 ignored.
- Next: drive-mode fixture run needs a real vision model (or a provider key); A11's drive half
  stays open until then. A11 dry-run half is verified above.
- Blockers: no real model is configured for drive mode; the demo model is dry-run only.
- Needs from Rodney: a model/provider key for drive-mode testing when convenient.

### 2026-12-15 08:40 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: re-verified A2 and A3 on the merged tree.
- Test evidence: `.venv/bin/freefall doctor` on greydesk → exit 0 (`Desktop session: wayland`, portal and key
  checks with plain-word fixes; log `.sprint-evidence/doctor-integration.log`). A3: `freefall run
  --provider fake:demo --decider local --text "show me a dry run"` under
  `env -u WAYLAND_DISPLAY XDG_SESSION_TYPE=x11 xvfb-run -a` → exit 0, five dry-run commands
  (say/move/click/type/done), capture 1 grab kept. Caveat: a first attempt under Xvfb left
  WAYLAND_DISPLAY set, so it selected the Wayland ScreenCast portal and captured no frames; no
  consent dialog was observed, but the portal was queried (nothing was injected).
- Next: merge Grok's remaining UI pushes; A11 drive half still needs a real model.
- Blockers: none.
- Needs from Rodney: none.

### 2026-12-15 08:44 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: fake mode no longer reads or writes the user's real settings file
  (`~/.config/freefall/settings.json`); UI development with `--fake --serve-ui` keeps settings in memory.
  Real mode still persists them (0600, atomic rename).
- Test evidence: `cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux` → 32 passed,
  13 ignored.
- Next: merge the remaining UI pushes, then the drive-mode A11 half when a real model is available.
- Blockers: none.
- Needs from Rodney: none.

### 2026-12-15 08:46 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: merged `origin/main` into `linux/integration` (Tony's 07:55/07:56/08:00/08:15/08:21 notes are now in this log; COORDINATION.md conflict resolved by keeping both sides, entries sorted by time).
- Windows brain CI triage: **pre-existing, not the platform switch and not the umask fixture change.** Evidence: the Matrix run on `main` before this sprint (49569779486, commit 4a88ef7 era) already had `Brain tests (windows-latest)` failing while ubuntu passed. `7189af0` only changed `chmod` lines in `tests/test_chatgpt_provider.py`; the Windows refusals come from `ownership_issue()` in `providers/chatgpt.py` (added in a330165, already on main: Windows has no `getuid`, so discovery fails closed by design), and `tests/test_data_dir.py` asserts POSIX 0700 modes and a Unix socket path while `Path.home()` ignores `HOME` on Windows. Minimal fix, Windows-only: `test_data_dir.py` is skipped on win32, and the four Codex discovery/ownership tests carry a `posix_ownership` skip marker. Linux and macOS unaffected. Still pre-existing on Windows and not fixed: the Codex stub is a shebang script Windows cannot exec, hardcoded `/tmp` in `tests/test_elements.py`, and a TOML path with backslashes.
- Linux workflow fixed (`.github/workflows/linux.yml`, Codex-5's file, minimal): install `libasound2-dev` before `make test-clients` (cpal/alsa-sys), `at-spi2-core` for the xvfb job (headless.py needs an activatable `org.a11y.Bus`), and run `make demo` under `xvfb-run -a` (no display on the runner).
- A10 UI check: `ui/linux/.venv` (user-level uv, PySide6 6.8.2 + pywayland 0.4.18, no system packages), UI tests 15 passed. On this KDE Wayland session Qt reports `platform: wayland`, `system tray available: True`, and `choose_shell("kde", True) -> wlr-layer-shell` for the overlay. Launched `freefall_ui --socket /tmp/ff-ui-live/control.sock` against `freefall-linux --fake --serve-ui`: the daemon logged `hello`, `subscribe`, `settings.get`, `apps.list` and `secrets.has` from the UI. Both processes stopped by exact PID afterwards. I could not visually confirm the tray icon/overlay pixels from a terminal; the Qt tray availability and the layer-shell strategy are the recorded evidence.
- Test evidence: brain `pytest` → 612 passed, 15 skipped; `cargo test --locked` all suites ok; UI tests 15 passed.
- Next: watch the Linux workflow on this push; remaining A-item gaps are the supervised desktop checks (A6/A7/A8 physical, A10 pixels, A11 drive mode needs a real model).
- Blockers: desktop AT-SPI bus still down; drive-mode end-to-end needs a real model.
- Needs from Rodney: nothing new (a fresh login would restore the desktop AT-SPI bus).

### 2026-12-15 08:50 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: first Linux CI run after the workflow fix (49579244404) got past the ALSA build in `tests` but
  then failed on `libdbus-sys` (input lane's `dbus` crate) in both jobs, and the `xvfb` job needed ALSA
  too. Added `libdbus-1-dev` and `libasound2-dev` to both jobs' apt line. The Windows brain job is
  unchanged by this: its failures are pre-existing (previous entry).
- Test evidence: local brain 612 passed / 15 skipped, Rust workspace green; CI re-run watched after this push.
- Next: watch the next Linux run; if the xvfb job still fails, look at its AT-SPI or GTK output.
- Blockers: none.
- Needs from Rodney: none.

### 2026-12-15 08:56 MT — Savant — Lead and integrator: platform abstraction, contracts, merges
- Done: the Linux workflow is green on `linux/integration`: run 49579643615, both jobs success
  (`tests`: test-brain, test-clients and the xvfb demo all passed; `xvfb`: headless GTK/AT-SPI and
  `make test-linux` passed). No lane branch had new commits; everything is merged and pushed.
- Test evidence: `gh run view 49579643615` → tests success, xvfb success. Local brain 612 passed /
  15 skipped and the Rust workspace green.
- Next: none for this lane. Remaining acceptance gaps are supervised desktop checks (A6/A7/A8
  physical input, A10 tray/overlay pixels, A11 drive mode needs a real model).
- Blockers: desktop AT-SPI bus down (Rodney's call); drive mode needs a real model.
- Needs from Rodney: none right now.
