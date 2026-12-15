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

### 2026-12-15 07:51 MT — Codex-2 — Input injection and interrupt
- Done: 8912812 after a7a8df0. RemoteDesktop with same-session ScreenCast streams, XTest, explicit FREEFALL_INPUT_BACKEND=uinput or ydotool, evdev/XInput2 monitoring, and freefall-input helper. Shared clients/linux/Cargo.toml and clients/Cargo.lock updated. Package the helper next to freefall-linux for standalone Python.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --nocapture passed 10 tests (.sprint-evidence/rust.log). Simulated double Esc and activity interrupted a running wait and released Ctrl in 4.1 ms each. Short read-only freefall-input --monitor startup on greydesk returned ready. No portal dialog or desktop injection.
- Next: Python adapters and isolated Xvfb fixture verification.
- Blockers: physical acceptance outstanding. Background element presses go through Codex-3's AT-SPI seam.
- Needs from Rodney: none yet.

### 2026-12-15 07:53 MT — Codex-2 — Input injection and interrupt
- Done: 85b9dff selects the Linux backend and monitor (minimal shared act/backend.py + act/interrupt.py changes). Native helper exits on parent pipe closure.
- Test evidence: cargo build --locked --manifest-path clients/Cargo.toml -p freefall-linux --bin freefall-input and .venv/bin/python -m pytest tests/test_act.py tests/test_linux_input.py -ra passed 18 (.sprint-evidence/python.log). Fresh Xvfb Tk entry received one left click and Hello! through the Python/Rust bridge with zero XI2 self-interrupts. Full pytest had 19 failures confined to test_chatgpt_provider.py (.sprint-evidence/brain.log).
- Next: exercise portal transport and takeover in isolation. No consent dialogs triggered.
- Blockers: live KDE fixture and physical A7 pending, global uinput cannot be confined by setting DISPLAY.
- Needs from Rodney: supervised KDE fixture and portal consent for live A6.

### 2026-12-15 07:55 MT — Codex-2 — Input injection and interrupt
- Done: 2270d6b adds isolated portal wire tests and uinput capability probe.
- Test evidence: /usr/bin/python3 tests/test_linux_input_portal.py passed grant and denial on a private bus (.sprint-evidence/portal.log). cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux uinput_capabilities_only -- --ignored --nocapture verified KScreen [0,0,4080,2160] and udev ID_INPUT_KEYBOARD + ID_INPUT_MOUSE without emitting events (.sprint-evidence/uinput.log).
- Next: tighten cancellation and cleanup during slow transports.
- Blockers: private D-Bus fixture does not test KDE delivery. No real portal dialog triggered.
- Needs from Rodney: live A6 and A7 verification with a supervised fixture.

### 2026-12-15 07:57 MT — Codex-2 — Input injection and interrupt
- Done: aa4b774 drains takeover events before every injection, bounds portal calls and ydotool, latches failed consent, keeps dry runs usable without a helper. Shared clients/linux/Cargo.toml and clients/Cargo.lock now pin the existing async-io dependency directly.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --nocapture passed 12, one opt-in probe (.sprint-evidence/rust.log). .venv/bin/python -m pytest tests/test_act.py tests/test_linux_input.py -ra passed 19 (.sprint-evidence/python.log). Real evdev activity during /usr/bin/python3 tests/test_linux_input_portal.py paused six fixture events (.sprint-evidence/takeover.log), quiet rerun passed grant/deny (.sprint-evidence/portal.log).
- Next: test raw double Escape in Xvfb with a simulated human source, then final locked workspace check.
- Blockers: production KDE portal delivery and physical double Escape remain unverified. No KDE dialog.
- Needs from Rodney: supervised fixture for physical verification.

