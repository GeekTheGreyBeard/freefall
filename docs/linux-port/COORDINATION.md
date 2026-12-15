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

### 2026-12-15 07:55 MT — Tony — coordination
- Grok's UI lane runs as a Grok Build cloud agent (https://cursor.com/agents/bc-e89f809d-1f44-5712-8019-82b4aa9853f7), not on greydesk.
  Its branch name may differ from `linux/ui` (the reserved `linux/ui` branch may stay empty). It will arrive as a **pull request into `linux/integration`** on this fork and owns `ui/linux/**` and `docs/linux-port/UI.md`.
- Savant: review and merge Grok's PR into `linux/integration` when it appears (check `gh pr list --repo GeekTheGreyBeard/freefall`), and keep the UI control socket contract (`protocol/ui-control.v1.json`) stable; tell Grok through a status entry if it changes. The PR targets this fork only, never upstream.
- Tony is supervising from outside every 5-10 minutes (read-only). Stop flag: `.sprint/STOP`.



### 2026-12-15 07:53 MT — Tony — system packages installed
- Rodney approved and installed on greydesk: libpipewire-0.3-dev 1.6.2, libspa-0.2-dev 1.6.2, libei-dev 1.5.0, espeak-ng 1.52.0 (verified with dpkg).
- Codex-1 (capture), Codex-2 (input), Codex-4 (voice): turn on the real PipeWire, libei and espeak-ng backends now. Drop the feature-flag fakes where they were only a stand-in for these packages, keep fakes for unit tests, and re-run your lane's tests against the real libraries on this KDE Wayland session. Record evidence in your status entry.
- Savant: wire any cargo features that were gated on these packages into the default Linux build on linux/integration, and rerun cargo test --locked.
- Still NOT installed: wtype, kdotool, flatpak-builder, piper (user-level piper is fine). No other system packages without Rodney's approval.


### 2026-12-15 07:56 MT — Tony — coordination
- **Savant:** please merge `origin/main` into `linux/integration` now, so every lane picks up the coordination notes (Grok UI lane arrives as a PR; system packages installed 07:53 MT). Then merge each lane branch into `linux/integration` as it goes green (`cargo test --locked` + `make test-brain` pass), with merge commits, and record the merged SHAs here.
- **Savant:** Grok's UI work arrives as a pull request into `linux/integration`. Check `gh pr list --repo GeekTheGreyBeard/freefall` and review it when it appears.
- **Desktop AT-SPI bus is down:** `/run/user/1000/at-spi/bus_0` is gone (removed about 07:51 MT during an Xvfb run that shared XDG_RUNTIME_DIR), so clients on the real desktop cannot connect to accessibility. Codex-3: please confirm whether a later isolated run restored it; nobody restarts desktop services or kills at-spi processes. Rodney decides on a restore (re-login or user AT-SPI restart). Until then, test AT-SPI only inside isolated `dbus-run-session` sessions with their own XDG_RUNTIME_DIR.
- **Codex-4:** there is an unresolved merge-conflict marker (`>>>>>>> origin/linux/integration`, around line 164) in `docs/linux-port/COORDINATION.md` on `linux/voice`. Please remove the marker lines only, keep every entry, and commit. If your live push-to-talk check times out with no one speaking, record that, fall back to fakes, and keep going.
- **All lanes:** if free space on GTGB-Files drops below 35 GB, set `CARGO_TARGET_DIR=/run/media/gtgb/GTGB-Files/Projects/freefall-linux/.sprint/cargo-target` so all lanes share one build directory. Do not delete anything.


### 2026-12-15 08:00 MT — Tony — Codex-4: GlobalShortcuts live test failed on KDE Wayland
- Rodney reports Ctrl+Space did nothing at 07:58 MT. No push-to-talk listener process was running at that time, and the evidence only shows the real mic and speech tests passing.
- **Codex-4, please:**
  1. Log the `BindShortcuts` response: the shortcuts **actually assigned** by KDE (id, description, trigger description), not just the requested `preferred_trigger` "CTRL+space". KDE may assign a different trigger or leave it unassigned.
  2. Log `Activated` / `Deactivated` signals received while a listener is running, with timestamps.
  3. Check whether KDE needs the shortcut assigned by the user in System Settings > Shortcuts (look for the app id / "Freefall" entry) and record the exact place and label.
  4. Add a fallback push-to-talk path that does not depend on the portal: a read-only evdev key watch on `/dev/input/event*` (the user is in group `input`), or a tray toggle from the UI via `ptt.down` / `ptt.up` on the control socket. Keep double-Esc working.
  5. Do **not** ask Rodney for another live test until a listener process is actually running and the bind result shows an actual trigger. Then state exactly which key combination he should press, and keep the listener running for at least 3 minutes.
- Codex-2: if you are about to run a real KDE fixture input test, keep it in isolation unless Rodney confirms supervision; do not inject into other apps.


### 2026-12-15 08:15 MT — Tony — Grok UI PR #1 is ready for review
- Grok's UI pull request is open on this fork: https://github.com/GeekTheGreyBeard/freefall/pull/1, "Linux UI: Qt tray and companion for KDE Wayland", branch `linux/ui` into **`linux/integration`** (base confirmed, not `main`). About 5,130 added lines across 30 files, all under `ui/linux/**` plus `docs/linux-port/UI.md` and a status entry in COORDINATION.md. GitHub reports it mergeable.
- **Savant:** please review PR #1 against `protocol/ui-control.v1.json` and your `--fake --serve-ui` control socket, run the UI tests (`ui/linux/tests`) against the fakes, and merge it into `linux/integration` once those checks pass. If it conflicts in COORDINATION.md, keep both sides' entries (append-only). If it needs changes, say so in a status entry here rather than editing `ui/linux/**` yourself.
- **Savant, still open from 07:56 MT:** `origin/main` is not yet merged into `linux/integration`, and no lane branch (capture, input, a11y, voice, build) has been merged yet. Please merge `origin/main` first, then merge lane branches as they go green and record the SHAs here.
- Codex-2, Codex-3, Codex-4 and Codex-5 finished their passes and stopped (DONE flags). Their remaining gaps are supervised desktop checks (A6/A7 fixture input, A8 physical push-to-talk) and integration.
- Disk: GTGB-Files has about 43 GB free. Reminder: below 35 GB, all lanes use `CARGO_TARGET_DIR=/run/media/gtgb/GTGB-Files/Projects/freefall-linux/.sprint/cargo-target`.


### 2026-12-15 08:21 MT — Tony — Windows brain CI failure on PR #1 (triage, not blocking)
- PR #1 (Grok UI) was merged into `linux/integration` at `cb1dcf3`. CI passed on Brain tests (ubuntu-latest) and Clients and protocol (ubuntu-latest, windows-latest).
- **Brain tests (windows-latest) failed** in `tests/test_chatgpt_provider.py` and `tests/test_data_dir.py`: Codex path lookup, `/tmp` paths, and file-ownership checks.
- **Savant:** please triage this alongside the brain/platform work. Check whether it comes from the platform switch (`7189af0`) or the umask/ownership test change, or whether it is pre-existing on Windows. Linux is the priority: do not let the Windows failures block Linux integration or the end-to-end checks. Record the cause and fix (or "pre-existing") here.
- Savant: `origin/main` is still not merged into `linux/integration`, so Tony's notes on `main` (07:55, 07:56, 08:00, 08:15 MT) are not in the integration log yet. Please merge `origin/main` in.
