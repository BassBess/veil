//! Shared lifecycle and wall-clock supervision for local Python subprocesses.
use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{self, Receiver, SyncSender};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

const POLL: Duration = Duration::from_millis(25);
pub const TIMEOUT: &str = "The local engine operation timed out.";
pub const CANCELLED: &str = "The local engine operation was cancelled.";
const STOPPED: &str = "The local engine stopped before it completed the request.";

type Ack = SyncSender<Result<(), &'static str>>;
type Input = (Vec<u8>, Ack);

pub struct Pipes {
    child: Child,
    input: Option<SyncSender<Input>>,
    output: Option<Receiver<Result<Vec<u8>, &'static str>>>,
    threads: Vec<JoinHandle<()>>,
}

impl Pipes {
    pub fn spawn(mut command: Command, max_response: usize, framed: bool) -> Result<Self, String> {
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            command.process_group(0);
        }
        let mut child = command.stdin(Stdio::piped()).stdout(Stdio::piped())
            .stderr(Stdio::null()).spawn()
            .map_err(|_| "Unable to start the local Python runtime. Check the engine installation.")?;
        let mut stdin = child.stdin.take().expect("piped stdin");
        let stdout = child.stdout.take().expect("piped stdout");
        let (input, requests) = mpsc::sync_channel::<Input>(1);
        let (responses, output) = mpsc::sync_channel(1);
        let writer = thread::spawn(move || {
            for (bytes, ack) in requests {
                let result = stdin.write_all(&bytes).map_err(|_| STOPPED);
                let _ = ack.send(result);
                if !framed || result.is_err() {
                    break;
                }
            }
        });
        let reader = thread::spawn(move || {
            let mut reader = BufReader::new(stdout);
            loop {
                let mut frame = Vec::new();
                let mut bounded = reader.by_ref().take(max_response as u64 + 1);
                let result = if framed {
                    bounded.read_until(b'\n', &mut frame)
                } else {
                    bounded.read_to_end(&mut frame)
                };
                let message = match result {
                    Ok(len) if len > max_response => Err("Local engine output exceeds the size limit."),
                    Ok(0) | Err(_) => break,
                    Ok(_) if framed && frame.last() != Some(&b'\n') => Err("Incomplete local engine response."),
                    Ok(_) => Ok(frame),
                };
                let valid = message.is_ok();
                if responses.send(message).is_err() || !valid || !framed {
                    break;
                }
            }
        });
        Ok(Self { child, input: Some(input), output: Some(output), threads: vec![writer, reader] })
    }

    pub fn send(&self, bytes: Vec<u8>, deadline: Instant, cancel: Option<&Path>) -> Result<(), String> {
        check(deadline, cancel)?;
        let (ack, result) = mpsc::sync_channel(1);
        self.input.as_ref().ok_or(STOPPED)?.try_send((bytes, ack)).map_err(|_| STOPPED)?;
        receive(&result, deadline, cancel)?.map_err(str::to_owned)
    }

    pub fn receive(&self, deadline: Instant, cancel: Option<&Path>) -> Result<Vec<u8>, String> {
        receive(self.output.as_ref().ok_or(STOPPED)?, deadline, cancel)?.map_err(str::to_owned)
    }

    fn finish(&mut self, deadline: Instant) -> Result<(), String> {
        loop {
            check(deadline, None)?;
            match self.child.try_wait().map_err(|_| STOPPED)? {
                Some(status) if status.success() => return Ok(()),
                Some(_) => return Err(STOPPED.into()),
                None => thread::sleep(POLL),
            }
        }
    }
}

fn check(deadline: Instant, cancel: Option<&Path>) -> Result<Duration, String> {
    if cancel.is_some_and(Path::exists) {
        return Err(CANCELLED.into());
    }
    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() { Err(TIMEOUT.into()) } else { Ok(remaining) }
}

