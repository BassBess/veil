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
    reaped: bool,
    #[cfg(windows)]
    job: Option<std::os::windows::io::OwnedHandle>,
    _parent_lifetime: mpsc::Sender<()>,
}

/// Production Linux workers see the runtime, their optional catalog and an
/// explicitly chosen model-import input. Network is enabled only for downloads.
pub fn local_worker(
    command: Command, catalog: Option<&Path>, import: Option<(&Path, &Path)>, download: bool,
) -> Result<Command, String> {
    #[cfg(all(target_os = "linux", not(debug_assertions)))]
    {
        let exe = std::env::current_exe().map_err(|_| "Unable to locate Veil worker resources.")?;
        let prefix = exe.parent().and_then(Path::parent).ok_or("Unable to locate Veil worker resources.")?;
        let bwrap = prefix.join("runtime-dependencies/bin/bwrap");
        if !bwrap.is_file() {
            return Err("The installed Veil worker sandbox is missing. Reinstall the Veil package.".into());
        }
        if let Some(root) = catalog {
            use std::os::unix::fs::DirBuilderExt;
            std::fs::DirBuilder::new().recursive(true).mode(0o700).create(root)
                .map_err(|_| "Unable to prepare the local model library.")?;
            if !std::fs::symlink_metadata(root).is_ok_and(|metadata| metadata.is_dir()) {
                return Err("The local model library path is unsafe.".into());
            }
        }
        Ok(sandbox(&bwrap, prefix, command, catalog, import, download))
    }
    #[cfg(not(all(target_os = "linux", not(debug_assertions))))]
    {
        let _ = (catalog, import);
        let mut command = command;
        if !download {
            command.env("HF_HUB_OFFLINE", "1").env("TRANSFORMERS_OFFLINE", "1")
                .env("HF_HUB_DISABLE_TELEMETRY", "1").env("ORT_DISABLE_TELEMETRY", "1")
                .env("DO_NOT_TRACK", "1");
        }
        Ok(command)
    }
}

#[cfg(all(target_os = "linux", any(test, not(debug_assertions))))]
fn sandbox(
    bwrap: &Path, prefix: &Path, command: Command, catalog: Option<&Path>,
    import: Option<(&Path, &Path)>, download: bool,
) -> Command {
    let mut wrapper = Command::new(bwrap);
    wrapper.args(["--unshare-pid", "--die-with-parent", "--unshare-ipc", "--unshare-uts",
                  "--new-session", "--clearenv", "--cap-drop", "ALL",
                  "--ro-bind", "/nix/store", "/nix/store", "--dev", "/dev",
                  "--proc", "/proc", "--tmpfs", "/tmp",
                  "--setenv", "HOME", "/nonexistent",
                  "--setenv", "XDG_RUNTIME_DIR", "/tmp",
                  "--setenv", "TMPDIR", "/tmp",
                  "--setenv", "XDG_CACHE_HOME", "/tmp",
                  "--setenv", "PATH", "/nonexistent",
                  "--setenv", "OPENBLAS_NUM_THREADS", "1",
                  "--setenv", "OMP_NUM_THREADS", "2",
                  "--setenv", "VEIL_WORKER_ISOLATION", if download { "download_network" } else { "linux_namespaces" }]);
    wrapper.arg("--ro-bind").arg(prefix).arg(prefix);
    if download {
        wrapper.args(["--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf"]);
    } else {
        wrapper.arg("--unshare-net");
        wrapper.args(["--setenv", "VEIL_WORKER_BWRAP"]).arg(bwrap);
    }
    if let Some(root) = catalog {
        wrapper.arg("--bind").arg(root).arg(root);
    }
    if let Some((input, target)) = import {
        wrapper.arg("--ro-bind").arg(input).arg(target);
    }
    for key in ["LD_LIBRARY_PATH", "FONTCONFIG_FILE", "XDG_DATA_DIRS", "SSL_CERT_FILE"] {
        if let Some(value) = std::env::var_os(key) {
            wrapper.args(["--setenv", key]).arg(value);
        }
    }
    for (key, value) in command.get_envs() {
        if let Some(value) = value {
            wrapper.arg("--setenv").arg(key).arg(value);
        }
    }
    wrapper.arg("--chdir").arg(command.get_current_dir().unwrap_or(Path::new("/")));
    wrapper.arg("--").arg(command.get_program()).args(command.get_args());
    wrapper
}

