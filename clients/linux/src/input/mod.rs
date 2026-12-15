//! Input injection and the interrupt source for Linux (Codex-2's lane).
//!
//! Stub until the input lane fills it in: the RemoteDesktop portal or libei
//! on Wayland, uinput/ydotool and XTest fallbacks, keymap translation.

use freefall_client_core::backend::Input;
use freefall_client_core::protocol::Mode;

/// The input backend for this display server. `mode_hint` is the session's
/// starting mode so the backend can ask for the narrowest permission it
/// needs. Errors are plain words.
pub fn new_input(
    _server: crate::display::DisplayServer,
    _mode_hint: Mode,
) -> Result<Box<dyn Input>, String> {
    Err("input on Linux is not built yet".into())
}

/// Double-Esc stop and human-activity pause source.
pub fn new_interrupt() -> Result<Box<dyn crate::control::Interrupt>, String> {
    Err("the stop shortcut on Linux is not built yet".into())
}
