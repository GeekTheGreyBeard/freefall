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

### 2026-12-15 07:49 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done ff163de — A1 and A9. Wallet API ready for Savant to wire into the UI and brain.
- Test evidence — make test-brain 561 passed, 13 skipped (.sprint-evidence/brain-fixed.log). Initial 19 failures all in tests/test_chatgpt_provider.py (group-writable fixtures under umask 0002, names in .sprint-evidence/test-brain.log). Test-only umask 077 fixed them. make test-clients 44 passed (test-clients.log). KWallet ksecretd via freefall.secrets.set/has/get matched a generated temporary provider credential, then secret-tool clear removed it (wallet.log). pytest tests/test_secrets.py tests/test_firstrun.py 23 passed (secrets.log). No portal dialogs.
- Next — Doctor and packaging.
- Blockers — None.
- Needs from Rodney — None.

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

### 2026-12-15 07:52 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done 524aae2 — A12 local dist/Freefall-x86_64.AppImage with Python, Rust client and offline demo. Desktop and autostart files plus Flatpak manifest.
- Test evidence — packaging/linux/build-appimage.sh passed (.sprint-evidence/package-final.log, image.sha256). APPIMAGE_EXTRACT_AND_RUN=1 dist/Freefall-x86_64.AppImage --demo ran five fake commands (image-demo.log). Same image doctor --json validated against DoctorResult (packed.json). desktop-file-validate passed and Flatpak JSON parsed. No portal dialogs or release.
- Next — Final test pass and check integration.
- Blockers — Normal FUSE mount denied (launch.log), extraction works. Tray not present yet. No flatpak-builder for sandbox testing.
- Needs from Rodney — Optional flatpak-builder for local Flatpak verification.

### 2026-12-15 07:53 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (fa23813) — KWin one-shot window script, EWMH clients/PID/active ordering and AT-SPI fallback including GNOME. Pinned tempfile 3.27.0 in shared clients/linux/Cargo.toml + clients/Cargo.lock.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux (7 passed, 4 opt-in). --lib kde_snapshot -- --ignored --nocapture reported 12 windows, 8 visible, script unloaded. clients/linux/fixtures/test-atspi.sh passed GTK including protected descendants and X11 private hierarchy. Logs .sprint-evidence/{linux,kwin,gtk}.log. No portal dialog triggered.
- Next — Final Wayland regression and privacy review.
- Blockers — Desktop accessibility socket still missing, using isolated test sessions.
- Needs from Rodney — See prior entry.

### 2026-12-15 07:54 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done f51ac7d — Final lane handoff against integration a7a8df0. Piper detection aligned with voice lane, espeak-ng now detected. A1/A2/A3/A9 passed, A12 launched using extract-and-run.
- Test evidence — Under .sprint-evidence/ — make test-brain 569 passed 13 skipped (retest.log), make test-clients 46 passed (final-test-clients.log), make test-linux 8 Python and 5 Rust passed (final-test-linux.log), make demo passed (final-demo.log), make doctor (final-doctor.log). Rebuilt local AppImage (repack.log, repack.sha256), APPIMAGE_EXTRACT_AND_RUN=1 with --demo passed (repack-demo.log) and doctor --json validated 25 checks (repack.json). No portal prompts, live input or release.
- Next — Savant to wire secrets and shared platform switch when available. Rebuild with Grok’s tray after UI merge.
- Blockers — Desktop AT-SPI socket unavailable on final probe. FUSE mount denied. Tray absent from integration. Hosted CI, Flatpak build and native macOS/Windows unverified.
- Needs from Rodney — None for tested path. Optional flatpak-builder for sandbox testing.

