//! GlobalShortcuts v1. The private bus connection owns the portal session.
use dbus::Path;
use dbus::arg::{PropMap, Variant};
use dbus::blocking::Connection;
use dbus::message::MatchRule;
use freefall_client_core::safety::KillSwitch;
use std::sync::mpsc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const DESKTOP: &str = "org.freedesktop.portal.Desktop";
const ROOT: &str = "/org/freedesktop/portal/desktop";
const GLOBAL: &str = "org.freedesktop.portal.GlobalShortcuts";
const FAILED: &str =
    "Global shortcuts unavailable. Check xdg-desktop-portal-kde and KDE Shortcuts.";
const WAIT: Duration = Duration::from_secs(5);

#[derive(Debug, PartialEq)]
pub(super) enum Event {
    Down,
    Up,
    Stop,
    Closed,
}

#[derive(Default)]
struct Keys {
    talk: bool,
    escape: bool,
    kill: KillSwitch,
}

impl Keys {
    fn change(&mut self, id: &str, down: bool, now: f64) -> Option<Event> {
        match id {
            "talk" if self.talk != down => {
                self.talk = down;
                Some(if down { Event::Down } else { Event::Up })
            }
            "stop" if self.escape != down => {
                self.escape = down;
                if down && self.kill.on_escape(now) {
                    self.talk = false;
                    return Some(Event::Stop);
                }
                None
            }
            _ => None,
        }
    }
}

fn options(items: &[(&str, &str)]) -> PropMap {
    let mut map = PropMap::new();
    for &(key, value) in items {
        map.insert(key.into(), Variant(Box::new(value.to_owned())));
    }
    map
}

fn timestamp() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis()
}

// a(sa{sv}) is decoded dynamically inside the response variant. Never
// substitute preferred_trigger for a compositor assignment.
fn assigned(result: PropMap) -> Result<bool, String> {
    let shortcuts = result
        .get("shortcuts")
        .and_then(|v| v.0.as_iter())
        .ok_or(FAILED)?;
    let mut talk = false;
    let mut stop = false;
    for shortcut in shortcuts {
        let mut fields = shortcut.as_iter().ok_or(FAILED)?;
        let id = fields.next().and_then(|v| v.as_str()).ok_or(FAILED)?;
        let mut props = fields.next().and_then(|v| v.as_iter()).ok_or(FAILED)?;
        let mut description = None;
        let mut trigger = None;
        while let Some(key) = props.next() {
            let value = props.next().ok_or(FAILED)?.as_str();
            match key.as_str() {
                Some("description") => description = value,
                Some("trigger_description") => trigger = value,
                _ => {}
            }
        }
        eprintln!(
            "unix_ms={} id={id:?} description={description:?} trigger_description={trigger:?}",
            timestamp()
        );
        if trigger.is_some_and(|s| !s.trim().is_empty() && !s.trim().eq_ignore_ascii_case("none")) {
            talk |= id == "talk";
            stop |= id == "stop";
        }
    }
    Ok(talk && stop)
}

pub(super) struct Portal {
    bus: Connection,
    owner: String,
}

impl Portal {
    pub(super) fn open() -> Result<Self, String> {
        let bus = Connection::new_session().map_err(|_| FAILED)?;
        let proxy = bus.with_proxy("org.freedesktop.DBus", "/org/freedesktop/DBus", WAIT);
        let (owner,): (String,) = proxy
            .method_call("org.freedesktop.DBus", "GetNameOwner", (DESKTOP,))
            .map_err(|_| FAILED)?;
        Ok(Self { bus, owner })
    }

