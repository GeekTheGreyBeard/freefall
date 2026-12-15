//! Synchronous AT-SPI2 backend. Never use the global AT-SPI cache or
//! Properties.GetAll: both can fetch protected data before we know the role.
#![cfg(target_os = "linux")]
use crate::{atspi, proc::ProcProbe};
use freefall_client_core::{
    backend::{Accessibility, AxAction},
    privacy::{AxNode, ProcessProbe, TargetBinding, WindowInfo},
    protocol::AxElement,
};
use std::collections::{HashMap, HashSet};
use std::time::{Duration, Instant};
use zbus::{
    blocking::{Connection, connection::Builder},
    zvariant::{OwnedObjectPath, OwnedValue},
};

const ACCESSIBLE: &str = "org.a11y.atspi.Accessible";
const COMPONENT: &str = "org.a11y.atspi.Component";
const TEXT: &str = "org.a11y.atspi.Text";
const EDIT: &str = "org.a11y.atspi.EditableText";
const ROOT: &str = "/org/a11y/atspi/accessible/root";
const TIMEOUT: Duration = Duration::from_millis(750);
const STALE: &str = "The selected control changed or closed. Refresh the window.";
const UNAVAILABLE: &str = "Cannot reach AT-SPI. Enable desktop accessibility and restart the app.";

type Object = (String, OwnedObjectPath);
type Rect = [i32; 4];

fn session() -> zbus::Result<Connection> {
    Builder::session()?.method_timeout(TIMEOUT).build()
}

fn connect() -> zbus::Result<Connection> {
    let address: String = session()?.call_method(
        Some("org.a11y.Bus"), "/org/a11y/bus", Some("org.a11y.Bus"), "GetAddress", &(),
    )?.body().deserialize()?;
    Builder::address(address.as_str())?.method_timeout(TIMEOUT).build()
}

fn binding(pid: u32) -> Option<TargetBinding> {
    Some(TargetBinding { pid, start_time: ProcProbe.start_time(pid)? })
}

fn owner(bus: &Connection, name: &str) -> Option<TargetBinding> {
    // Well-known names could change owner between resolving and reading.
    if !name.starts_with(':') { return None; }
    let pid = bus.call_method(
        Some("org.freedesktop.DBus"), "/org/freedesktop/DBus",
        Some("org.freedesktop.DBus"), "GetConnectionUnixProcessID", &(name,),
    ).ok()?.body().deserialize().ok()?;
    binding(pid)
}

fn children(bus: &Connection, name: &str, path: &str) -> Option<Vec<Object>> {
    bus.call_method(Some(name), path, Some(ACCESSIBLE), "GetChildren", &())
        .ok()?.body().deserialize().ok()
}

fn apps(bus: &Connection) -> Option<Vec<Object>> {
    children(bus, "org.a11y.atspi.Registry", ROOT)
}

struct Node<'a> {
    bus: &'a Connection,
    name: &'a str,
    path: &'a str,
}

impl Node<'_> {
    fn accessible(&self, method: &str) -> Option<zbus::Message> {
        self.bus.call_method(Some(self.name), self.path, Some(ACCESSIBLE), method, &()).ok()
    }

    // This guard precedes every other operation, including child enumeration.
    fn safe_role(&self) -> Option<String> {
        let code: u32 = self.accessible("GetRole")?.body().deserialize().ok()?;
        if code == 0 || code == 40 { return None; } // ATSPI_ROLE_INVALID or ATSPI_ROLE_PASSWORD_TEXT
        let role: String = self.accessible("GetRoleName")?.body().deserialize().ok()?;
        let role = role.trim().to_ascii_lowercase();
        (!role.is_empty() && !atspi::role(&role).1).then_some(role)
    }

    fn state(&self) -> Option<u32> {
        let states: Vec<u32> = self.accessible("GetState")?.body().deserialize().ok()?;
        states.first().copied()
    }

    fn property(&self, interface: &str, key: &str) -> Option<OwnedValue> {
        self.bus.call_method(Some(self.name), self.path,
            Some("org.freedesktop.DBus.Properties"), "Get", &(interface, key))
            .ok()?.body().deserialize().ok()
    }

    fn string(&self, key: &str) -> String {
        self.property(ACCESSIBLE, key).and_then(|v| String::try_from(v).ok())
            .unwrap_or_default().chars().take(512).collect()
    }

    fn extents(&self) -> Option<Rect> {
        let (x, y, w, h): (i32, i32, i32, i32) = self.bus.call_method(
            Some(self.name), self.path, Some(COMPONENT), "GetExtents", &(0u32,),
        ).ok()?.body().deserialize().ok()?;
        (x != i32::MIN && y != i32::MIN && w > 0 && h > 0).then_some([x, y, w, h])
    }

    fn text(&self) -> Option<String> {
        let count = i32::try_from(self.property(TEXT, "CharacterCount")?).ok()?;
        if count <= 0 { return None; }
        self.bus.call_method(Some(self.name), self.path, Some(TEXT), "GetText",
            &(0i32, count.min(512))).ok()?.body().deserialize().ok()
    }

    fn children(&self) -> impl Iterator<Item = OwnedObjectPath> + '_ {
        children(self.bus, self.name, self.path).unwrap_or_default().into_iter()
            .filter_map(|(name, path)| (name == self.name).then_some(path))
    }
}

