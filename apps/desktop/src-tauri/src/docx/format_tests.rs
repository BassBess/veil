//! Exercise the desktop import, IPC, history and save paths without GUI dialogs.
use super::*;
use crate::{database, documents::import_path_with_limit, engine::EngineState, protection};
use serde_json::json;

fn fixtures(folder: &Path, action: &str) {
    let script =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../scripts/audit-format-fixtures.py");
    let engine = crate::engine_command().unwrap();
    let status = std::process::Command::new(engine.get_program())
        .args(["-I", "-X", "utf8"])
        .arg(script)
        .arg(action)
        .arg(folder)
        .status()
        .unwrap();
    assert!(status.success(), "{action}");
}

#[test]
#[ignore = "requires the Python document runtime and Pango"]
fn six_formats_through_ipc_and_reopened_vault() {
    let temp = tempfile::Builder::new()
        .prefix("Veil été 文 ")
        .tempdir()
        .unwrap();
    let folder = temp.path();
    fixtures(folder, "create-cycle");
    let text = "morgan@example.org met morgan@example.org";
    let pdf = protection::render_fresh_document(text, "pdf").unwrap();
    std::fs::write(folder.join("scope-input.pdf"), pdf).unwrap();

    let root = folder.join("models");
    let engine = EngineState::default();
    let profile = engine
        .request(
            &root,
            json!({"action": "profile_save", "profile": {
                "name": "Fictional review", "schema": 1, "policy": "static",
                "legacy_nlp": false, "languages": ["en"], "budget": {}, "steps": [
                    {"component": "exact-span", "capability": "detection_fusion"},
                    {"component": "veil-ranking", "capability": "entity_ranking"}
                ]
            }}),
        )
        .unwrap();
    engine
        .request(
            &root,
            json!({"action": "profile_activate", "id": profile["id"]}),
        )
        .unwrap();

    let path = folder.join("fictional.vault");
    let open = |create| {
        database::Vault::open(
            path.clone(),
            database::inspect(&path).unwrap(),
            "Fictional disposable passphrase",
            create,
            database::Mode::Passphrase,
        )
        .unwrap()
    };
    let mut vault = open(true);
    let mut history = Vec::new();
    for format in ["txt", "csv", "docx", "xlsx", "pptx", "pdf"] {
        let input = folder.join(format!("scope-input.{format}"));
        let output = folder.join(format!("scope-saved.{format}"));
        let original = std::fs::read(&input).unwrap();
        let state = DocxState::default();
        let imported = import_path_with_limit(&input, 20_000_000, &state).unwrap();
        let source_id = imported.source_id.as_deref().unwrap();
        let result = engine
            .detect(
                &root,
                imported.text.clone(),
                vec!["EMAIL_ADDRESS".into()],
                vec![],
                Default::default(),
                state.table_layout(Some(source_id), &imported.text).unwrap(),
            )
            .unwrap();
        let hits = result["detections"].as_array().unwrap();
        assert_eq!(hits.len(), 2, "{format}");
        // Approve only the first occurrence. The second must survive export.
        let approved = crate::review::ReviewedEntity {
            id: "first".into(),
            entity_type: "EMAIL_ADDRESS".into(),
            text: hits[0]["text"].as_str().unwrap().into(),
            start: hits[0]["start"].as_u64().unwrap() as usize,
            end: hits[0]["end"].as_u64().unwrap() as usize,
        };
        let preview = vault
            .repo
            .process_with_pseudonyms(
                "default",
                imported.text.clone(),
                vec![approved],
                None,
                Default::default(),
                Default::default(),
            )
            .unwrap();
        let id = preview.record.id;
        let (record, _) = vault.repo.history_document("default", &id).unwrap();
        validate_output(&imported.text, &record.text, &record.export_replacements).unwrap();
        assert!(
            record.text.contains("[EMAIL_001] met morgan@example.org"),
            "{format}"
        );
        let edits = &record.export_replacements;
        let bytes = match format {
            "txt" => record.text.as_bytes().to_vec(),
            "pdf" => protection::render_fresh_document(&record.text, format).unwrap(),
            "docx" => {
                render_docx(&state.source(source_id).unwrap(), edits)
                    .unwrap()
                    .0
            }
            _ => {
                let layout = match format {
                    "csv" => LayoutFormat::Csv,
                    "xlsx" => LayoutFormat::Spreadsheet,
                    "pptx" => LayoutFormat::Presentation,
                    _ => unreachable!(),
                };
                let source = state.layout_source(source_id, layout).unwrap();
                render_native(&source, format, edits).unwrap().0
            }
        };
        assert!(state.ensure_destination(&input).is_err());
        protection::save_output(&output, &bytes, &state, |file| {
            protection::publish_output(file, &output)
        })
        .unwrap();
        assert_eq!(original, std::fs::read(&input).unwrap());
        let saved = import_path_with_limit(&output, 20_000_000, &state).unwrap();
        assert_eq!(saved.text, record.text, "{format}");
        history.push((id, imported.text, output, saved.text, format));
    }
    drop(vault);
    fixtures(folder, "verify-cycle");
    let reopened = open(false);
    reopened.verify_integrity().unwrap();
    for (id, original, output, saved, format) in history {
        assert_eq!(
            reopened.repo.history_export_text("default", &id).unwrap(),
            saved
        );
        assert_eq!(reopened.repo.restore("default", &id).unwrap(), original);
        let state = DocxState::default();
        let imported = import_path_with_limit(&output, 20_000_000, &state).unwrap();
        let source_id = imported.source_id.as_deref().unwrap();
        let plan = protection::restoration_plan(&reopened.repo, "default", &saved, "exact", Some(&id)).unwrap();
        let fingerprint = plan.fingerprint.clone();
        assert_eq!(plan.occurrences.len(), 1, "{format}");
        let restore = protection::apply_restoration(&saved, plan, &fingerprint, vec![0]).unwrap();
        assert_eq!(restore.text, original, "{format}");
        validate_output(&saved, &restore.text, &restore.export_replacements).unwrap();
        let restored = match format {
            "txt" => restore.text.into_bytes(),
            "docx" => render_docx(&state.source(source_id).unwrap(), &restore.export_replacements).unwrap().0,
            "pdf" => protection::render_fresh_document(&restore.text, "pdf").unwrap(),
            _ => {
                let layout = match format {
                    "csv" => LayoutFormat::Csv,
                    "xlsx" => LayoutFormat::Spreadsheet,
                    "pptx" => LayoutFormat::Presentation,
                    _ => unreachable!(),
                };
                let source = state.layout_source(source_id, layout).unwrap();
                render_native(&source, format, &restore.export_replacements).unwrap().0
            }
        };
        let restored_path = folder.join(format!("restored.{format}"));
        std::fs::write(&restored_path, restored).unwrap();
        assert_eq!(import_path_with_limit(&restored_path, 20_000_000, &state).unwrap().text, original, "{format}");

    }
}
