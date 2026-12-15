//! Window metadata only. The accessibility walker never uses window hints
//! as authority to read an application.
use super::{WindowInfo, binding, session, TIMEOUT};
use crate::display::{self, DisplayServer};
use std::{io::Write, path::Path, sync::mpsc};
use x11rb::{connection::Connection as _, protocol::xproto::{AtomEnum, ConnectionExt}};
use zbus::{blocking::Connection, message::Header};

pub(super) fn list() -> Option<Vec<WindowInfo>> {
    let env = |k: &str| std::env::var(k).ok();
    match display::detect(&env) {
        DisplayServer::X11 => x11(),
        DisplayServer::Wayland if env("XDG_CURRENT_DESKTOP")?.split(':')
            .any(|name| name.eq_ignore_ascii_case("KDE")) => {
                kwin(&session().ok()?, Path::new(&env("XDG_RUNTIME_DIR")?))
            }
        // GNOME Shell's restricted Introspect.GetWindows does not reliably
        // supply PID + global origin. Use AT-SPI top-levels there.
        _ => None,
    }
}

fn x11() -> Option<Vec<WindowInfo>> {
    let (conn, screen) = x11rb::connect(None).ok()?;
    read_clients(&conn, conn.setup().roots[screen].root)
}

fn read_clients(conn: &impl x11rb::connection::Connection, root: u32) -> Option<Vec<WindowInfo>> {
    let atom = |name: &[u8]| conn.intern_atom(true, name).ok()?.reply().ok().map(|a| a.atom);
    let clients = atom(b"_NET_CLIENT_LIST")?;
    let pid = atom(b"_NET_WM_PID")?;
    if clients == 0 || pid == 0 { return None; }
    let reply = conn.get_property(false, root, clients, AtomEnum::WINDOW, 0, 4096)
        .ok()?.reply().ok()?;
    if reply.type_ != u32::from(AtomEnum::WINDOW) { return None; }
    let active = atom(b"_NET_ACTIVE_WINDOW").filter(|a| *a != 0).and_then(|a| {
        conn.get_property(false, root, a, AtomEnum::WINDOW, 0, 1)
            .ok()?.reply().ok()?.value32()?.next()
    });
    let mut ids: Vec<_> = reply.value32()?.collect();
    ids.sort_by_key(|id| Some(*id) != active);
    Some(ids.into_iter().filter_map(|id| {
        let property = conn.get_property(false, id, pid, AtomEnum::CARDINAL, 0, 1)
            .ok()?.reply().ok()?;
        if property.type_ != u32::from(AtomEnum::CARDINAL) { return None; }
        let owner = binding(property.value32()?.next()?)?;
        let attrs = conn.get_window_attributes(id).ok()?.reply().ok()?;
        let geometry = conn.get_geometry(id).ok()?.reply().ok()?;
        let origin = conn.translate_coordinates(id, root, 0, 0).ok()?.reply().ok()?;
        Some(WindowInfo {
            owner,
            rect: [origin.dst_x.into(), origin.dst_y.into(), geometry.width.into(), geometry.height.into()],
            on_screen: attrs.map_state == x11rb::protocol::xproto::MapState::VIEWABLE,
        })
    }).collect())
}

struct Reply {
    sender: String,
    tx: mpsc::SyncSender<String>,
}

#[zbus::interface(name = "ai.freefall.Windows")]
impl Reply {
    fn snapshot(&self, rows: &str, #[zbus(header)] header: Header<'_>) {
        if header.sender().map(|n| n.as_str()) == Some(self.sender.as_str()) {
            let _ = self.tx.try_send(rows.to_owned());
        }
    }
}

fn window(row: &str) -> Option<WindowInfo> {
    let mut fields = row.split(',');
    let owner = binding(fields.next()?.parse().ok()?)?;
    let mut rect = [0.0_f64; 4];
    for v in &mut rect {
        *v = fields.next()?.parse().ok()?;
        if !v.is_finite() { return None; }
    }
    if rect[2] <= 0. || rect[3] <= 0. { return None; }
    let on_screen = fields.next()?.parse().ok()?;
    Some(WindowInfo { owner, rect, on_screen })
}

const SCRIPTING: &str = "org.kde.kwin.Scripting";

