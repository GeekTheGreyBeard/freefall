//! Listen only. Discard the identity of every key except Escape at the source.
use super::{DisplayServer, fallback::NAME, x11::X11};
use evdev::{Device, EventType, KeyCode};
use std::{
    fs::File,
    io,
    time::{Duration, Instant},
};

pub enum Source {
    Evdev(Vec<Device>),
    X11(Box<X11>),
}
impl Source {
    pub fn open(server: DisplayServer) -> Result<Self, String> {
        if server == DisplayServer::X11 {
            return X11::open(true)
                .map(|x| Self::X11(Box::new(x)))
                .map_err(|_| "Enable XInput2 for takeover monitoring".into());
        }
        if server != DisplayServer::Wayland {
            return Err("No graphical session".into());
        }
        let mut devices = Vec::new();
        let mut escape = false;
        let mut pointer = false;
        for entry in std::fs::read_dir("/dev/input")
            .map_err(|_| "Cannot list input devices")?
            .flatten()
        {
            if !entry.file_name().as_encoded_bytes().starts_with(b"event") {
                continue;
            }
            let Ok(file) = File::open(entry.path()) else {
                continue;
            };
            let Ok(dev) = Device::from_fd(file.into()) else {
                continue;
            };
            if matches!(dev.name(), Some(NAME | "ydotoold virtual device")) {
                continue;
            }
            let has = |k| dev.supported_keys().is_some_and(|keys| keys.contains(k));
            let mouse = has(KeyCode::BTN_LEFT)
                || has(KeyCode::BTN_TOUCH)
                || dev.supported_relative_axes().is_some();
            if !mouse && !has(KeyCode::KEY_ESC) && !has(KeyCode::KEY_A) {
                continue;
            }
            dev.set_nonblocking(true)
                .map_err(|_| "Cannot monitor input safely")?;
            escape |= has(KeyCode::KEY_ESC);
            pointer |= mouse;
            devices.push(dev);
        }
        if !escape || !pointer {
            return Err(
                "Read access to keyboard and pointer in /dev/input is needed for safe drive mode"
                    .into(),
            );
        }
        Ok(Self::Evdev(devices))
    }
    // A modifier held before startup produces no press edge. Check the
    // current state too, so plain text cannot become a desktop shortcut.
    pub(super) fn check_modifiers(&self, releases: &[super::Action]) -> Result<(), String> {
        const MODS: [u16; 8] = [29, 42, 54, 56, 97, 100, 125, 126];
        let held = match self {
            Self::Evdev(devices) => {
                let mut held = false;
                for dev in devices {
                    if dev.supported_keys().is_none() {
                        continue;
                    }
                    let keys = dev.get_key_state().map_err(|_| "Cannot check held keys")?;
                    held |= MODS.iter().any(|&k| keys.contains(KeyCode(k)));
                }
                held
            }
            Self::X11(x) => {
                let keys = x.keymap().map_err(|_| "Cannot check X11 held keys")?;
                MODS.iter().any(|&k| {
                    let code = usize::from(k) + 8;
                    keys[code / 8] & (1 << (code % 8)) != 0
                        && !releases.contains(&super::Action::Key(k, false))
                })
            }
        };
        if held {
            Err("Paused until you release the modifier keys".into())
        } else {
            Ok(())
        }
    }

    pub fn drain(&mut self, mut event: impl FnMut(bool)) -> Result<(), String> {
        match self {
            Self::X11(x) => {
                while let Some(esc) = x.poll().map_err(|_| "Lost XInput2 connection")? {
                    event(esc);
                }
            }
            Self::Evdev(devices) => {
                for dev in devices {
                    match dev.fetch_events() {
                        Ok(events) => {
                            for e in events {
                                if let Some(esc) = classify(e.event_type(), e.code(), e.value()) {
                                    event(esc);
                                }
                            }
                        }
                        Err(e) if e.kind() == io::ErrorKind::WouldBlock => (),
                        Err(_) => return Err("Lost an input device. Restart drive mode.".into()),
                    }
                }
            }
        }
        Ok(())
    }
}
fn classify(kind: EventType, code: u16, value: i32) -> Option<bool> {
    match kind {
        EventType::KEY if value > 0 => Some(code == 1 && value == 1),
        EventType::RELATIVE if value != 0 => Some(false),
        EventType::ABSOLUTE if matches!(code, 0 | 1 | 53 | 54) => Some(false),
        _ => None,
    }
}

