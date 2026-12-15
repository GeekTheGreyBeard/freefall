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
        let (conn, index) = x11rb::connect(None)?;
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
