use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, Ordering},
};

use serde::{Deserialize, Serialize};
use tauri_plugin_dialog::DialogExt;
use zeroize::Zeroizing;

use super::{
    OfficeState,
    store::backup::{Verification, restore_backup},
};

#[derive(Default)]
pub struct BackupState(Arc<Mutex<Option<Arc<AtomicBool>>>>);

struct Job {
    state: Arc<Mutex<Option<Arc<AtomicBool>>>>,
    cancel: Arc<AtomicBool>,
}

impl Drop for Job {
    fn drop(&mut self) {
        if let Ok(mut current) = self.state.lock() {
            *current = None;
        }
    }
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum BackupAction {
    Create { passphrase: Zeroizing<String> },
    Verify { passphrase: Zeroizing<String> },
    Stage { passphrase: Zeroizing<String> },
    Cancel,
}

#[derive(Serialize)]
#[serde(tag = "result", rename_all = "snake_case")]
pub enum BackupResult {
    Saved,
    Verified { verification: Verification },
}

#[tauri::command]
pub async fn office_backup(
    app: tauri::AppHandle,
    office: tauri::State<'_, OfficeState>,
    backup: tauri::State<'_, BackupState>,
    action: BackupAction,
) -> Result<Option<BackupResult>, String> {
    let job = {
        let state = Arc::clone(&backup.0);
        let cancel = {
            let mut active = state
                .lock()
                .map_err(|_| "Office backup control is unavailable.")?;
            if matches!(action, BackupAction::Cancel) {
                if let Some(cancel) = &*active {
                    cancel.store(true, Ordering::Relaxed);
                }
                return Ok(None);
            }
            if active.is_some() {
                return Err("Another Office backup operation is running.".into());
            }
            let cancel = Arc::new(AtomicBool::new(false));
            *active = Some(cancel.clone());
            cancel
        };
        Job { state, cancel }
    };
    let office = Arc::clone(&office.0);
    tauri::async_runtime::spawn_blocking(move || {
        let dialog = || {
            app.dialog()
                .file()
                .add_filter("Veil Office backup", &["veiloffice"])
        };
        match action {
            BackupAction::Create { passphrase } => {
                let Some(file) = dialog()
                    .set_file_name("veil-office.veiloffice")
                    .blocking_save_file()
                else {
                    return Ok(None);
                };
                let path = file
                    .into_path()
                    .map_err(|_| "Choose a local backup file.")?;
                if !path
                    .extension()
                    .and_then(|ext| ext.to_str())
                    .is_some_and(|ext| ext.eq_ignore_ascii_case("veiloffice"))
                {
                    return Err("Save the backup with the .veiloffice extension.".into());
                }
                let guard = office
                    .lock()
                    .map_err(|_| "The Office service is unavailable.")?;
                guard
                    .host()?
                    .with_store(|store| store.create_backup(&path, &passphrase, &job.cancel))?;
                Ok(Some(BackupResult::Saved))
            }
            BackupAction::Verify { ref passphrase } | BackupAction::Stage { ref passphrase } => {
                let Some(file) = dialog().blocking_pick_file() else {
                    return Ok(None);
                };
                let path = file
                    .into_path()
                    .map_err(|_| "Choose a local backup file.")?;
                let destination = if matches!(action, BackupAction::Stage { .. }) {
                    let Some(folder) = app.dialog().file().blocking_pick_folder() else {
                        return Ok(None);
                    };
                    Some(
                        folder
                            .into_path()
                            .map_err(|_| "Choose a local recovery folder.")?,
                    )
                } else {
                    None
                };
                let verification =
                    restore_backup(&path, destination.as_deref(), passphrase, &job.cancel)?;
                Ok(Some(BackupResult::Verified { verification }))
            }
            BackupAction::Cancel => Ok(None),
        }
    })
    .await
    .map_err(|_| "The Office backup operation could not complete.")?
}
