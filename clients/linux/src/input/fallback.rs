use super::{Action, Sink};
use evdev::{
    AbsInfo, AbsoluteAxisCode as Axis, AttributeSet, EventType, InputEvent, KeyCode,
    RelativeAxisCode as Rel, UinputAbsSetup, uinput::VirtualDevice,
};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub const NAME: &str = "Freefall virtual input";

pub struct Uinput {
    device: VirtualDevice,
    bounds: [i32; 4],
}

/// KScreen reports output sizes in logical coordinates, including rotation.
fn bounds(outputs: &serde_json::Value) -> Option<[i32; 4]> {
    let mut b = [i32::MAX, i32::MAX, i32::MIN, i32::MIN];
    for o in outputs["outputs"]
        .as_array()?
        .iter()
        .filter(|o| o["enabled"] == true)
    {
        for (i, pos, len) in [(0, "x", "width"), (1, "y", "height")] {
            let origin = i32::try_from(o["pos"][pos].as_i64()?).ok()?;
            let size = i32::try_from(o["size"][len].as_i64()?).ok()?;
            b[i] = b[i].min(origin);
            b[i + 2] = b[i + 2].max(origin.checked_add(size)?);
        }
    }
    (b[2] > b[0] && b[3] > b[1]).then_some(b)
}

impl Uinput {
    pub fn open() -> Result<Self, Box<dyn std::error::Error>> {
        let output = Command::new("kscreen-doctor").arg("-j").output()?;
        let bounds =
            bounds(&serde_json::from_slice(&output.stdout)?).ok_or("Missing KScreen geometry")?;
        let mut keys = AttributeSet::<KeyCode>::new();
        for k in (1..=138).chain(272..=274) {
            keys.insert(KeyCode(k));
        }
        let mut rel = AttributeSet::<Rel>::new();
        rel.insert(Rel::REL_WHEEL);
        rel.insert(Rel::REL_HWHEEL);
        let axis = |a| UinputAbsSetup::new(a, AbsInfo::new(0, 0, 65535, 0, 0, 0));
        let device = VirtualDevice::builder()?
            .name(NAME)
            .with_keys(&keys)?
            .with_relative_axes(&rel)?
            .with_absolute_axis(&axis(Axis::ABS_X))?
            .with_absolute_axis(&axis(Axis::ABS_Y))?
            .build()?;
        std::thread::sleep(std::time::Duration::from_millis(200));
        Ok(Self { device, bounds })
    }
}
fn encode(bounds: [i32; 4], a: Action) -> Result<Vec<InputEvent>, String> {
    let event = InputEvent::new;
    let abs = |v: f64, i: usize| {
        let lo = f64::from(bounds[i]);
        let hi = f64::from(bounds[i + 2]);
        (lo..hi)
            .contains(&v)
            .then(|| ((v - lo) * 65535. / (hi - lo)) as i32)
            .ok_or("Point outside desktop")
    };
    let events = match a {
        Action::Key(k, d) | Action::Button(k, d) => vec![event(EventType::KEY.0, k, d.into())],
        Action::Move(x, y) => vec![
            event(EventType::ABSOLUTE.0, 0, abs(x, 0)?),
            event(EventType::ABSOLUTE.0, 1, abs(y, 1)?),
        ],
        Action::Scroll(h, n) => vec![event(
            EventType::RELATIVE.0,
            if h { 6 } else { 8 },
            if h { n } else { -n },
        )],
        _ => return Err("Unsupported uinput action".into()),
    };
    Ok(events)
}
impl Sink for Uinput {
    fn send(&mut self, a: Action) -> Result<(), String> {
        let events = encode(self.bounds, a)?;
        self.device
            .emit(&events)
            .map_err(|_| "Could not write to /dev/uinput".into())
    }
}
pub struct Ydotool;
impl Sink for Ydotool {
    fn send(&mut self, a: Action) -> Result<(), String> {
        let mut c = Command::new("ydotool");
        match a {
            Action::Key(k, d) => c.arg("key").arg(format!("{k}:{}", u8::from(d))),
            Action::Button(k, d) => c
                .arg("click")
                .arg(format!("0x{:x}", (k - 272) | if d { 64 } else { 128 })),
            Action::Move(x, y) => c
                .args(["mousemove", "--absolute", "--"])
                .arg((x as i32).to_string())
                .arg((y as i32).to_string()),
            Action::Scroll(h, n) => c
                .args(["mousemove", "--wheel", "--"])
                .arg(if h { n } else { 0 }.to_string())
                .arg(if h { 0 } else { -n }.to_string()),
            _ => return Err("Unsupported ydotool action".into()),
        };
        let error = "Check that ydotool is installed and ydotoold is running";
        let mut child = c
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| error)?;
        let start = Instant::now();
        loop {
            match child.try_wait() {
                Ok(Some(status)) if status.success() => return Ok(()),
                Ok(Some(_)) => return Err(error.into()),
                Ok(None) if start.elapsed() < Duration::from_millis(100) => {
                    std::thread::sleep(Duration::from_millis(2))
                }
                _ => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err("ydotool stopped responding".into());
                }
            }
        }
    }
}