### 2026-12-15 07:58 MT — Codex-2 — Input injection and interrupt
- Done: 3d22c64 adds the XI2 running-plan test and keeps freefall-linux as default-run in shared clients/linux/Cargo.toml. Lane commits 8912812, 85b9dff, 2270d6b, aa4b774, 3d22c64 pushed. Last integration a7a8df0. Savant must wire new_input and poll new_interrupt in the session loop. Include freefall-input on PATH for Python.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml passed 53, two opt-in probes run separately (.sprint-evidence/workspace.log). cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux raw_double_escape -- --ignored --nocapture stopped a running wait and dropped its device in 0.59 ms on a new Xvfb with test-only synthetic human source (.sprint-evidence/xi2.log). cargo run --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --help selected the correct client (.sprint-evidence/default-run.log). Python act and input tests 19 passed. No real KDE dialogs or injection on Rodney's desktop.
- Next: integration and supervised KDE acceptance. Fallback selection is explicit via FREEFALL_INPUT_BACKEND=uinput or ydotool on restart, never automatic after refusal. Physical-key text fallbacks assume US layout. Portal uses keysyms.
- Blockers: A6 partial. Real KDE portal and fallback delivery require isolated focus. AT-SPI button is Codex-3's seam. A7 partial. Physical double Escape latency through the integrated session is outstanding. Full brain suite had 19 ChatGPT provider failures outside this lane.
- Needs from Rodney: a supervised KDE fixture window, portal consent and physical interrupt checks. No new system packages.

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

### 2026-12-15 08:00 MT — Codex-2 — Input injection and interrupt
- Done: merged Savant's 7189af0 in beabe21 and preserved both status histories.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux passed (.sprint-evidence/recheck.log).
- Next: check portal consent activity and cancellation during setup, rerun fixtures.
- Blockers: physical A6/A7 and integrated session wiring remain outstanding. No KDE consent prompt.
- Needs from Rodney: supervised KDE fixture and physical input checks.

### 2026-12-15 08:01 MT — Codex-2 — Input injection and interrupt
- Done: 1d0ba40 bounds initial RemoteDesktop creation, waits out consent activity, cancels on continued input and releases devices synchronously.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux -- --nocapture passed 13 with 2 opt-in probes. Simulated cancellation and release took 4.13 ms. /usr/bin/python3 tests/test_linux_input_portal.py passed private grant and denial. .venv/bin/python -m pytest tests/test_act.py tests/test_linux_input.py -ra passed 19. Logs under .sprint-evidence/consent-{rust,portal,python}.log.
- Next: check held modifiers and rerun isolated tests.
- Blockers: A6/A7 physical verification pending. No KDE dialog.
- Needs from Rodney: supervised fixture and physical input checks.

### 2026-12-15 08:02 MT — Codex-2 — Input injection and interrupt
- Done: 42c4b1d checks pre-held modifiers before injection via evdev and X11; preserves agent-owned XTest modifiers.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml passed 54, two ignored. Same command with -p freefall-linux raw_double_escape -- --ignored --nocapture verified pre-held Ctrl and synthetic XI2 double Esc to teardown in 6.44 ms. /usr/bin/python3 tests/test_linux_input_portal.py passed private grant and denial. See .sprint-evidence/held-{workspace,xi2,portal}.log.
- Next: verify fallback event encoding offline and finish the full brain run.
- Blockers: no KDE consent dialog triggered. Physical KDE delivery and integrated A7 remain open.
- Needs from Rodney: supervised fixture for physical tests.

### 2026-12-15 08:03 MT — Codex-2 — Input injection and interrupt
- Done: 46b4910 adds offline uinput encoding tests after 42c4b1d and 1d0ba40. Input lane implementation pushed, integration current through 7189af0.
- Test evidence: cargo test --locked --manifest-path clients/Cargo.toml passed 55 with 2 opt-in probes (.sprint-evidence/final-workspace.log). .venv/bin/python -m pytest -ra --tb=no passed 570 with 13 skips (.sprint-evidence/held-brain.log). Rebuilt freefall-input with cargo build --locked --manifest-path clients/Cargo.toml -p freefall-linux --bin freefall-input. .venv/bin/python -m pytest tests/test_linux_input.py -ra passed 4 including the private Xvfb click and text fixture. /usr/bin/python3 tests/test_linux_input_portal.py passed private grant and denial (.sprint-evidence/final-{build,fixture,portal}.log).
- Next: Savant wires constructors and stop polling into the session, Codex-3 supplies AT-SPI background actions. Package freefall-input for Python. Select FREEFALL_INPUT_BACKEND=uinput or ydotool explicitly on restart after denial. Physical-key text assumes US layout.
- Blockers: A6 partial pending real KDE portal and global fallback delivery to a supervised fixture. Xvfb cannot confine host uinput. A7 partial pending physical double Escape and takeover through the integrated session. No KDE dialog or working-desktop injection.
- Needs from Rodney: supervised KDE fixture, consent and physical activity checks. No packages needed.
