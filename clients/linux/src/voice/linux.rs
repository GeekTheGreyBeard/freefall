use super::{
    evdev::Evdev,
    mic::{Reader, Recording},
    portal::{Event, Portal},
};
use crate::control::{Interrupt, Ptt, Voice};
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::{
    atomic::{AtomicU64, Ordering},
    mpsc,
};
use std::thread::{self, JoinHandle};

/// One daemon, one shortcut source. Each interrupt consumer observes a stop once.
/// Wrap input::new_interrupt() so activity detection stays with the input lane.
static STOP: AtomicU64 = AtomicU64::new(0);

struct Combined {
    input: Box<dyn Interrupt>,
    seen: u64,
}

pub fn with_portal_stop(input: Box<dyn Interrupt>) -> Box<dyn Interrupt> {
    Box::new(Combined {
        input,
        seen: STOP.load(Ordering::Acquire),
    })
}

impl Interrupt for Combined {
    fn start(&mut self) -> Result<(), String> {
        self.input.start()
    }
    fn stop_requested(&mut self) -> bool {
        let generation = STOP.load(Ordering::Acquire);
        let portal = self.seen != generation;
        self.seen = generation;
        self.input.stop_requested() || portal
    }
    fn user_activity(&mut self) -> bool {
        self.input.user_activity()
    }
    fn stop(&mut self) {
        self.input.stop();
    }
}

/// Convert a complete 16 kHz recording to the brain's 24 kHz AudioIn PCM16LE.
pub fn wire_audio(samples: &[i16]) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(samples.len() * 3 + 2);
    for i in 0..(samples.len() * 3 / 2) {
        let index = i * 2 / 3;
        let fraction = (i * 2 % 3) as i32;
        let a = samples[index] as i32;
        let b = samples.get(index + 1).copied().unwrap_or(samples[index]) as i32;
        let sample = (((3 - fraction) * a + fraction * b) / 3) as i16;
        bytes.extend_from_slice(&sample.to_le_bytes());
    }
    bytes
}

enum Update {
    Down(Result<Reader, String>),
    Up,
    Cancel,
}

struct Watch {
    shutdown: mpsc::Sender<()>,
    worker: JoinHandle<()>,
    updates: mpsc::Receiver<Update>,
}

enum Source {
    Portal(Portal),
    Evdev(Evdev),
}

fn watch(
    mut source: Source,
    events: mpsc::Receiver<Event>,
    updates: mpsc::SyncSender<Update>,
    shutdown: mpsc::Receiver<()>,
) {
    // Opening an ALSA device can stall. Keep dispatching stop signals even if
    // the device is slow. Dropping the source closes all event senders.
    thread::scope(|scope| {
        let capture = scope.spawn(move || capture_events(events, updates));
        while !capture.is_finished()
            && matches!(shutdown.try_recv(), Err(mpsc::TryRecvError::Empty))
        {
            let result = match &mut source {
                Source::Portal(portal) => portal.process(),
                Source::Evdev(evdev) => evdev.process(),
            };
            if let Err(error) = result {
                eprintln!("{error}");
                break;
            }
        }
        drop(source);
    });
}

pub(super) fn shortcut_stop() {
    STOP.fetch_add(1, Ordering::Release);
}

fn capture_events(events: mpsc::Receiver<Event>, updates: mpsc::SyncSender<Update>) {
    let mut recording = None;
    while let Ok(event) = events.recv() {
        let update = match event {
            Event::Down => {
                let mic = Recording::start();
                Update::Down(mic.map(|stream| {
                    let reader = stream.reader();
                    recording = Some(stream);
                    reader
                }))
            }
            Event::Up => {
                drop(recording.take());
                Update::Up
            }
            Event::Stop => {
                drop(recording.take());
                Update::Cancel
            }
            Event::Closed => return,
        };
        // A stalled client must not leave a live microphone or unbounded audio queue.
        if updates.try_send(update).is_err() {
            return;
        }
    }
}

#[derive(Default)]
struct LinuxVoice {
    evdev: bool,
    watch: Option<Watch>,
    reader: Option<Result<Reader, String>>,
}

pub fn new_voice() -> Result<Box<dyn Voice>, String> {
    let evdev = match std::env::var("FREEFALL_PTT_BACKEND").as_deref() {
        Ok("evdev") => true,
        Ok("portal") | Err(std::env::VarError::NotPresent) => false,
        _ => return Err("Set FREEFALL_PTT_BACKEND to portal or evdev.".into()),
    };
    Ok(Box::new(LinuxVoice {
        evdev,
        watch: None,
        reader: None,
    }))
}

