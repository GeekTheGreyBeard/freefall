//! One logical desktop (display 1). The core maps frame pixels to its global bounds.
#![cfg(target_os = "linux")]

use crate::{display::DisplayServer, proc::ProcProbe};
use freefall_client_core::{
    backend::{Capture, Frame},
    privacy::{CapturePlan, CaptureScope, ProcessProbe, TargetBinding, WindowInfo, plan_capture},
    protocol::DisplayInfo,
};

#[cfg(feature = "portal-pipewire")]
mod portal;
mod x11;

type Rect = [i32; 4];

pub fn new_capture(server: DisplayServer) -> Result<Box<dyn Capture>, String> {
    match server {
        DisplayServer::X11 => Ok(Box::new(x11::X11::open()?)),
        #[cfg(feature = "portal-pipewire")]
        DisplayServer::Wayland => Ok(Box::new(portal::Wayland::open()?)),
        #[cfg(not(feature = "portal-pipewire"))]
        DisplayServer::Wayland => Err("Rebuild with the portal-pipewire feature for Wayland".into()),
        DisplayServer::None => Err("Start a graphical desktop session before capturing".into()),
    }
}

fn info([x, y, w, h]: Rect) -> DisplayInfo {
    DisplayInfo {
        id: 1, width_pt: w.into(), height_pt: h.into(), scale: 1.0,
        origin: [x.into(), y.into()],
    }
}

fn region(plan: &CapturePlan) -> Result<Rect, String> {
    let rect = plan.region.map(|v| v as i32);
    if rect.map(f64::from) != plan.region || rect[2] <= 0 || rect[3] <= 0
        || i64::from(rect[2]) * i64::from(rect[3]) > 64_000_000
        || rect[2] > 65535 || rect[3] > 65535
    {
        return Err("Invalid capture geometry".into());
    }
    Ok(rect)
}

// CapturePlan contains no binding. Recompute the complete plan for each
// candidate and refuse ambiguous matches. FrameGuard checks the session binding.
fn owner(plan: &CapturePlan, bounds: Rect, windows: &[WindowInfo]) -> Result<Option<TargetBinding>, String> {
    if plan.keep.is_none() {
        return if plan.windows.is_none() && plan.region == bounds.map(f64::from) {
            Ok(None)
        } else {
            Err("Unexpected full-screen capture plan".into())
        };
    }
    let mut found = None;
    for window in windows {
        let binding = window.owner;
        if Some(binding) == found { continue; }
        let scope = CaptureScope::Private { display: 1, binding, name: String::new() };
        if plan_capture(&scope, bounds.map(f64::from), windows).as_ref() == Ok(plan) {
            if found.is_some() { return Err("Several apps match the selected window".into()); }
            found = Some(binding);
        }
    }
    match found {
        Some(b) if ProcProbe.start_time(b.pid) == Some(b.start_time) => Ok(found),
        _ => Err("The selected window moved, closed or changed owner".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ambiguous_or_closed_window_is_refused() {
        let pid = std::process::id();
        let binding = TargetBinding { pid, start_time: ProcProbe.start_time(pid).unwrap() };
        let scope = CaptureScope::Private { display: 1, binding, name: String::new() };
        let bounds = [0, 0, 100, 100];
        let w = WindowInfo { owner: binding, rect: [10., 10., 20., 20.], on_screen: true };
        let plan = plan_capture(&scope, bounds.map(f64::from), std::slice::from_ref(&w)).unwrap();
        assert!(owner(&plan, bounds, &[]).is_err());
        assert_eq!(owner(&plan, bounds, std::slice::from_ref(&w)).unwrap(), Some(binding));
        let mut other = w.clone();
        other.owner.pid += 1;
        assert!(owner(&plan, bounds, &[w, other]).is_err());
    }
}
