use tauri::Manager;
mod account_key;
mod database;
mod diagnostics;
mod documents;
mod docx;
mod engine;
mod export_review;
#[cfg(test)]
mod foundation_tests;
mod identity_links;
#[cfg(test)]
mod identity_tests;
mod os_auth;
mod office;
mod protection;
mod process;
mod review;
mod setup_choice;
mod vault_storage;
use std::path::PathBuf;
use std::process::Command;

fn validate_detection_request(text: &str, entities: &[String]) -> Result<(), String> {
    if text.trim().is_empty() {
        return Err("Please enter text before detection".into());
    }

    if text.len() > 500_000 {
        return Err("Text exceeds the 500,000-byte limit".into());
    }

    if entities.is_empty() || entities.len() > 128 {
        return Err("Select between 1 and 128 PII categories".into());
    }

    for entity in entities {
        if !review::supported_entity(entity) && !review::custom_entity(entity) {
            return Err(format!("Unsupported PII category: {entity}"));
        }
    }

    Ok(())
}

fn python_command(module: &str) -> Result<Command, String> {
    #[cfg(debug_assertions)]
    let engine_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../engines/python");
    #[cfg(not(debug_assertions))]
    let engine_dir = packaged_python_root(
        &std::env::current_exe().map_err(|_| "Could not locate the Veil executable.")?,
    ).ok_or("The installed Veil Python runtime is missing. Reinstall or extract the complete Veil package.")?;

    #[cfg(all(windows, debug_assertions))]
    let relative_python = "Scripts/python.exe";
    #[cfg(all(windows, not(debug_assertions)))]
    let relative_python = "python.exe";
    #[cfg(not(windows))]
    let relative_python = "bin/python";

    #[cfg(debug_assertions)]
    let python = std::env::var_os("VEIL_DEV_PYTHON").map(PathBuf::from)
        .filter(|path| path.is_absolute()).unwrap_or_else(|| engine_dir.join(".venv").join(relative_python));
    #[cfg(not(debug_assertions))]
    let python = engine_dir.join(relative_python);
    if !python.is_file() {
        return Err("The Veil Python runtime is missing. Check the engine setup or reinstall Veil.".into());
    }
    let mut command = Command::new(python);
    command.env("ORT_DISABLE_TELEMETRY", "1")
        .env("HF_HUB_OFFLINE", "1")
        .env("HF_HUB_DISABLE_TELEMETRY", "1")
        .env("TRANSFORMERS_OFFLINE", "1")
        .env("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
        .env_remove("HF_TOKEN")
        .env_remove("HUGGING_FACE_HUB_TOKEN")
        .env_remove("PYTHONPATH")
        .env_remove("PYTHONHOME");
    #[cfg(debug_assertions)]
    command.args(["-E", "-s"]);
    #[cfg(not(debug_assertions))]
    command.args(["-I"]);
    #[cfg(all(windows, not(debug_assertions)))]
    {
        let native = engine_dir.join("native");
        command.env_remove("WEASYPRINT_DLL_DIRECTORIES").env_remove("FONTCONFIG_FILE").env_remove("FONTCONFIG_PATH");
        if native.is_dir() {
            command.env("WEASYPRINT_DLL_DIRECTORIES", &native);
            let config = native.join("fonts.conf");
            if config.is_file() {
                command.env("FONTCONFIG_FILE", config).env("FONTCONFIG_PATH", &native);
            }
        }
    }
    command.args(["-B", "-X", "utf8", "-m", module]).current_dir(engine_dir);
    Ok(command)
}

#[cfg(any(not(debug_assertions), all(test, windows)))]
fn packaged_python_root(executable: &std::path::Path) -> Option<PathBuf> {
    let directory = executable.parent()?;
    #[cfg(windows)]
    {
        let full_package = directory.join("py");
        if full_package.join("python.exe").is_file() {
            return full_package.canonicalize().ok();
        }
        let installed = directory.join("lib/veil/engine");
        if installed.join("python.exe").is_file() {
            return installed.canonicalize().ok();
        }
        if directory.file_name()?.to_str()?.eq_ignore_ascii_case("bin") {
            let portable = directory.parent()?.join("lib/veil/engine");
            if portable.join("python.exe").is_file() {
                return portable.canonicalize().ok();
            }
        }
        None
    }
    #[cfg(not(windows))]
    directory.join("../lib/veil/engine").canonicalize().ok()
}

#[cfg(all(test, windows))]
#[test]
fn windows_packaged_python_resolves_installed_and_portable_layouts() {
    let root = tempfile::tempdir().unwrap();
    let engine = root.path().join("lib/veil/engine");
    std::fs::create_dir_all(&engine).unwrap();
    std::fs::write(engine.join("python.exe"), []).unwrap();
    let expected = engine.canonicalize().unwrap();
    assert_eq!(packaged_python_root(&root.path().join("Veil.exe")).unwrap(), expected);
    assert_eq!(packaged_python_root(&root.path().join("bin/Veil.exe")).unwrap(), expected);
    assert!(packaged_python_root(&root.path().join("unrelated/Veil.exe")).is_none());
    let full_package = root.path().join("py");
    std::fs::create_dir(&full_package).unwrap();
    std::fs::write(full_package.join("python.exe"), []).unwrap();
    assert_eq!(packaged_python_root(&root.path().join("Veil.exe")).unwrap(), full_package.canonicalize().unwrap());
}

fn engine_command() -> Result<Command, String> {
    process::local_worker(python_command("veil_engine.bridge")?, None, None, false)
}

#[cfg(windows)]
const WINDOWS_RELEASE_IDENTIFIER: &str = "org.veilapp.desktop";
#[cfg(windows)]
const WINDOWS_LEGACY_IDENTIFIER: &str = "com.tauri.dev";

pub(crate) fn veil_data_directory(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    let directory = app.path().app_data_dir().map_err(|_| "Could not locate Veil application data.")?;
    #[cfg(windows)]
    if app.config().identifier == WINDOWS_RELEASE_IDENTIFIER {
        return Ok(directory.with_file_name(WINDOWS_LEGACY_IDENTIFIER));
    }
    Ok(directory)
}

#[cfg(windows)]
fn windows_release_browser_directory(current: PathBuf) -> PathBuf {
    let legacy = current.with_file_name(WINDOWS_LEGACY_IDENTIFIER);
    if !current.exists() && legacy.is_dir() {
        return legacy;
    }
    current
}

#[cfg(all(test, windows))]
#[test]
fn windows_release_keeps_an_existing_browser_profile() {
    let root = tempfile::tempdir().unwrap();
    let current = root.path().join(WINDOWS_RELEASE_IDENTIFIER);
    let legacy = root.path().join(WINDOWS_LEGACY_IDENTIFIER);

    assert_eq!(windows_release_browser_directory(current.clone()), current);
    std::fs::create_dir(&legacy).unwrap();
    assert_eq!(windows_release_browser_directory(current.clone()), legacy);
    assert!(!current.exists());
    std::fs::create_dir(&current).unwrap();
    assert_eq!(windows_release_browser_directory(current.clone()), current);
}

#[cfg(windows)]
pub fn check_windows_runtime() -> Result<(), String> {
    let scratch = tempfile::tempdir().map_err(|_| "Could not prepare runtime check storage.")?;
    engine::check_installed_runtime(&scratch.path().join("models"))?;
    let sample = "Fictional runtime check PERSON_001 EMAIL_001";
    for format in ["pdf", "docx"] {
        let file = protection::render_fresh_document(sample, format)?;
        let reopened = documents::parse_snapshot(&format!("runtime-check.{format}"), &file, 20 * 1024 * 1024)
            .map_err(|error| error.message().to_owned())?;
        if reopened.text.trim() != sample {
            return Err(format!("The installed {format} runtime changed the probe text."));
        }
    }
    office::check_installed_runtime(&scratch.path().join("office/bootstrap.v1"))
}

pub fn write_runtime_diagnostics(destination: &std::path::Path) -> Result<bool, String> {
    diagnostics::write_smoke_report(destination)
}

#[tauri::command]
async fn detect_pii(
    app: tauri::AppHandle,
    state: tauri::State<'_, engine::EngineState>,
    text: String,
    entities: Vec<String>,
) -> Result<serde_json::Value, String> {
    engine::detect_local(app, state.inner().clone(), text, entities, vec![], Default::default(), None).await
}

#[cfg(test)]
fn detect_default(text: String, entities: Vec<String>) -> Result<serde_json::Value, String> {
    run_detection_with_options(text, entities, vec![], Default::default())
}

#[cfg(test)]
fn run_detection_with_options(
    text: String,
    entities: Vec<String>,
    rules: Vec<protection::DetectionRule>,
    options: protection::DetectionOptions,
) -> Result<serde_json::Value, String> {
    let root = tempfile::tempdir().map_err(|_| "Unable to prepare an isolated engine")?;
    engine::EngineState::default().detect(root.path(), text, entities, rules, options, None)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let config = app.config().app.windows.first().ok_or("Missing main window configuration")?;
            let builder = tauri::WebviewWindowBuilder::from_config(app, config)?;
            #[cfg(windows)]
            let builder = if app.config().identifier == WINDOWS_RELEASE_IDENTIFIER {
                builder.data_directory(windows_release_browser_directory(app.path().app_local_data_dir()?))
            } else {
                builder
            };
            let _window = builder
                .on_navigation(|url| {
                    let host = url.host_str();
                    let local = (url.scheme() == "tauri" && host == Some("localhost"))
                        || (matches!(url.scheme(), "http" | "https") && host == Some("tauri.localhost") && url.port().is_none());
                    #[cfg(debug_assertions)]
                    let local = local || (url.scheme() == "http" && host == Some("localhost") && url.port() == Some(5173));
                    local
                })
                .build()?;
            #[cfg(windows)]
            office::device_lock::watch(&_window);
            Ok(())
        })
        .manage(protection::VaultState::default())
        .manage(export_review::ReviewExports::default())
        .manage(documents::DroppedDocuments::default())
        .manage(docx::DocxState::default())
        .manage(engine::EngineState::default())
        .manage(office::OfficeState::default())
        .manage(office::backup::BackupState::default())
        .on_window_event(|window, event| {
            if matches!(event, tauri::WindowEvent::Destroyed) && window.label() == "main" {
                engine::downloads::pause_on_close(&window.state::<engine::EngineState>());
                let _ = engine::cancel_detection(window.state::<engine::EngineState>());
            }
            if let tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) = event {
                window
                    .state::<documents::DroppedDocuments>()
                    .authorize(paths.clone());
            }
        })
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            office::office_action,
            office::office_host_addresses,
            office::workspace::office_workspace,
            office::workspace::office_detect,
            office::backup::office_backup,
            detect_pii,
            engine::cancel_detection,
            engine::engine_configuration,
            engine::engine_status,
            setup_choice::installer_setup_choice,
            diagnostics::runtime_diagnostics,
            engine::import_engine_file,
            engine::export_engine_profile,
            engine::downloads::start_model_download,
            engine::downloads::pause_model_download,
            engine::downloads::resume_model_download,
            engine::downloads::cancel_model_download,
            engine::downloads::model_download_status,
            protection::set_vault_protection,
            protection::save_detection_rules,
            protection::list_detection_rules,
            protection::detect_with_rules,
            protection::reset_vault,
            protection::vault_status,
            protection::verify_vault_integrity,
            protection::unlock_vault,
            protection::lock_vault,
            protection::list_projects,
            protection::create_project,
            protection::rename_project,
            protection::delete_project,
            protection::list_saved_identities,
            protection::save_identity,
            protection::delete_saved_identity,
            protection::find_saved_identity,
            protection::find_vault_matches,
            protection::process_reviewed_text,
            protection::inspect_imported_restoration,
            protection::restore_imported_project_text,
            export_review::invalidate_review_export,
            identity_links::propose_identity_links,
            protection::list_vault_records,
            protection::read_vault_record,
            protection::restore_vault_record,
            protection::list_vault_occurrences,
            protection::preview_vault_restoration,
            protection::clear_vault_records,
            protection::delete_vault_record,
            protection::export_processed_text,
            docx::export_processed_docx,
            docx::export_processed_native,
            docx::export_processed_pdf_layout,
            docx::preview_processed_pdf_page,
            docx::clear_docx_source,
            documents::parse_document,
            documents::parse_dropped_document,
            review::validate_reviewed_detections
        ])
        .run(tauri::generate_context!())
        .expect("error while building Veil");
}