fn kwin(bus: &Connection, runtime: &Path) -> Option<Vec<WindowInfo>> {
    let sender: String = bus.call_method(Some("org.freedesktop.DBus"), "/org/freedesktop/DBus",
        Some("org.freedesktop.DBus"), "GetNameOwner", &("org.kde.KWin",))
        .ok()?.body().deserialize().ok()?;
    let (tx, rx) = mpsc::sync_channel(1);
    bus.object_server().at("/Windows", Reply { sender: sender.clone(), tx }).ok()?;
    // getWindowInfo lacks pid on Plasma 6. This one-shot script never changes
    // focus or window state. Only numeric geometry, pid and visibility leave KWin.
    let mut file = tempfile::Builder::new().prefix("freefall-").suffix(".js")
        .tempfile_in(runtime).ok()?;
    let script = include_str!("snapshot.js").replace("@DEST@", bus.unique_name()?.as_str());
    file.write_all(script.as_bytes()).ok()?;
    let path = file.path().to_str()?;
    let plugin = file.path().file_name()?.to_str()?;
    let dest = Some(sender.as_str());
    let id: i32 = bus.call_method(dest, "/Scripting", Some(SCRIPTING), "loadScript", &(path, plugin))
        .ok()?.body().deserialize().ok()?;
    if id < 0 { return None; }
    let object = format!("/Scripting/Script{id}");
    let rows = bus.call_method(dest, object.as_str(), Some("org.kde.kwin.Script"), "run", &())
        .ok().and_then(|_| rx.recv_timeout(TIMEOUT).ok());
    let _ = bus.call_method(dest, "/Scripting", Some(SCRIPTING), "unloadScript", &(plugin,));
    Some(rows?.lines().filter_map(window).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn filters_bad_geometry() {
        let pid = std::process::id();
        assert!(window(&format!("{pid},-5,0,100,50,true")).unwrap().on_screen);
        for row in ["0,NaN,1,2,true", "0,0,-1,2,false", "0,0,0,1,true", "0,1"] {
            assert!(window(&format!("{pid},{row}")).is_none());
        }
    }

    #[test]
    #[ignore = "run clients/linux/fixtures/test-atspi.sh"]
    fn x11_fixture() {
        use x11rb::{
            protocol::xproto::{CreateWindowAux, PropMode, WindowClass},
            wrapper::ConnectionExt as _,
        };
        let (conn, screen) = x11rb::connect(None).unwrap();
        let root = conn.setup().roots[screen].root;
        // Use a private parent, never change the real root's EWMH properties.
        let create = |parent, x, y| {
            let id = conn.generate_id().unwrap();
            conn.create_window(0, id, parent, x, y, 100, 80, 0, WindowClass::INPUT_OUTPUT,
                0, &CreateWindowAux::new()).unwrap().check().unwrap();
            conn.map_window(id).unwrap().check().unwrap();
            id
        };
        let parent = create(root, 0, 0);
        let client = create(parent, 12, 14);
        let other = create(parent, 0, 0);
        let set = |id, key: &[u8], kind: AtomEnum, values: &[u32]| {
            let atom = conn.intern_atom(false, key).unwrap().reply().unwrap().atom;
            conn.change_property32(PropMode::REPLACE, id, atom, kind, values)
                .unwrap().check().unwrap();
        };
        let pid = std::process::id();
        set(parent, b"_NET_CLIENT_LIST", AtomEnum::WINDOW, &[other, client]);
        set(parent, b"_NET_ACTIVE_WINDOW", AtomEnum::WINDOW, &[client]);
        set(client, b"_NET_WM_PID", AtomEnum::CARDINAL, &[pid]);
        set(other, b"_NET_WM_PID", AtomEnum::CARDINAL, &[pid]);
        conn.unmap_window(other).unwrap().check().unwrap();
        let windows = read_clients(&conn, parent).unwrap();
        assert_eq!(windows.len(), 2);
        assert_eq!(windows[0].owner, binding(pid).unwrap());
        assert_eq!(windows[0].rect, [12., 14., 100., 80.]);
        assert!(windows[0].on_screen && !windows[1].on_screen);
    }

    #[test]
    #[ignore = "read-only Plasma 6 window snapshot"]
    fn kde_snapshot() {
        let bus = session().unwrap();
        let windows = kwin(&bus, &std::env::current_dir().unwrap()).unwrap();
        let visible = windows.iter().filter(|w| w.on_screen).count();
        println!("KWin windows={} visible={visible}", windows.len());
        assert!(visible > 0);
    }
}
