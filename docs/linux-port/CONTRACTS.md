# Linux port: shared contracts

Owner: Savant (`linux/integration`). This file is the agreement lanes build against. It changes only
on `linux/integration`, additively where possible, and every change gets a status entry in
[COORDINATION.md](COORDINATION.md). PLAN.md says what to build; this says how the pieces meet.

## 1. Rust: the OS seams

`clients/core/src/backend.rs` defines `Capture`, `Accessibility`, `Input` and `ProcessProbe`, and the
`Backends` struct. Each Linux lane implements one seam in its own module and exposes exactly one
constructor. `clients/linux/src/lib.rs` (Savant) calls them from `real_backends()`.

```rust
capture::new_capture(display::DisplayServer) -> Result<Box<dyn Capture>, String>
input::new_input(display::DisplayServer, protocol::Mode) -> Result<Box<dyn Input>, String>
input::new_interrupt() -> Result<Box<dyn control::Interrupt>, String>
atspi_dbus::new_accessibility() -> Result<Box<dyn Accessibility>, String>
atspi_dbus::list_windows() -> Vec<privacy::WindowInfo>
voice::new_voice() -> Result<Box<dyn control::Voice>, String>
```

Rules for constructors:

- Return `Err(plain words)` when the backend cannot start, e.g. "The screen-sharing permission was
  denied in the KDE dialog". Never panic, never return a backend that silently does nothing.
- `real_backends()` asks for each seam separately and falls back per seam: a missing voice backend
  does not stop capture. Only capture, accessibility and input are required for a session.
- Report `Input::name()` and `observed.via` from the existing protocol enums (`x-observed-via`).
- Keep platform code behind `#[cfg(target_os = "linux")]` where macOS/Windows builds could see it.
- Add dependencies to `clients/linux/Cargo.toml` (minimal, additive, pinned `=x.y.z`) and say so in
  your status entry. Savant resolves `clients/Cargo.toml` and `clients/Cargo.lock` conflicts.
- Tests with fakes (`freefall_client_core::fakes`) must run on any OS; only real-desktop tests may
  skip when there is no Linux session.

### `control::Interrupt` (defined here first)

```rust
pub trait Interrupt: Send {
    fn start(&mut self) -> Result<(), String>; // watch shortcut/evdev; idempotent
    fn stop_requested(&mut self) -> bool;      // edge-triggered: true once per double-Esc
    fn user_activity(&mut self) -> bool;       // edge-triggered: true once per activity burst
    fn stop(&mut self);                       // release everything; idempotent
}
```

`FakeInterrupt` in `control.rs` queues `request_stop()` / `report_activity()` for tests.

### `control::Voice`

```rust
pub enum Ptt { Down, Up }

pub trait Voice: Send {
    fn name(&self) -> &'static str;              // e.g. "global-shortcuts+pipewire"
    fn start(&mut self) -> Result<(), String>;   // mic + PTT shortcut; idempotent
    fn poll_ptt(&mut self) -> Option<Ptt>;       // one edge since the last call
    fn read_audio(&mut self) -> Result<Vec<i16>, String>; // PCM16 mono 16 kHz, non-blocking
    fn speak(&mut self, text: &str) -> Result<(), String>;
    fn stop(&mut self);
}
```

`FakeVoice` queues PTT edges and audio chunks and records spoken text.

## 2. Python: one platform switch

`src/freefall/platform.py` (Savant) is the only place that names an OS:

```python
PLATFORM: str            # "macos" | "windows" | "linux"
def primary_modifier() -> str   # "cmd" | "ctrl"
def unit() -> str               # "pt" | "px"
def os_label() -> str           # "macOS" | "Windows" | "Linux"
```

No other module compares `sys.platform` (or `platform.system()`, `os.name`) except to pick a device
module that cannot exist elsewhere. Linux is never treated as macOS. Existing macOS and Windows
behavior must stay identical; the platform tests run on all three.

## 3. UI control socket (`protocol/ui-control.v1.json`)

Grok's UI talks to `freefall-linux --serve-ui` (or `--fake --serve-ui`) over a Unix socket and nothing
else. It never reads the screen, posts input or stores API keys.

- Path: `$XDG_RUNTIME_DIR/freefall/control.sock`, mode 0600, newline-delimited JSON, one object per
  line, UTF-8, max 1 MiB per line.
- Request `{"id","method","params"}`; response `{"id","ok":true,"result"}` or
  `{"id","ok":false,"error":{"code","message"}}`; event `{"event","data"}` after `subscribe`.
- The schema in `protocol/ui-control.v1.json` is the contract; the method and event tables in
  COORDINATION.md are the human summary.
- `hello` is the first request and returns `session_type` and `capabilities`. Unknown methods get a
  `unknown_method` error; unknown events are ignored by the UI so v1 stays additive.
- `--fake` serves the same API with fake backends, so UI work never needs a real screen.

## 4. Merging

- Commit by pathspec, push only to your lane branch, never rebase a shared branch.
- Shared files (`clients/Cargo.toml`, `clients/Cargo.lock`, `clients/linux/Cargo.toml`,
  `clients/linux/src/lib.rs`, `main.rs`, `protocol/**`, this directory) are resolved by Savant at merge
  time. Keep edits there minimal and say what you changed.
- `linux/integration` must always build and pass `make test-brain` plus
  `cargo test --locked --manifest-path clients/Cargo.toml`.