#[test]
fn logical_bounds() {
    use serde_json::json;
    let outputs = json!({"outputs":[
        {"enabled":true,"pos":{"x":-800,"y":0},"size":{"width":800,"height":600}},
        {"enabled":true,"pos":{"x":0,"y":-100},"size":{"width":900,"height":720}},
        {"enabled":false}
    ]});
    assert_eq!(bounds(&outputs), Some([-800, -100, 900, 620]));
    assert_eq!(bounds(&json!({"outputs":[]})), None);
}

#[test]
#[ignore = "creates a transient virtual device without emitting events"]
fn uinput_capabilities_only() {
    let mut u = Uinput::open().unwrap();
    eprintln!("KScreen desktop bounds {:?}", u.bounds);
    let path = u
        .device
        .enumerate_dev_nodes_blocking()
        .unwrap()
        .next()
        .unwrap()
        .unwrap();
    let d = evdev::Device::from_fd(std::fs::File::open(&path).unwrap().into()).unwrap();
    assert_eq!(d.name(), Some(NAME));
    let keys = d.supported_keys().unwrap();
    assert!(keys.contains(KeyCode::KEY_A) && keys.contains(KeyCode::BTN_LEFT));
    assert!(d.supported_absolute_axes().unwrap().contains(Axis::ABS_X));
    let output = Command::new("udevadm")
        .args(["info", "--query=property", "--name"])
        .arg(path)
        .output()
        .unwrap();
    for line in String::from_utf8_lossy(&output.stdout)
        .lines()
        .filter(|line| line.starts_with("ID_INPUT_"))
    {
        eprintln!("{line}");
    }
}

#[test]
fn uinput_fixture_events_without_device() {
    let desktop = [-800, 20, 800, 620];
    let events = |action| {
        encode(desktop, action)
            .unwrap()
            .into_iter()
            .map(|e| (e.event_type().0, e.code(), e.value()))
            .collect::<Vec<_>>()
    };
    assert_eq!(events(Action::Move(-800., 20.)), [(3, 0, 0), (3, 1, 0)]);
    assert_eq!(events(Action::Move(0., 320.)), [(3, 0, 32767), (3, 1, 32767)]);
    assert!(encode(desktop, Action::Move(800., 20.)).is_err());
    assert_eq!(events(Action::Button(272, true)), [(1, 272, 1)]);
    assert_eq!(events(Action::Button(272, false)), [(1, 272, 0)]);
    assert_eq!(events(Action::Key(30, true)), [(1, 30, 1)]);
    assert_eq!(events(Action::Key(30, false)), [(1, 30, 0)]);
    assert_eq!(events(Action::Scroll(false, 1)), [(2, 8, -1)]);
}
