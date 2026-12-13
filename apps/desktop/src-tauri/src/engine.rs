//! Local engine IPC. Download workers never receive the detection request format.
use serde::Serialize;
use serde_json::{Value, json};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, TryLockError};
use std::time::{Duration, Instant};
use tauri::State;
use tauri_plugin_dialog::DialogExt;

use crate::process::{CANCELLED, Pipes};
const MAX_FRAME: usize = 16_000_000;
const MAX_REQUEST: usize = 5_000_000;
const PROTOCOL: u64 = 1;
const ENGINE_TIMEOUT: Duration = Duration::from_secs(180);

struct Worker {
    pipes: Pipes,
    sequence: u64,
}

impl Worker {
    fn start(mode: &str, root: &Path) -> Result<Self, String> {
        let module = "veil_engine.service";
        #[cfg(all(debug_assertions, target_os = "linux"))]
        let module = if mode == "serve"
            && std::env::var("VEIL_DEV_77").as_deref() == Ok("1")
            && root.join("preview77.enabled").is_file()
        {
            "veil_engine.preview_service"
        } else {
            module
        };
        let mut command = crate::python_command(module)?;
        command.args([mode.as_ref(), root.as_os_str()]);
        if mode == "serve" {
            #[cfg(not(debug_assertions))]
            {
                let runtime = command.get_current_dir().and_then(Path::parent)
                    .ok_or("Unable to locate optional runtime resources.")?;
                #[cfg(windows)]
                let optional = runtime.join("gliner/Scripts/python.exe");
                #[cfg(not(windows))]
                let optional = runtime.join("gliner/bin/python");
                command.arg(optional);
            }
            #[cfg(debug_assertions)]
            if let Some(optional) = std::env::var_os("VEIL_DEV_GLINER_PYTHON").map(PathBuf::from)
                .filter(|path| path.is_absolute()) {
                command.arg(optional);
            }
        }
        if mode == "download" {
            command.env_remove("HF_HUB_OFFLINE");
        }
        let command = crate::process::local_worker(command, Some(root), None, mode == "download")?;
        Ok(Self { pipes: Pipes::spawn(command, MAX_FRAME, true)?, sequence: 0 })
    }

    fn send(&self, request: &Value, deadline: Instant, cancellation: Option<&Path>) -> Result<(), String> {
        let mut frame = serde_json::to_vec(request).map_err(|_| "Invalid local engine request")?;
        frame.push(b'\n');
        if frame.len() > MAX_REQUEST {
            return Err("The local engine request exceeds the size limit.".into());
        }
        self.pipes.send(frame, deadline, cancellation)
    }

    fn receive(&self, deadline: Instant, cancellation: Option<&Path>) -> Result<Value, String> {
        let frame = self.pipes.receive(deadline, cancellation)?;
        serde_json::from_slice(&frame).map_err(|_| "Invalid response from the local engine".into())
    }

    fn exchange(&mut self, mut request: Value, deadline: Instant, cancellation: Option<&Path>) -> Result<Value, String> {
        self.sequence = self.sequence.checked_add(1).ok_or("Local engine sequence exhausted.")?;
        request["request_id"] = self.sequence.into();
        self.send(&request, deadline, cancellation)?;
        let reply = self.receive(deadline, cancellation)?;
        if reply["request_id"] != self.sequence || reply["protocol"] != PROTOCOL {
            return Err("The local engine returned an incompatible or stale response.".into());
        }
        Ok(reply)
    }
}

#[derive(Clone, Default)]
pub struct EngineState {
    worker: Arc<Mutex<Option<Worker>>>,
    detection: Arc<Mutex<Option<PathBuf>>>,
    download: Arc<Mutex<Option<Download>>>,
}

#[derive(Serialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum StatusRead {
    Ready { snapshot: Value },
    Busy,
}

fn engine_root(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    Ok(crate::veil_data_directory(app)?.join("privacy-engine"))
}

#[cfg(windows)]
pub(crate) fn check_installed_runtime(path: &Path) -> Result<(), String> {
    let status = EngineState::default().request(path, json!({"action": "status"}))?;
    if status["runtime_capabilities"]["onnx"]["usable"] != true {
        return Err("The installed Veil ONNX runtime could not start.".into());
    }
    Ok(())
}

