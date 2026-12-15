use super::*;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, ChildStdout, Command, Stdio};
use serde_json::json;

// Embed the standalone worker so the binary also works outside a source checkout.
const WORKER: &str = include_str!("../../../../src/freefall/capture/linux.py");
const LAYOUT: &str = include_str!("../../../../src/freefall/capture/displays_linux.py");

struct Worker {
    child: Child,
    output: BufReader<ChildStdout>,
    binding: Option<TargetBinding>,
}

impl Worker {
    fn start(binding: Option<TargetBinding>) -> Result<Self, String> {
        let mut child = Command::new("/usr/bin/python3").args(["-I", "-c", WORKER])
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().map_err(|_| "Cannot start the system Python ScreenCast helper")?;
        let output = BufReader::new(child.stdout.take().unwrap());
        Ok(Self { child, output, binding })
    }

    fn read(&mut self, request: &serde_json::Value) -> Result<Vec<u8>, String> {
        writeln!(self.child.stdin.as_mut().unwrap(), "{request}").map_err(|_| "ScreenCast stopped")?;
        let mut header = String::new();
        self.output.read_line(&mut header).map_err(|_| "ScreenCast worker stopped")?;
        if let Some(reason) = header.strip_prefix("error ") { return Err(reason.trim().into()); }
        let n = header.trim().parse::<usize>().ok().filter(|n| (4..=128<<20).contains(n))
            .ok_or("No ScreenCast frame. Check system Python, Pillow, Gio and Gst PipeWire.")?;
        let mut bytes = vec![0; n];
        self.output.read_exact(&mut bytes).map_err(|_| "Incomplete PipeWire frame")?;
        if !bytes.starts_with(&[255, 216]) || !bytes.ends_with(&[255, 217]) {
            return Err("Invalid ScreenCast JPEG".into());
        }
        Ok(bytes)
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        self.child.stdin.take();
        // Closing the worker's private bus connection also releases the session.
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

pub(super) struct Wayland {
    bounds: Rect,
    outputs: Vec<Rect>,
    worker: Option<Worker>,
    stopped: bool,
}

impl Wayland {
    pub fn open() -> Result<Self, String> {
        let result = Command::new("/usr/bin/python3").args(["-I", "-c", LAYOUT])
            .output().map_err(|_| "Cannot run the system Python KScreen helper")?;
        let rows: Vec<(i32, i32, i32, i32, f64)> = serde_json::from_slice(&result.stdout)
            .map_err(|_| "Cannot read Wayland geometry. Check kscreen-doctor -j.")?;
        let outputs: Vec<_> = rows.into_iter().map(|(x,y,w,h,_)| [x,y,w,h]).collect();
        let x = outputs.iter().map(|r| r[0]).min().ok_or("No displays")?;
        let y = outputs.iter().map(|r| r[1]).min().unwrap();
        let w = outputs.iter().map(|r| r[0]+r[2]).max().unwrap()-x;
        let h = outputs.iter().map(|r| r[1]+r[3]).max().unwrap()-y;
        Ok(Self { bounds: [x,y,w,h], outputs, worker: None, stopped: false })
    }

    fn frame(&mut self, plan: &CapturePlan) -> Result<Frame, String> {
        let rect = region(plan)?;
        let mut request = json!({"region":rect, "required":self.outputs, "desktop":self.bounds});
        let binding = if plan.keep.is_some() {
            owner(plan, self.bounds, &self.windows())?
        } else {
            owner(plan, self.bounds, &[])?
        };
        if let Some(b) = binding {
            request["pid"] = json!(b.pid);
            request["start_time"] = json!(b.start_time);
            request["keep"] = json!(plan.keep);
        }
        if self.worker.is_none() { self.worker = Some(Worker::start(binding)?); }
        let worker = self.worker.as_mut().unwrap();
        if worker.binding != binding { return Err("Restart capture after changing scope".into()); }
        let jpeg = worker.read(&request)?;
        if binding.is_some() && owner(plan, self.bounds, &self.windows())? != binding {
            return Err("The selected window changed".into());
        }
        Ok(Frame { jpeg, width: rect[2] as u32, height: rect[3] as u32, owner: binding })
    }
}

impl Capture for Wayland {
    fn displays(&self) -> Vec<DisplayInfo> { vec![info(self.bounds)] }
    fn display_bounds(&self, display: u32) -> Option<[f64;4]> {
        (display == 1).then(|| self.bounds.map(f64::from))
    }
    fn windows(&self) -> Vec<WindowInfo> { crate::atspi_dbus::list_windows() }
    fn grab(&mut self, display: u32, plan: &CapturePlan) -> Result<Frame, String> {
        if self.stopped || display != 1 { return Err("Screen sharing is unavailable".into()); }
        let result = self.frame(plan);
        if result.is_err() {
            self.worker = None;
            self.stopped = true;
        }
        result
    }
}

#[test]
#[ignore = "live KDE monitor picker"]
fn desktop() {
    let mut cap = Wayland::open().unwrap();
    let plan = CapturePlan { region: cap.display_bounds(1).unwrap(), keep: None, windows: None };
    for _ in 0..2 {
        let f = cap.grab(1, &plan).unwrap();
        assert_eq!([f.width, f.height], [plan.region[2] as u32, plan.region[3] as u32]);
        println!("JPEG {}x{} ({} bytes)", f.width, f.height, f.jpeg.len());
    }
}