#[derive(Default)]
pub struct State {
    last_escape: Option<Instant>,
    pub activity: Option<Instant>,
    pub stopped: bool,
}
impl State {
    pub fn feed(&mut self, esc: bool, now: Instant) {
        self.activity = Some(now);
        if esc {
            self.stopped |= self
                .last_escape
                .is_some_and(|t| now.duration_since(t) <= Duration::from_secs(1));
            self.last_escape = Some(now);
        }
    }
    pub fn check(&self) -> Result<(), String> {
        if self.stopped {
            Err("Stopped by double Escape or lost input monitor".into())
        } else if self
            .activity
            .is_some_and(|t| t.elapsed() < Duration::from_secs(1))
        {
            Err("Paused for human input".into())
        } else {
            Ok(())
        }
    }
}
#[test]
fn repeat_is_not_second_escape() {
    assert_eq!(classify(EventType::KEY, 1, 1), Some(true));
    assert_eq!(classify(EventType::KEY, 1, 2), Some(false));
    assert_eq!(classify(EventType::KEY, 1, 0), None);
    assert_eq!(classify(EventType::RELATIVE, 0, -2), Some(false));
}

use std::sync::{
    Arc,
    atomic::{AtomicBool, Ordering},
};
#[derive(Default)]
pub struct Watcher {
    stop: Arc<AtomicBool>,
    activity: Arc<AtomicBool>,
    running: Arc<AtomicBool>,
    thread: Option<std::thread::JoinHandle<()>>,
}
impl crate::control::Interrupt for Watcher {
    fn start(&mut self) -> Result<(), String> {
        if self.thread.is_some() {
            return Ok(());
        }
        let mut source = Source::open(crate::display::detect(&|k| std::env::var(k).ok()))?;
        let (stop, activity, running) = (
            self.stop.clone(),
            self.activity.clone(),
            self.running.clone(),
        );
        running.store(true, Ordering::Release);
        self.thread = Some(
            std::thread::Builder::new()
                .name("freefall-interrupt".into())
                .spawn(move || {
                    let mut state = State::default();
                    while running.load(Ordering::Acquire) {
                        let result = source.drain(|esc| {
                            let now = Instant::now();
                            if state
                                .activity
                                .is_none_or(|t| now.duration_since(t) >= Duration::from_millis(50))
                            {
                                activity.store(true, Ordering::Release);
                            }
                            state.feed(esc, now);
                            if state.stopped {
                                stop.store(true, Ordering::Release);
                                state = State::default();
                            }
                        });
                        if result.is_err() {
                            stop.store(true, Ordering::Release);
                            break;
                        }
                        std::thread::sleep(Duration::from_millis(5));
                    }
                })
                .map_err(|_| "Cannot start interrupt monitor")?,
        );
        Ok(())
    }
    fn stop_requested(&mut self) -> bool {
        self.stop.swap(false, Ordering::AcqRel)
    }
    fn user_activity(&mut self) -> bool {
        self.activity.swap(false, Ordering::AcqRel)
    }
    fn stop(&mut self) {
        self.running.store(false, Ordering::Release);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
        self.stop.store(false, Ordering::Release);
        self.activity.store(false, Ordering::Release);
    }
}
impl Drop for Watcher {
    fn drop(&mut self) {
        crate::control::Interrupt::stop(self);
    }
}