fn payload(mut frame: Value) -> Result<Value, String> {
    if let Some(message) = frame.get("error").and_then(Value::as_str) {
        return Err(message.to_owned());
    }
    frame
        .as_object_mut()
        .and_then(|object| object.remove("result"))
        .ok_or_else(|| "Invalid response from the local engine".into())
}

impl EngineState {
    fn request(&self, root: &Path, request: Value) -> Result<Value, String> {
        self.request_with_cancel(root, request, None)
    }

    fn request_with_cancel(
        &self,
        root: &Path,
        request: Value,
        cancellation: Option<&Path>,
    ) -> Result<Value, String> {
        let mut entry = self.worker.try_lock().map_err(|_| "The local engine is busy. Try again when the current operation finishes.")?;
        Self::exchange(&mut entry, root, request, cancellation)
    }

    fn exchange(
        entry: &mut Option<Worker>,
        root: &Path,
        request: Value,
        cancellation: Option<&Path>,
    ) -> Result<Value, String> {
        let deadline = Instant::now() + ENGINE_TIMEOUT;
        if entry.is_none() {
            let mut worker = Worker::start("serve", root)?;
            let hello = worker.exchange(json!({"action": "hello"}), deadline.min(Instant::now() + Duration::from_secs(20)), cancellation)?;
            if payload(hello)?["protocol"] != PROTOCOL {
                return Err("The installed Python engine uses an incompatible protocol.".into());
            }
            *entry = Some(worker);
        }
        let result = entry.as_mut().expect("initialized worker").exchange(request, deadline, cancellation);
        if result.is_err() {
            *entry = None;
        }
        payload(result?)
    }

    fn read_status(&self, root: &Path) -> Result<StatusRead, String> {
        let mut entry = match self.worker.try_lock() {
            Ok(entry) => entry,
            Err(TryLockError::WouldBlock) => return Ok(StatusRead::Busy),
            Err(TryLockError::Poisoned(_)) => return Err("The local engine is unavailable".into()),
        };
        let snapshot = Self::exchange(&mut entry, root, json!({"action": "status"}), None)?;
        Ok(StatusRead::Ready { snapshot: include_mapping_components(snapshot)? })
    }

    pub(crate) fn detect(
        &self,
        root: &Path,
        text: String,
        entities: Vec<String>,
        rules: Vec<crate::protection::DetectionRule>,
        options: crate::protection::DetectionOptions,
        structure: Option<crate::documents::TableLayout>,
    ) -> Result<Value, String> {
        crate::validate_detection_request(&text, &entities)?;
        options.validate()?;
        let directory =
            tempfile::tempdir().map_err(|_| "Unable to prepare detection cancellation")?;
        let cancel_path = directory.path().join("cancel");
        {
            let mut detection = self
                .detection
                .lock()
                .map_err(|_| "The local engine is unavailable")?;
            if detection.is_some() {
                return Err("Detection is already running".into());
            }
            *detection = Some(cancel_path.clone());
        }
        let result = self.request_with_cancel(
            root,
            json!({
                "action": "detect", "text": text, "entities": entities,
                "rules": rules, "language": options.language, "options": options, "structure": structure,
            }),
            Some(&cancel_path),
        );
        let mut detection = self
            .detection
            .lock()
            .map_err(|_| "The local engine is unavailable")?;
        *detection = None;
        if cancel_path.exists() {
            return Err("Detection was cancelled.".into());
        }
        result
    }
}

fn include_mapping_components(mut snapshot: Value) -> Result<Value, String> {
    snapshot["algorithms"]
        .as_array_mut()
        .ok_or("Invalid component registry")?
        .extend(crate::protection::MappingMode::components());
    Ok(snapshot)
}

#[tauri::command]
pub async fn engine_status(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
) -> Result<StatusRead, String> {
    let root = engine_root(&app)?;
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || state.read_status(&root))
        .await
        .map_err(|_| "The engine status task stopped unexpectedly".to_owned())?
}

pub(crate) async fn detect_local(
    app: tauri::AppHandle,
    state: EngineState,
    text: String,
    entities: Vec<String>,
    rules: Vec<crate::protection::DetectionRule>,
    options: crate::protection::DetectionOptions,
    structure: Option<crate::documents::TableLayout>,
) -> Result<Value, String> {
    let root = engine_root(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        state.detect(&root, text, entities, rules, options, structure)
    })
    .await
    .map_err(|_| "The local detection task stopped unexpectedly".to_owned())?
}

