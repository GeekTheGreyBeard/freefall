//! Drive input is lazy. Dry runs and AT-SPI element actions never open a device.
use crate::{control::Interrupt, display::DisplayServer};
use freefall_client_core::{backend::Input, protocol::Mode};

#[cfg(target_os = "linux")]
mod driver;

#[cfg(target_os = "linux")]
pub fn new_input(server: DisplayServer, _mode_hint: Mode) -> Result<Box<dyn Input>, String> {
    Ok(Box::new(driver::Driver::new(server)?))
}
#[cfg(target_os = "linux")]
pub fn new_interrupt() -> Result<Box<dyn Interrupt>, String> {
    Ok(Box::new(driver::monitor::Watcher::default()))
}
#[cfg(not(target_os = "linux"))]
pub fn new_input(_: DisplayServer, _: Mode) -> Result<Box<dyn Input>, String> {
    Err("Linux input requires Linux".into())
}
#[cfg(not(target_os = "linux"))]
pub fn new_interrupt() -> Result<Box<dyn Interrupt>, String> {
    Err("Linux input monitoring requires Linux".into())
}
