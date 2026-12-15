//! Private stdin/stdout bridge for the standalone Python executor.
//! No input text appears in argv, responses, or diagnostics.
#[cfg(target_os = "linux")]
fn main() {
    if let Err(e) = linux::run() {
        println!("error {e}");
    }
}
#[cfg(not(target_os = "linux"))]
fn main() {
    std::process::exit(1);
}

#[cfg(target_os = "linux")]
mod linux {
    use freefall_client_core::{lines::Button, plan::PlannedEvent as E, protocol::Mode};
    use freefall_linux::{display, input};
    use serde_json::Value;
    use std::{
        io::{self, BufRead},
        thread,
        time::Duration,
    };

    fn parse(v: Value) -> Result<E, String> {
        let err = "Invalid Linux input event";
        let kind = v["kind"].as_str().ok_or(err)?;
        Ok(match kind {
            "mouse_move" | "mouse_drag" => E::MouseMove {
                x: v["x"].as_f64().ok_or(err)?,
                y: v["y"].as_f64().ok_or(err)?,
            },
            "mouse_down" | "mouse_up" => {
                let button = match v["button"].as_str() {
                    Some("left") => Button::Left,
                    Some("middle") => Button::Middle,
                    Some("right") => Button::Right,
                    _ => return Err(err.into()),
                };
                if kind == "mouse_down" {
                    E::MouseDown { button }
                } else {
                    E::MouseUp { button }
                }
            }
            "key_down" | "key_up" => {
                let key = v["key"].as_str().ok_or(err)?.to_owned();
                if kind == "key_down" {
                    E::KeyDown { key }
                } else {
                    E::KeyUp { key }
                }
            }
            "unicode" => E::Unicode {
                text: v["text"].as_str().ok_or(err)?.to_owned(),
            },
            "sleep" => E::Sleep {
                ms: v["ms"].as_u64().ok_or(err)?.min(10000),
            },
            // Python plans signed Quartz lines; core plans pixels, positive down/right.
            "scroll" => E::Scroll {
                dx: v["dx"].as_i64().ok_or(err)?.saturating_mul(-40),
                dy: v["dy"].as_i64().ok_or(err)?.saturating_mul(-40),
            },
            _ => return Err(err.into()),
        })
    }
    pub fn run() -> Result<(), String> {
        match std::env::args().nth(1).as_deref() {
            Some("--monitor") => {
                let mut watcher = input::new_interrupt()?;
                watcher.start()?;
                let parent = thread::spawn(|| {
                    let _ = io::stdin().read_line(&mut String::new());
                });
                println!("ready");
                while !parent.is_finished() {
                    if watcher.stop_requested() {
                        println!("stop");
                        break;
                    }
                    if watcher.user_activity() {
                        println!("activity");
                    }
                    thread::sleep(Duration::from_millis(5));
                }
            }
            Some("--drive") => {
                let mut driver =
                    input::new_input(display::detect(&|k| std::env::var(k).ok()), Mode::Drive)?;
                println!("ready");
                for line in io::stdin().lock().lines() {
                    let event = parse(
                        serde_json::from_str(&line.map_err(|_| "Input closed")?)
                            .map_err(|_| "Invalid event")?,
                    )?;
                    match driver.post(&[event], Mode::Drive, None) {
                        Ok(_) => println!("ok"),
                        Err(e) => println!("error {e}"),
                    }
                }
            }
            _ => return Err("Expected --drive or --monitor".into()),
        }
        Ok(())
    }
}