#[tauri::command]
pub fn cancel_detection(state: State<'_, EngineState>) -> Result<(), String> {
    if let Some(path) = state
        .detection
        .lock()
        .map_err(|_| "The local engine is unavailable")?
        .as_ref()
    {
        std::fs::write(path, []).map_err(|_| "Unable to cancel detection")?;
    }
    Ok(())
}

#[tauri::command]
pub async fn engine_configuration(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
    action: String,
    id: Option<String>,
    profile: Option<Value>,
    mappings: Option<Value>,
    reset_token: Option<String>,
) -> Result<Value, String> {
    if !matches!(
        action.as_str(),
        "status"
            | "model_load"
            | "model_unload"
            | "model_remove"
            | "model_configuration"
            | "model_configure"
            | "model_label_reset_preview"
            | "model_label_reset"
            | "profile_save"
            | "profile_save_recommended"
            | "profile_activate"
            | "profile_delete"
    ) {
        return Err("Unsupported engine configuration action".into());
    }
    let root = engine_root(&app)?;
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let data = state.request(
            &root,
            json!({"action": action, "id": id, "profile": profile, "mappings": mappings,
                "reset_token": reset_token}),
        )?;
        if action == "status" {
            return include_mapping_components(data);
        }
        Ok(data)
    })
    .await
    .map_err(|_| "The engine configuration task stopped unexpectedly".to_owned())?
}

#[tauri::command]
pub async fn import_engine_file(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
    kind: String,
) -> Result<Option<Value>, String> {
    let root = engine_root(&app)?;
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let dialog = app.dialog().file();
        let (selected, action) = match kind.as_str() {
            "model_file" => (
                dialog
                    .add_filter(
                        "Model files",
                        &["onnx", "gguf", "safetensors", "json", "veilmodel"],
                    )
                    .blocking_pick_file(),
                "model_import",
            ),
            "model_directory" => (dialog.blocking_pick_folder(), "model_import"),
            "profile" => (
                dialog
                    .add_filter("Veil profile", &["json"])
                    .blocking_pick_file(),
                "profile_import",
            ),
            _ => return Err("Choose a supported import type".into()),
        };
        let Some(file) = selected else {
            return Ok(None);
        };
        let path = file
            .into_path()
            .map_err(|_| "Choose a local file or folder")?;
        #[cfg(all(target_os = "linux", not(debug_assertions)))]
        {
            let _ = state;
            import_in_sandbox(&root, &path, action).map(Some)
        }
        #[cfg(not(all(target_os = "linux", not(debug_assertions))))]
        state.request(&root, json!({"action": action, "path": path})).map(Some)
    })
    .await
    .map_err(|_| "The import task stopped unexpectedly".to_owned())?
}

#[cfg(all(target_os = "linux", not(debug_assertions)))]
fn import_in_sandbox(root: &Path, path: &Path, action: &str) -> Result<Value, String> {
    let metadata = std::fs::symlink_metadata(path).map_err(|_| "Unable to open the selected model or profile.")?;
    let alias = Path::new("/veil-import");
    let name = path.file_name().ok_or("Choose a named model or profile.")?;
    let archive = path.extension().and_then(std::ffi::OsStr::to_str)
        .is_some_and(|extension| extension.eq_ignore_ascii_case("veilmodel"));
    let selected = alias.join(name);
    let (source, target) = if metadata.is_dir() || (metadata.is_file() && (archive || action == "profile_import")) {
        (path, selected.as_path())
    } else if metadata.is_file() {
        // Raw weights and manifests can reference sibling artifact files.
        (path.parent().ok_or("Choose a local model folder.")?, alias)
    } else {
        return Err("Choose a regular local model file, directory, or profile.".into());
    };
    let mut command = crate::python_command("veil_engine.service")?;
    command.args(["import".as_ref(), root.as_os_str()]);
    let command = crate::process::local_worker(command, Some(root), Some((source, target)), false)?;
    let frame = crate::process::run(command, &json!({"action": action, "path": selected}),
                                    MAX_REQUEST, MAX_FRAME, ENGINE_TIMEOUT)?;
    payload(frame)
}