fn showing(state: u32) -> bool {
    // SHOWING, VISIBLE, neither DEFUNCT nor ICONIFIED.
    state & ((1 << 25) | (1 << 30)) == (1 << 25) | (1 << 30)
        && state & ((1 << 6) | (1 << 15)) == 0
}

fn enabled(state: u32) -> bool {
    state & ((1 << 8) | (1 << 24)) != 0
}

fn pixels([x, y, w, h]: Rect, [left, top, width, height]: [f64; 4], frame: [u32; 2]) -> [i64; 4] {
    let sx = f64::from(frame[0]) / width;
    let sy = f64::from(frame[1]) / height;
    [(f64::from(x)-left)*sx, (f64::from(y)-top)*sy, f64::from(w)*sx, f64::from(h)*sy]
        .map(|v| v.round().clamp(i32::MIN as f64, i32::MAX as f64) as i64)
}

struct Route {
    owner: TargetBinding,
    name: String,
    paths: Vec<String>,
    role: String,
}

struct Backend {
    bus: Connection,
    routes: HashMap<String, Route>,
}

struct Walk<'a> {
    routes: &'a mut HashMap<String, Route>,
    owner: TargetBinding,
    region: [f64; 4],
    frame: [u32; 2],
    seen: HashSet<(String, String)>,
    deadline: Instant,
}

impl Walk<'_> {
    fn full(&self) -> bool {
        self.seen.len() >= 2048 || Instant::now() >= self.deadline
    }

    fn visit(&mut self, node: Node<'_>, ancestors: &[String]) -> Option<AxNode> {
        if ancestors.len() >= 48 || self.full()
            || !self.seen.insert((node.name.into(), node.path.into())) { return None; }
        let role = node.safe_role()?;
        let kind = atspi::role(&role).0;
        let mut paths = ancestors.to_vec();
        paths.push(node.path.into());
        let mut acc = atspi::Accessible { role_name: role.clone(), ..Default::default() };
        let control = !matches!(kind, "group" | "window");
        if control {
            let state = node.state()?;
            if !showing(state) { return None; }
            acc.rect = pixels(node.extents()?, self.region, self.frame);
            acc.enabled = enabled(state);
            acc.name = node.string("Name");
            acc.description = node.string("Description");
            if kind == "field" { acc.text = node.text(); }
        }
        let mut ax = atspi::to_ax(&acc, self.owner);
        if control {
            let id = format!("{}{}", node.name, node.path);
            self.routes.insert(id.clone(), Route {
                owner: self.owner, name: node.name.into(), paths: paths.clone(), role,
            });
            ax.id = Some(id);
        }
        for path in node.children() {
            if self.full() { break; }
            if let Some(child) = self.visit(Node { path: path.as_str(), ..node }, &paths) {
                ax.children.push(child);
            }
        }
        Some(ax)
    }
}

pub fn new_accessibility() -> Result<Box<dyn Accessibility>, String> {
    let bus = connect().map_err(|_| UNAVAILABLE)?;
    Ok(Box::new(Backend { bus, routes: HashMap::new() }))
}

impl Accessibility for Backend {
    fn tree(&mut self, target: TargetBinding, region: [f64; 4], frame: [u32; 2])
        -> Result<Vec<AxNode>, String>
    {
        self.routes.clear();
        if binding(target.pid) != Some(target) { return Err(STALE.into()); }
        if !region.iter().all(|v| v.is_finite()) || region[2] <= 0.0 || region[3] <= 0.0
            || frame.contains(&0) { return Err("Invalid accessibility frame size.".into()); }
        let mut roots = Vec::new();
        let mut walk = Walk {
            routes: &mut self.routes, owner: target, region, frame, seen: HashSet::new(),
            deadline: Instant::now() + Duration::from_secs(3),
        };
        for (name, path) in apps(&self.bus).ok_or(UNAVAILABLE)? {
            if path.as_str() != ROOT || owner(&self.bus, &name) != Some(target) { continue; }
            if let Some(root) = walk.visit(Node { bus: &self.bus, name: &name, path: ROOT }, &[]) {
                roots.push(root);
            }
        }
        if binding(target.pid) != Some(target) {
            self.routes.clear();
            return Err(STALE.into());
        }
        Ok(roots)
    }

