//! Opt-in Ctrl+Space fallback. No grabs, writes, or logging of raw keys.
//! Losing synchronization or a device closes the session, discarding pending audio.
use super::portal::Event;
use freefall_client_core::safety::KillSwitch;
use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Read};
use std::mem::{offset_of, size_of};
use std::os::unix::fs::OpenOptionsExt;
use std::sync::mpsc::Sender;
use std::time::{Duration, Instant};

const ESC: u16 = 1;
const LEFT_CTRL: u16 = 29;
const RIGHT_CTRL: u16 = 97;
const SPACE: u16 = 57;
const EVENT_SIZE: usize = size_of::<libc::input_event>();
const UNAVAILABLE: &str = "No readable keyboard. Check /dev/input permissions or use the portal.";

fn keyboard(bits: &str) -> bool {
    // Linux sysfs prints a bitmap as native words, most significant first.
    let has = |code: u16| {
        bits.split_whitespace()
            .rev()
            .nth(code as usize / usize::BITS as usize)
            .and_then(|word| usize::from_str_radix(word, 16).ok())
            .is_some_and(|word| word & (1 << (code as u32 % usize::BITS)) != 0)
    };
    has(ESC) && has(SPACE) && (has(LEFT_CTRL) || has(RIGHT_CTRL))
}

struct Keyboard {
    file: File,
    modifiers: Modifiers,
}

#[derive(Default)]
struct Modifiers {
    ctrl: [bool; 2],
    other: [bool; 6],
}

struct Chord {
    active: Option<usize>,
    kill: KillSwitch,
}

impl Chord {
    fn key(
        &mut self,
        device: usize,
        modifiers: &mut Modifiers,
        code: u16,
        down: bool,
        now: f64,
    ) -> Option<Event> {
        // Left/right Shift, Alt and Meta must not turn another shortcut into PTT.
        const OTHER: [u16; 6] = [42, 54, 56, 100, 125, 126];
        if let Some(index) = OTHER.iter().position(|&key| key == code) {
            modifiers.other[index] = down;
            return None;
        }
        let ctrl = &mut modifiers.ctrl;
        match code {
            ESC if down && self.kill.on_escape(now) => {
                self.active = None;
                return Some(Event::Stop);
            }
            LEFT_CTRL => ctrl[0] = down,
            RIGHT_CTRL => ctrl[1] = down,
            SPACE if down && ctrl.contains(&true)
                && !modifiers.other.contains(&true)
                && self.active.is_none() =>
            {
                self.active = Some(device);
                return Some(Event::Down);
            }
            SPACE if !down => {}
            _ => return None,
        }
        if self.active == Some(device) && (code == SPACE || !ctrl.contains(&true)) {
            self.active = None;
            return Some(Event::Up);
        }
        None
    }
}

pub(super) struct Evdev {
    devices: Vec<Keyboard>,
    chord: Chord,
    start: Instant,
    events: Sender<Event>,
}