### 2026-12-15 07:55 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (68de35d) — A5 backend + core element_table verified on greydesk KDE Wayland in isolated D-Bus/runtime sessions. Includes 3a763b1 and fa23813, dynamic password transition rejects cached action. Stand-alone Python coordinate callback has no target binding, so left disabled for Linux AX reads.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml passed 48 default tests (.sprint-evidence/workspace.log). clients/linux/fixtures/test-atspi.sh passed 2 including X pointer stability (.sprint-evidence/gtk.log). In dbus-run-session with private XDG_RUNTIME_DIR and native Wayland, ran Linux lib test binary with FREEFALL_QT_PID and qt_read_only --ignored --nocapture for fresh Kate (38) and Dolphin (28), gtk_fixture --ignored --nocapture (3, protected field and descendants omitted). Logs .sprint-evidence/{kate-2,qt-final,gtkway-final}.log. No portal dialog triggered.
- Next — Savant integrates, Codex-5 calls fixture CI script. Recheck existing apps after desktop bus recovery.
- Blockers — Original desktop bus_0 still missing after initial Xvfb test. No service restart attempted. GNOME fallback and ax-value branch not live-tested. WebSocket end-to-end is integration scope.
- Needs from Rodney — Restore desktop AT-SPI when convenient via fresh login or user service restart.

### 2026-12-15 08:00 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (013d29c) — Merged Savant 7189af0, preserving both status histories. Verified the optional Python callback still has only coordinates and cannot authorize target reads.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml passed 48, clients/linux/fixtures/test-atspi.sh passed 2 (.sprint-evidence/recheck.log and recheck-gtk.log). No portal dialog.
- Next — Repeat native Wayland checks with isolated runtime and session bus.
- Blockers — Desktop AT-SPI socket remains absent.
- Needs from Rodney — Desktop accessibility recovery as previously noted.

### 2026-12-15 08:01 MT — Codex-5 — Build, doctor, CI, secrets, packaging
- Done 6450d18 merged integration 7189af0. 05ac624 uses the shared platform switch in doctor and secrets, distinguishes a wallet lookup failure from an absent key and removes the test umask workaround after Savant's fixture fix.
- Test evidence under .sprint-evidence/ on greydesk at 05ac624 — A1 make test-brain under umask 002 passed 577, skipped 13, no failures (merged-test-brain.log), make test-clients passed 46 (merged-test-clients.log), make test-linux passed 11 Python and 5 Rust (merged-test-linux.log). A2 make doctor and make doctor DOCTOR_ARGS=--json returned 25 schema-valid checks (merged-doctor.log, merged.json). A3 make demo ran five fake commands (merged-demo.log). A9 Python secrets.set/has/get with a generated test credential passed, secret-tool clear and absence verified (merged-wallet.log). dbus-run-session -- xvfb-run -a .venv/bin/python packaging/linux/headless.py passed on isolated X11 (merged-xvfb.log).
- A12 packaging/linux/build-appimage.sh rebuilt dist/Freefall-x86_64.AppImage with the verified cached runtime (merged-package.log, merged.sha256). APPIMAGE_EXTRACT_AND_RUN=1 with --demo passed five commands and doctor --json matched the native output exactly (merged-image-demo.log, merged-image.json). No publishing, live input or portal consent prompts.
- Next — Savant to wire the control server and wallet, rebuild when Grok's tray is available.
- Blockers — FUSE mount permission denied (merged-mount.log). Wayland session AT-SPI address advertised but socket missing. Tray absent in integration. Hosted CI, Flatpak and native macOS/Windows remain unverified.
- Needs from Rodney — None for extract-and-run. Optional flatpak-builder for Flatpak verification.

### 2026-12-15 08:02 MT — Codex-3 — Accessibility (AT-SPI) and window/app detection
- Done (a185ad4) — Shared bounded registration wait. A5 backend and core element table passed on greydesk native KDE Wayland with a private session bus and runtime. Kate forks, so the read-only probe used the Kate PID verified against that private runtime.
- Test evidence — cargo test --locked --manifest-path clients/Cargo.toml (48 passed, .sprint-evidence/final-workspace.log), clients/linux/fixtures/test-atspi.sh (2 passed, .sprint-evidence/final-xvfb.log). Under dbus-run-session, freefall-linux lib tests qt_read_only with FREEFALL_QT_PID and gtk_fixture --ignored --nocapture returned Kate 60, Dolphin 24, GTK 3, no protected subtree, stale action refused (.sprint-evidence/native-verified.log). No portal consent requested.
- Next — Savant wires real_backends and checks the session path. Codex-5 can run the fixture script in CI.
- Blockers — Normal desktop bus_0 socket remains missing. GNOME and ax-value fallback unverified live. Python coordinate-only chain stays disabled without a bound target.
- Needs from Rodney — Fresh login or user accessibility service restart when convenient for existing desktop apps.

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
