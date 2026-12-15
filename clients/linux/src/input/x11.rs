use super::{Action, Sink};
use x11rb::{
    connection::Connection,
    protocol::{Event, xinput as xi, xproto::*, xtest},
    rust_connection::RustConnection,
};

pub struct X11 {
    conn: RustConnection,
    root: Window,
    size: (u16, u16),
    synthetic: Vec<u16>,
}

type Error = Box<dyn std::error::Error>;
impl X11 {
    pub fn open(monitor: bool) -> Result<Self, Error> {
        Self::connect(None, monitor)
    }
    fn connect(display: Option<&str>, monitor: bool) -> Result<Self, Error> {
        let (conn, index) = x11rb::connect(display)?;
        let screen = &conn.setup().roots[index];
        let root = screen.root;
        let size = (screen.width_in_pixels, screen.height_in_pixels);
        let mut synthetic = Vec::new();
        if monitor {
            xi::xi_query_version(&conn, 2, 1)?.reply()?;
            let mask = xi::XIEventMask::RAW_KEY_PRESS
                | xi::XIEventMask::RAW_BUTTON_PRESS
                | xi::XIEventMask::RAW_MOTION;
            xi::xi_select_events(
                &conn,
                root,
                &[xi::EventMask {
                    deviceid: 1,
                    mask: vec![mask],
                }],
            )?
            .check()?;
            for d in xi::xi_query_device(&conn, 0u16)?.reply()?.infos {
                if d.name.starts_with(b"Virtual core XTEST ") {
                    synthetic.push(d.deviceid);
                }
            }
        } else {
            xtest::get_version(&conn, 2, 2)?.reply()?;
        }
        Ok(Self {
            conn,
            root,
            size,
            synthetic,
        })
    }

    pub fn keymap(&self) -> Result<[u8; 32], Error> {
        Ok(self.conn.query_keymap()?.reply()?.keys)
    }

    pub fn poll(&self) -> Result<Option<bool>, Error> {
        while let Some(ev) = self.conn.poll_for_event()? {
            let (source, escape) = match ev {
                Event::XinputRawKeyPress(k) => (
                    k.sourceid,
                    k.detail == 9 && !k.flags.contains(xi::KeyEventFlags::KEY_REPEAT),
                ),
                Event::XinputRawButtonPress(b) => (b.sourceid, false),
                Event::XinputRawMotion(m) => (m.sourceid, false),
                _ => continue,
            };
            if !self.synthetic.contains(&source) {
                return Ok(Some(escape));
            }
        }
        Ok(None)
    }
    fn inject(&self, action: Action) -> Result<(), Error> {
        let send = |kind, detail, x, y| -> Result<(), Error> {
            xtest::fake_input(&self.conn, kind, detail, 0, self.root, x, y, 0)?.check()?;
            Ok(())
        };
        match action {
            Action::Key(k, d) => send(
                if d {
                    KEY_PRESS_EVENT
                } else {
                    KEY_RELEASE_EVENT
                },
                (k + 8).try_into()?,
                0,
                0,
            ),
            Action::Button(k, d) => send(
                if d {
                    BUTTON_PRESS_EVENT
                } else {
                    BUTTON_RELEASE_EVENT
                },
                match k {
                    272 => 1,
                    273 => 3,
                    274 => 2,
                    _ => return Err("Invalid button".into()),
                },
                0,
                0,
            ),
            Action::Move(x, y)
                if x >= 0.
                    && y >= 0.
                    && x < f64::from(self.size.0)
                    && y < f64::from(self.size.1) =>
            {
                send(
                    MOTION_NOTIFY_EVENT,
                    0,
                    (x as i32).try_into()?,
                    (y as i32).try_into()?,
                )
            }
            Action::Scroll(h, n) => {
                let b = if h { 6 } else { 4 } + u8::from(n > 0);
                send(BUTTON_PRESS_EVENT, b, 0, 0)?;
                send(BUTTON_RELEASE_EVENT, b, 0, 0)
            }
            _ => Err("Invalid X11 input".into()),
        }
    }
}
impl Sink for X11 {
    fn send(&mut self, a: Action) -> Result<(), String> {
        self.inject(a)
            .map_err(|_| "XTest failed. Check the X11 display and coordinates.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::input::driver::{Device, Driver, monitor::Source};
    use freefall_client_core::{backend::Input, plan::PlannedEvent, protocol::Mode};
    use std::{
        io::{BufRead, BufReader},
        process::{Child, Command, Stdio},
        thread,
        time::{Duration, Instant},
    };

    struct Server(Child);
    impl Drop for Server {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }

    #[test]
    #[ignore = "starts an isolated Xvfb and synthesizes two Escape presses there"]
    fn raw_double_escape_stops_running_plan() {
        let mut server = Server(
            Command::new("Xvfb")
                .args([
                    "-displayfd",
                    "1",
                    "-nolisten",
                    "tcp",
                    "-screen",
                    "0",
                    "640x480x24",
                ])
                .stdout(Stdio::piped())
                .spawn()
                .unwrap(),
        );
        let mut number = String::new();
        BufReader::new(server.0.stdout.take().unwrap())
            .read_line(&mut number)
            .unwrap();
        let display = format!(":{}", number.trim().parse::<u16>().unwrap());
        assert!(server.0.try_wait().unwrap().is_none());
        assert_ne!(std::env::var("DISPLAY").ok().as_ref(), Some(&display));
        let mut sender = X11::connect(Some(&display), false).unwrap();
        sender.send(Action::Key(29, true)).unwrap();
        let guard = Source::X11(Box::new(X11::connect(Some(&display), true).unwrap()));
        assert!(guard.check_modifiers(&[]).is_err());
        assert!(guard.check_modifiers(&[Action::Key(29, false)]).is_ok());
        sender.send(Action::Key(29, false)).unwrap();
        assert!(guard.check_modifiers(&[]).is_ok());
        let mut listener = X11::connect(Some(&display), true).unwrap();
        // Only this private test listener treats XTest as a second, human keyboard.
        listener.synthetic.clear();
        let live = Driver::watch(Source::X11(Box::new(listener))).unwrap();
        live.lock().unwrap().device = Some(Device {
            sink: Box::new(X11::connect(Some(&display), false).unwrap()),
            releases: vec![],
        });
        let mut driver = Driver::new(crate::display::DisplayServer::X11).unwrap();
        driver.live = Some(live.clone());
        let plan = thread::spawn(move || {
            driver.post(
                &[
                    PlannedEvent::Sleep { ms: 2000 },
                    PlannedEvent::KeyDown { key: "a".into() },
                ],
                Mode::Drive,
                None,
            )
        });
        thread::sleep(Duration::from_millis(40));
        assert!(!plan.is_finished());
        let start = Instant::now();
        for _ in 0..2 {
            sender.send(Action::Key(1, true)).unwrap();
            sender.send(Action::Key(1, false)).unwrap();
        }
        assert!(plan.join().unwrap().is_err());
        loop {
            let state = live.lock().unwrap();
            if state.state.stopped && state.device.is_none() {
                break;
            }
            drop(state);
            assert!(start.elapsed() < Duration::from_millis(300));
            thread::sleep(Duration::from_millis(1));
        }
        eprintln!(
            "XI2 double Escape to plan cancellation and teardown: {:?}",
            start.elapsed()
        );
        assert!(start.elapsed() < Duration::from_millis(300));
    }
}