    fn act(&mut self, target: TargetBinding, element: &AxElement, action: &AxAction)
        -> Result<&'static str, String>
    {
        let route = self.routes.get(element.id.as_deref().ok_or(STALE)?).ok_or(STALE)?;
        if target != route.owner || owner(&self.bus, &route.name) != Some(target) {
            return Err(STALE.into());
        }
        // Revalidate every edge from the root. A cached path may now be under
        // a password field, have disappeared, or point to a different role.
        let mut node = Node { bus: &self.bus, name: &route.name, path: ROOT };
        for path in route.paths.iter().skip(1) {
            node.safe_role().ok_or(STALE)?;
            if !node.children().any(|p| p.as_str() == path) { return Err(STALE.into()); }
            node.path = path;
        }
        if node.safe_role().as_ref() != Some(&route.role)
            || atspi::role(&route.role).0 != element.role
        {
            return Err(STALE.into());
        }
        let state = node.state().ok_or(STALE)?;
        if !showing(state) || !enabled(state) || binding(target.pid) != Some(target) {
            return Err(STALE.into());
        }
        let call = |reply: zbus::Result<zbus::Message>, via| {
            match reply.and_then(|m| m.body().deserialize::<bool>()) {
                Ok(true) => Ok(via),
                _ => Err("The app did not confirm the accessibility action.".to_string()),
            }
        };
        let dest = Some(node.name);
        match action {
            AxAction::Press => call(self.bus.call_method(dest, node.path,
                Some("org.a11y.atspi.Action"), "DoAction", &(0i32,)), "ax-press"),
            AxAction::Focus => call(self.bus.call_method(dest, node.path,
                Some(COMPONENT), "GrabFocus", &()), "ax-focus"),
            AxAction::Insert(text) => {
                if element.role != "field" || state & (1 << 7) == 0 {
                    return Err("Select an editable text field.".into());
                }
                let caret = node.property(TEXT, "CaretOffset").and_then(|v| i32::try_from(v).ok());
                if let Some(pos) = caret.filter(|p| *p >= 0) {
                    // ATK takes a UTF-8 byte length, although the caret counts characters.
                    return call(self.bus.call_method(dest, node.path, Some(EDIT), "InsertText",
                        &(pos, text.as_str(), text.len() as i32)), "ax-insert");
                }
                // Never overwrite existing text or retry an ambiguous write.
                if node.property(TEXT, "CharacterCount").and_then(|v| i32::try_from(v).ok()) == Some(0) {
                    return call(self.bus.call_method(dest, node.path, Some(EDIT), "SetTextContents",
                        &(text.as_str(),)), "ax-value");
                }
                Err("The app did not provide a text insertion point.".into())
            }
        }
    }
}

#[path = "windows/mod.rs"]
mod windows;

pub fn list_windows() -> Vec<WindowInfo> {
    if let Some(windows) = windows::list() { return windows; }
    let Ok(bus) = connect() else { return Vec::new() };
    let mut windows = Vec::new();
    for (name, path) in apps(&bus).unwrap_or_default() {
        let Some(owner) = owner(&bus, &name) else { continue };
        let app = Node { bus: &bus, name: &name, path: path.as_str() };
        if app.path != ROOT || app.safe_role().as_deref() != Some("application") { continue; }
        for path in app.children() {
            let win = Node { path: path.as_str(), ..app };
            if !matches!(win.safe_role().as_deref(), Some("frame" | "dialog" | "window")) { continue; }
            if let (Some(state), Some(rect)) = (win.state(), win.extents()) {
                windows.push(WindowInfo { owner, rect: rect.map(f64::from), on_screen: showing(state) });
            }
        }
    }
    windows
}

#[cfg(test)]
mod tests {
    use super::*;
    use freefall_client_core::privacy::element_table;
    use std::{process::{Child, Command}, thread::sleep};

    #[test]
    fn scales_with_negative_origin() {
        assert_eq!(pixels([-1900, 30, 10, 20], [-1920., 10., 100., 100.], [200, 150]),
            [40, 30, 20, 30]);
    }

