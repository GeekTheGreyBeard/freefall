// ------------------------------------------------------------ UI control socket
//
// `freefall-linux --serve-ui` (or `--fake --serve-ui`) serves
// protocol/ui-control.v1.json on a Unix socket: newline-delimited JSON, one
// request/response pair per line plus pushed events after `subscribe`. The UI
// never talks to the brain directly and never posts input itself.
//
// Threads: one accept loop, a reader and a writer per client. The session
// itself (a real brain session or the scripted fake one) runs on the main
// thread, so backends that are not `Send` stay usable; readers talk to it
// through a command channel.

use std::collections::{HashMap, HashSet, VecDeque};
use std::io::{BufRead, BufReader, Write};
use std::net::{SocketAddr, TcpStream};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use freefall_client_core::privacy::{CaptureScope, ProcessProbe, TargetBinding};
use freefall_client_core::protocol::{BrainEvent, ConfirmRequest, Mode, DEFAULT_BRAIN_URL};
use freefall_client_core::session::{Client as BrainClient, ClientConfig, ConfirmHook};
use freefall_client_core::transport::WsTransport;
use serde_json::{json, Value};

/// One line of the control protocol is at most this many bytes.
pub const MAX_LINE: usize = 1 << 20;

/// Where the UI finds the control socket. `FREEFALL_UI_SOCKET` overrides it
/// (tests, and several users on one machine).
pub fn socket_path() -> PathBuf {
    if let Some(p) = std::env::var_os("FREEFALL_UI_SOCKET") {
        return PathBuf::from(p);
    }
    if let Some(dir) = std::env::var_os("XDG_RUNTIME_DIR") {
        return PathBuf::from(dir).join("freefall/control.sock");
    }
    let user = std::env::var("USER").unwrap_or_else(|_| "user".into());
    PathBuf::from(format!("/tmp/freefall-{user}")).join("control.sock")
}

#[derive(Debug, Clone, PartialEq)]
struct ServeArgs {
    fake: bool,
    brain: String,
    text: Option<String>,
    mode: Mode,
    private: Option<String>,
    /// Stop after this long. For smoke tests and demos; None runs until killed.
    exit_after: Option<u64>,
}

const SERVE_USAGE: &str = "usage: freefall-linux --serve-ui [--fake] [--brain URL] [--text TEXT] \
[--mode dry-run|background|drive] [--private APP] [--exit-after SECONDS]";

fn parse_serve_args(args: &[String]) -> Result<ServeArgs, String> {
    let mut a = ServeArgs {
        fake: false,
        brain: DEFAULT_BRAIN_URL.into(),
        text: None,
        mode: Mode::DryRun,
        private: None,
        exit_after: None,
    };
    let mut it = args.iter();
    while let Some(flag) = it.next() {
        let mut value = || it.next().cloned().ok_or(format!("{flag} needs a value"));
        match flag.as_str() {
            "--serve-ui" => {}
            "--fake" => a.fake = true,
            "--brain" => a.brain = value()?,
            "--text" => a.text = Some(value()?),
            "--mode" => a.mode = Mode::parse(&value()?).ok_or("mode is dry-run, background or drive")?,
            "--private" => a.private = Some(value()?),
            "--exit-after" => a.exit_after = Some(value()?.parse().map_err(|_| "exit-after must be a number of seconds")?),
            "--help" | "-h" => return Err(SERVE_USAGE.into()),
            other => return Err(format!("unknown argument {other}\n{SERVE_USAGE}")),
        }
    }
    Ok(a)
}

/// Run `--serve-ui`: bind the socket, serve clients, own the session. Blocks
/// until the process is killed (or `--exit-after` elapses).
pub fn run_serve_ui(args: &[String]) -> i32 {
    match serve(args) {
        Ok(()) => 0,
        Err(e) => {
            eprintln!("{e}");
            2
        }
    }
}

fn serve(args: &[String]) -> Result<(), String> {
    let a = parse_serve_args(args)?;
    let path = socket_path();
    let listener = bind_socket(&path)?;
    let (cmd_tx, cmd_rx) = mpsc::channel();
    // The command sender lives in the server; the receiver stays with the loop.
    let server = Arc::new(Server::new(&a, cmd_tx));
    let accept_server = server.clone();
    thread::spawn(move || accept_loop(listener, accept_server));
    println!("freefall-linux: UI control socket at {} ({})", path.display(), if a.fake { "fake" } else { "real" });
    println!("freefall-linux: {} session, brain {}", session_type(), a.brain);
    let mut lp = Loop {
        server,
        cmd_rx: Arc::new(Mutex::new(cmd_rx)),
        deferred: Arc::new(Mutex::new(VecDeque::new())),
        brain: a.brain.clone(),
        fake: a.fake,
        default_text: a.text.clone(),
        default_private: a.private.clone(),
        running: None,
        deadline: a.exit_after.map(|s| Instant::now() + Duration::from_secs(s)),
    };
    lp.run();
    let _ = std::fs::remove_file(&path);
    Ok(())
}

fn bind_socket(path: &Path) -> Result<UnixListener, String> {
    let dir = path.parent().ok_or("the socket path has no folder")?;
    std::fs::create_dir_all(dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    std::fs::set_permissions(dir, std::fs::Permissions::from_mode(0o700))
        .map_err(|e| format!("cannot protect {}: {e}", dir.display()))?;
    if path.exists() {
        match UnixStream::connect(path) {
            Ok(_) => return Err(format!("another Freefall UI server is already running at {}", path.display())),
            Err(_) => {
                let _ = std::fs::remove_file(path);
            }
        }
    }
    let listener = UnixListener::bind(path).map_err(|e| format!("cannot listen on {}: {e}", path.display()))?;
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600))
        .map_err(|e| format!("cannot protect {}: {e}", path.display()))?;
    Ok(listener)
}