#[cfg(test)]
mod detection_request_tests {
    use super::*;

    fn categories() -> Vec<String> {
        vec!["PERSON".into()]
    }

    #[test]
    fn accepts_valid_request() {
        assert!(validate_detection_request("John Smith", &categories()).is_ok());
    }

    #[test]
    fn rejects_empty_text() {
        assert!(validate_detection_request("   ", &categories()).is_err());
    }

    #[test]
    fn rejects_no_categories() {
        assert!(validate_detection_request("John Smith", &[]).is_err());
    }

    #[test]
    fn rejects_unknown_category() {
        assert!(validate_detection_request("John Smith", &["UNKNOWN".into()]).is_err());
    }

    #[test]
    fn rejects_oversized_input() {
        let text = "a".repeat(500_001);
        assert!(validate_detection_request(&text, &categories()).is_err());
    }
}

#[cfg(test)]
mod detection_review_flow_tests {
    use super::*;
    use crate::review::{validate_reviewed_detections, ReviewedEntity};

    #[test]
    #[ignore = "requires the local Python engine and Arabic model"]
    fn document_references_round_trip_through_sidecar_and_vault() {
        let first = "٠٠٣١٥\u{200f}/\u{200f}٢٤";
        let second = "٠٠٣١٥/٢٥";
        let email = "ada(at)example(dot)com";
        let source = format!("🧪 أرقام القضايا {first} و{second}. ثم {first}. القسم {second}. بريد {email}.");
        let response = run_detection_with_options(
            source.clone(),
            vec!["ID_NUMBER".into(), "EMAIL_ADDRESS".into()],
            vec![],
            protection::DetectionOptions {
                language: "ar".into(),
                ..Default::default()
            },
        )
        .unwrap();
        let reviewed: Vec<ReviewedEntity> = response["detections"]
            .as_array()
            .unwrap()
            .iter()
            .enumerate()
            .map(|(index, item)| {
                let mut item = item.clone();
                item["id"] = format!("reference-{index}").into();
                serde_json::from_value(item).unwrap()
            })
            .collect();
        assert_eq!(
            reviewed
                .iter()
                .map(|span| span.text.as_str())
                .collect::<Vec<_>>(),
            vec![first, second, first, email]
        );
        let expected = format!("🧪 أرقام القضايا ID_001 وID_002. ثم ID_001. القسم {second}. بريد EMAIL_001.");
        let mut vault = protection::SessionVault::default();
        let anonymous = vault
            .process(source.clone(), reviewed.clone(), "anonymize")
            .unwrap();
        assert_eq!(anonymous.text, expected);
        let pseudo = vault.process(source.clone(), reviewed, "pseudonymize").unwrap();
        assert_eq!(pseudo.text, expected);
        assert_eq!(vault.pseudonyms.len(), 3);
        assert_eq!(vault.restore(&pseudo.id).unwrap(), source);
    }