#[tauri::command]
pub async fn export_engine_profile(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
    id: String,
) -> Result<bool, String> {
    let root = engine_root(&app)?;
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let profile = state.request(&root, json!({"action": "profile_export", "id": id}))?;
        let Some(file) = app
            .dialog()
            .file()
            .add_filter("Veil profile", &["json"])
            .set_file_name("veil-profile.json")
            .blocking_save_file()
        else {
            return Ok(false);
        };
        let path = file.into_path().map_err(|_| "Choose a local file")?;
        let mut pending =
            tempfile::NamedTempFile::new_in(path.parent().ok_or("Invalid output folder")?)
                .map_err(|_| "Unable to prepare the profile file")?;
        serde_json::to_writer_pretty(&mut pending, &profile)
            .map_err(|_| "Unable to write the profile file")?;
        pending
            .as_file()
            .sync_all()
            .map_err(|_| "Unable to save the profile file")?;
        pending
            .persist(path)
            .map_err(|_| "Unable to replace the profile file")?;
        Ok(true)
    })
    .await
    .map_err(|_| "The profile export task stopped unexpectedly".to_owned())?
}

#[derive(Clone, Serialize)]
pub struct Download {
    id: String,
    status: &'static str,
    progress: Option<Value>,
    error: Option<String>,
    #[serde(skip)]
    cancel_path: PathBuf,
}

#[tauri::command]
pub fn model_download_status(state: State<'_, EngineState>) -> Result<Option<Download>, String> {
    Ok(state
        .download
        .lock()
        .map_err(|_| "The model download service is unavailable")?
        .clone())
}

#[tauri::command]
pub fn cancel_model_download(state: State<'_, EngineState>) -> Result<(), String> {
    let mut current = state
        .download
        .lock()
        .map_err(|_| "The model download service is unavailable")?;
    if let Some(job) = current.as_mut().filter(|job| job.status == "running") {
        std::fs::write(&job.cancel_path, []).map_err(|_| "Unable to cancel the model download")?;
        job.status = "cancelling";
    }
    Ok(())
}

#[tauri::command]
pub fn start_model_download(
    app: tauri::AppHandle,
    state: State<'_, EngineState>,
    source: Option<String>,
    model_id: Option<String>,
    authorized: bool,
) -> Result<Download, String> {
    let valid_source = source.as_deref().is_some_and(|source| !source.is_empty() && source.len() <= 640);
    let valid_model = model_id.as_deref().is_some_and(|id| {
        id.len() == 64 && id.bytes().all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
    });
    if !authorized || !((valid_source && model_id.is_none()) || (valid_model && source.is_none())) {
        return Err("Choose a Hugging Face model and authorize its download".into());
    }
    let root = engine_root(&app)?;
    let jobs = state.download.clone();
    let mut current = jobs
        .lock()
        .map_err(|_| "The model download service is unavailable")?;
    if current
        .as_ref()
        .is_some_and(|job| matches!(job.status, "running" | "cancelling"))
    {
        return Err("Wait for the current model download to finish".into());
    }
    let directory = tempfile::tempdir().map_err(|_| "Unable to prepare the download")?;
    let cancel_path = directory.path().join("cancel");
    let initial = Download {
        id: uuid::Uuid::new_v4().to_string(),
        status: "running",
        progress: None,
        error: None,
        cancel_path: cancel_path.clone(),
    };
    *current = Some(initial.clone());
    drop(current);
    tauri::async_runtime::spawn_blocking(move || {
        let request = json!({"source": source, "model_id": model_id, "authorized": authorized,
            "cancel_path": cancel_path});
        let result = run_download(&root, &request, &jobs);
        if let Ok(mut entry) = jobs.lock() {
            if let Some(job) = entry.as_mut() {
                match result {
                    Ok(_) => job.status = "finished",
                    Err(error) if error == "Model download cancelled." => job.status = "cancelled",
                    Err(error) => {
                        job.status = "failed";
                        job.error = Some(error);
                    }
                }
            }
        }
        drop(directory);
    });
    Ok(initial)
}