fn session_type() -> &'static str {
    match crate::display::detect(&|k| std::env::var(k).ok()) {
        crate::display::DisplayServer::X11 => "x11",
        crate::display::DisplayServer::Wayland | crate::display::DisplayServer::None => "wayland",
    }
}

// ------------------------------------------------------------------- requests

#[derive(Debug, Clone)]
struct Req {
    id: String,
    method: String,
    params: Value,
}

#[derive(Debug, Clone)]
struct ApiError {
    code: &'static str,
    message: String,
}

impl ApiError {
    fn new(code: &'static str, message: impl Into<String>) -> Self {
        ApiError { code, message: message.into() }
    }
}

type ApiResult = Result<Value, ApiError>;

fn parse_request(line: &str) -> Result<Req, ApiError> {
    let v: Value = serde_json::from_str(line).map_err(|e| ApiError::new("bad_request", format!("Each line must be one JSON object: {e}")))?;
    let obj = v.as_object().ok_or_else(|| ApiError::new("bad_request", "Each line must be one JSON object."))?;
    let id = obj.get("id").and_then(Value::as_str).ok_or_else(|| ApiError::new("bad_request", "The request needs an id."))?;
    let method = obj.get("method").and_then(Value::as_str).ok_or_else(|| ApiError::new("bad_request", "The request needs a method."))?;
    let params = obj.get("params").cloned().unwrap_or_else(|| json!({}));
    if !params.is_object() {
        return Err(ApiError::new("bad_request", "params must be an object."));
    }
    Ok(Req { id: id.to_string(), method: method.to_string(), params })
}

fn str_param(p: &Value, name: &str) -> Result<String, ApiError> {
    p.get(name)
        .and_then(Value::as_str)
        .map(str::to_string)
        .ok_or_else(|| ApiError::new("bad_request", format!("{name} must be a string.")))
}

fn opt_str_param(p: &Value, name: &str) -> Result<Option<String>, ApiError> {
    match p.get(name) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        _ => Err(ApiError::new("bad_request", format!("{name} must be a string."))),
    }
}

fn bool_param(p: &Value, name: &str) -> Result<bool, ApiError> {
    p.get(name)
        .and_then(Value::as_bool)
        .ok_or_else(|| ApiError::new("bad_request", format!("{name} must be true or false.")))
}

#[derive(Default)]
struct Subscription {
    active: bool,
    only: Option<HashSet<String>>,
}

struct Subscriber {
    id: u64,
    tx: Sender<String>,
    sub: Arc<Mutex<Subscription>>,
}

struct Shared {
    fake: bool,
    brain: String,
    provider: Mutex<String>,
    state: Mutex<String>,
    mode: Mutex<String>,
    private_target: Mutex<Option<String>>,
    session: Mutex<Option<String>>,
    settings: Mutex<Settings>,
    confirms: Mutex<HashMap<String, Sender<bool>>>,
    fake_secrets: Mutex<HashSet<String>>,
    ptt_down: Mutex<bool>,
}

struct Server {
    shared: Arc<Shared>,
    clients: Arc<Mutex<Vec<Subscriber>>>,
    cmd_tx: Sender<Cmd>,
    next_client: Mutex<u64>,
    next_session: Mutex<u64>,
    next_confirm: Mutex<u64>,
}

impl Server {
    fn new(a: &ServeArgs, cmd_tx: Sender<Cmd>) -> Self {
        let settings = Settings::load(a.fake);
        let provider = settings.provider.clone();
        let shared = Shared {
            fake: a.fake,
            brain: a.brain.clone(),
            provider: Mutex::new(provider),
            state: Mutex::new("idle".into()),
            mode: Mutex::new(a.mode.as_str().into()),
            private_target: Mutex::new(a.private.clone()),
            session: Mutex::new(None),
            settings: Mutex::new(settings),
            confirms: Mutex::new(HashMap::new()),
            fake_secrets: Mutex::new(HashSet::new()),
            ptt_down: Mutex::new(false),
        };
        Server {
            shared: Arc::new(shared),
            clients: Arc::new(Mutex::new(Vec::new())),
            cmd_tx,
            next_client: Mutex::new(0),
            next_session: Mutex::new(0),
            next_confirm: Mutex::new(0),
        }
    }

    fn broadcast(&self, event: &str, data: Value) {
        let line = json!({"event": event, "data": data}).to_string();
        let clients = self.clients.lock().unwrap();
        for c in clients.iter() {
            let sub = c.sub.lock().unwrap();
            if sub.active && sub.only.as_ref().is_none_or(|s| s.contains(event)) {
                let _ = c.tx.send(line.clone());
            }
        }
    }

    fn set_state(&self, state: &str) {
        *self.shared.state.lock().unwrap() = state.to_string();
        self.broadcast("state", json!({"state": state}));
    }

