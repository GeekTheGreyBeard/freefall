//! AT-SPI over D-Bus and the window list (Codex-3's lane).
//!
//! Stub until the accessibility lane fills it in.

use freefall_client_core::backend::Accessibility;
use freefall_client_core::privacy::WindowInfo;

/// The accessibility backend: AT-SPI, reading only the bound target app.
pub fn new_accessibility() -> Result<Box<dyn Accessibility>, String> {
    Err("accessibility (AT-SPI) on Linux is not built yet".into())
}

/// Top-level windows with their owning process, for Private mode and the
/// app picker. Empty until the lane provides it.
pub fn list_windows() -> Vec<WindowInfo> {
    Vec::new()
}