    fn wait_for_window(target: TargetBinding, deadline: Instant) -> [f64; 4] {
        loop {
            assert_eq!(binding(target.pid), Some(target), "test app exited");
            if let Some(window) = list_windows().into_iter().find(|w| w.owner == target && w.on_screen) {
                return window.rect;
            }
            assert!(Instant::now() < deadline, "no visible window registered for the test app");
            sleep(Duration::from_millis(100));
        }
    }

    #[test]
    #[ignore = "read-only check on an existing Kate or Dolphin process"]
    fn qt_read_only() {
        let pid = std::env::var("FREEFALL_QT_PID").unwrap().parse().unwrap();
        let process = std::fs::read_to_string(format!("/proc/{pid}/comm")).unwrap();
        assert!(matches!(process.trim(), "kate" | "dolphin"));
        let target = binding(pid).unwrap();
        let region = wait_for_window(target, Instant::now() + Duration::from_secs(7));
        let frame = [region[2] as u32, region[3] as u32];
        let tree = new_accessibility().unwrap().tree(target, region, frame).unwrap();
        let (table, _) = element_table(&tree, target, frame);
        println!("{} read-only ax.elements count={} frame={frame:?}", process.trim(), table.len());
        assert!(!table.is_empty());
    }

    struct Fixture(Child);
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }

    #[test]
    #[ignore = "run clients/linux/fixtures/test-atspi.sh"]
    fn gtk_fixture() {
        let mut ax = new_accessibility().unwrap();
        let child = Fixture(Command::new("/usr/bin/python3")
            .arg(concat!(env!("CARGO_MANIFEST_DIR"), "/fixtures/atspi_gtk.py")).spawn().unwrap());
        let target = binding(child.0.id()).unwrap();
        let deadline = Instant::now() + Duration::from_secs(7);
        let region = wait_for_window(target, deadline);
        let frame = [region[2] as u32, region[3] as u32];
        let stale = TargetBinding { start_time: target.start_time + 1, ..target };
        assert!(ax.tree(stale, region, frame).is_err());
        let mut read = || {
            let tree = ax.tree(target, region, frame).unwrap();
            element_table(&tree, target, frame).0
        };
        let table = loop {
            let table = read();
            if table.len() >= 3 { break table; }
            assert!(Instant::now() < deadline, "fixture missing or incomplete");
            sleep(Duration::from_millis(100));
        };
        assert_eq!(table.len(), 3, "protected descendant must be absent");
        assert_eq!(table.iter().filter(|e| e.role == "field").count(), 1);
        assert!(!table.iter().any(|e| e.title.as_deref() == Some("Excluded field")
            || e.value.as_deref() == Some("excluded-fixture-content")));
        let field = table.iter().find(|e| e.title.as_deref() == Some("Fixture input")).unwrap();
        let button = table.iter().find(|e| e.title.as_deref() == Some("Fixture button")).unwrap();
        assert!(ax.act(stale, field, &AxAction::Focus).is_err());
        assert_eq!(ax.act(target, field, &AxAction::Focus).unwrap(), "ax-focus");
        assert_eq!(ax.act(target, field, &AxAction::Insert("héllo".into())).unwrap(), "ax-insert");
        let pointer = || {
            use x11rb::{connection::Connection, protocol::xproto::ConnectionExt};
            if crate::display::detect(&|k| std::env::var(k).ok()) != crate::display::DisplayServer::X11 {
                return None;
            }
            let (conn, screen) = x11rb::connect(None).unwrap();
            let pos = conn.query_pointer(conn.setup().roots[screen].root).unwrap().reply().unwrap();
            Some((pos.root_x, pos.root_y))
        };
        let before = pointer();
        assert_eq!(ax.act(target, button, &AxAction::Press).unwrap(), "ax-press");
        sleep(Duration::from_millis(150));
        assert_eq!(before, pointer());
        let after = element_table(&ax.tree(target, region, frame).unwrap(), target, frame).0;
        assert!(after.iter().any(|e| e.title.as_deref() == Some("Pressed")));
        assert!(after.iter().any(|e| e.value.as_deref() == Some("héllo")));
        let protect = after.iter().find(|e| e.title.as_deref() == Some("Protect input")).unwrap();
        assert_eq!(ax.act(target, protect, &AxAction::Press).unwrap(), "ax-press");
        sleep(Duration::from_millis(150));
        // The same object path is now protected. Do not refresh the routes
        // before attempting the stale action: act itself must reject it.
        assert!(ax.act(target, field, &AxAction::Focus).is_err());
        let hidden = element_table(&ax.tree(target, region, frame).unwrap(), target, frame).0;
        assert!(!hidden.iter().any(|e| e.role == "field"));
        println!("GTK ax.elements={} password omitted, stale owner rejected, focus/insert/press verified", table.len());
    }
}