#[cfg(windows)]
fn worker_job(child: &Child) -> Result<std::os::windows::io::OwnedHandle, String> {
    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
        SetInformationJobObject,
    };

    // An unnamed, non-inheritable handle belongs only to the supervisor.
    let raw = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
    if raw.is_null() {
        return Err("Unable to create the Windows worker supervisor.".into());
    }
    let job = unsafe { OwnedHandle::from_raw_handle(raw) };
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    let configured = unsafe {
        SetInformationJobObject(job.as_raw_handle(), JobObjectExtendedLimitInformation,
            (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
            std::mem::size_of_val(&limits) as u32)
    };
    // No request reaches Python before it and its subsequent children are supervised.
    if configured == 0 || unsafe { AssignProcessToJobObject(job.as_raw_handle(), child.as_raw_handle()) } == 0 {
        return Err("Unable to supervise the Windows worker. Check process restrictions on this account.".into());
    }
    Ok(job)
}

#[cfg(windows)]
fn resume_worker(child: &Child) -> Result<(), String> {
    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
    use windows_sys::Win32::{
        Foundation::INVALID_HANDLE_VALUE,
        System::{
            Diagnostics::ToolHelp::{
                CreateToolhelp32Snapshot, TH32CS_SNAPTHREAD, THREADENTRY32, Thread32First, Thread32Next,
            },
            Threading::{
                GetProcessIdOfThread, OpenThread, ResumeThread, THREAD_QUERY_LIMITED_INFORMATION,
                THREAD_SUSPEND_RESUME,
            },
        },
    };

    // Stable std::process::Child does not expose the primary thread handle.
    // A newly created suspended worker must have exactly one thread. Recheck
    // ownership on the opened handle before resuming it, never just a cached ID.
    const ERROR: &str = "Could not start the supervised Windows worker.";
    let snapshot = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0) };
    if snapshot == INVALID_HANDLE_VALUE {
        return Err(ERROR.into());
    }
    let snapshot = unsafe { OwnedHandle::from_raw_handle(snapshot) };
    let mut entry = THREADENTRY32 {
        dwSize: std::mem::size_of::<THREADENTRY32>() as u32,
        ..Default::default()
    };
    let mut found = unsafe { Thread32First(snapshot.as_raw_handle(), &mut entry) };
    let mut primary = None;
    while found != 0 {
        if entry.th32OwnerProcessID == child.id() && primary.replace(entry.th32ThreadID).is_some() {
            return Err(ERROR.into());
        }
        found = unsafe { Thread32Next(snapshot.as_raw_handle(), &mut entry) };
    }
    let id = primary.ok_or(ERROR)?;
    let raw = unsafe { OpenThread(THREAD_SUSPEND_RESUME | THREAD_QUERY_LIMITED_INFORMATION, 0, id) };
    if raw.is_null() {
        return Err(ERROR.into());
    }
    let thread = unsafe { OwnedHandle::from_raw_handle(raw) };
    if unsafe { GetProcessIdOfThread(thread.as_raw_handle()) } != child.id()
        || unsafe { ResumeThread(thread.as_raw_handle()) } != 1
    {
        return Err(ERROR.into());
    }
    Ok(())
}