    #[test]
    #[ignore = "requires all four local language models"]
    fn multilingual_detection_rules_and_both_processing_modes() {
        for (language, source, name) in [
            (
                "en",
                "John Smith lives in London. John Smith called.",
                "John Smith",
            ),
            (
                "fr",
                "Jean Dupont habite à Paris. Jean Dupont téléphone.",
                "Jean Dupont",
            ),
            (
                "es",
                "María García vive en Madrid. María García llama.",
                "María García",
            ),
            (
                "ar",
                "محمد أحمد يعيش في بيروت. محمد أحمد يتصل.",
                "محمد أحمد",
            ),
        ] {
            let options = protection::DetectionOptions {
                language: language.into(),
                ..Default::default()
            };
            let response = run_detection_with_options(
                source.into(),
                vec!["PERSON".into()],
                vec![],
                options.clone(),
            )
            .unwrap();
            let spans: Vec<ReviewedEntity> = response["detections"]
                .as_array()
                .unwrap()
                .iter()
                .enumerate()
                .map(|(index, item)| {
                    let mut item = item.clone();
                    item["id"] = format!("hit-{index}").into();
                    serde_json::from_value(item).unwrap()
                })
                .collect();
            assert!(spans.iter().any(|span| span.text == name), "{language}");
            let mut data = protection::SessionVault::default();
            let anonymized = data
                .process(source.into(), spans.clone(), "anonymize")
                .unwrap();
            assert!(!anonymized.text.contains(name));
            assert!(data.records.is_empty());
            assert!(data.pseudonyms.is_empty());
            let pseudonymized = data.process(source.into(), spans, "pseudonymize").unwrap();
            assert_eq!(anonymized.text, pseudonymized.text);
            assert_eq!(data.restore(&pseudonymized.id).unwrap(), source);
            let ignored = protection::DetectionOptions {
                ignored_phrases: vec![protection::DetectionRule {
                    phrase: name.into(),
                    entity_type: "PERSON".into(),
                }],
                ..options
            };
            let response =
                run_detection_with_options(source.into(), vec!["PERSON".into()], vec![], ignored)
                    .unwrap();
            assert!(!response["suppressed"].as_array().unwrap().is_empty());
        }
    }

    #[test]
    #[ignore = "requires engines/python/.venv with the English model installed"]
    fn reviews_only_the_second_occurrence_of_a_detected_email() {
        let email = "mira@example.com";
        let text = format!("\u{1f600} Send to {email} or copy {email} for review.");
        let result = detect_default(text.clone(), vec!["EMAIL_ADDRESS".into()]).unwrap();
        let hits = result["detections"].as_array().unwrap();
        assert_eq!(hits.len(), 2);

        for (hit, (byte_offset, _)) in hits.iter().zip(text.match_indices(email)) {
            let start = text[..byte_offset].chars().count();
            assert_eq!(hit["entity_type"], "EMAIL_ADDRESS");
            assert_eq!(hit["text"], email);
            assert_eq!(hit["start"], start);
            assert_eq!(hit["end"], start + email.len());
        }

        let mut accepted = hits[1].clone();
        accepted["id"] = "detection-1".into();
        let reviewed: ReviewedEntity = serde_json::from_value(accepted).unwrap();
        let approved = validate_reviewed_detections(text, vec![reviewed]).unwrap();
        assert_eq!(approved.len(), 1);
        assert_eq!(approved[0].id, "detection-1");
        assert_eq!(hits[1]["start"], approved[0].start);
    }
}
