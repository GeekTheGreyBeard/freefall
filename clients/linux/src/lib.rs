//! Freefall client for Linux.
//!
//! The session, protocol, safety and privacy rules come from
//! `freefall-client-core`. This crate adds the Linux backends:
//!
//! - X11: full screen from the root window; Private mode composites only the
//!   bound process's top-level windows (XComposite, `_NET_WM_PID` plus the
//!   /proc start time). Drive-mode input with XTest.
//! - Wayland: the xdg-desktop-portal ScreenCast picker. Full screen is a
//!   monitor source; Private mode a window source, so the compositor sends
//!   that one window only. Drive-mode input through the RemoteDesktop portal,
//!   which asks the user first.
//! - Accessibility on both: AT-SPI over D-Bus, the target's application only
//!   ([`atspi`]). Background mode acts through AT-SPI actions (Action,
//!   EditableText, Component.GrabFocus), never the pointer.
//!
//! Each lane exposes one constructor ([`capture::new_capture`],
//! [`atspi_dbus::new_accessibility`], [`input::new_input`]); [`real_backends`]
//! asks for each seam and reports every missing one in plain words. Until a
//! lane lands, its stub returns an error and `--fake` still runs the whole
//! client with the core's fake backends.

pub mod atspi;
pub mod atspi_dbus;
pub mod capture;
pub mod control;
pub mod display;
pub mod input;
pub mod proc;
pub mod voice;

use freefall_client_core::backend::Backends;
use freefall_client_core::protocol::Mode;

pub const CLIENT_NAME: &str = "freefall-linux/0.1";

/// The Linux backends, one seam at a time. Each lane's constructor either
/// returns its backend or a plain-word reason; all reasons are reported
/// together so the user sees everything that is missing at once.
pub fn real_backends() -> Result<Backends, String> {
    let server = display::detect(&|k| std::env::var(k).ok());
    if server == display::DisplayServer::None {
        return Err("No graphical session found: log in to a KDE, GNOME or X11 desktop (WAYLAND_DISPLAY or DISPLAY).".into());
    }
    let mut problems = Vec::new();
    let capture = match capture::new_capture(server) {
        Ok(c) => Some(c),
        Err(e) => {
            problems.push(format!("Screen capture: {e}"));
            None
        }
    };
    let ax = match atspi_dbus::new_accessibility() {
        Ok(a) => Some(a),
        Err(e) => {
            problems.push(format!("Accessibility: {e}"));
            None
        }
    };
    let input = match input::new_input(server, Mode::DryRun) {
        Ok(i) => Some(i),
        Err(e) => {
            problems.push(format!("Input: {e}"));
            None
        }
    };
    match (capture, ax, input) {
        (Some(capture), Some(ax), Some(input)) => {
            Ok(Backends { capture, ax, input, probe: Box::new(proc::ProcProbe) })
        }
        _ => Err(problems.join("\n")),
    }
}