fn run_download(
    root: &Path,
    request: &Value,
    jobs: &Mutex<Option<Download>>,
) -> Result<Value, String> {
    let worker = Worker::start("download", root)?;
    let cancel = request["cancel_path"].as_str().map(Path::new);
    let normalize_cancel = |error: String| {
        if error == CANCELLED { "Model download cancelled.".into() } else { error }
    };
    let deadline = Instant::now() + Duration::from_secs(1800);
    let mut message = request.clone();
    message.as_object_mut().ok_or("Invalid download request.")?.remove("cancel_path");
    worker.send(&message, deadline.min(Instant::now() + Duration::from_secs(20)), cancel)
        .map_err(normalize_cancel)?;
    loop {
        let frame = worker.receive(deadline.min(Instant::now() + Duration::from_secs(90)), cancel)
            .map_err(normalize_cancel)?;
        if let Some(progress) = frame.get("progress") {
            if let Ok(mut entry) = jobs.lock() {
                if let Some(job) = entry.as_mut() {
                    job.progress = Some(progress.clone());
                }
            }
        } else {
            return payload(frame);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(all(debug_assertions, target_os = "linux"))]
    #[test]
    #[ignore = "requires opt-in and local R13C models"]
    fn preview77_desktop_profiles_ipc() {
        assert_eq!(std::env::var("VEIL_DEV_77").unwrap(), "1");
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        std::fs::write(root.join("preview77.enabled"), b"").unwrap();
        let state = EngineState::default();
        let status = state.request(root, json!({"action":"status"})).unwrap();
        assert!(status["active_profile"].is_null());
        assert_eq!(status["profiles"], json!([]));
        assert_eq!(status["models"], json!([]));
        assert_eq!(status["tracer_pack"]["ready"], false);
        let mut last_id = Value::Null;
        for mode in ["fast", "accurate"] {
            let component = format!("veil-{mode}-preview");
            let mut doc = status["profile_template"].clone();
            doc["name"] = json!(mode);
            doc["steps"][0]["component"] = json!("taxonomy-aware");
            doc["steps"].as_array_mut().unwrap().insert(0,
                json!({"capability":"span_detection","component":component}));
            let profile = state.request(root, json!({"action":"profile_save","profile":doc})).unwrap();
            last_id = profile["id"].clone();
            state.request(root, json!({"action":"profile_activate","id":profile["id"]})).unwrap();
            let result = state.detect(root, "📄 Email: alex@example.org".into(),
                vec!["EMAIL_ADDRESS".into()], vec![], Default::default(), None).unwrap();
            assert_eq!(result["detections"][0]["text"], "alex@example.org");
            let status = state.request(root, json!({"action":"status"})).unwrap();
            assert!(status["last_run"]["metrics"].as_array().unwrap().iter().any(|m|
                m["component"] == component.as_str() && m["model_calls"] == 1));
            let example = concat!(
                "Employee: Daniel Mercer\nEmployee ID: HR-88319\nEmail: daniel.mercer@example.com\n",
                "Phone: +1 202-555-0147\nAddress: 125 Example Street\n\n",
                "Bank account number: 1234567890123456\nPayment card: 4242 4242 4242 4242\n\n",
                "Inventory SKU: HR-88319\nTotal rows processed: 1234567890\n\n",
                "Daniel Mercer submitted his resignation yesterday."
            );
            let repeated = state.detect(root, example.into(),
                vec!["PERSON".into(), "EMPLOYEE_ID".into(), "ACCOUNT_NUMBER".into(),
                     "PHONE_NUMBER".into(), "EMAIL_ADDRESS".into(), "CREDIT_CARD".into(),
                     "BANK_ACCOUNT".into(), "STREET_ADDRESS".into()],
                vec![], Default::default(), None).unwrap();
            let hits = repeated["detections"].as_array().unwrap();
            for (start, name) in example.match_indices("Daniel Mercer") {
                assert!(hits.iter().any(|s| s["entity_type"] == "PERSON" && s["text"] == name
                    && s["start"] == start && s["end"] == start + name.len()
                    && s["requires_review"] != true), "Incomplete name in {mode}: {hits:?}");
            }
            for label in ["Inventory SKU: ", "Total rows processed: "] {
                let start = example.find(label).unwrap() + label.len();
                let end = start + example[start..].find('\n').unwrap();
                assert!(!hits.iter().any(|s| s["requires_review"] != true
                    && s["start"].as_u64().unwrap() < end as u64
                    && s["end"].as_u64().unwrap() > start as u64));
            }
            println!("Two full names and both business controls verified in {mode}");
            let counts = state.detect(root, "Record count: 2025550147".into(),
                vec!["ACCOUNT_NUMBER".into(), "PHONE_NUMBER".into()], vec![],
                Default::default(), None).unwrap();
            assert!(counts["detections"].as_array().unwrap().iter()
                .all(|span| span["requires_review"] == true));
            let error = state.detect(root, "x".repeat(513), vec!["PERSON".into()],
                vec![], Default::default(), None).unwrap_err();
            assert!(error.contains("512"));
            println!("Desktop IPC passed for {mode}");
        }
        drop(state);
        let state = EngineState::default();
        let status = state.request(root, json!({"action":"status"})).unwrap();
        assert_eq!(status["profiles"].as_array().unwrap().len(), 2);
        assert_eq!(status["active_profile"], last_id);
    }

    #[test]
    #[ignore = "requires the local Python engine and its base dependencies"]
    fn affiliated_role_profile_returns_review_only_spans_through_ipc() {
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        let state = EngineState::default();
        let profile = state.request(root, json!({"action": "profile_save", "profile": {
            "schema": 1, "name": "Fictional affiliated role profile", "policy": "static",
            "legacy_nlp": false, "languages": ["fr"], "budget": {},
            "steps": [
                {"component": "affiliated-roles-v1", "capability": "span_detection"},
                {"component": "taxonomy-aware", "capability": "detection_fusion"},
                {"component": "veil-ranking", "capability": "entity_ranking"}
            ]
        }})).unwrap();
        state.request(root, json!({"action": "profile_activate", "id": profile["id"]})).unwrap();

        let role = "la seule chercheuse de son institut spécialisée en mycologie";
        let text = format!("🌱 {role}. Contact: fixture@example.org.");
        let options = || crate::protection::DetectionOptions {
            language: "fr".into(),
            ..Default::default()
        };
        let reviewed = state.detect(
            root, text.clone(), vec!["INDIRECT_IDENTIFIER".into(), "EMAIL_ADDRESS".into()],
            vec![], options(), None,
        ).unwrap();
        assert_eq!(reviewed["detections"][0]["text"], role);
        assert_eq!(reviewed["detections"][0]["start"], 2);
        assert_eq!(reviewed["detections"][0]["end"], role.chars().count() + 2);
        assert_eq!(reviewed["detections"][0]["requires_review"], true);
        assert_eq!(reviewed["detections"][1]["text"], "fixture@example.org");

        let email_only = state.detect(root, text, vec!["EMAIL_ADDRESS".into()], vec![], options(), None).unwrap();
        assert_eq!(email_only["detections"].as_array().unwrap().len(), 1);
        assert_eq!(email_only["detections"][0]["text"], "fixture@example.org");
    }

    #[test]
    #[ignore = "requires the local Python engine and spreadsheet libraries"]
    fn spreadsheet_review_flows_through_native_import_and_engine() {
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        let state = EngineState::default();
        let source = crate::docx::DocxState::default();
        let input = root.join("fictional.csv");
        std::fs::write(&input, "Name,Employee ID,Stock code\n\"🌱 | Atlas\",ZX-48216,ZX-48216\n").unwrap();
        let parsed = crate::documents::import_path_with_limit(&input, 1_048_576, &source).unwrap();
        let profile = state.request(root, json!({"action": "profile_save", "profile": {
            "schema": 1, "name": "Fictional spreadsheet review", "policy": "static",
            "legacy_nlp": false, "languages": ["en"], "budget": {},
            "steps": [
                {"component": "spreadsheet-staff-ids-v1", "capability": "span_detection"},
                {"component": "taxonomy-aware", "capability": "detection_fusion"},
                {"component": "veil-ranking", "capability": "entity_ranking"}
            ]
        }})).unwrap();
        state.request(root, json!({"action": "profile_activate", "id": profile["id"]})).unwrap();
        let layout = source.table_layout(parsed.source_id.as_deref(), &parsed.text).unwrap();
        let entities = vec!["EMPLOYEE_ID".into()];
        let without = state.detect(root, parsed.text.clone(), entities.clone(), vec![], Default::default(), None).unwrap();
        assert_eq!(without["detections"], json!([]));
        let result = state.detect(root, parsed.text.clone(), entities, vec![], Default::default(), layout).unwrap();
        let proposals = result["detections"].as_array().unwrap();
        assert_eq!(proposals.len(), 1);
        assert_eq!(proposals[0]["text"], "ZX-48216");
        assert_eq!(proposals[0]["start"].as_u64().unwrap() as usize,
            parsed.text.split_once("ZX-48216").unwrap().0.chars().count());
        assert_eq!(proposals[0]["requires_review"], true);
    }

    #[test]
    #[ignore = "requires VEIL_PHASE7_TEST_CATALOG pointing to a disposable verified v1 catalog"]
    fn verified_v1_models_run_through_native_ipc() {
        let root = PathBuf::from(std::env::var_os("VEIL_PHASE7_TEST_CATALOG").unwrap());
        let state = EngineState::default();
        let profile = state
            .request(&root, json!({"action": "profile_save_recommended"}))
            .unwrap();
        assert_eq!(profile["recipe"], json!({"id": "veil.default", "version": 1}));
        state
            .request(&root, json!({"action": "profile_activate", "id": profile["id"]}))
            .unwrap();

        let text = "🌱 Patient name: Maya Chen. Email: maya.chen@example.com.";
        let outcome = state
            .detect(
                &root,
                text.into(),
                vec!["PERSON".into(), "EMAIL_ADDRESS".into()],
                vec![],
                Default::default(),
                None,
            )
            .unwrap();
        let hits = outcome["detections"].as_array().unwrap();
        assert!(hits.iter().any(|hit| hit["entity_type"] == "PERSON" && hit["text"] == "Maya Chen"));
        assert!(hits.iter().any(|hit| hit["entity_type"] == "EMAIL_ADDRESS"
            && hit["text"] == "maya.chen@example.com"));
        for hit in hits {
            let start = hit["start"].as_u64().unwrap() as usize;
            let end = hit["end"].as_u64().unwrap() as usize;
            assert_eq!(text.chars().skip(start).take(end - start).collect::<String>(), hit["text"]);
        }
        let status = state.request(&root, json!({"action": "status"})).unwrap();
        assert_eq!(status["active_profile"], profile["id"]);
        assert_eq!(status["last_run"]["complete"], true);
        assert_eq!(status["last_run"]["metrics"].as_array().unwrap().iter().filter(
            |item| item["component"].as_str().is_some_and(|id| id.starts_with("model:"))
                && item["model_calls"].as_u64().unwrap_or(0) > 0
        ).count(), 2);
    }

    #[test]
    fn status_contention_is_typed_and_keeps_mutations_serialized() {
        let directory = tempfile::tempdir().unwrap();
        let state = EngineState::default();
        let held = state.worker.lock().unwrap();
        assert!(matches!(state.read_status(directory.path()), Ok(StatusRead::Busy)));
        let mutation = state.request(directory.path(), json!({"action": "profile_activate", "id": null}));
        assert!(mutation.unwrap_err().contains("engine is busy"));
        drop(held);
        assert!(matches!(state.read_status(directory.path()), Ok(StatusRead::Ready { .. })));
    }

    #[test]
    #[ignore = "requires the local Python engine and its base dependencies"]
    fn active_profile_is_used_through_ipc_and_survives_worker_restart() {
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        let state = EngineState::default();
        let profile = state
            .request(
                root,
                json!({"action": "profile_save", "profile": {
                    "schema": 1, "name": "Fictional rule profile", "policy": "static",
                    "legacy_nlp": false, "languages": ["ar"], "budget": {},
                    "steps": [
                        {"component": "exact-span", "capability": "detection_fusion"},
                        {"component": "confidence-ranking", "capability": "entity_ranking"}
                    ]
                }}),
            )
            .unwrap();
        state
            .request(
                root,
                json!({"action": "profile_activate", "id": profile["id"]}),
            )
            .unwrap();
        drop(state);

        let reopened = EngineState::default();
        let status = reopened.request(root, json!({"action": "status"})).unwrap();
        assert_eq!(status["active_profile"], profile["id"]);
        let text = "🙂 بريد mira@example.com".to_string();
        let categories = vec!["EMAIL_ADDRESS".into()];
        let incompatible = reopened.detect(
            root,
            text.clone(),
            categories.clone(),
            vec![],
            Default::default(),
            None,
        );
        assert!(incompatible.unwrap_err().contains("does not support"));
        let options = crate::protection::DetectionOptions {
            language: "ar".into(),
            ..Default::default()
        };
        let result = reopened
            .detect(root, text, categories, vec![], options, None)
            .unwrap();
        assert_eq!(result["detections"][0]["text"], "mira@example.com");
        assert_eq!(result["detections"][0]["start"], 7);
        let status = reopened.request(root, json!({"action": "status"})).unwrap();
        assert_eq!(status["last_run"]["complete"], true);
        assert!(!status.to_string().contains("mira@example.com"));
        assert!(
            status["last_run"]["metrics"]
                .as_array()
                .unwrap()
                .iter()
                .any(|metric| metric["component"] == "confidence-ranking"
                    && metric["invocations"] == 1)
        );
    }
}
