use super::{Action, Sink};
use ashpd::desktop::{
    PersistMode, Session,
    remote_desktop::{Axis, DeviceType, KeyState, RemoteDesktop},
    screencast::{CursorMode, Screencast, SourceType},
};
use async_io::Timer;
use futures_lite::future::{block_on, race};
use std::time::{Duration, Instant};

async fn bounded<F: Future<Output = Result<(), ashpd::Error>>>(call: F) -> Result<(), String> {
    race(
        async {
            call.await
                .map_err(|_| "Remote desktop input failed. Check the sharing session.".to_string())
        },
        async {
            Timer::after(Duration::from_millis(80)).await;
            Err("Remote desktop stopped responding".into())
        },
    )
    .await
}

async fn cancelled<T>(stopped: impl Fn() -> bool, start: Instant) -> Result<T, String> {
    loop {
        if stopped() {
            return Err("Stopped while requesting desktop permission".into());
        }
        if start.elapsed() >= Duration::from_secs(50) {
            return Err("Remote desktop permission timed out".into());
        }
        Timer::after(Duration::from_millis(10)).await;
    }
}

struct Monitor {
    node: u32,
    origin: (i32, i32),
    size: (i32, i32),
}
impl Monitor {
    fn local(&self, x: f64, y: f64) -> Option<(u32, f64, f64)> {
        let (x, y) = (x - self.origin.0 as f64, y - self.origin.1 as f64);
        ((0.0..self.size.0 as f64).contains(&x) && (0.0..self.size.1 as f64).contains(&y))
            .then_some((self.node, x, y))
    }
}

pub struct Portal {
    remote: RemoteDesktop<'static>,
    session: Session<'static, RemoteDesktop<'static>>,
    monitors: Vec<Monitor>,
}
impl Portal {
    pub async fn open(stopped: impl Fn() -> bool) -> Result<Self, String> {
        let err = |_| {
            "Remote desktop unavailable or denied. Grant keyboard, pointer and screen sharing, or explicitly choose a fallback.".to_string()
        };
        let start = Instant::now();
        let (remote, session) = race(cancelled(&stopped, start), async {
            let remote = RemoteDesktop::new().await.map_err(err)?;
            let session = remote.create_session().await.map_err(err)?;
            Ok((remote, session))
        })
        .await?;
        let result = race(cancelled(stopped, start), async {
            let devices = DeviceType::Keyboard | DeviceType::Pointer;
            remote
                .select_devices(&session, devices, None, PersistMode::DoNot)
                .await
                .map_err(err)?
                .response()
                .map_err(err)?;
            // The node must belong to this very RemoteDesktop session.
            Screencast::new()
                .await
                .map_err(err)?
                .select_sources(
                    &session,
                    CursorMode::Hidden,
                    SourceType::Monitor.into(),
                    true,
                    None,
                    PersistMode::DoNot,
                )
                .await
                .map_err(err)?
                .response()
                .map_err(err)?;
            let selection = remote
                .start(&session, None)
                .await
                .map_err(err)?
                .response()
                .map_err(err)?;
            if !selection.devices().contains(devices) {
                return Err("Both keyboard and pointer permission are needed".into());
            }
            let monitors: Vec<_> = selection
                .streams()
                .unwrap_or_default()
                .iter()
                .filter_map(|s| {
                    Some(Monitor {
                        node: s.pipe_wire_node_id(),
                        origin: s.position()?,
                        size: s.size()?,
                    })
                })
                .collect();
            if monitors.is_empty() {
                return Err("No monitor with logical coordinates was shared".into());
            }
            Ok(monitors)
        })
        .await;
        if result.is_err() {
            let _ = bounded(session.close()).await;
        }
        Ok(Self {
            remote,
            session,
            monitors: result?,
        })
    }
}
impl Drop for Portal {
    fn drop(&mut self) {
        let _ = block_on(bounded(self.session.close()));
    }
}
impl Sink for Portal {
    fn send(&mut self, event: Action) -> Result<(), String> {
        let state = |down| {
            if down {
                KeyState::Pressed
            } else {
                KeyState::Released
            }
        };
        let s = &self.session;
        let r = &self.remote;
        fn send(call: impl Future<Output = Result<(), ashpd::Error>>) -> Result<(), String> {
            block_on(bounded(call))
        }
        match event {
            Action::Move(x, y) => {
                let (id, x, y) = self
                    .monitors
                    .iter()
                    .find_map(|m| m.local(x, y))
                    .ok_or("Point outside the shared monitors")?;
                send(r.notify_pointer_motion_absolute(s, id, x, y))
            }
            Action::Key(k, d) => send(r.notify_keyboard_keycode(s, k.into(), state(d))),
            Action::Symbol(k, d) => send(r.notify_keyboard_keysym(s, k, state(d))),
            Action::Button(k, d) => send(r.notify_pointer_button(s, k.into(), state(d))),
            Action::Scroll(horizontal, n) => send(r.notify_pointer_axis_discrete(
                s,
                if horizontal {
                    Axis::Horizontal
                } else {
                    Axis::Vertical
                },
                n,
            )),
        }
    }
    fn symbols(&self) -> bool {
        true
    }
}
#[test]
fn logical_monitor_coordinates() {
    let m = Monitor {
        node: 72,
        origin: (-800, 20),
        size: (800, 600),
    };
    assert_eq!(m.local(-700.5, 40.), Some((72, 99.5, 20.)));
    assert_eq!(m.local(0., 40.), None);
    assert_eq!(m.local(-1., 620.), None);
}

#[test]
fn unresponsive_portal_is_bounded() {
    let start = Instant::now();
    assert!(block_on(bounded(std::future::pending())).is_err());
    assert!(start.elapsed() < Duration::from_millis(300));
    assert!(block_on(cancelled::<()>(|| true, start)).is_err());
}