impl Evdev {
    pub(super) fn open(events: Sender<Event>) -> Result<Self, String> {
        let mut devices = Vec::new();
        for entry in fs::read_dir("/dev/input").map_err(|_| UNAVAILABLE)?.flatten() {
            let name = entry.file_name();
            let Some(name) = name.to_str().filter(|s| s.starts_with("event")) else {
                continue;
            };
            let path = format!("/sys/class/input/{name}/device/capabilities/key");
            if !fs::read_to_string(path).is_ok_and(|bits| keyboard(&bits)) {
                continue;
            }
            if let Ok(file) = OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW)
                .open(entry.path())
            {
                devices.push(Keyboard {
                    file,
                    modifiers: Modifiers::default(),
                });
            }
        }
        if devices.is_empty() {
            return Err(UNAVAILABLE.into());
        }
        eprintln!("Freefall evdev: {} readable keyboard(s), Ctrl+Space and double Esc", devices.len());
        Ok(Self {
            devices,
            chord: Chord { active: None, kill: KillSwitch::new() },
            start: Instant::now(),
            events,
        })
    }

    pub(super) fn process(&mut self) -> Result<(), String> {
        let mut buf = [0u8; EVENT_SIZE * 32];
        for (index, keyboard) in self.devices.iter_mut().enumerate() {
            let n = match keyboard.file.read(&mut buf) {
                Ok(n) if n > 0 && n % EVENT_SIZE == 0 => n,
                Err(e) if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::Interrupted) => continue,
                _ => return Err(UNAVAILABLE.into()),
            };
            for raw in buf[..n].chunks_exact(EVENT_SIZE) {
                let data = &raw[offset_of!(libc::input_event, type_)..];
                let kind = u16::from_ne_bytes(data[..2].try_into().unwrap());
                let code = u16::from_ne_bytes(data[2..4].try_into().unwrap());
                let value = i32::from_ne_bytes(data[4..8].try_into().unwrap());
                if (kind, code) == (0, 3) { // EV_SYN / SYN_DROPPED
                    return Err("Keyboard events lost. Restart voice.".into());
                }
                if kind != 1 || !matches!(value, 0 | 1) { // EV_KEY, exclude auto-repeat
                    continue;
                }
                let now = self.start.elapsed().as_secs_f64();
                if let Some(event) =
                    self.chord.key(index, &mut keyboard.modifiers, code, value == 1, now)
                {
                    if event == Event::Stop {
                        super::linux::shortcut_stop();
                    }
                    self.events.send(event).map_err(|_| UNAVAILABLE)?;
                }
            }
        }
        std::thread::sleep(Duration::from_millis(10));
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::fd::OwnedFd;
    use std::os::unix::net::UnixDatagram;
    use std::sync::mpsc;

    #[test]
    fn keyboard_bitmap_requires_shortcut_keys() {
        let bits = if usize::BITS == 64 {
            "200000020000002"
        } else {
            "2000000 20000002"
        };
        assert!(keyboard(bits));
        assert!(!keyboard("ff0000 0 0 0"));
        assert!(!keyboard("malformed"));
    }

    #[test]
    fn double_escape_cancels_and_release_does_not_submit() {
        let mut chord = Chord { active: None, kill: KillSwitch::new() };
        let ctrl = &mut Modifiers::default();
        assert_eq!(chord.key(0, ctrl, SPACE, true, 0.), None);
        assert_eq!(chord.key(0, ctrl, RIGHT_CTRL, true, 0.1), None);
        assert_eq!(chord.key(0, ctrl, SPACE, true, 0.2), Some(Event::Down));
        assert_eq!(chord.key(1, &mut Modifiers::default(), SPACE, false, 0.3), None);
        assert_eq!(chord.key(0, ctrl, ESC, true, 0.4), None);
        assert_eq!(chord.key(0, ctrl, ESC, false, 0.5), None);
        assert_eq!(chord.key(0, ctrl, ESC, true, 0.6), Some(Event::Stop));
        assert_eq!(chord.key(0, ctrl, SPACE, false, 0.7), None);
    }

    #[test]
    fn read_native_events_ignore_repeat_and_fail_closed_on_loss() {
        // Private socket pair only. No events reach a desktop input device.
        let (tx, rx) = UnixDatagram::pair().unwrap();
        let (events, received) = mpsc::channel();
        let mut source = Evdev {
            devices: vec![Keyboard {
                file: File::from(OwnedFd::from(rx)),
                modifiers: Modifiers::default(),
            }],
            chord: Chord { active: None, kill: KillSwitch::new() },
            start: Instant::now(),
            events,
        };
        let send = |kind: u16, code: u16, value: i32| {
            let mut raw = [0; EVENT_SIZE];
            let data = &mut raw[offset_of!(libc::input_event, type_)..];
            data[..2].copy_from_slice(&kind.to_ne_bytes());
            data[2..4].copy_from_slice(&code.to_ne_bytes());
            data[4..8].copy_from_slice(&value.to_ne_bytes());
            tx.send(&raw).unwrap();
        };
        for (code, value) in [
            (LEFT_CTRL, 1),
            (42, 1), // Ctrl+Shift+Space must not activate
            (SPACE, 1),
            (SPACE, 0),
            (42, 0),
            (SPACE, 1),
            (SPACE, 2),
            (LEFT_CTRL, 0),
            (SPACE, 0),
            (RIGHT_CTRL, 1),
            (SPACE, 1),
            (SPACE, 0),
        ] {
            send(1, code, value);
            source.process().unwrap();
        }
        assert_eq!(
            received.try_iter().collect::<Vec<_>>(),
            [Event::Down, Event::Up, Event::Down, Event::Up]
        );
        send(0, 3, 0);
        assert!(source.process().is_err());
    }

    #[test]
    #[ignore = "opens local keyboards read-only, without opening the microphone"]
    fn readable_keyboards() {
        let (events, _received) = mpsc::channel();
        let mut source = Evdev::open(events).unwrap();
        source.process().unwrap();
    }
}