impl Pipes {
    pub fn spawn(mut command: Command, max_response: usize, framed: bool) -> Result<Self, String> {
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            command.process_group(0);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            use windows_sys::Win32::System::Threading::{CREATE_NO_WINDOW, CREATE_SUSPENDED};
            // The venv redirector may spawn the interpreter before reading stdin.
            command.creation_flags(CREATE_NO_WINDOW | CREATE_SUSPENDED);
        }
        command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        // A dedicated parent thread outlives the task that requested this
        // worker. Linux parent-death signals follow the spawning thread.
        let (started, child) = mpsc::sync_channel(1);
        let (parent_lifetime, closed) = mpsc::channel();
        thread::Builder::new().name("veil-worker-parent".into()).spawn(move || {
            let result = command.spawn();
            let running = result.is_ok();
            if started.send(result).is_ok() && running {
                let _ = closed.recv();
            }
        }).map_err(|_| "Unable to supervise the local Python runtime.")?;
        let mut child = child.recv().ok().and_then(Result::ok)
            .ok_or("Unable to start the local Python runtime. Check the engine installation.")?;
        #[cfg(windows)]
        let job = match worker_job(&child).and_then(|job| resume_worker(&child).map(|()| job)) {
            Ok(job) => Some(job),
            Err(error) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(error);
            }
        };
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
        Ok(Self { child, input: Some(input), output: Some(output), threads: vec![writer, reader], reaped: false, #[cfg(windows)] job, _parent_lifetime: parent_lifetime })
    }

    pub fn send(&self, bytes: Vec<u8>, deadline: Instant, cancel: Option<&Path>) -> Result<(), String> {
        check(Some(deadline), cancel)?;
        let (ack, result) = mpsc::sync_channel(1);
        self.input.as_ref().ok_or(STOPPED)?.try_send((bytes, ack)).map_err(|_| STOPPED)?;
        receive(&result, Some(deadline), cancel)?.map_err(str::to_owned)
    }

    pub fn receive(&self, deadline: impl Into<Option<Instant>>, cancel: Option<&Path>) -> Result<Vec<u8>, String> {
        receive(self.output.as_ref().ok_or(STOPPED)?, deadline.into(), cancel)?.map_err(str::to_owned)
    }

    fn finish(&mut self, deadline: Instant) -> Result<(), String> {
        loop {
            check(Some(deadline), None)?;
            match self.child.try_wait().map_err(|_| STOPPED)? {
                Some(status) => {
                    self.reaped = true;
                    return if status.success() { Ok(()) } else { Err(STOPPED.into()) };
                }
                None => thread::sleep(POLL),
            }
        }
    }
}

fn check(deadline: Option<Instant>, cancel: Option<&Path>) -> Result<Duration, String> {
    if cancel.is_some_and(Path::exists) {
        return Err(CANCELLED.into());
    }
    let remaining = deadline.map_or(POLL, |time| time.saturating_duration_since(Instant::now()));
    if remaining.is_zero() { Err(TIMEOUT.into()) } else { Ok(remaining) }
}

