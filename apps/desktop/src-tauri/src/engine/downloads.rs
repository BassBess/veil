use super::{EngineState, Worker, engine_root};
use crate::process::{CANCELLED, TIMEOUT};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Read};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::State;

const UNAVAILABLE: &str = "The model download service is unavailable.";
const SAVE_ERROR: &str = "Veil could not save the model download state.";
const TICKET: &str = "pending-model-download.json";

type Jobs = Arc<Mutex<Option<Download>>>;

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
enum Status {
    Running,
    Pausing,
    Paused,
    Interrupted,
    Cancelling,
    Finished,
    Cancelled,
    Failed,
}

#[derive(Clone, Deserialize, Serialize)]
struct Ticket {
    id: String,
    source: Option<String>,
    model_id: Option<String>,
    progress: Option<Value>,
}

#[derive(Clone, Serialize)]
pub struct Download {
    id: String,
    status: Status,
    source: Option<String>,
    model_id: Option<String>,
    progress: Option<Value>,
    error: Option<String>,
    #[serde(skip)]
    signal: Option<PathBuf>,
}

impl Download {
    fn from_ticket(ticket: &Ticket, status: Status, signal: Option<PathBuf>) -> Self {
        Self {
            id: ticket.id.clone(),
            status,
            source: ticket.source.clone(),
            model_id: ticket.model_id.clone(),
            progress: ticket.progress.clone(),
            error: None,
            signal,
        }
    }
}

fn lowercase_hex(value: &str, length: usize) -> bool {
    value.len() == length
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

fn valid_request(source: Option<&str>, model_id: Option<&str>) -> bool {
    match (source, model_id) {
        (Some(source), None) => !source.trim().is_empty() && source.len() <= 640,
        (None, Some(model_id)) => lowercase_hex(model_id, 64),
        _ => false,
    }
}

fn regular_file(metadata: &fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if metadata.file_attributes() & 0x400 != 0 {
            return false;
        }
    }
    metadata.is_file()
}

fn load_ticket(root: &Path) -> Result<Option<Ticket>, String> {
    let path = root.join(TICKET);
    match fs::symlink_metadata(&path) {
        Ok(metadata) if regular_file(&metadata) && metadata.len() <= 16_384 => {}
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(None),
        _ => return Err("Veil could not read the saved model download.".into()),
    }
    let input = File::open(&path).map_err(|_| "Veil could not read the saved model download.")?;
    let ticket: Ticket = serde_json::from_reader(input.take(16_384))
        .map_err(|_| "The saved model download could not be read.")?;
    if !lowercase_hex(&ticket.id, 32)
        || !valid_request(ticket.source.as_deref(), ticket.model_id.as_deref())
    {
        return Err("The saved model download is invalid.".into());
    }
    Ok(Some(ticket))
}

fn save_ticket(root: &Path, ticket: &Ticket) -> Result<(), String> {
    let mut temporary = tempfile::NamedTempFile::new_in(root).map_err(|_| SAVE_ERROR)?;
    serde_json::to_writer(&mut temporary, ticket).map_err(|_| SAVE_ERROR)?;
    temporary.as_file().sync_all().map_err(|_| SAVE_ERROR)?;
    temporary
        .persist(root.join(TICKET))
        .map_err(|_| SAVE_ERROR)?;
    Ok(())
}

fn remove_ticket(root: &Path) -> Result<(), String> {
    match fs::remove_file(root.join(TICKET)) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
        Err(_) => Err(SAVE_ERROR.into()),
    }
}

fn download_lock(root: &Path) -> Result<File, String> {
    let mut directories = fs::DirBuilder::new();
    directories.recursive(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        directories.mode(0o700);
    }
    directories.create(root).map_err(|_| SAVE_ERROR)?;
    if !fs::symlink_metadata(root).is_ok_and(|metadata| metadata.is_dir()) {
        return Err(SAVE_ERROR.into());
    }
    let path = root.join(".model-download.lock");
    if fs::symlink_metadata(&path).is_ok_and(|metadata| !regular_file(&metadata)) {
        return Err(SAVE_ERROR.into());
    }
    let mut options = OpenOptions::new();
    options.read(true).write(true).create(true).truncate(false);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
    }
    let lock = options.open(path).map_err(|_| SAVE_ERROR)?;
    lock.try_lock()
        .map_err(|_| "A model download is already in use in another Veil window.")?;
    Ok(lock)
}

#[tauri::command]
pub fn model_download_status(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
) -> Result<Option<Download>, String> {
    let current = state.download.lock().map_err(|_| UNAVAILABLE)?;
    if let Some(download) = &*current {
        return Ok(Some(download.clone()));
    }
    Ok(load_ticket(&engine_root(&app)?)?
        .map(|ticket| Download::from_ticket(&ticket, Status::Paused, None)))
}