impl Voice for LinuxVoice {
    fn name(&self) -> &'static str {
        if self.evdev {
            "evdev+pipewire"
        } else {
            "global-shortcuts+pipewire"
        }
    }

    fn start(&mut self) -> Result<(), String> {
        if self.watch.is_some() {
            return Ok(());
        }
        let (send, events) = mpsc::channel();
        let source = if self.evdev {
            Source::Evdev(Evdev::open(send)?)
        } else {
            let portal = Portal::open()?;
            portal.bind(send)?;
            Source::Portal(portal)
        };
        let (shutdown, quit) = mpsc::channel();
        let (tx, updates) = mpsc::sync_channel(8);
        let worker = thread::Builder::new()
            .name("freefall-shortcuts".into())
            .spawn(move || watch(source, events, tx, quit))
            .map_err(|_| "Cannot start the shortcut listener.")?;
        self.watch = Some(Watch {
            shutdown,
            worker,
            updates,
        });
        self.reader = None;
        Ok(())
    }

    fn poll_ptt(&mut self) -> Option<Ptt> {
        match self.watch.as_ref()?.updates.try_recv() {
            Ok(Update::Down(reader)) => {
                self.reader = Some(reader);
                Some(Ptt::Down)
            }
            Ok(Update::Up) => Some(Ptt::Up),
            Ok(Update::Cancel) => {
                self.reader = None;
                None
            }
            Err(mpsc::TryRecvError::Empty) => None,
            Err(mpsc::TryRecvError::Disconnected) => {
                self.stop();
                self.reader = Some(Err(
                    "Shortcut session closed. Restart voice in Freefall.".into()
                ));
                None
            }
        }
    }

    fn read_audio(&mut self) -> Result<Vec<i16>, String> {
        match &self.reader {
            Some(Ok(reader)) => reader.read(),
            Some(Err(message)) => Err(message.clone()),
            None => Ok(Vec::new()),
        }
    }

    fn speak(&mut self, text: &str) -> Result<(), String> {
        if text.trim().is_empty() {
            return Ok(());
        }
        let error = "Cannot start local speech. Check the Freefall Python environment.";
        let generation = STOP.load(Ordering::Acquire);
        let mut child = Command::new("python3")
            .args(["-m", "freefall.audio.linux_tts", "--managed"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| error)?;
        // Keep the pipe open while speaking. EOF tells Python to stop its own
        // player immediately, including if the daemon exits unexpectedly.
        let mut pipe = child.stdin.take().unwrap();
        let wrote = writeln!(pipe, "{}", text.replace(['\n', '\r'], " "));
        while wrote.is_ok() && generation == STOP.load(Ordering::Acquire) {
            if child.try_wait().map_err(|_| error)?.is_some() {
                break;
            }
            thread::sleep(std::time::Duration::from_millis(20));
        }
        drop(pipe);
        let output = child.wait_with_output().map_err(|_| error)?;
        if wrote.is_err() || !output.status.success() {
            return Err(error.into());
        }
        match output.stdout.trim_ascii() {
            b"piper" | b"espeak-ng" | b"cancelled" => Ok(()),
            _ => Err("Showing text only. Install a Piper voice or espeak-ng for speech.".into()),
        }
    }

    fn stop(&mut self) {
        self.reader = None;
        if let Some(watch) = self.watch.take() {
            let _ = watch.shutdown.send(());
            let _ = watch.worker.join();
        }
    }
}

impl Drop for LinuxVoice {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::control::FakeInterrupt;

    #[test]
    fn stop_and_input_are_edge_triggered() {
        let mut input = FakeInterrupt::new();
        input.report_activity();
        let mut combined = with_portal_stop(Box::new(input));
        combined.start().unwrap();
        assert!(combined.user_activity());
        assert!(!combined.user_activity());
        shortcut_stop();
        assert!(combined.stop_requested());
        assert!(!combined.stop_requested());
        combined.stop();
    }

    // Unlike kde_bind, keep processing after registration and after each release.
    // Only counts samples. No file output, playback or network transcription.
    #[test]
    #[ignore = "five-minute shortcut listener, opens microphone while held"]
    fn live_ptt_listener() -> Result<(), String> {
        use std::time::{Duration, Instant};
        let mut voice = new_voice()?;
        let mut interrupt = with_portal_stop(Box::new(FakeInterrupt::new()));
        interrupt.start()?;
        voice.start()?;
        let start = Instant::now();
        eprintln!("Ready pid={} backend={}", std::process::id(), voice.name());
        let mut samples = 0;
        let mut completed = 0;
        let mut heartbeat = 30;
        while start.elapsed() < Duration::from_secs(300) {
            if start.elapsed().as_secs() >= heartbeat {
                eprintln!("Listening for {heartbeat}s, completed holds={completed}");
                heartbeat += 30;
            }
            let edge = voice.poll_ptt();
            if interrupt.stop_requested() {
                samples = 0;
                eprintln!("Double Esc cancelled capture");
            }
            if edge == Some(Ptt::Down) {
                samples = 0;
                eprintln!("PTT down at {:?}", start.elapsed());
            }
            samples += voice.read_audio()?.len();
            if edge == Some(Ptt::Up) {
                eprintln!("PTT up at {:?}, {samples} samples", start.elapsed());
                completed += usize::from(samples > 0);
                samples = 0;
            }
            thread::sleep(Duration::from_millis(10));
        }
        voice.stop();
        interrupt.stop();
        if completed == 0 {
            return Err("No complete hold with audio in five minutes.".into());
        }
        Ok(())
    }

    #[test]
    #[ignore = "plays a short test through the configured speech engine"]
    fn real_speech() {
        new_voice().unwrap().speak("Freefall speech test.").unwrap();
    }

    #[test]
    fn disconnected_session_reports_error_and_stops() {
        let (shutdown, _) = mpsc::channel();
        let (_, updates) = mpsc::sync_channel(1);
        let worker = thread::spawn(|| {});
        let mut voice = LinuxVoice {
            evdev: false,
            watch: Some(Watch {
                shutdown,
                updates,
                worker,
            }),
            reader: None,
        };
        assert_eq!(voice.poll_ptt(), None);
        assert!(voice.read_audio().is_err());
        voice.stop();
        voice.stop();
        assert!(voice.read_audio().unwrap().is_empty());
    }

    #[test]
    fn wire_rate_and_endianness() {
        assert_eq!(wire_audio(&[-3, 3]), [253, 255, 1, 0, 3, 0]);
        assert_eq!(wire_audio(&[0; 16000]).len(), 48000);
    }
}
