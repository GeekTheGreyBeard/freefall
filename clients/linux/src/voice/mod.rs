//! Set FREEFALL_PTT_BACKEND=evdev to explicitly use read-only keyboard events
//! instead of the portal. Never bypass a denied portal request automatically.
//! Global shortcut PTT. Capture only while the user is holding the talk key.
//! Drain read_audio once more on Up before submitting the utterance.

#[cfg(target_os = "linux")]
mod evdev;
#[cfg(target_os = "linux")]
mod linux;
#[cfg(target_os = "linux")]
mod mic;
#[cfg(target_os = "linux")]
mod portal;

#[cfg(target_os = "linux")]
pub use linux::{new_voice, wire_audio, with_portal_stop};

#[cfg(not(target_os = "linux"))]
pub fn new_voice() -> Result<Box<dyn crate::control::Voice>, String> {
    Err("The PipeWire voice backend requires Linux.".into())
}