#[tauri::command]
pub fn start_model_download(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
    source: Option<String>,
    model_id: Option<String>,
    authorized: bool,
) -> Result<Download, String> {
    if !authorized || !valid_request(source.as_deref(), model_id.as_deref()) {
        return Err("Choose a Hugging Face model and authorize its download.".into());
    }
    let root = engine_root(&app)?;
    let lock = download_lock(&root)?;
    if load_ticket(&root)?.is_some() {
        return Err("Resume or cancel the saved download before starting another one.".into());
    }
    let ticket = Ticket {
        id: uuid::Uuid::new_v4().simple().to_string(),
        source,
        model_id,
        progress: None,
    };
    launch(root, ticket, state.download.clone(), lock)
}

#[tauri::command]
pub fn resume_model_download(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
    id: String,
) -> Result<Download, String> {
    let root = engine_root(&app)?;
    let lock = download_lock(&root)?;
    let ticket = load_ticket(&root)?
        .filter(|ticket| ticket.id == id)
        .ok_or("This saved download is no longer available.")?;
    launch(root, ticket, state.download.clone(), lock)
}

fn launch(root: PathBuf, mut ticket: Ticket, jobs: Jobs, lock: File) -> Result<Download, String> {
    let signal = tempfile::Builder::new()
        .prefix(".download-signal-")
        .tempdir_in(&root)
        .map_err(|_| "Unable to prepare the model download.")?;
    let initial = Download::from_ticket(&ticket, Status::Running, Some(signal.path().join("stop")));
    let mut active = jobs.lock().map_err(|_| UNAVAILABLE)?;
    save_ticket(&root, &ticket)?;
    *active = Some(initial.clone());
    drop(active);
    tauri::async_runtime::spawn_blocking(move || {
        let _lock = lock;
        let outcome = run_download(&root, &mut ticket, &jobs, &signal.path().join("stop"));
        let requested = jobs
            .lock()
            .ok()
            .and_then(|active| active.as_ref().map(|job| job.status));
        let (status, error) = match outcome {
            Outcome::Finished => match remove_ticket(&root) {
                Ok(()) => (Status::Finished, None),
                Err(error) => (Status::Interrupted, Some(error)),
            },
            _ if requested == Some(Status::Cancelling) => {
                discard(&root, &ticket.id, Status::Cancelled, None)
            }
            _ if requested == Some(Status::Pausing) => (Status::Paused, None),
            Outcome::Interrupted(error) => (Status::Interrupted, Some(error)),
            Outcome::Failed(error) => discard(&root, &ticket.id, Status::Failed, Some(error)),
        };
        let error = if matches!(status, Status::Paused | Status::Interrupted) {
            save_ticket(&root, &ticket).err().or(error)
        } else {
            error
        };
        finish(&jobs, &ticket.id, status, error);
        drop(signal);
    });
    Ok(initial)
}

fn signal_stop(job: &mut Download, status: Status) -> Result<(), String> {
    let stop = job.signal.as_deref().ok_or(UNAVAILABLE)?;
    fs::write(stop, []).map_err(|_| "Veil could not stop the model download.")?;
    job.status = status;
    Ok(())
}

#[tauri::command]
pub fn pause_model_download(state: State<'_, EngineState>, id: String) -> Result<(), String> {
    pause(&state, Some(&id))
}

pub(crate) fn pause_on_close(state: &EngineState) {
    let _ = pause(state, None);
}

fn pause(state: &EngineState, id: Option<&str>) -> Result<(), String> {
    let mut active = state.download.lock().map_err(|_| UNAVAILABLE)?;
    if let Some(job) = active
        .as_mut()
        .filter(|job| job.status == Status::Running && id.is_none_or(|id| job.id == id))
    {
        signal_stop(job, Status::Pausing)?;
    }
    Ok(())
}

#[tauri::command]
pub fn cancel_model_download(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
    id: String,
) -> Result<(), String> {
    let mut active = state.download.lock().map_err(|_| UNAVAILABLE)?;
    if let Some(job) = active.as_mut().filter(|job| job.id == id) {
        match job.status {
            Status::Running => return signal_stop(job, Status::Cancelling),
            Status::Pausing
            | Status::Cancelling
            | Status::Finished
            | Status::Cancelled
            | Status::Failed => return Ok(()),
            Status::Paused | Status::Interrupted => {}
        }
    }
    let root = engine_root(&app)?;
    let lock = download_lock(&root)?;
    let ticket = load_ticket(&root)?
        .filter(|ticket| ticket.id == id)
        .ok_or("This saved download is no longer available.")?;
    *active = Some(Download::from_ticket(&ticket, Status::Cancelling, None));
    drop(active);
    let jobs = state.download.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let _lock = lock;
        let (status, error) = discard(&root, &ticket.id, Status::Cancelled, None);
        finish(&jobs, &ticket.id, status, error);
    });
    Ok(())
}

