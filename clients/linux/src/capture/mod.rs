//! Screen capture for Linux (Codex-1's lane).
//!
//! Stub until the capture lane fills it in: Wayland through the ScreenCast
//! portal plus PipeWire, X11 through XShm/XComposite.

use freefall_client_core::backend::Capture;

/// The capture backend for this display server. Errors are plain words.
pub fn new_capture(_server: crate::display::DisplayServer) -> Result<Box<dyn Capture>, String> {
    Err("screen capture on Linux is not built yet".into())
}
