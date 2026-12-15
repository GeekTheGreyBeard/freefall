#[path = "fallback.rs"]
mod fallback;
#[path = "keys.rs"]
mod keys;
#[path = "monitor.rs"]
pub mod monitor;
#[path = "portal.rs"]
mod portal;
#[path = "x11.rs"]
mod x11;

use crate::display::DisplayServer;
use freefall_client_core::{
    backend::Input, lines::Button, plan::PlannedEvent as E, privacy::TargetBinding, protocol::Mode,
};
use std::{
    sync::{Arc, Mutex},
    thread,
    time::{Duration, Instant},
};

#[derive(Debug, Copy, Clone, PartialEq)]
enum Action {
    Move(f64, f64),
    Key(u16, bool),
    Symbol(i32, bool),
    Button(u16, bool),
    Scroll(bool, i32),
}
impl Action {
    fn release(self) -> Option<Self> {
        match self {
            Self::Key(k, true) => Some(Self::Key(k, false)),
            Self::Button(b, true) => Some(Self::Button(b, false)),
            Self::Symbol(s, true) => Some(Self::Symbol(s, false)),
            _ => None,
        }
    }
}
trait Sink: Send {
    fn send(&mut self, a: Action) -> Result<(), String>;
    fn symbols(&self) -> bool {
        false
    }
}
struct Device {
    sink: Box<dyn Sink>,
    releases: Vec<Action>,
}
impl Device {
    fn release_all(&mut self) {
        while let Some(a) = self.releases.pop() {
            let _ = self.sink.send(a);
        }
    }
    fn emit(&mut self, a: Action) -> Result<(), String> {
        if let Some(up) = a.release() {
            if self.releases.contains(&up) {
                return Ok(());
            }
            self.releases.push(up);
        } else if matches!(a, Action::Key(..) | Action::Button(..) | Action::Symbol(..))
            && !self.releases.contains(&a)
        {
            return Ok(());
        }
        self.sink.send(a)?;
        self.releases.retain(|e| *e != a);
        Ok(())
    }
}
impl Drop for Device {
    fn drop(&mut self) {
        self.release_all();
    }
}

#[derive(Default)]
struct Live {
    state: monitor::State,
    source: Option<monitor::Source>,
    device: Option<Device>,
}
impl Live {
    // Drain on the posting thread too, so a rapid batch cannot outrun the poller.
    fn poll(&mut self) {
        if let Some(source) = &mut self.source {
            if source
                .drain(|esc| self.state.feed(esc, Instant::now()))
                .is_err()
            {
                self.state.stopped = true;
            }
        }
    }
}

