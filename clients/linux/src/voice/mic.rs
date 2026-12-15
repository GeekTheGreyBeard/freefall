//! The default ALSA PCM routes through PipeWire or Pulse on a desktop.
//! Keep the non-Send cpal stream on its own thread and release it on PTT up.
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{BufferSize, SampleRate, StreamConfig};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::{self, JoinHandle};
use std::time::Duration;

const RATE: u32 = 16_000;
const MAX_SAMPLES: usize = RATE as usize * 120;
const OPEN_ERROR: &str = "Cannot open the microphone. Check the default input in KDE Audio settings.";

#[derive(Default)]
struct Buffer {
    samples: Vec<i16>,
    failed: bool,
}

impl Buffer {
    fn append(&mut self, data: &[i16]) {
        if self.samples.len() + data.len() > MAX_SAMPLES {
            self.failed = true;
        } else if !self.failed {
            self.samples.extend_from_slice(data);
        }
    }

    fn take(&mut self) -> Result<Vec<i16>, String> {
        if self.failed {
            return Err("Recording interrupted or longer than two minutes. Please try again.".into());
        }
        Ok(std::mem::take(&mut self.samples))
    }
}

pub(super) struct Recording {
    stop: mpsc::Sender<()>,
    worker: Option<JoinHandle<()>>,
    buffer: Arc<Mutex<Buffer>>,
}

impl Recording {
    pub(super) fn start() -> Result<Self, String> {
        let (stop, release) = mpsc::channel();
        let (ready, started) = mpsc::channel();
        let buffer = Arc::new(Mutex::new(Buffer::default()));
        let audio = buffer.clone();
        let errors = buffer.clone();
        let buffer_for_timeout = buffer.clone();
        let worker = thread::Builder::new().name("freefall-mic".into()).spawn(move || {
            let Some(device) = cpal::default_host().default_input_device() else { return };
            let config = StreamConfig {
                channels: 1, sample_rate: SampleRate(RATE), buffer_size: BufferSize::Default,
            };
            let Ok(stream) = device.build_input_stream(
                &config,
                move |data: &[i16], _| audio.lock().unwrap().append(data),
                move |_| errors.lock().unwrap().failed = true,
                None,
            ) else { return };
            if stream.play().is_ok() && ready.send(()).is_ok() {
                if release.recv_timeout(Duration::from_secs(120)).is_err() {
                    drop(stream);
                    // Discard a stuck shortcut's recording even if no release ever arrives.
                    let mut b = buffer_for_timeout.lock().unwrap();
                    b.failed = true;
                    b.samples.clear();
                }
            }
        }).map_err(|_| OPEN_ERROR.to_string())?;
        started.recv_timeout(Duration::from_secs(5)).map_err(|_| OPEN_ERROR.to_string())?;
        Ok(Self { stop, worker: Some(worker), buffer })
    }

    pub(super) fn finish(mut self) -> Result<Vec<i16>, String> {
        self.close();
        let samples = self.buffer.lock().unwrap().take()?;
        if samples.is_empty() {
            return Err("No microphone audio. Hold the talk key while speaking.".into());
        }
        Ok(samples)
    }

    fn close(&mut self) {
        if let Some(worker) = self.worker.take() {
            let _ = self.stop.send(());
            if worker.join().is_err() {
                self.buffer.lock().unwrap().failed = true;
            }
        }
    }
}

impl Drop for Recording {
    fn drop(&mut self) {
        self.close();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_callback_order_and_rejects_truncation() {
        let mut b = Buffer::default();
        b.append(&[-32768, 0]);
        b.append(&[32767]);
        assert_eq!(b.take().unwrap(), [-32768, 0, 32767]);
        b.append(&vec![0; MAX_SAMPLES + 1]);
        assert!(b.take().is_err());
    }

    #[test]
    #[ignore = "opens the default microphone for 600 ms"]
    fn real_microphone() {
        let recording = Recording::start().unwrap();
        thread::sleep(Duration::from_millis(600));
        let count = recording.finish().unwrap().len();
        println!("mic: {count} mono PCM16 samples in 600 ms");
        assert!((4800..=12800).contains(&count));
    }
}