    fn dispatch(&self, sub: &Arc<Mutex<Subscription>>, req: &Req) -> ApiResult {
        let p = &req.params;
        match req.method.as_str() {
            "hello" => {
                let _client = str_param(p, "client")?;
                let _version = str_param(p, "version")?;
                Ok(json!({
                    "backend_version": env!("CARGO_PKG_VERSION"),
                    "session_type": session_type(),
                    "capabilities": capabilities(self.shared.fake),
                }))
            }
            "subscribe" => {
                let mut s = sub.lock().unwrap();
                s.active = true;
                s.only = match p.get("events") {
                    None | Some(Value::Null) => None,
                    Some(Value::Array(a)) => {
                        let mut set = HashSet::new();
                        for v in a {
                            let name = v.as_str().ok_or_else(|| ApiError::new("bad_request", "events must be strings."))?;
                            if !EVENTS.contains(&name) {
                                return Err(ApiError::new("bad_request", format!("unknown event {name}")));
                            }
                            set.insert(name.to_string());
                        }
                        Some(set)
                    }
                    _ => return Err(ApiError::new("bad_request", "events must be an array of event names.")),
                };
                Ok(json!({}))
            }
            "status" => Ok(json!({
                "state": self.shared.state.lock().unwrap().clone(),
                "mode": self.shared.mode.lock().unwrap().clone(),
                "private_target": self.shared.private_target.lock().unwrap().clone(),
                "brain": if brain_up(&self.shared.brain) { "up" } else { "down" },
                "provider": self.shared.provider.lock().unwrap().clone(),
            })),
            "doctor" => Ok(json!({"checks": self.doctor_checks()})),
            "permissions.request" => {
                let kind = str_param(p, "kind")?;
                if !PERMISSIONS.contains(&kind.as_str()) {
                    return Err(ApiError::new("bad_request", format!("unknown permission {kind}")));
                }
                if self.shared.fake {
                    return Ok(json!({"granted": true, "detail": "Fake mode: every permission is granted."}));
                }
                Ok(json!({"granted": false, "detail": permission_hint(&kind)}))
            }
            "session.start" => {
                let mode = Mode::parse(&str_param(p, "mode")?)
                    .ok_or_else(|| ApiError::new("bad_request", "mode is dry-run, background or drive."))?;
                let text = opt_str_param(p, "text")?;
                let private_app = opt_str_param(p, "private_app")?;
                self.ask(|reply| Cmd::Start { text, mode, private_app, reply }).map(|id| json!({"session_id": id}))
            }
            "session.stop" => self.ask(|reply| Cmd::Stop { reply }).map(|_| json!({})),
            "ptt.down" | "ptt.up" => {
                let down = req.method == "ptt.down";
                *self.shared.ptt_down.lock().unwrap() = down;
                let _ = self.cmd_tx.send(Cmd::Ptt { down });
                Ok(json!({}))
            }
            "live.start" => self.ask(|reply| Cmd::Live { start: true, reply }).map(|_| json!({})),
            "live.stop" => self.ask(|reply| Cmd::Live { start: false, reply }).map(|_| json!({})),
            "confirm.reply" => {
                let confirm_id = str_param(p, "confirm_id")?;
                let approved = bool_param(p, "approved")?;
                self.ask(|reply| Cmd::Confirm { confirm_id, approved, reply }).map(|_| json!({}))
            }
            "task.action" => {
                let task_id = str_param(p, "task_id")?;
                let action = str_param(p, "action")?;
                if !["activate", "dismiss", "finish"].contains(&action.as_str()) {
                    return Err(ApiError::new("bad_request", "action is activate, dismiss or finish."));
                }
                self.ask(|reply| Cmd::Task { task_id, action, reply }).map(|_| json!({}))
            }
            "settings.get" => {
                let settings = self.shared.settings.lock().unwrap();
                let key = opt_str_param(p, "key")?;
                Ok(json!({ "settings": settings.get(key.as_deref())? }))
            }
            "settings.set" => {
                let key = str_param(p, "key")?;
                let value = str_param(p, "value")?;
                let mut settings = self.shared.settings.lock().unwrap();
                settings.set(&key, &value)?;
                if !self.shared.fake {
                    settings.save().map_err(|e| ApiError::new("internal", e))?;
                }
                if key == "provider" {
                    *self.shared.provider.lock().unwrap() = settings.provider.clone();
                }
                Ok(json!({ "settings": settings.get(None)? }))
            }
            "secrets.set" => {
                let name = secret_name(p)?;
                let value = str_param(p, "value")?;
                let present = self.secret_set(&name, &value)?;
                Ok(json!({ "present": present }))
            }
            "secrets.has" => {
                let name = secret_name(p)?;
                Ok(json!({ "present": self.secret_has(&name)? }))
            }
            "apps.list" => Ok(json!({ "apps": list_apps(self.shared.fake) })),
            other => Err(ApiError::new("unknown_method", format!("unknown method {other}"))),
        }
    }

    fn ask<T>(&self, build: impl FnOnce(Sender<Result<T, String>>) -> Cmd) -> Result<T, ApiError> {
        let (tx, rx) = mpsc::channel();
        self.cmd_tx
            .send(build(tx))
            .map_err(|_| ApiError::new("internal", "the session loop is not running"))?;
        rx.recv_timeout(Duration::from_secs(10))
            .map_err(|_| ApiError::new("internal", "the session did not answer in time"))?
            .map_err(|e| ApiError::new("not_ready", e))
    }

    fn doctor_checks(&self) -> Vec<Value> {
        let mut out = Vec::new();
        let st = crate::display::detect(&|k| std::env::var(k).ok());
        out.push(if st == crate::display::DisplayServer::None {
            check("session", "Graphical session", "fail", Some("Log in to a KDE, GNOME or X11 desktop session."))
        } else {
            check("session", "Graphical session", "ok", None)
        });
        out.push(if brain_up(&self.shared.brain) {
            check("brain", "Freefall brain", "ok", None)
        } else {
            check("brain", "Freefall brain", "fail", Some("Start it: freefall serve (or let the app start it)."))
        });
        let at_spi = std::env::var("AT_SPI_BUS").is_ok()
            || std::env::var_os("XDG_RUNTIME_DIR").is_some_and(|d| Path::new(&d).join("at-spi/bus_0").exists());
        out.push(if at_spi {
            check("accessibility", "Accessibility (AT-SPI)", "ok", None)
        } else {
            check("accessibility", "Accessibility (AT-SPI)", "warn", Some("Turn on Settings > Accessibility > Screen reader so apps expose their elements."))
        });
        out.push(if secret_tool() {
            check("secrets", "Secret Service (KWallet)", "ok", None)
        } else {
            check("secrets", "Secret Service (KWallet)", "warn", Some("Install libsecret-tools (secret-tool) to save API keys."))
        });
        out.push(check("voice", "Microphone and push-to-talk", "warn", Some("Checked when you start voice.")));
        out.push(check("screencast", "Screen sharing", "warn", Some("KDE asks for permission the first time Freefall captures the screen.")));
        out
    }