pub struct Driver {
    server: DisplayServer,
    backend: &'static str,
    live: Option<Arc<Mutex<Live>>>,
}
impl Driver {
    pub fn new(server: DisplayServer) -> Result<Self, String> {
        let backend = match server {
            DisplayServer::None => return Err("No graphical session".into()),
            DisplayServer::X11 => "xtest",
            DisplayServer::Wayland => match std::env::var("FREEFALL_INPUT_BACKEND").as_deref() {
                Ok("uinput") => "uinput",
                Ok("ydotool") => "ydotool",
                Err(_) | Ok("portal") => "portal-remote-desktop",
                _ => return Err("Choose portal, uinput or ydotool for Wayland input".into()),
            },
        };
        Ok(Self {
            server,
            backend,
            live: None,
        })
    }
    fn watch(source: monitor::Source) -> Result<Arc<Mutex<Live>>, String> {
        let live = Arc::new(Mutex::new(Live {
            source: Some(source),
            ..Live::default()
        }));
        let weak = Arc::downgrade(&live);
        thread::Builder::new()
            .name("freefall-takeover".into())
            .spawn(move || {
                while let Some(shared) = weak.upgrade() {
                    {
                        let mut l = shared.lock().unwrap();
                        l.poll();
                        if l.state.check().is_err() {
                            if let Some(d) = &mut l.device {
                                d.release_all();
                            }
                        }
                        if l.state.stopped {
                            l.device = None;
                            break;
                        }
                    }
                    drop(shared);
                    thread::sleep(Duration::from_millis(5));
                }
            })
            .map_err(|_| "Cannot start input monitor")?;
        Ok(live)
    }
    fn start(&mut self) -> Result<(), String> {
        if self.live.is_some() {
            return Ok(());
        }
        let source = monitor::Source::open(self.server)?;
        let live = Self::watch(source)?;
        // Keep a failed or cancelled permission request latched. Never silently
        // reopen a session after a stop or start a second picker for a key-up.
        self.live = Some(live.clone());
        let sink: Box<dyn Sink> = match self.backend {
            "xtest" => Box::new(x11::X11::open(false).map_err(|_| "Enable XTest for X11 input")?),
            "uinput" => Box::new(
                fallback::Uinput::open()
                    .map_err(|_| "Check /dev/uinput access and KScreen geometry")?,
            ),
            "ydotool" => Box::new(fallback::Ydotool),
            _ => Box::new(futures_lite::future::block_on(portal::Portal::open(
                || live.lock().unwrap().state.stopped,
            ))?),
        };
        let consent = if self.backend == "portal-remote-desktop" {
            Self::wait_after_consent(&live)
        } else {
            Ok(())
        };
        let mut current = live.lock().unwrap();
        if current.state.stopped {
            return Err("Stopped during input setup".into());
        }
        current.device = Some(Device {
            sink,
            releases: vec![],
        });
        consent
    }
    // The click granting consent is itself real input. Wait out its quiet
    // period once. Any later activity cancels this plan, including another Esc.
    fn wait_after_consent(live: &Mutex<Live>) -> Result<(), String> {
        let mut current = live.lock().unwrap();
        current.poll();
        let grant_activity = current.state.activity;
        while !current.state.stopped
            && current.state.activity == grant_activity
            && current.state.check().is_err()
        {
            drop(current);
            thread::sleep(Duration::from_millis(5));
            current = live.lock().unwrap();
            current.poll();
        }
        current.state.check()
    }
    fn run(&self, events: &[E]) -> Result<(), String> {
        let live = self.live.as_ref().unwrap();
        let send = |a| {
            let mut l = live.lock().unwrap();
            l.poll();
            l.state.check()?;
            if let (Some(source), Some(device)) = (&l.source, &l.device) {
                if !device.releases.contains(&a) {
                    source.check_modifiers(&device.releases)?;
                }
            }
            l.device.as_mut().ok_or("Input session ended")?.emit(a)
        };
        let symbols = live
            .lock()
            .unwrap()
            .device
            .as_ref()
            .is_some_and(|d| d.sink.symbols());
        for e in events {
            live.lock().unwrap().state.check()?;
            match e {
                E::MouseMove { x, y } if x.is_finite() && y.is_finite() => {
                    send(Action::Move(*x, *y))?
                }
                E::MouseMove { .. } => return Err("Invalid coordinates".into()),
                E::MouseDown { button } | E::MouseUp { button } => send(Action::Button(
                    match button {
                        Button::Left => 272,
                        Button::Right => 273,
                        Button::Middle => 274,
                    },
                    matches!(e, E::MouseDown { .. }),
                ))?,
                E::KeyDown { key } | E::KeyUp { key } => {
                    let down = matches!(e, E::KeyDown { .. });
                    let plus = matches!(key.as_str(), "+" | "plus");
                    if plus && down {
                        send(Action::Key(42, true))?;
                    }
                    send(Action::Key(keys::code(key)?, down))?;
                    if plus && !down {
                        send(Action::Key(42, false))?;
                    }
                }
                E::Unicode { text } => {
                    if !symbols {
                        for c in text.chars() {
                            keys::stroke(c)?;
                        }
                    }
                    for c in text.chars() {
                        if symbols && !c.is_control() {
                            let sym = c as i32 | if c as u32 > 255 { 0x01000000 } else { 0 };
                            send(Action::Symbol(sym, true))?;
                            send(Action::Symbol(sym, false))?;
                        } else {
                            let (k, shift) = keys::stroke(c)?;
                            if shift {
                                send(Action::Key(42, true))?;
                            }
                            send(Action::Key(k, true))?;
                            send(Action::Key(k, false))?;
                            if shift {
                                send(Action::Key(42, false))?;
                            }
                        }
                        thread::sleep(Duration::from_millis(4));
                    }
                }
                E::Scroll { dx, dy } => {
                    for (h, n) in [(true, *dx), (false, *dy)] {
                        for _ in 0..n.unsigned_abs().div_ceil(40).min(100) {
                            send(Action::Scroll(h, n.signum() as i32))?;
                        }
                    }
                }
                E::Sleep { ms } => {
                    let mut left = *ms;
                    while left > 0 {
                        live.lock().unwrap().state.check()?;
                        thread::sleep(Duration::from_millis(left.min(5)));
                        left = left.saturating_sub(5);
                    }
                }
            }
        }
        Ok(())
    }
}
impl Drop for Driver {
    fn drop(&mut self) {
        // The polling thread may still hold an Arc when the helper exits.
        // Finish releasing keys and closing the session on the caller thread.
        if let Some(live) = &self.live {
            let device = live.lock().unwrap().device.take();
            drop(device);
        }
    }
}
impl Input for Driver {
    fn name(&self) -> &'static str {
        "hid-events"
    }
    fn post(
        &mut self,
        events: &[E],
        mode: Mode,
        target: Option<TargetBinding>,
    ) -> Result<&'static str, String> {
        if mode == Mode::DryRun {
            return Ok("dry-run");
        }
        if mode != Mode::Drive || target.is_some() {
            return Err("Use AT-SPI element actions for background or private targets".into());
        }
        if events.is_empty() {
            return Ok("noop");
        }
        self.start()?;
        if let Err(e) = self.run(events) {
            if let Some(d) = &mut self.live.as_ref().unwrap().lock().unwrap().device {
                d.release_all();
            }
            return Err(e);
        }
        Ok("hid-events")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[derive(Default)]
    struct Fake(Arc<Mutex<Vec<Action>>>);
    impl Sink for Fake {
        fn send(&mut self, a: Action) -> Result<(), String> {
            self.0.lock().unwrap().push(a);
            Ok(())
        }
    }
    #[test]
    fn consent_quiet_period_observes_takeover() {
        let live = Arc::new(Mutex::new(Live::default()));
        live.lock().unwrap().state.feed(false, Instant::now());
        let other = live.clone();
        let takeover = thread::spawn(move || {
            thread::sleep(Duration::from_millis(30));
            other.lock().unwrap().state.feed(false, Instant::now());
        });
        let start = Instant::now();
        assert!(Driver::wait_after_consent(&live).unwrap_err().starts_with("Paused"));
        takeover.join().unwrap();
        assert!(start.elapsed() < Duration::from_millis(300));
        let click = Instant::now() - Duration::from_millis(975);
        live.lock().unwrap().state.feed(false, click);
        Driver::wait_after_consent(&live).unwrap();
        assert!(click.elapsed() >= Duration::from_secs(1));
    }

    #[test]
    fn no_device_for_dry_background_or_private() {
        let mut d = Driver::new(DisplayServer::X11).unwrap();
        let e = [E::KeyDown { key: "cmd".into() }];
        assert_eq!(d.post(&e, Mode::DryRun, None), Ok("dry-run"));
        assert!(d.post(&e, Mode::Background, None).is_err());
        assert!(
            d.post(
                &e,
                Mode::Drive,
                Some(TargetBinding {
                    pid: 123,
                    start_time: 1
                })
            )
            .is_err()
        );
        assert!(d.live.is_none());
    }
    #[test]
    fn takeover_cancels_running_plan_and_releases_modifier() {
        for double in [true, false] {
            let mut d = Driver::new(DisplayServer::X11).unwrap();
            let fake = Fake::default();
            let events = fake.0.clone();
            let live = Arc::new(Mutex::new(Live {
                state: monitor::State::default(),
                source: None,
                device: Some(Device {
                    sink: Box::new(fake),
                    releases: vec![],
                }),
            }));
            d.live = Some(live.clone());
            let t = thread::spawn(move || {
                d.post(
                    &[
                        E::KeyDown { key: "cmd".into() },
                        E::Sleep { ms: 1500 },
                        E::MouseDown {
                            button: Button::Left,
                        },
                    ],
                    Mode::Drive,
                    None,
                )
            });
            let start = Instant::now();
            while events.lock().unwrap().is_empty() {
                assert!(start.elapsed() < Duration::from_secs(1));
                thread::sleep(Duration::from_millis(1));
            }
            let now = Instant::now();
            {
                let mut l = live.lock().unwrap();
                l.state.feed(double, now);
                if double {
                    l.state.feed(true, Instant::now());
                }
                assert_eq!(l.state.stopped, double);
            }
            let error = t.join().unwrap().unwrap_err();
            assert!(error.starts_with(if double { "Stopped" } else { "Paused" }));
            eprintln!(
                "double_escape={double}, cancellation and release {:?}",
                now.elapsed()
            );
            assert!(now.elapsed() < Duration::from_millis(300));
            assert_eq!(
                *events.lock().unwrap(),
                [Action::Key(29, true), Action::Key(29, false)]
            );
        }
    }
}