fn receive<T>(channel: &Receiver<T>, deadline: Option<Instant>, cancel: Option<&Path>) -> Result<T, String> {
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
        #[cfg(windows)]
        drop(self.job.take());
        #[cfg(unix)]
        if !self.reaped {
            // The leader's ID has not been reaped and cannot be reused. A descendant may still hold a pipe.
            unsafe { libc::kill(-(self.child.id() as i32), libc::SIGKILL); }
        }
        if !self.reaped { let _ = self.child.kill(); }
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

#[cfg(all(test, windows))]
mod windows_tests {
    use super::*;

    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
    use windows_sys::Win32::{
        Foundation::{WAIT_OBJECT_0, WAIT_TIMEOUT},
        System::{
            JobObjects::IsProcessInJob,
            Threading::{
                OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE, WaitForSingleObject,
            },
        },
    };

    fn supervised(pipes: &Pipes, pid: u32) -> OwnedHandle {
        let raw = unsafe { OpenProcess(PROCESS_SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) };
        assert!(!raw.is_null());
        let handle = unsafe { OwnedHandle::from_raw_handle(raw) };
        let job = pipes.job.as_ref().unwrap().as_raw_handle();
        let mut member = 0;
        assert_ne!(unsafe { IsProcessInJob(raw, job, &mut member) }, 0);
        assert_ne!(member, 0);
        assert_eq!(unsafe { WaitForSingleObject(raw, 0) }, WAIT_TIMEOUT);
        handle
    }

    #[test]
    fn windows_job_closes_a_running_worker() {
        let mut command = Command::new("cmd.exe");
        command.args(["/d", "/c", "set /p input="]);
        let mut pipes = Pipes::spawn(command, 1024, true).unwrap();
        let worker = supervised(&pipes, pipes.child.id());
        // Close just the job, without Pipes::drop's direct child kill.
        drop(pipes.job.take());
        assert_eq!(unsafe { WaitForSingleObject(worker.as_raw_handle(), 5000) }, WAIT_OBJECT_0);
    }

    #[test]
    #[ignore = "requires the Windows Python virtual environment"]
    fn windows_venv_descendants_stop_on_cancel_and_timeout() {
        let python = std::env::var_os("VEIL_DEV_PYTHON").map(std::path::PathBuf::from)
            .unwrap_or_else(|| Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../../../engines/python/.venv/Scripts/python.exe"));
        // The launcher, interpreter and nested interpreter can all precede
        // the first IPC request. The leaf inherits stdout and holds it open.
        let script = r#"
import os, subprocess, sys
leaf = 'import os,time; print(os.getppid(), os.getpid(), flush=True); time.sleep(30)'
subprocess.run([sys.executable, '-I', '-c', leaf], check=True)
"#;
        for cancel in [true, false, true] {
            let mut command = Command::new(&python);
            command.args(["-I", "-c", script]);
            let pipes = Pipes::spawn(command, 1024, true).unwrap();
            let ready = pipes.receive(Instant::now() + Duration::from_secs(10), None).unwrap();
            let mut workers = vec![supervised(&pipes, pipes.child.id())];
            for pid in std::str::from_utf8(&ready).unwrap().split_whitespace() {
                workers.push(supervised(&pipes, pid.parse().unwrap()));
            }
            assert_eq!(workers.len(), 3);
            let signal = tempfile::NamedTempFile::new().unwrap();
            let result = pipes.receive(Instant::now() + Duration::from_millis(100),
                                       cancel.then_some(signal.path()));
            assert_eq!(result.unwrap_err(), if cancel { CANCELLED } else { TIMEOUT });
            drop(pipes);
            for worker in workers {
                assert_eq!(unsafe { WaitForSingleObject(worker.as_raw_handle(), 5000) }, WAIT_OBJECT_0);
            }
        }
    }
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
        assert_eq!(pipes.receive(None::<Instant>, Some(cancelled.path())).unwrap_err(), CANCELLED);
        drop(pipes);
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "printf 'ok\\n'"]);
        let pipes = Pipes::spawn(command, 8, true).unwrap();
        assert_eq!(pipes.receive(Instant::now() + Duration::from_secs(1), None).unwrap(), b"ok\n");
    }
}

#[cfg(all(test, target_os = "linux"))]
mod namespace_tests {
    use super::*;
    use std::fs::{File, OpenOptions};
    use std::os::fd::AsRawFd;
    use std::path::PathBuf;