    fn secret_has(&self, name: &str) -> Result<bool, ApiError> {
        if self.shared.fake {
            return Ok(self.shared.fake_secrets.lock().unwrap().contains(name));
        }
        let out = Command::new("secret-tool")
            .args(["lookup", "service", SECRET_SERVICE, "account", name])
            .stdin(Stdio::null())
            .output()
            .map_err(|_| ApiError::new("unsupported", "secret-tool is not installed; install libsecret-tools."))?;
        // The value is never returned or logged: only whether there is one.
        Ok(out.status.success() && !out.stdout.iter().all(u8::is_ascii_whitespace))
    }

    fn secret_set(&self, name: &str, value: &str) -> Result<bool, ApiError> {
        if self.shared.fake {
            self.shared.fake_secrets.lock().unwrap().insert(name.to_string());
            return Ok(true);
        }
        let mut child = Command::new("secret-tool")
            .args(["store", "--label=Freefall", "service", SECRET_SERVICE, "account", name])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| ApiError::new("unsupported", "secret-tool is not installed; install libsecret-tools."))?;
        if let Some(mut stdin) = child.stdin.take() {
            stdin
                .write_all(value.as_bytes())
                .map_err(|_| ApiError::new("internal", "could not write to the Secret Service."))?;
        }
        let status = child.wait().map_err(|_| ApiError::new("internal", "the Secret Service did not answer."))?;
        Ok(status.success())
    }
}

const EVENTS: &[&str] = &[
    "state", "transcript", "say", "label", "pointer.cue", "ink", "confirm.request", "task", "permission.needed", "error",
];
const PERMISSIONS: &[&str] = &["screencast", "remote_desktop", "global_shortcuts", "accessibility", "microphone"];
const SECRET_SERVICE: &str = "ai.freefall.app";

fn capabilities(fake: bool) -> Vec<&'static str> {
    if fake {
        vec!["capture", "input", "accessibility", "voice", "interrupt", "live", "private"]
    } else {
        // Seams announce themselves as their backends land; the socket itself
        // and the session bridge are always there.
        vec!["live"]
    }
}

fn permission_hint(kind: &str) -> &'static str {
    match kind {
        "screencast" => "Screen sharing is granted in the KDE dialog the first time Freefall captures the screen.",
        "remote_desktop" => "Remote control is granted in the KDE dialog the first time Freefall moves the pointer.",
        "global_shortcuts" => "The push-to-talk shortcut is set up when voice starts.",
        "accessibility" => "Turn on Settings > Accessibility > Screen reader (AT-SPI) so Freefall can read app elements.",
        "microphone" => "The microphone is checked when voice starts.",
        _ => "Unknown permission.",
    }
}

fn check(id: &str, label: &str, status: &str, fix: Option<&str>) -> Value {
    let mut v = json!({"id": id, "label": label, "status": status});
    if let Some(f) = fix {
        v["fix"] = json!(f);
    }
    v
}

fn secret_name(p: &Value) -> Result<String, ApiError> {
    let name = str_param(p, "name")?;
    let ok = !name.is_empty()
        && name.len() <= 128
        && name.starts_with(|c: char| c.is_ascii_uppercase())
        && name.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == '_');
    if !ok {
        return Err(ApiError::new("bad_request", "name must be an environment variable name like OPENROUTER_API_KEY."));
    }
    Ok(name)
}