    fn request(&self, method: &str, args: impl dbus::arg::AppendAll) -> Result<PropMap, String> {
        // Subscribe before calling. Fast portal responses may precede the method reply.
        let rule = MatchRule::new_signal("org.freedesktop.portal.Request", "Response")
            .with_strict_sender(self.owner.clone());
        let (send, recv) = mpsc::channel();
        let token = self
            .bus
            .add_match(rule, move |body: (u32, PropMap), _, msg| {
                let _ = send.send((msg.path().map(|p| p.to_string()), body));
                true
            })
            .map_err(|_| FAILED)?;
        let (path,): (Path<'static>,) = self
            .bus
            .with_proxy(DESKTOP, ROOT, WAIT)
            .method_call(GLOBAL, method, args)
            .map_err(|_| FAILED)?;
        let deadline = Instant::now() + Duration::from_secs(60);
        loop {
            self.bus
                .process(Duration::from_millis(100))
                .map_err(|_| FAILED)?;
            if let Ok((Some(p), (code, result))) = recv.try_recv() {
                if p != path.to_string() {
                    continue;
                }
                self.bus.remove_match(token).map_err(|_| FAILED)?;
                if matches!(method, "BindShortcuts" | "ListShortcuts") {
                    eprintln!("unix_ms={} {method} code={code} results={result:?}", timestamp());
                }
                return match code {
                    0 => Ok(result),
                    1 => Err("Shortcut setup was cancelled in KDE.".into()),
                    _ => Err(FAILED.into()),
                };
            }
            if Instant::now() >= deadline {
                return Err("Shortcut approval timed out. Retry in KDE.".into());
            }
        }
    }

    pub(super) fn process(&self) -> Result<(), String> {
        self.bus
            .process(Duration::from_millis(10))
            .map_err(|_| FAILED)?;
        Ok(())
    }

    pub(super) fn bind(&self, events: mpsc::Sender<Event>) -> Result<(), String> {
        let result = self.request(
            "CreateSession",
            (options(&[
                ("handle_token", "freefall_create"),
                ("session_handle_token", "freefall_voice"),
            ]),),
        )?;
        let handle = result
            .get("session_handle")
            .and_then(|v| v.0.as_str())
            .ok_or(FAILED)?;
        let session = Path::new(handle.to_owned()).map_err(|_| FAILED)?;
        let closed = MatchRule::new_signal("org.freedesktop.portal.Session", "Closed")
            .with_path(session.clone())
            .with_strict_sender(self.owner.clone());
        let send = events.clone();
        self.bus
            .add_match(closed, move |_: (), _, _| {
                let _ = send.send(Event::Closed);
                false
            })
            .map_err(|_| FAILED)?;
        let changed = MatchRule::new_signal("org.freedesktop.DBus", "NameOwnerChanged")
            .with_strict_sender("org.freedesktop.DBus");
        let send = events.clone();
        self.bus
            .add_match(
                changed,
                move |(name, _, _): (String, String, String), _, _| {
                    if name == DESKTOP {
                        let _ = send.send(Event::Closed);
                    }
                    true
                },
            )
            .map_err(|_| FAILED)?;
        let keys = std::sync::Arc::new(std::sync::Mutex::new(Keys {
            kill: KillSwitch::new(),
            ..Default::default()
        }));
        let start = Instant::now();
        for (signal, down) in [("Activated", true), ("Deactivated", false)] {
            let rule = MatchRule::new_signal(GLOBAL, signal)
                .with_path(ROOT)
                .with_strict_sender(self.owner.clone());
            let active = session.clone();
            let state = keys.clone();
            let send = events.clone();
            self.bus
                .add_match(
                    rule,
                    move |(path, id, portal_time, _): (Path, String, u64, PropMap), _, _| {
                        if path == active {
                            eprintln!(
                                "unix_ms={} {signal} id={id:?} portal_timestamp={portal_time}",
                                timestamp()
                            );
                            let now = start.elapsed().as_secs_f64();
                            if let Some(event) = state.lock().unwrap().change(&id, down, now) {
                                if event == Event::Stop {
                                    super::linux::shortcut_stop();
                                }
                                let _ = send.send(event);
                            }
                        }
                        true
                    },
                )
                .map_err(|_| FAILED)?;
        }
        let shortcuts = vec![
            (
                "talk",
                options(&[
                    ("description", "Hold to talk to Freefall"),
                    ("preferred_trigger", "CTRL+space"),
                ]),
            ),
            (
                "stop",
                options(&[
                    ("description", "Stop Freefall (press twice)"),
                    ("preferred_trigger", "Escape"),
                ]),
            ),
        ];
        let bound = self.request(
            "BindShortcuts",
            (
                session.clone(),
                shortcuts,
                "",
                options(&[("handle_token", "freefall_bind")]),
            ),
        );
        let listed = self.request(
            "ListShortcuts",
            (session, options(&[("handle_token", "freefall_list")])),
        );
        let bound = bound.and_then(assigned);
        let listed = listed.and_then(assigned);
        if !bound? || !listed? {
            return Err(
                "Assign Freefall talk and stop keys in KDE System Settings → Shortcuts.".into(),
            );
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_actual_triggers_count() {
        for (trigger, expected) in [
            (None, false),
            (Some(""), false),
            (Some("none"), false),
            (Some("Meta+F8"), true),
        ] {
            let mut talk = options(&[("preferred_trigger", "CTRL+space")]);
            if let Some(value) = trigger {
                talk.extend(options(&[("trigger_description", value)]));
            }
            let shortcuts = vec![
                ("talk".to_owned(), talk),
                ("stop".to_owned(), options(&[("trigger_description", "Esc")])),
            ];
            let mut result = PropMap::new();
            result.insert("shortcuts".into(), Variant(Box::new(shortcuts)));
            assert_eq!(assigned(result), Ok(expected));
        }
    }

    #[test]
    fn edges_and_double_escape() {
        let mut keys = Keys {
            kill: KillSwitch::new(),
            ..Default::default()
        };
        assert_eq!(keys.change("talk", true, 0.), Some(Event::Down));
        assert_eq!(keys.change("talk", true, 0.1), None);
        assert_eq!(keys.change("talk", false, 0.2), Some(Event::Up));
        assert_eq!(keys.change("stop", true, 1.), None);
        assert_eq!(keys.change("stop", true, 1.1), None);
        assert_eq!(keys.change("stop", false, 1.2), None);
        assert_eq!(keys.change("stop", true, 2.1), None);
        assert_eq!(keys.change("stop", false, 2.2), None);
        assert_eq!(keys.change("talk", true, 2.3), Some(Event::Down));
        assert_eq!(keys.change("stop", true, 2.4), Some(Event::Stop));
        assert_eq!(keys.change("talk", false, 2.5), None);
    }

    #[test]
    #[ignore = "may prompt for KDE shortcut consent"]
    fn kde_bind() {
        let portal = Portal::open().unwrap();
        let (send, _recv) = mpsc::channel();
        portal.bind(send).unwrap();
    }
}
