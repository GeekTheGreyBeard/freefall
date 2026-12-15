//! Control seams shared by the Linux lanes: the interrupt source (double-Esc
//! stop and human-activity pause) and voice I/O (push-to-talk, microphone,
//! text-to-speech).
//!
//! Lane modules implement these traits (`input::new_interrupt`,
//! `voice::new_voice`) and [`crate::real_backends`] wires the real ones; the
//! fakes below let the session and the UI control socket run on any machine
//! with `--fake`.
//!
//! Errors are plain-word strings a user can act on, e.g. "The global shortcut
//! permission was denied in the KDE dialog".

use std::collections::VecDeque;

/// The stop gesture and the human-activity pause source.
///
/// `stop_requested` is edge-triggered: it returns true once per double-Esc.
/// `user_activity` is edge-triggered too: it returns true once per burst of
/// real mouse or keyboard activity, so a caller can pause injection without
/// draining a level flag.
pub trait Interrupt: Send {
    /// Start watching (the GlobalShortcuts portal on Wayland, XInput2 on
    /// X11, evdev read-only for activity). Idempotent.
    fn start(&mut self) -> Result<(), String>;
    /// True once after a double-Esc.
    fn stop_requested(&mut self) -> bool;
    /// True once after the user touched the mouse or keyboard.
    fn user_activity(&mut self) -> bool;
    /// Stop watching and release every handle. Idempotent.
    fn stop(&mut self);
}

/// One push-to-talk edge.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Ptt {
    Down,
    Up,
}

/// Voice I/O: microphone audio, push-to-talk events and speech output.
///
/// Audio is PCM16 mono at 16 kHz, the protocol's `audio_in` rate after
/// resampling, as raw samples (not bytes).
pub trait Voice: Send {
    /// `voice_backend` in status events: "global-shortcuts+pipewire" etc.
    fn name(&self) -> &'static str;
    /// Open the microphone and the push-to-talk shortcut. Idempotent.
    fn start(&mut self) -> Result<(), String>;
    /// One push-to-talk edge since the last call, if any. The global
    /// shortcut works without a UI; the UI can also drive it.
    fn poll_ptt(&mut self) -> Option<Ptt>;
    /// PCM16 mono 16 kHz samples captured since the last call; empty when
    /// nothing is available yet. Never blocks.
    fn read_audio(&mut self) -> Result<Vec<i16>, String>;
    /// Speak text through piper, then espeak-ng, then the provider voice.
    fn speak(&mut self, text: &str) -> Result<(), String>;
    /// Close devices and release the shortcut. Idempotent.
    fn stop(&mut self);
}

// ------------------------------------------------------------------- fakes

/// Scripted [`Interrupt`] for tests and `--fake`: the test decides when the
/// stop gesture or human activity happens.
#[derive(Debug, Default)]
pub struct FakeInterrupt {
    started: bool,
    stops: VecDeque<()>,
    activity: VecDeque<()>,
    pub start_calls: u32,
    pub stop_calls: u32,
}

impl FakeInterrupt {
    pub fn new() -> Self {
        Self::default()
    }

    /// Queue one double-Esc.
    pub fn request_stop(&mut self) {
        self.stops.push_back(());
    }

    /// Queue one burst of human activity.
    pub fn report_activity(&mut self) {
        self.activity.push_back(());
    }
}

impl Interrupt for FakeInterrupt {
    fn start(&mut self) -> Result<(), String> {
        self.started = true;
        self.start_calls += 1;
        Ok(())
    }
    fn stop_requested(&mut self) -> bool {
        self.stops.pop_front().is_some()
    }
    fn user_activity(&mut self) -> bool {
        self.activity.pop_front().is_some()
    }
    fn stop(&mut self) {
        self.started = false;
        self.stop_calls += 1;
    }
}

/// Scripted [`Voice`] for tests and `--fake`: queued PTT edges and audio
/// chunks go in, spoken text comes out in `spoken`.
#[derive(Debug, Default)]
pub struct FakeVoice {
    started: bool,
    ptt: VecDeque<Ptt>,
    audio: VecDeque<Vec<i16>>,
    pub spoken: Vec<String>,
    pub start_calls: u32,
    pub stop_calls: u32,
}

impl FakeVoice {
    pub fn new() -> Self {
        Self::default()
    }

    /// Queue a push-to-talk edge.
    pub fn push_ptt(&mut self, edge: Ptt) {
        self.ptt.push_back(edge);
    }

    /// Queue one chunk of PCM16 mono 16 kHz audio.
    pub fn push_audio(&mut self, samples: Vec<i16>) {
        self.audio.push_back(samples);
    }
}

impl Voice for FakeVoice {
    fn name(&self) -> &'static str {
        "fake"
    }
    fn start(&mut self) -> Result<(), String> {
        self.started = true;
        self.start_calls += 1;
        Ok(())
    }
    fn poll_ptt(&mut self) -> Option<Ptt> {
        self.ptt.pop_front()
    }
    fn read_audio(&mut self) -> Result<Vec<i16>, String> {
        Ok(self.audio.pop_front().unwrap_or_default())
    }
    fn speak(&mut self, text: &str) -> Result<(), String> {
        self.spoken.push(text.to_string());
        Ok(())
    }
    fn stop(&mut self) {
        self.started = false;
        self.stop_calls += 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fake_interrupt_is_edge_triggered() {
        let mut i = FakeInterrupt::new();
        i.start().unwrap();
        assert!(!i.stop_requested());
        i.request_stop();
        i.request_stop();
        assert!(i.stop_requested());
        assert!(i.stop_requested());
        assert!(!i.stop_requested());
        i.report_activity();
        assert!(i.user_activity());
        assert!(!i.user_activity());
        i.stop();
        assert_eq!((i.start_calls, i.stop_calls), (1, 1));
    }

    #[test]
    fn fake_voice_round_trips() {
        let mut v = FakeVoice::new();
        v.start().unwrap();
        v.push_ptt(Ptt::Down);
        v.push_audio(vec![1, -2, 3]);
        assert_eq!(v.poll_ptt(), Some(Ptt::Down));
        assert_eq!(v.poll_ptt(), None);
        assert_eq!(v.read_audio().unwrap(), vec![1, -2, 3]);
        assert!(v.read_audio().unwrap().is_empty());
        v.speak("hello").unwrap();
        assert_eq!(v.spoken, vec!["hello".to_string()]);
        v.stop();
        assert_eq!((v.start_calls, v.stop_calls), (1, 1));
    }
}


// The UI control socket lives in its own module so this file (the traits and
// fakes) stays portable: Windows builds the traits, not the Unix socket.
#[cfg(unix)]
pub mod ui;
#[cfg(unix)]
pub use ui::run_serve_ui;
#[cfg(not(unix))]
pub fn run_serve_ui(_args: &[String]) -> i32 {
    eprintln!("The UI control socket needs a Unix system.");
    2
}