fn secret_tool() -> bool {
    Command::new("secret-tool")
        .args(["lookup", "service", SECRET_SERVICE, "account", "__freefall_probe__"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .is_ok()
}

fn list_apps(fake: bool) -> Vec<Value> {
    if fake {
        return vec![
            json!({"pid": 4242, "name": "FixtureApp", "title": "Fake fixture window"}),
            json!({"pid": 4243, "name": "FakeEditor", "title": "untitled.txt"}),
        ];
    }
    let mut seen = HashSet::new();
    let mut apps = Vec::new();
    for w in crate::atspi_dbus::list_windows() {
        if seen.insert(w.owner.pid) {
            apps.push(json!({"pid": w.owner.pid, "name": app_name(w.owner.pid), "title": ""}));
        }
    }
    apps
}

fn app_name(pid: u32) -> String {
    std::fs::read_to_string(format!("/proc/{pid}/comm"))
        .map(|s| s.trim().to_string())
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| format!("pid {pid}"))
}

fn brain_addr(url: &str) -> (String, u16) {
    let rest = url.strip_prefix("ws://").or_else(|| url.strip_prefix("wss://")).unwrap_or(url);
    let authority = rest.split('/').next().unwrap_or(rest);
    match authority.rsplit_once(':') {
        Some((h, p)) => (h.to_string(), p.parse().unwrap_or(8765)),
        None => (authority.to_string(), 8765),
    }
}

fn brain_up(url: &str) -> bool {
    let (host, port) = brain_addr(url);
    let Ok(ip) = host.parse() else { return false };
    TcpStream::connect_timeout(&SocketAddr::new(ip, port), Duration::from_millis(200)).is_ok()
}

// ------------------------------------------------------------------ settings

#[derive(Debug, Clone, PartialEq)]
struct Settings {
    provider: String,
    model: String,
    voice: String,
    shortcut: String,
    mode_default: String,
    private_default: bool,
}

impl Settings {
    fn defaults(fake: bool) -> Self {
        Settings {
            provider: if fake { "fake:demo".into() } else { std::env::var("FREEFALL_PROVIDER").unwrap_or_else(|_| "openrouter".into()) },
            model: String::new(),
            voice: "piper".into(),
            shortcut: "ctrl+space".into(),
            mode_default: "dry-run".into(),
            private_default: false,
        }
    }

    fn path() -> PathBuf {
        let base = std::env::var_os("XDG_CONFIG_HOME")
            .map(PathBuf::from)
            .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".config")))
            .unwrap_or_else(|| PathBuf::from("."));
        base.join("freefall/settings.json")
    }

    fn load(fake: bool) -> Self {
        let mut s = Self::defaults(fake);
        // Fake mode is for UI development: never read or write the user's real settings.
        if fake {
            return s;
        }
        if let Ok(text) = std::fs::read_to_string(Self::path())
            && let Ok(v) = serde_json::from_str::<Value>(&text)
        {
            for key in KEYS {
                if let Some(val) = v.get(*key).and_then(Value::as_str) {
                    let _ = s.set(key, val);
                }
            }
        }
        s
    }

    fn save(&self) -> Result<(), String> {
        let path = Self::path();
        let dir = path.parent().ok_or("bad settings path")?;
        std::fs::create_dir_all(dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
        let text = serde_json::to_string_pretty(&self.all()).map_err(|e| e.to_string())?;
        let tmp = path.with_extension("json.tmp");
        std::fs::write(&tmp, text).map_err(|e| format!("cannot write {}: {e}", tmp.display()))?;
        std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600))
            .map_err(|e| format!("cannot protect {}: {e}", tmp.display()))?;
        std::fs::rename(&tmp, &path).map_err(|e| format!("cannot replace {}: {e}", path.display()))
    }

    fn all(&self) -> Value {
        json!({
            "provider": self.provider,
            "model": self.model,
            "voice": self.voice,
            "shortcut": self.shortcut,
            "mode_default": self.mode_default,
            "private_default": self.private_default,
        })
    }

    fn get(&self, key: Option<&str>) -> ApiResult {
        let all = self.all();
        match key {
            None => Ok(all),
            Some(k) => all
                .get(k)
                .map(|v| json!({ k: v }))
                .ok_or_else(|| ApiError::new("bad_request", format!("unknown setting {k}"))),
        }
    }

    fn set(&mut self, key: &str, value: &str) -> Result<(), ApiError> {
        match key {
            "provider" => self.provider = value.to_string(),
            "model" => self.model = value.to_string(),
            "voice" => self.voice = value.to_string(),
            "shortcut" => self.shortcut = value.to_string(),
            "mode_default" => {
                if Mode::parse(value).is_none() {
                    return Err(ApiError::new("bad_request", "mode_default is dry-run, background or drive."));
                }
                self.mode_default = value.to_string();
            }
            "private_default" => {
                self.private_default = match value {
                    "true" | "1" | "yes" => true,
                    "false" | "0" | "no" => false,
                    _ => return Err(ApiError::new("bad_request", "private_default is true or false.")),
                }
            }
            other => return Err(ApiError::new("bad_request", format!("unknown setting {other}"))),
        }
        Ok(())
    }
}

const KEYS: &[&str] = &["provider", "model", "voice", "shortcut", "mode_default", "private_default"];

// -------------------------------------------------------------- session loop

enum Cmd {
    Start {
        text: Option<String>,
        mode: Mode,
        private_app: Option<String>,
        reply: Sender<Result<String, String>>,
    },
    Stop {
        reply: Sender<Result<(), String>>,
    },
    Confirm {
        confirm_id: String,
        approved: bool,
        reply: Sender<Result<(), String>>,
    },
    Task {
        task_id: String,
        action: String,
        reply: Sender<Result<(), String>>,
    },
    Ptt {
        down: bool,
    },
    Live {
        start: bool,
        reply: Sender<Result<(), String>>,
    },
    /// Internal: stop the session after the confirm hook saw a Stop request.
    Halt,
}

struct Loop {
    server: Arc<Server>,
    cmd_rx: Arc<Mutex<Receiver<Cmd>>>,
    deferred: Arc<Mutex<VecDeque<Cmd>>>,
    brain: String,
    fake: bool,
    default_text: Option<String>,
    default_private: Option<String>,
    running: Option<Running>,
    deadline: Option<Instant>,
}

enum Running {
    Fake(FakePlan),
    Real(RealRun),
}

struct RealRun {
    client: BrainClient<WsTransport>,
    last_capture: Instant,
}

struct FakePlan {
    steps: VecDeque<(Instant, FakeStep)>,
    done: bool,
}