fn receive<T>(channel: &Receiver<T>, deadline: Instant, cancel: Option<&Path>) -> Result<T, String> {
    loop {
        let remaining = check(deadline, cancel)?;
        match channel.recv_timeout(remaining.min(POLL)) {
            Ok(value) => return Ok(value),
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => return Err(STOPPED.into()),
        }
    }
}

impl Drop for Pipes {
    fn drop(&mut self) {
        self.input.take();
        self.output.take();
        #[cfg(unix)]
        {
            // This child owns its own process group. A descendant may still hold a pipe.
            unsafe { libc::kill(-(self.child.id() as i32), libc::SIGKILL); }
        }
        let _ = self.child.kill();
        // Keep teardown bounded even if the OS cannot currently reap a process.
        let deadline = Instant::now() + Duration::from_millis(250);
        while Instant::now() < deadline {
            let reaped = !matches!(self.child.try_wait(), Ok(None));
            if reaped && self.threads.iter().all(JoinHandle::is_finished) {
                break;
            }
            thread::sleep(POLL);
        }
        for handle in self.threads.drain(..).filter(JoinHandle::is_finished) {
            let _ = handle.join();
        }
    }
}

pub fn run(
    command: Command, request: &serde_json::Value, max_request: usize,
    max_response: usize, timeout: Duration,
) -> Result<serde_json::Value, String> {
    let bytes = serde_json::to_vec(request).map_err(|_| "Invalid local engine request.")?;
    run_bytes(command, bytes, max_request, max_response, timeout)
}

pub fn run_bytes(
    command: Command, bytes: Vec<u8>, max_request: usize, max_response: usize, timeout: Duration,
) -> Result<serde_json::Value, String> {
    let deadline = Instant::now() + timeout;
    if bytes.len() > max_request {
        return Err("The local engine request exceeds the size limit.".into());
    }
    let mut pipes = Pipes::spawn(command, max_response, false)?;
    pipes.send(bytes, deadline, None)?;
    let output = pipes.receive(deadline, None)?;
    pipes.finish(deadline)?;
    serde_json::from_slice(&output).map_err(|_| "Invalid response from the local engine.".into())
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    #[test]
    fn stuck_write_and_partial_response_share_a_deadline() {
        for source in ["sleep 10", "printf '{'; sleep 10"] {
            let mut command = Command::new("/bin/sh");
            command.args(["-c", source]);
            let start = Instant::now();
            let pipes = Pipes::spawn(command, 1024, false).unwrap();
            let deadline = start + Duration::from_millis(125);
            let result = if source.starts_with("sleep") {
                pipes.send(vec![b'x'; 1_000_000], deadline, None)
            } else {
                pipes.send(vec![b'x'], deadline, None).and_then(|_| pipes.receive(deadline, None).map(drop))
            };
            assert_eq!(result.unwrap_err(), TIMEOUT);
            drop(pipes);
            assert!(start.elapsed() < Duration::from_secs(2));
        }
    }

    #[test]
    fn malformed_oversized_and_cancelled_frames_are_bounded() {
        for (script, expected) in [("printf abc", "Incomplete"), ("printf 123456789", "size limit")] {
            let mut command = Command::new("/bin/sh");
            command.args(["-c", script]);
            let pipes = Pipes::spawn(command, 8, true).unwrap();
            assert!(pipes.receive(Instant::now() + Duration::from_secs(1), None).unwrap_err().contains(expected));
        }
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "sleep 10"]);
        let pipes = Pipes::spawn(command, 8, true).unwrap();
        let cancelled = tempfile::NamedTempFile::new().unwrap();
        assert_eq!(pipes.receive(Instant::now() + Duration::from_secs(1), Some(cancelled.path())).unwrap_err(), CANCELLED);
        drop(pipes);
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "printf 'ok\\n'"]);
        let pipes = Pipes::spawn(command, 8, true).unwrap();
        assert_eq!(pipes.receive(Instant::now() + Duration::from_secs(1), None).unwrap(), b"ok\n");
    }
}
