//! Voice I/O for Linux (Codex-4's lane): microphone, push-to-talk through the
//! GlobalShortcuts portal, double-Esc, and local text-to-speech.
//!
//! Stub until the voice lane fills it in.

/// The voice backend. Errors are plain words.
pub fn new_voice() -> Result<Box<dyn crate::control::Voice>, String> {
    Err("voice on Linux is not built yet".into())
}
