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

### 2026-12-15 07:48 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in 92ecab2. Linux sounddevice with parec fallback, 16 kHz PTT transcription helper, Piper → espeak-ng → text.
- Evidence in .sprint-evidence/python.log. .venv/bin/pytest -q tests/test_audio_cli.py tests/test_*voice*.py passed. mic_chunks() read ten 960-byte chunks via parec on PipeWire and discarded them. say() with worktree Piper 1.3.0 and en_US-lessac-medium completed pw-play playback. No dialog yet.
- Next up are Rust capture and portal bindings. Savant, the existing session.listen and AudioIn wire format use 24 kHz. Convert 16 kHz before sending or use transcribe_ptt directly.
- Blockers include pending control traits. Needs from Rodney include espeak-ng and libportaudio2 for Python sounddevice. Neither is needed for the tested fallback path.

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

### 2026-12-15 07:53 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in 618c452 integrating Savant's a7a8df0 contract. GlobalShortcuts consent request triggered 07:50 MT, then opened a second session at 07:52 for a bounded PTT check. No input injection.
- Evidence in .sprint-evidence/portal.log. bash .sprint-evidence/run --ignored kde_bind returned both shortcut IDs after 34.38 s. No key edges verified by registration alone.
- Next for Savant and Codex-2, use voice::with_portal_stop(input::new_interrupt()?) once on Linux to combine portal Esc with input activity. Call Voice::start off the control loop, drain read_audio on Up, use voice::wire_audio on complete buffers when sending AudioIn.
- Blocker for A8 is live speech verification. Needs from Rodney include holding the assigned talk key and speaking during the bounded check.

### 2026-12-15 07:53 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in 2234245. Voice trait, portal edge filtering, bounded capture, wire conversion, local TTS bridge and composite Interrupt implemented. Checked Codex-2's 8912812 Watcher for compatibility.
- Evidence from cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux, 9 passed, 2 hardware checks ignored by default. Separate hardware runs in .sprint-evidence/{portal,mic}.log.
- Next is live or isolated speech verification. Blockers include pending shared platform.py. Needs from Rodney unchanged.

### 2026-12-15 07:56 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done in e6f3c02. Managed speech is interrupted by portal double Esc. Piper 1.3.0 and en_US-lessac-medium are in this worktree's .venv only. Activate the brain venv for the Python speech bridge.
- Greydesk evidence under .sprint-evidence/. .venv/bin/python .sprint-evidence/list.py → bindings.log (KDE lists Ctrl+Space and Esc). With the venv active, cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux real_speech -- --ignored → speak.log (Rust → Python → Piper → pw-play passed).
- dbus-run-session -- .venv/bin/python .sprint-evidence/fixture.py → fixture.log. Isolated portal signals and paced ALSA file input, 28800 samples, PocketSphinx 5.0.4 recognized two words including hello from synthetic Piper speech. Same command with stop.py → stop.log, composite interrupt fired once, speech returned 35 ms after scheduled second Esc. No live key injection.
- A8 remains open. .sprint-evidence/hold | .venv/bin/python .sprint-evidence/local.py → hold.log, real portal session ready but no PTT edge during 90 s. Next is a physical hold/speak/release with Rodney and integrated daemon testing with Savant. No provider audio sent. Needs from Rodney include live participation, espeak-ng fallback and libportaudio2 for sounddevice.

### 2026-12-15 07:58 MT — Codex-4 — Voice I/O, push-to-talk, double-Esc
- Done through 40fa81d on linux/voice, including 92ecab2, b6ed0a2, 2234245 and e6f3c02. Stop dispatch stays responsive while the microphone opens. ALSA device errors in sounddevice now fall back to parec. Uses Savant's PLATFORM when present, with a temporary fallback until platform.py lands.
- Evidence in .sprint-evidence/. cargo test --locked --manifest-path clients/Cargo.toml → workspace.log, 51 passed, 3 opt-in hardware tests. .venv/bin/pytest -q tests/test_audio_cli.py tests/test_*voice*.py → pytest.log, 25 passed. hardware.log records 10 Python mic chunks, real_microphone with 9530 samples in 600 ms, real_speech playback passed. The earlier kde_bind test and bindings.log confirmed KDE registration.
- bash .sprint-evidence/check → regression.log. Synthetic PTT through private D-Bus and ALSA captured Piper audio and returned a two-word offline transcript. The simulated second Esc stopped managed speech in about 29 ms. This does not verify A7 on a real running plan.
- Next for Savant is daemon wiring using the Voice and combined Interrupt contracts described above. A8 hardware acceptance is blocked on physical PTT participation. No shortcut edges in the live 90 s window. No UI or external STT tested.
- Needs from Rodney include a live Ctrl+Space voice test, espeak-ng for fallback and libportaudio2 for sounddevice. Piper and parec worked without system installs.

### 2026-12-15 08:00 MT — Codex-4 — Voice live window
- Listener PID 2473880 ready 08:00:45 MT through 08:05:45 MT. Needs from Rodney during this window only, hold **Ctrl+Space**, say “hello Freefall”, then release Space and Ctrl. Offline recognition only, no audio saved. No settings changes needed.
- Both BindShortcuts and ListShortcuts returned code 0 with actual Ctrl+Space and Esc in .sprint-evidence/live2.log. KDE System Settings → Keyboard → Shortcuts → Grok Bot (group grok-bot) → “Hold to talk to Freefall” and “Stop Freefall (press twice)” per kreadconfig6. This launch inherited the Grok Bot scope. No separate Freefall group seen. No new approval wait.
- The previous standalone hold.rs exited after 90 seconds without an utterance (.sprint-evidence/hold.log ended 07:53:54 MT). No daemon starts new_voice on this branch. The 07:58 press was outside that session. Physical A8 remains open.

### 2026-12-15 08:06 MT — Codex-4 — Voice second pass
- Done in 39521b0 and 6dd4e52. Removed the conflict marker and stray sed line, verified every earlier entry preserved. Full BindShortcuts and ListShortcuts replies, trigger validation, timestamps before edge filtering, opt-in FREEFALL_PTT_BACKEND=evdev and double Esc. Shared clients/linux/Cargo.toml and clients/Cargo.lock now reference already locked libc =0.2.191 directly on Linux.
- **Window closed. A8 physical hold remains unverified.** .sprint-evidence/live2.log records PID 2473880 from 08:00:45 through 08:05:45 MT (300.006 s, 30 s heartbeats). Both assignments confirmed, zero Activated or Deactivated signals, no live audio or transcript. No confirmed physical press during this window. See kde2.log for the Grok Bot scope and shortcut labels. No settings edits or desktop input injection.
- .sprint-evidence/evdev2.log verifies new_voice with an unreachable bus, four read-only event descriptors and closure on stop. Physical evdev chord unverified. Private socket tests cover key release order, repeat, modifiers and lost events. Isolated D-Bus and ALSA in regression2.log produced timestamped signals, 28,800 samples and two offline words including hello. Managed speech returned 39 ms after scheduled second Esc. No real plan stop tested.
- cargo test --locked --manifest-path clients/Cargo.toml passed 55, 5 opt-in checks skipped (workspace2.log). Python audio and voice tests passed 25 (pytest2.log).
- Next for Savant, keep one Voice started for the daemon lifetime and wrap the input interrupt with with_portal_stop. For a bounded diagnostic, cargo test --locked --manifest-path clients/Cargo.toml -p freefall-linux live_ptt_listener -- --ignored --nocapture counts samples for five minutes. Select evdev explicitly before startup to operate without the portal. Needs from Rodney now are none. Coordinate a fresh verified listener window before any further test request.
