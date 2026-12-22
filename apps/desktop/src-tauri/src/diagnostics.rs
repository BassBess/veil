//! Explicit diagnostics. Only structured, allowlisted metadata leaves the engine.
use serde_json::{Value, json};
use std::io::Write;
use std::path::Path;
use tauri::State;

use crate::{database, engine, protection};

fn report(engine: Value) -> Value {
    json!({
        "schema": 1,
        "application": env!("CARGO_PKG_VERSION"),
        "revision": option_env!("VEIL_BUILD_REVISION")
            .filter(|value| matches!(value.len(), 40 | 64) && value.bytes().all(|byte| byte.is_ascii_hexdigit())),
        "platform": std::env::consts::OS,
        "architecture": std::env::consts::ARCH,
        "runtime_layout": if cfg!(debug_assertions) { "development" } else { "installed" },
        "office": { "host_platform": cfg!(any(windows, target_os = "macos")),
                    "device_enrollment_platform": cfg!(windows),
                    "password_client": true },
        "engine": engine
    })
}

fn selection(language: &str, categories: &[String], developer_mode: bool) -> Value {
    use std::collections::BTreeSet;

    let custom: BTreeSet<_> = categories
        .iter()
        .filter(|value| crate::review::custom_entity(value))
        .collect();
    let builtin: BTreeSet<_> = categories
        .iter()
        .filter(|value| !custom.contains(value))
        .map(|value| protection::canonical_category(value))
        .filter(|category| protection::category_prefix(category).is_some())
        .collect();
    json!({
        "language": matches!(language, "en" | "ar" | "es" | "fr").then_some(language),
        "builtin_categories": builtin,
        "custom_category_count": custom.len(),
        "developer_mode": developer_mode
    })
}

#[tauri::command]
pub async fn runtime_diagnostics(
    app: tauri::AppHandle,
    state: State<'_, engine::EngineState>,
    language: String,
    categories: Vec<String>,
    developer_mode: bool,
    verify: bool,
) -> Result<Value, String> {
    let root = engine::engine_root(&app)?;
    let state = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut result =
            report(state.request(&root, json!({"action": "diagnostics", "verify": verify}))?);
        result["selection"] = selection(&language, &categories, developer_mode);
        Ok(result)
    })
    .await
    .map_err(|_| "The diagnostics task stopped unexpectedly.".to_string())?
}

#[test]
fn diagnostic_selection_excludes_custom_labels_and_free_text() {
    let categories = [
        "PERSON",
        "CUSTOM_PERSON",
        "CUSTOM_FICTIONAL",
        "CUSTOM_FICTIONAL",
        "Fictional input",
    ]
    .map(str::to_owned);
    let report = selection("Fictional language", &categories, false);
    assert_eq!(report["builtin_categories"], json!(["PERSON"]));
    assert_eq!(report["custom_category_count"], 2);
    assert!(report["language"].is_null());
    assert!(!report.to_string().to_lowercase().contains("fictional"));
}

fn vault_probe(path: &Path) -> Result<(), String> {
    use crate::review::ReviewedEntity;
    let password = "Fictional disposable diagnostics passphrase";
    let mut vault = database::Vault::open(
        path.to_owned(),
        database::inspect(path)?,
        password,
        true,
        database::Mode::Passphrase,
    )?;
    let original = "Fictional Mira Vale.";
    let reviewed = vec![ReviewedEntity {
        id: "fixture".into(),
        entity_type: "PERSON".into(),
        text: "Mira Vale".into(),
        start: 10,
        end: 19,
    }];
    let preview = vault.repo.process_with_pseudonyms(
        "default",
        original.to_owned(),
        reviewed,
        None,
        Default::default(),
        Default::default(),
    )?;
    let record = preview.record.id;
    drop(vault);
    let reopened = database::Vault::open(
        path.to_owned(),
        database::inspect(path)?,
        password,
        false,
        database::Mode::Passphrase,
    )?;
    reopened.verify_integrity()?;
    if reopened.repo.restore("default", &record)? != original {
        return Err("Fictional history restoration differed.".into());
    }
    Ok(())
}

fn document_probe(format: &str) -> bool {
    let sample = "Fictional runtime check PERSON_001 EMAIL_001";
    let artifact = match format {
        "txt" => format!("\u{feff}{sample}\r\n").into_bytes(),
        "csv" => format!("Label,Value\r\nFixture,{sample}\r\n").into_bytes(),
        _ => match protection::render_fresh_document(sample, format) {
            Ok(file) => file,
            Err(_) => return false,
        },
    };
    crate::documents::parse_snapshot(
        &format!("runtime-check.{format}"),
        &artifact,
        20 * 1024 * 1024,
    )
    .is_ok_and(|document| {
        document.text.trim()
            == if format == "csv" {
                format!("Label | Value\nFixture | {sample}")
            } else {
                sample.to_owned()
            }
    })
}

pub(super) fn write_smoke_report(destination: &Path) -> Result<bool, String> {
    if !destination.is_absolute() {
        return Err("Choose a new absolute diagnostics output path.".into());
    }
    let folder = destination
        .parent()
        .ok_or("Choose a diagnostics output folder.")?;
    let mut output = tempfile::NamedTempFile::new_in(folder)
        .map_err(|_| "Could not prepare diagnostics output.")?;
    let scratch =
        tempfile::tempdir().map_err(|_| "Could not prepare isolated diagnostic storage.")?;
    let engine = engine::EngineState::default().request(
        &scratch.path().join("models"),
        json!({"action": "diagnostics", "smoke": true}),
    );
    let detection_ok = engine
        .as_ref()
        .is_ok_and(|value| value["fictional_core_detection"] == "passed");
    let engine_ok = engine.is_ok();
    let mut result = report(engine.unwrap_or_else(|_| json!({"status": "unavailable"})));
    let mut checks = serde_json::Map::new();
    checks.insert("engine".into(), json!(engine_ok));
    checks.insert("fictional_core_detection".into(), json!(detection_ok));
    checks.insert(
        "vault_history_reopen".into(),
        json!(vault_probe(&scratch.path().join("fictional.vault")).is_ok()),
    );
    for format in ["txt", "csv", "docx", "pdf"] {
        checks.insert(format.into(), json!(document_probe(format)));
    }
    let passed = checks.values().all(|value| value == true);
    result["smoke"] = Value::Object(checks);
    serde_json::to_writer_pretty(output.as_file_mut(), &result)
        .map_err(|_| "Could not write diagnostics.")?;
    output
        .write_all(b"\n")
        .and_then(|_| output.as_file().sync_all())
        .map_err(|_| "Could not save diagnostics.")?;
    output
        .persist_noclobber(destination)
        .map_err(|_| "Choose a new filename for the diagnostics report.")?;
    Ok(passed)
}