enum FakeStep {
    Event(&'static str, Value),
    State(&'static str),
    Confirm { text: String, risk: f64 },
    Finish,
}

impl Loop {
    fn run(&mut self) {
        loop {
            if self.deadline.is_some_and(|d| Instant::now() >= d) {
                self.server.set_state("stopped");
                *self.server.shared.session.lock().unwrap() = None;
                return;
            }
            let cmds = self.take_commands();
            for c in cmds {
                self.handle_cmd(c);
            }
            if let Some(mut run) = self.running.take() {
                let keep = match &mut run {
                    Running::Fake(p) => {
                        p.tick(&self.server);
                        !p.done
                    }
                    Running::Real(r) => self.tick_real(r),
                };
                if keep {
                    self.running = Some(run);
                } else {
                    self.end_session();
                }
            }
            let deferred: Vec<Cmd> = self.deferred.lock().unwrap().drain(..).collect();
            for c in deferred {
                self.handle_cmd(c);
            }
        }
    }

    fn take_commands(&self) -> Vec<Cmd> {
        let rx = self.cmd_rx.lock().unwrap();
        if self.running.is_some() {
            rx.try_iter().collect()
        } else {
            match rx.recv_timeout(Duration::from_millis(250)) {
                Ok(c) => vec![c],
                Err(_) => Vec::new(),
            }
        }
    }

    fn handle_cmd(&mut self, cmd: Cmd) {
        match cmd {
            Cmd::Start { text, mode, private_app, reply } => {
                if self.running.is_some() {
                    let _ = reply.send(Err("A session is already running.".into()));
                    return;
                }
                let started = if self.fake {
                    self.start_fake(text.or_else(|| self.default_text.clone()), mode, private_app.or_else(|| self.default_private.clone()))
                } else {
                    self.start_real(text, mode, private_app)
                };
                match started {
                    Ok(id) => {
                        let _ = reply.send(Ok(id));
                    }
                    Err(e) => {
                        self.server.set_state("error");
                        let _ = reply.send(Err(e));
                    }
                }
            }
            Cmd::Stop { reply } => match self.running.take() {
                Some(mut run) => {
                    if let Running::Real(r) = &mut run {
                        let _ = r.client.stop();
                    }
                    self.end_session();
                    let _ = reply.send(Ok(()));
                }
                None => {
                    let _ = reply.send(Err("No session is running.".into()));
                }
            },
            Cmd::Confirm { confirm_id, approved, reply } => {
                match self.server.shared.confirms.lock().unwrap().remove(&confirm_id) {
                    Some(tx) => {
                        let _ = tx.send(approved);
                        self.server.broadcast("say", json!({"text": if approved { "Approved." } else { "Denied." }}));
                        let _ = reply.send(Ok(()));
                    }
                    None => {
                        let _ = reply.send(Err(format!("No confirmation {confirm_id} is waiting.")));
                    }
                }
            }
            Cmd::Task { task_id, action, reply } => {
                if let Some(Running::Real(r)) = &mut self.running {
                    match r.client.task_action(&action, &json!(task_id)) {
                        Ok(()) => {
                            let _ = reply.send(Ok(()));
                        }
                        Err(e) => {
                            let _ = reply.send(Err(e));
                        }
                    }
                } else {
                    self.server.broadcast("task", json!({"task_id": task_id, "state": action, "title": ""}));
                    let _ = reply.send(Ok(()));
                }
            }
            Cmd::Halt => {
                self.running.take();
                self.end_session();
            }
            Cmd::Ptt { down } => {
                *self.server.shared.ptt_down.lock().unwrap() = down;
                if self.fake {
                    if down {
                        self.server.set_state("listening");
                        self.server.broadcast("transcript", json!({"text": "…", "final": false}));
                    } else {
                        self.server.set_state("idle");
                        self.server.broadcast("transcript", json!({"text": "(fake) push-to-talk released", "final": true}));
                    }
                }
            }
            Cmd::Live { start, reply } => {
                if start {
                    self.server.set_state("listening");
                    let _ = reply.send(Ok(()));
                } else {
                    self.server.set_state("idle");
                    let _ = reply.send(Ok(()));
                }
            }
        }
    }

    fn end_session(&mut self) {
        *self.server.shared.session.lock().unwrap() = None;
        self.server.set_state("idle");
    }

    fn start_fake(&mut self, text: Option<String>, mode: Mode, private: Option<String>) -> Result<String, String> {
        let mut n = self.server.next_session.lock().unwrap();
        *n += 1;
        let id = format!("fake-{}", *n);
        drop(n);
        *self.server.shared.session.lock().unwrap() = Some(id.clone());
        *self.server.shared.mode.lock().unwrap() = mode.as_str().to_string();
        *self.server.shared.private_target.lock().unwrap() = private;
        let task = text.unwrap_or_else(|| "Fake task".into());
        let t0 = Instant::now();
        let mut steps = VecDeque::new();
        steps.push_back((t0, FakeStep::State("listening")));
        steps.push_back((t0 + Duration::from_millis(300), FakeStep::State("thinking")));
        steps.push_back((t0 + Duration::from_millis(600), FakeStep::Event("say", json!({"text": format!("Fake plan for: {task}")}))));
        steps.push_back((t0 + Duration::from_millis(800), FakeStep::Event("label", json!({"text": "Step 1 of 3"}))));
        steps.push_back((t0 + Duration::from_millis(1000), FakeStep::Event("pointer.cue", json!({"display": 1, "x": 640, "y": 400, "label": "Search", "kind": "click"}))));
        steps.push_back((t0 + Duration::from_millis(1200), FakeStep::Event("task", json!({"task_id": "fake-1", "state": "running", "title": task}))));
        steps.push_back((t0 + Duration::from_millis(1500), FakeStep::Event("ink", json!({"shapes": [{"kind": "circle", "x": 640, "y": 400, "r": 32}]}))));
        steps.push_back((t0 + Duration::from_millis(1800), FakeStep::Confirm { text: "Open the fixture window?".into(), risk: 0.2 }));
        steps.push_back((t0 + Duration::from_millis(2600), FakeStep::State("acting")));
        steps.push_back((t0 + Duration::from_millis(3000), FakeStep::Event("say", json!({"text": "Done (fake)."}))));
        steps.push_back((t0 + Duration::from_millis(3200), FakeStep::Event("task", json!({"task_id": "fake-1", "state": "done", "title": ""}))));
        steps.push_back((t0 + Duration::from_millis(3400), FakeStep::Finish));
        self.running = Some(Running::Fake(FakePlan { steps, done: false }));
        Ok(id)
    }

    fn start_real(&mut self, text: Option<String>, mode: Mode, private: Option<String>) -> Result<String, String> {
        // Connect first: a missing brain must fail before any portal dialog.
        let transport = WsTransport::connect(&self.brain, Duration::from_secs(3))?;
        let backends = crate::real_backends()?;
        let mut cfg = ClientConfig::new(crate::CLIENT_NAME);
        cfg.mode = mode;
        cfg.drive_consent = mode == Mode::Drive;
        if let Some(name) = private {
            let w = crate::atspi_dbus::list_windows()
                .into_iter()
                .find(|w| app_name(w.owner.pid).eq_ignore_ascii_case(&name))
                .ok_or_else(|| format!("No open app named {name}."))?;
            let start = crate::proc::ProcProbe.start_time(w.owner.pid).ok_or_else(|| format!("Cannot read the process start time for {name}."))?;
            cfg.scope = CaptureScope::Private { display: 1, binding: TargetBinding { pid: w.owner.pid, start_time: start }, name };
        }
        cfg.confirm_hook = Some(ConfirmHook(Arc::new(self.confirm_hook())));
        let mut client = BrainClient::new(cfg, transport, backends);
        let created = client.start(Duration::from_secs(3))?;
        let _ = client.capture_once();
        if let Some(t) = text {
            client.send_text(&t)?;
        }
        *self.server.shared.session.lock().unwrap() = Some(created.session.clone());
        *self.server.shared.mode.lock().unwrap() = mode.as_str().to_string();
        self.server.set_state("thinking");
        self.running = Some(Running::Real(RealRun { client, last_capture: Instant::now() }));
        Ok(created.session)
    }

    fn confirm_hook(&self) -> impl Fn(&ConfirmRequest) -> bool + Send + Sync + 'static {
        let server = self.server.clone();
        let cmd_rx = self.cmd_rx.clone();
        let deferred = self.deferred.clone();
        move |req: &ConfirmRequest| {
            server.broadcast("confirm.request", json!({"confirm_id": req.confirm_id, "text": req.summary, "risk": Value::Null}));
            let deadline = Instant::now() + Duration::from_secs(60);
            loop {
                let left = deadline.saturating_duration_since(Instant::now());
                if left.is_zero() {
                    return false; // no answer: deny
                }
                let msg = {
                    let rx = cmd_rx.lock().unwrap();
                    rx.recv_timeout(left.min(Duration::from_millis(500)))
                };
                match msg {
                    Ok(Cmd::Confirm { confirm_id, approved, reply }) if confirm_id == req.confirm_id => {
                        let _ = reply.send(Ok(()));
                        return approved;
                    }
                    Ok(Cmd::Stop { reply }) => {
                        let _ = reply.send(Ok(()));
                        deferred.lock().unwrap().push_back(Cmd::Halt);
                        return false;
                    }
                    Ok(other) => deferred.lock().unwrap().push_back(other),
                    Err(_) => continue,
                }
            }
        }
    }

    fn tick_real(&self, r: &mut RealRun) -> bool {
        if r.client.stopped() {
            return false;
        }
        match r.client.pump(Duration::from_millis(50)) {
            Ok(Some(event)) => {
                if std::env::var_os("FREEFALL_UI_DEBUG").is_some() {
                    eprintln!("brain event: {event:?}");
                }
                map_brain_event(&self.server, &event)
            }
            Ok(None) => {}
            Err(e) => {
                if std::env::var_os("FREEFALL_UI_DEBUG").is_some() {
                    eprintln!("brain error: {e}");
                }
                self.server.broadcast("error", json!({"code": "brain", "message": e}));
                return false;
            }
        }
        if r.last_capture.elapsed() >= Duration::from_secs(1) {
            let _ = r.client.capture_once();
            r.last_capture = Instant::now();
        }
        true
    }
}

impl FakePlan {
    fn tick(&mut self, server: &Server) {
        let now = Instant::now();
        while self.steps.front().is_some_and(|(at, _)| *at <= now) {
            let (_, step) = self.steps.pop_front().unwrap();
            match step {
                FakeStep::Event(name, data) => server.broadcast(name, data),
                FakeStep::State(state) => server.set_state(state),
                FakeStep::Confirm { text, risk } => {
                    let mut n = server.next_confirm.lock().unwrap();
                    *n += 1;
                    let id = format!("confirm-{}", *n);
                    drop(n);
                    let (tx, _rx) = mpsc::channel();
                    server.shared.confirms.lock().unwrap().insert(id.clone(), tx);
                    server.broadcast("confirm.request", json!({"confirm_id": id, "text": text, "risk": risk}));
                }
                FakeStep::Finish => {
                    self.done = true;
                }
            }
        }
    }
}

fn map_brain_event(server: &Server, event: &BrainEvent) {
    match event {
        BrainEvent::Say(s) => server.broadcast("say", json!({"text": s.text})),
        BrainEvent::Label(l) => server.broadcast("label", json!({"text": l.label})),
        BrainEvent::TaskUpdated(t) => server.broadcast("task", serde_json::to_value(t).unwrap_or(Value::Null)),
        BrainEvent::Ink(v) => server.broadcast("ink", v.clone()),
        BrainEvent::Error(e) => server.broadcast("error", json!({"code": e.code, "message": e.message})),
        BrainEvent::Commands(c) => {
            for cmd in &c.cmds {
                if let Some(t) = &cmd.target {
                    let kind = match cmd.line.split_whitespace().next().unwrap_or("") {
                        "click" | "double" | "el_press" => "click",
                        "type" | "el_type" => "type",
                        "drag" => "drag",
                        _ => "point",
                    };
                    server.broadcast("pointer.cue", json!({
                        "display": t.display.unwrap_or(1), "x": t.x, "y": t.y,
                        "label": cmd.line, "kind": kind,
                    }));
                }
            }
        }
        BrainEvent::Other(kind) if kind.starts_with("live.") => {
            server.broadcast("state", json!({"state": "listening", "detail": kind}));
        }
        _ => {}
    }
}

fn accept_loop(listener: UnixListener, server: Arc<Server>) {
    for stream in listener.incoming() {
        let Ok(stream) = stream else { continue };
        let id = {
            let mut n = server.next_client.lock().unwrap();
            *n += 1;
            *n
        };
        let (tx, rx) = mpsc::channel::<String>();
        let sub = Arc::new(Mutex::new(Subscription::default()));
        server.clients.lock().unwrap().push(Subscriber { id, tx: tx.clone(), sub: sub.clone() });
        let Ok(write_half) = stream.try_clone() else { continue };
        thread::spawn(move || writer_loop(write_half, rx));
        let s = server.clone();
        thread::spawn(move || reader_loop(s, id, stream, tx, sub));
    }
}

fn writer_loop(stream: UnixStream, rx: Receiver<String>) {
    let mut w = std::io::BufWriter::new(stream);
    for line in rx {
        if writeln!(w, "{line}").and_then(|_| w.flush()).is_err() {
            break;
        }
    }
}

fn reader_loop(server: Arc<Server>, id: u64, stream: UnixStream, tx: Sender<String>, sub: Arc<Mutex<Subscription>>) {
    let mut reader = BufReader::new(stream);
    let mut line = String::new();
    loop {
        line.clear();
        match reader.read_line(&mut line) {
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
        if line.len() > MAX_LINE {
            let _ = tx.send(json!({"id": "0", "ok": false, "error": {"code": "bad_request", "message": "line too long"}}).to_string());
            break;
        }
        let text = line.trim();
        if text.is_empty() {
            continue;
        }
        let response = match parse_request(text) {
            Ok(req) => {
                if std::env::var_os("FREEFALL_UI_DEBUG").is_some() {
                    eprintln!("ui request: {} {}", req.method, req.id);
                }
                let req_id = req.id.clone();
                match server.dispatch(&sub, &req) {
                    Ok(result) => json!({"id": req_id, "ok": true, "result": result}),
                    Err(e) => json!({"id": req_id, "ok": false, "error": {"code": e.code, "message": e.message}}),
                }
            }
            Err(e) => json!({"id": "0", "ok": false, "error": {"code": e.code, "message": e.message}}),
        };
        if tx.send(response.to_string()).is_err() {
            break;
        }
    }
    server.clients.lock().unwrap().retain(|c| c.id != id);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn serve_args_default_to_dry_run_and_parse_every_flag() {
        let a = parse_serve_args(&s(&["--serve-ui"])).unwrap();
        assert!(!a.fake);
        assert_eq!(a.mode, Mode::DryRun);
        assert_eq!(a.brain, DEFAULT_BRAIN_URL);
        let a = parse_serve_args(&s(&[
            "--serve-ui", "--fake", "--brain", "ws://127.0.0.1:9000/v1/session", "--text", "hi",
            "--mode", "background", "--private", "Kate", "--exit-after", "3",
        ]))
        .unwrap();
        assert!(a.fake);
        assert_eq!(a.mode, Mode::Background);
        assert_eq!(a.private.as_deref(), Some("Kate"));
        assert_eq!(a.exit_after, Some(3));
        assert!(parse_serve_args(&s(&["--mode", "nope"])).is_err());
        assert!(parse_serve_args(&s(&["--bogus"])).is_err());
    }

    #[test]
    fn requests_are_validated() {
        let r = parse_request(r#"{"id":"a","method":"status"}"#).unwrap();
        assert_eq!((r.id.as_str(), r.method.as_str(), r.params), ("a", "status", json!({})));
        assert!(parse_request("{").is_err());
        assert!(parse_request(r#"{"method":"status"}"#).is_err());
        assert!(parse_request(r#"{"id":"a","method":"status","params":[1]}"#).is_err());
    }

    #[test]
    fn settings_validate_and_round_trip() {
        let mut st = Settings::defaults(true);
        assert_eq!(st.provider, "fake:demo");
        st.set("mode_default", "drive").unwrap();
        assert_eq!(st.mode_default, "drive");
        assert!(st.set("mode_default", "warp").is_err());
        st.set("private_default", "true").unwrap();
        assert!(st.private_default);
        assert!(st.set("nope", "x").is_err());
        let all = st.all();
        assert_eq!(all["mode_default"], "drive");
        assert!(st.get(Some("provider")).unwrap()["provider"].is_string());
        assert!(st.get(Some("nope")).is_err());
    }

    #[test]
    fn brain_address_parses_urls() {
        assert_eq!(brain_addr("ws://127.0.0.1:8765/v1/session"), ("127.0.0.1".into(), 8765));
        assert_eq!(brain_addr("wss://example.com"), ("example.com".into(), 8765));
        assert_eq!(brain_addr("ws://localhost:9001"), ("localhost".into(), 9001));
    }

    #[test]
    fn secret_names_are_env_var_shaped() {
        let ok = json!({"name": "OPENROUTER_API_KEY", "value": "x"});
        assert_eq!(secret_name(&ok).unwrap(), "OPENROUTER_API_KEY");
        for bad in ["", "lower", "1ABC", "A-B", "A B"] {
            assert!(secret_name(&json!({"name": bad})).is_err(), "{bad}");
        }
    }
}