    const LEAF: &str = r#"
import ctypes, fcntl, os, socket, sys, time
from pathlib import Path

root, port = sys.argv[1:3]
libc = ctypes.CDLL(None, use_errno=True)
def try_host_loopback():
    with socket.socket() as sock:
        address = b'\x02\x00' + int(port).to_bytes(2, 'big') + socket.inet_aton('127.0.0.1') + b'\0' * 8
        return libc.connect(sock.fileno(), address, len(address))
assert try_host_loopback() == -1
try:
    socket.getaddrinfo('veil-fixture.invalid', 443)
except OSError:
    pass
else:
    raise AssertionError('Unexpected DNS result')
assert not os.environ.get('WAYLAND_DISPLAY')
assert not os.path.exists(os.path.join(root, '..', 'outside-secret'))
fd = os.open(os.path.join(root, 'worker-lease'), os.O_CREAT | os.O_RDWR, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
child = os.fork()
if child == 0:
    print('ready', flush=True)
    time.sleep(60)
else:
    os.waitpid(child, 0)
"#;

    fn acquire(file: &File) -> bool {
        unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) == 0 }
    }

    #[test]
    #[ignore = "requires an isolated Nix shell and a working unprivileged bubblewrap"]
    fn namespace_parent_death_releases_nested_processes_and_blocks_native_network() {
        let port = std::env::var("VEIL_FIXTURE_PORT").ok();
        if let Some(root) = std::env::var_os("VEIL_FIXTURE_CRASH_ROOT") {
            let root = PathBuf::from(root);
            let bwrap = PathBuf::from(std::env::var_os("VEIL_TEST_BWRAP").unwrap());
            let python = PathBuf::from(std::env::var_os("VEIL_DEV_PYTHON").unwrap());
            let prefix = python.parent().unwrap().parent().unwrap();
            let mut command = Command::new(&python);
            let mode = std::env::var("VEIL_FIXTURE_CRASH_CHECKPOINT").unwrap();
            command.args(["-I", "-u", "-c", LEAF]).arg(&root).arg(port.unwrap_or_else(|| "9".into()));
            let wrapped = sandbox(&bwrap, prefix, command, Some(&root), None, false);
            let deadline = Instant::now() + Duration::from_secs(10);
            let pipes = Pipes::spawn(wrapped, 4096, true).unwrap();
            assert_eq!(pipes.receive(deadline, None).unwrap(), b"ready\n");
            let blocked = thread::spawn(move || {
                if mode == "worker-write" {
                    pipes.send(vec![0; 1_000_000], deadline, None).unwrap();
                } else {
                    pipes.receive(deadline, None).unwrap();
                }
            });
            assert!(!blocked.is_finished());
            crate::foundation_tests::crash_checkpoint(
                &std::env::var("VEIL_FIXTURE_CRASH_CHECKPOINT").unwrap()
            );
            return;
        }

        // The isolated child targets a known listener rather than the public network.
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let parent = tempfile::tempdir().unwrap();
        let root = parent.path().join("visible");
        std::fs::create_dir(&root).unwrap();
        std::fs::write(parent.path().join("outside-secret"), b"fictional").unwrap();
        let test = "process::namespace_tests::namespace_parent_death_releases_nested_processes_and_blocks_native_network";
        for mode in ["worker-write", "worker-read", "worker-write", "worker-read"] {
            let barrier = root.join("barrier");
            let mut child = crate::foundation_tests::fixture_at(test, mode, &root)
                .env("VEIL_FIXTURE_PORT", listener.local_addr().unwrap().port().to_string())
                .spawn().unwrap();
            let announced = Instant::now() + Duration::from_secs(12);
            while !barrier.exists() && Instant::now() < announced && child.try_wait().unwrap().is_none() {
                thread::sleep(POLL);
            }
            let held = OpenOptions::new().write(true).open(root.join("worker-lease"));
            assert!(child.kill().is_ok(), "namespace fixture stopped before the crash checkpoint");
            child.wait().unwrap();
            assert!(barrier.exists(), "namespace fixture failed to signal readiness");
            std::fs::remove_file(barrier).unwrap();
            let held = held.unwrap();
            let deadline = Instant::now() + Duration::from_secs(3);
            while !acquire(&held) {
                assert!(Instant::now() < deadline, "descendant still owns the lease");
                thread::sleep(POLL);
            }
            drop(held);
            assert!(std::matches!(listener.accept(), Err(error) if error.kind() == std::io::ErrorKind::WouldBlock));
        }
    }
}