fn finish(jobs: &Jobs, id: &str, status: Status, error: Option<String>) {
    if let Ok(mut active) = jobs.lock() {
        if let Some(job) = active.as_mut().filter(|job| job.id == id) {
            job.status = status;
            job.signal = None;
            job.error = error;
        }
    }
}

fn discard(
    root: &Path,
    id: &str,
    status: Status,
    error: Option<String>,
) -> (Status, Option<String>) {
    let clean = (|| {
        let worker = Worker::start("download_cleanup", root)?;
        let deadline = Instant::now() + Duration::from_secs(30);
        worker.send(&json!({"discard": true, "job_id": id}), deadline, None)?;
        let reply = worker.receive(deadline, None)?;
        super::payload(reply)?;
        remove_ticket(root)
    })();
    match clean {
        Ok(()) => (status, error),
        Err(clean_error) => (Status::Interrupted, Some(error.unwrap_or(clean_error))),
    }
}

enum Outcome {
    Finished,
    Interrupted(String),
    Failed(String),
}

fn run_download(root: &Path, ticket: &mut Ticket, jobs: &Jobs, signal: &Path) -> Outcome {
    let mut saved_at = Instant::now();
    let result = (|| {
        let worker = Worker::start("download", root)?;
        let request = json!({"source": ticket.source, "model_id": ticket.model_id, "authorized": true,
            "job_id": ticket.id, "cancel_path": signal});
        worker.send(
            &request,
            Instant::now() + Duration::from_secs(20),
            Some(signal),
        )?;
        loop {
            let frame = worker.receive(Instant::now() + Duration::from_secs(90), Some(signal))?;
            if let Some(progress) = frame.get("progress") {
                // Keep the last known byte count while reconnecting to the model source.
                if progress["total"].is_null()
                    && progress["received"] == 0
                    && ticket.progress.is_some()
                {
                    continue;
                }
                ticket.progress = Some(progress.clone());
                if let Ok(mut active) = jobs.lock() {
                    if let Some(job) = active.as_mut().filter(|job| job.id == ticket.id) {
                        job.progress = ticket.progress.clone();
                    }
                }
                if saved_at.elapsed() >= Duration::from_secs(5) {
                    let _ = save_ticket(root, ticket);
                    saved_at = Instant::now();
                }
            } else {
                return Ok(frame);
            }
        }
    })();
    match result {
        Ok(frame) if frame.get("result").is_some() => Outcome::Finished,
        Ok(frame) => {
            let interrupted = frame["code"] == "download_interrupted";
            let error = super::payload(frame)
                .err()
                .unwrap_or_else(|| "Veil received an invalid download response.".into());
            if interrupted {
                Outcome::Interrupted(error)
            } else {
                Outcome::Failed(error)
            }
        }
        Err(error) if error == CANCELLED || error == TIMEOUT => {
            Outcome::Interrupted("The model download stopped. Resume when ready.".into())
        }
        Err(error) => Outcome::Interrupted(error),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saved_download_survives_restart_and_releases_its_slot() {
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        let ticket = Ticket {
            id: "a".repeat(32),
            source: Some("fictional/model".into()),
            model_id: None,
            progress: Some(json!({"received": 1024, "total": 4096, "file": "model.onnx"})),
        };
        {
            let _lock = download_lock(root).unwrap();
            save_ticket(root, &ticket).unwrap();
            assert!(download_lock(root).is_err());
        }
        let _lock = download_lock(root).unwrap();
        let persisted = load_ticket(root).unwrap().unwrap();
        let visible = Download::from_ticket(&persisted, Status::Paused, None);
        assert_eq!(visible.id, ticket.id);
        assert_eq!(visible.status, Status::Paused);
        assert_eq!(visible.progress, ticket.progress);
        remove_ticket(root).unwrap();
        assert!(load_ticket(root).unwrap().is_none());
    }

    #[test]
    #[ignore = "requires the local Python model store"]
    fn cancel_clears_the_saved_transfer_through_the_real_worker() {
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        let ticket = Ticket {
            id: "b".repeat(32),
            source: Some("fictional/model".into()),
            model_id: None,
            progress: None,
        };
        save_ticket(root, &ticket).unwrap();
        let partial = root.join(".downloads").join(&ticket.id);
        fs::create_dir_all(&partial).unwrap();
        fs::write(partial.join("unfinished.onnx"), b"fictional weights").unwrap();
        let other = root.join("keep.txt");
        fs::write(&other, b"unrelated fixture").unwrap();
        let (status, error) = discard(root, &ticket.id, Status::Cancelled, None);
        assert_eq!(status, Status::Cancelled, "{error:?}");
        assert!(!partial.exists());
        assert!(load_ticket(root).unwrap().is_none());
        assert_eq!(fs::read(other).unwrap(), b"unrelated fixture");
    }
}
