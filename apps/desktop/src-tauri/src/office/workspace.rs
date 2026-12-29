use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{io::Read, sync::Arc};
use tauri_plugin_dialog::DialogExt;
use zeroize::Zeroizing;

use super::privacy::{self, Publish, Review, Source, Span};
use super::store::{Employee, Permission};
use super::{Office, OfficeState};

pub(super) const FILE_LIMIT: usize = 8 * 1024 * 1024;
pub(super) const PAGE: usize = 25;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Project,
    Document,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FileKind {
    Original,
    Processed,
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Upload {
    pub project: String,
    pub document: Option<String>,
    pub version: Option<u32>,
    pub transfer: uuid::Uuid,
    pub name: String,
    pub length: usize,
    pub sha256: [u8; 32],
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    DiscardPublication { confirmation: uuid::Uuid },
    Browse {
        kind: Kind,
        parent: Option<String>,
        query: String,
        archived: bool,
        offset: u32,
    },
    RecoverProject { id: String },
    CreateSharedProject {
        name: String,
        creator_access: bool,
    },
    RenameProject {
        id: String,
        expected: String,
        name: String,
    },
    Project {
        id: String,
    },
    Members {
        project: String,
    },
    Assign {
        project: String,
        username: String,
        expected: Option<Vec<Permission>>,
        permissions: Option<Vec<Permission>>,
    },
    Upload {
        file: Upload,
    },
    DeleteProject { id: String, expected: String },
    DeleteDocument { id: String, version: u32 },
    UpdateDocument {
        id: String,
        name: String,
        version: u32,
        archived: bool,
    },
    History {
        id: String,
        offset: u32,
    },
    VerifyProcessedDownload {
        id: String,
        revision: u32,
        sha256: [u8; 32],
    },
    Download {
        id: String,
        revision: u32,
        kind: FileKind,
    },
    Preview {
        id: String,
        revision: u32,
        kind: FileKind,
    },
    AnalysisSource {
        source: Source,
    },
    IdentityCandidates {
        source: Source,
        span: Span,
    },
    Publish {
        review: Publish,
    },
    Restore {
        id: String,
        revision: u32,
    },
    Settings,
    RenameOffice {
        expected: String,
        name: String,
    },
    Activity {
        before: Option<i64>,
    },
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Entry {
    pub id: String,
    pub parent: Option<String>,
    pub name: String,
    pub version: u32,
    pub archived: bool,
    pub revision: Option<u32>,
    pub author: Option<String>,
    pub uploaded_at: Option<i64>,
    pub original_view: bool,
    pub original_download: bool,
    pub processed_view: bool,
    pub edit: bool,
    pub archive: bool,
    pub manage: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub documents: Option<i64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub members: Option<i64>,
}

#[derive(Deserialize, Serialize)]
pub struct Revision {
    pub number: u32,
    pub author: Option<String>,
    pub created_at: Option<i64>,
    pub original: bool,
    pub processed: bool,
    #[serde(default)]
    pub restorable: bool,
}

#[derive(Deserialize, Serialize)]
pub struct Assignment {
    pub employee: Employee,
    pub permissions: Option<Vec<Permission>>,
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "result", rename_all = "snake_case")]
pub enum Output {
    ProcessedDownloadVerified,
    PreviewDiscarded,
    PublicationFailed { reason: PublicationFailure, message: String },
    Entries {
        items: Vec<Entry>,
        more: bool,
    },
    Project {
        item: Entry,
    },
    History {
        revisions: Vec<Revision>,
        more: bool,
    },
    Members {
        items: Vec<Assignment>,
    },
    Saved {
        id: String,
    },
    // Local IPC result for the file picker, enriched from the submitted upload.
    UploadSelected {
        source: privacy::Source,
        name: String,
    },
    Uploaded {
        id: String,
        revision: u32,
    },
    DownloadSaved {
        outcome: crate::protection::SaveOutcome,
    },
    UploadReady,
    ReviewReady,
    IdentityCandidates {
        tokens: Vec<String>,
        more: bool,
    },
    Text {
        text: String,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        warnings: Vec<String>,
    },
    Settings {
        overview: super::store::OfficeOverview,
    },
    Activity {
        events: Vec<super::store::OfficeEvent>,
        next: Option<i64>,
    },
    File {
        name: String,
        length: usize,
        sha256: [u8; 32],
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        warnings: Vec<String>,
    },
    PublicationPreview {
        confirmation: uuid::Uuid,
        length: usize,
        sha256: [u8; 32],
        verification: crate::export_review::Verification,
    },
    PublicationText {
        confirmation: uuid::Uuid,
        text: String,
        verification: crate::export_review::Verification,
    },
    Preview {
        text: String,
        truncated: bool,
    },
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum PublicationFailure {
    Interrupted,
    OutcomeUnknown,
    SourceChanged,
    AccessDenied,
    PreviewExpiredOrChanged,
    Rejected,
}

fn review_failure(message: String, publishing: bool) -> Output {
    let reason = match message.as_str() {
        super::network::UNAVAILABLE | super::network::INTERRUPTED if publishing => PublicationFailure::OutcomeUnknown,
        super::network::UNAVAILABLE | super::network::INTERRUPTED | "Office download was interrupted." => PublicationFailure::Interrupted,
        "This Office document changed. Refresh its history before reviewing again." => PublicationFailure::SourceChanged,
        "Office access denied." | "The Office session ended. Sign in again."
            | "Sign in to the Office again." => PublicationFailure::AccessDenied,
        "Review and confirm a current Office publication preview."
            | "The Office processed copy changed. Generate a new preview." => PublicationFailure::PreviewExpiredOrChanged,
        _ => PublicationFailure::Rejected,
    };
    Output::PublicationFailed { reason, message }
}

pub(super) struct Transfer {
    pub output: Output,
    pub bytes: Option<Zeroizing<Vec<u8>>>,
}

impl From<Output> for Transfer {
    fn from(output: Output) -> Self {
        Self {
            output,
            bytes: None,
        }
    }
}

pub(super) fn sha(bytes: &[u8]) -> [u8; 32] {
    Sha256::digest(bytes).into()
}

pub(super) fn file_format(name: &str) -> Result<&str, String> {
    let (stem, ext) = name
        .rsplit_once('.')
        .ok_or("Choose a PDF, DOCX or TXT file.")?;
    if stem.trim().is_empty()
        || name.len() > 120
        || name.trim() != name
        || name
            .chars()
            .any(|c| c.is_control() || "/\\:*?\"<>|".contains(c))
        || stem.ends_with(['.', ' '])
        || matches!(
            stem.split('.')
                .next()
                .unwrap_or("")
                .to_ascii_uppercase()
                .as_str(),
            "CON"
                | "PRN"
                | "AUX"
                | "NUL"
                | "COM1"
                | "COM2"
                | "COM3"
                | "COM4"
                | "COM5"
                | "COM6"
                | "COM7"
                | "COM8"
                | "COM9"
                | "LPT1"
                | "LPT2"
                | "LPT3"
                | "LPT4"
                | "LPT5"
                | "LPT6"
                | "LPT7"
                | "LPT8"
                | "LPT9"
        )
    {
        return Err("Use a valid document name of up to 120 UTF-8 bytes.".into());
    }
    if ext.eq_ignore_ascii_case("pdf") {
        Ok("pdf")
    } else if ext.eq_ignore_ascii_case("docx") {
        Ok("docx")
    } else if ext.eq_ignore_ascii_case("txt") {
        Ok("txt")
    } else {
        Err("Choose a PDF, DOCX or TXT file.".into())
    }
}

pub(super) fn validate(
    file: &Upload,
    bytes: &[u8],
) -> Result<(Zeroizing<String>, Vec<String>), String> {
    if file.length == 0
        || file.length > FILE_LIMIT
        || bytes.len() != file.length
        || sha(bytes) != file.sha256
    {
        return Err("The Office file was incomplete or failed its integrity check.".into());
    }
    let ext = file_format(&file.name)?;
    if ext == "txt" {
        let text = std::str::from_utf8(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes))
            .map_err(|_| "Choose a UTF-8 text file.")?;
        if text.contains('\0') || text.len() > 500_000 {
            return Err("Office text files must contain up to 500,000 bytes of text.".into());
        }
        return Ok((
            Zeroizing::new(text.replace("\r\n", "\n").replace('\r', "\n")),
            Vec::new(),
        ));
    }
    crate::documents::parse_snapshot(&file.name, bytes, FILE_LIMIT as u64)
        .map(|doc| (Zeroizing::new(doc.text), doc.warnings))
        .map_err(|error| error.message().into())
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum WorkAction {
    Request {
        operation: Operation,
    },
    PickUpload {
        dropped_path: Option<std::path::PathBuf>,
        project: String,
        document: Option<String>,
        version: Option<u32>,
        transfer: uuid::Uuid,
    },
    SaveDownload {
        id: String,
        revision: u32,
        kind: FileKind,
        #[serde(default)]
        pdf: bool,
    },
    ReadSource {
        source: Source,
    },
    PublishReview {
        source: Source,
        request_id: uuid::Uuid,
        review: Review,
        preview: Option<bool>,
        confirmation: Option<uuid::Uuid>,
        interface_language: Option<String>,
    },
    Restore {
        id: String,
        revision: u32,
    },
}

impl Office {
    pub(super) fn work(
        &mut self,
        operation: Operation,
        bytes: Option<&[u8]>,
    ) -> Result<Transfer, String> {
        match self {
            Self::Host(host) if host.healthy() => {
                if let Operation::Upload { file } = operation {
                    let ready = host.with_store(|store| {
                        store.work(
                            &store.data.admin.clone(),
                            Operation::Upload { file: file.clone() },
                        )
                    })?;
                    if !matches!(ready.output, Output::UploadReady) {
                        return Ok(ready);
                    }
                    let _slot = super::network::TransferSlot::acquire()?;
                    let bytes = bytes.ok_or("Select a file to upload.")?;
                    let (extracted, warnings) = validate(&file, bytes)?;
                    return host.with_store(|store| {
                        store
                            .finish_upload(&store.data.admin.clone(), &file, bytes, &extracted, &warnings)
                            .map(Into::into)
                    });
                }
                if let Operation::DiscardPublication { confirmation } = operation {
                    return host.with_store(|store| {
                        store.discard_publication(&store.data.admin.clone(), "local-host", confirmation);
                        Ok(Output::PreviewDiscarded.into())
                    });
                }
                if let Operation::Publish { review } = operation {
                    return host.with_store(|store| {
                        let actor = store.data.admin.clone();
                        match bytes {
                            Some(body) => store.finish_publication(&actor, &review, body, "local-host"),
                            None => store.prepare_publication(&actor, &review).map(Into::into),
                        }
                    });
                }
                host.with_store(|store| store.work(&store.data.admin.clone(), operation))
            }
            Self::Client(client) => {
                let session = client
                    .active_session()
                    .ok_or("Sign in to the Office again.")?;
                client.pairing.work(session, operation, bytes)
            }
            _ => Err("Start hosting or sign in to an Office first.".into()),
        }
    }
}

#[tauri::command]
pub async fn office_workspace(
    app: tauri::AppHandle,
    state: tauri::State<'_, OfficeState>,
    docx: tauri::State<'_, crate::docx::DocxState>,
    action: WorkAction,
) -> Result<Option<Output>, String> {
    let state = Arc::clone(&state.0);
    let docx = docx.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let work = |operation, bytes: Option<&[u8]>| {
            state
                .lock()
                .map_err(|_| "The Office service is unavailable.")?
                .work(operation, bytes)
        };
        match action {
            WorkAction::Request { operation } => {
                if matches!(
                    operation,
                    Operation::Upload { .. }
                        | Operation::Download { .. }
                        | Operation::VerifyProcessedDownload { .. }
                        | Operation::Publish { .. }
                        | Operation::AnalysisSource { .. }
                        | Operation::Restore { .. }
                ) {
                    return Err("Use the Office file picker for file transfers.".into());
                }
                Ok(Some(work(operation, None)?.output))
            }
            WorkAction::ReadSource { source } => {
                let mut transfer = match work(Operation::AnalysisSource { source }, None) {
                    Ok(result) => result,
                    Err(message) => return Ok(Some(review_failure(message, false))),
                };
                let Output::File { warnings, .. } = &mut transfer.output else {
                    return Err("Expected Office source text.".into());
                };
                let warnings = std::mem::take(warnings);
                Ok(Some(Output::Text {
                    text: privacy::unpack_text(transfer)?,
                    warnings,
                }))
            }
            WorkAction::Restore { id, revision } => Ok(Some(Output::Text {
                warnings: Vec::new(),
                text: privacy::unpack_text(work(Operation::Restore { id, revision }, None)?)?,
            })),
            WorkAction::PublishReview {
                source,
                request_id,
                review,
                preview,
                confirmation,
                interface_language,
            } => {
                if review.replacements.len() > privacy::REVIEW_ITEMS {
                    return Err("Approve at most 1,000 replacements per Office review.".into());
                }
                let body = Zeroizing::new(
                    serde_json::to_vec(&review)
                        .map_err(|_| "Could not prepare the Office review.")?,
                );
                if body.len() > privacy::REVIEW_BYTES {
                    return Err("The Office review exceeds the allowed size.".into());
                }
                if preview != Some(true) {
                    use tauri_plugin_dialog::{MessageDialogButtons, MessageDialogKind};
                    if confirmation.is_none() {
                        return Err("Review and confirm a current Office publication preview.".into());
                    }
                    let french = interface_language.as_deref() == Some("fr");
                    if !app.dialog().message(if french {
                        "Publier le texte de l’aperçu aux membres autorisés du projet ?"
                    } else {
                        "Publish the previewed text to authorized project members?"
                    }).title(if french { "Confirmer la publication Office" } else { "Confirm Office publication" })
                        .kind(MessageDialogKind::Warning).buttons(MessageDialogButtons::YesNo).blocking_show()
                    {
                        return Ok(None);
                    }
                }
                let review = Publish {
                    source,
                    request_id,
                    length: body.len(),
                    sha256: sha(&body),
                    preview: preview.unwrap_or(false),
                    confirmation,
                };
                let Transfer { output, bytes } = match work(Operation::Publish { review }, Some(&body)) {
                    Ok(result) => result,
                    Err(message) => return Ok(Some(review_failure(message, preview != Some(true)))),
                };
                if let Output::PublicationPreview { confirmation, length, sha256, verification } = output {
                    let bytes = bytes.filter(|bytes| bytes.len() == length && sha(bytes) == sha256)
                        .ok_or("Office preview transfer failed its integrity check.")?;
                    let text = std::str::from_utf8(&bytes).map_err(|_| "Invalid Office preview text.")?;
                    Ok(Some(Output::PublicationText { confirmation, text: text.into(), verification }))
                } else {
                    Ok(Some(output))
                }
            }
            WorkAction::PickUpload {
                project,
                document,
                version,
                transfer,
                dropped_path,
            } => {
                let path = if let Some(path) = dropped_path {
                    use tauri::Manager;
                    app.state::<crate::documents::DroppedDocuments>()
                        .consume(&path)
                        .map_err(|error| error.message().to_owned())?;
                    path
                } else {
                    let Some(path) = app.dialog().file()
                        .add_filter("Office documents", &["pdf", "docx", "txt"])
                        .blocking_pick_file()
                    else {
                        return Ok(None);
                    };
                    path.into_path().map_err(|_| "Choose a local Office document.")?
                };
                let name = path
                    .file_name()
                    .and_then(|name| name.to_str())
                    .ok_or("Invalid Office file name.")?
                    .to_owned();
                file_format(&name)?;
                let file = crate::documents::open_document(&path, FILE_LIMIT as u64)
                    .map_err(|error| error.message().to_owned())?;
                let before = file
                    .metadata()
                    .map_err(|_| "Could not inspect the Office file.")?;
                let mut bytes = Zeroizing::new(Vec::new());
                (&file)
                    .take(FILE_LIMIT as u64 + 1)
                    .read_to_end(&mut bytes)
                    .map_err(|_| "Could not read the Office file.")?;
                let after = file
                    .metadata()
                    .map_err(|_| "Could not inspect the Office file.")?;
                if bytes.is_empty()
                    || bytes.len() > FILE_LIMIT
                    || before.len() != bytes.len() as u64
                    || before.modified().ok() != after.modified().ok()
                {
                    return Err(
                        "The file changed during import or exceeds 8 MiB. Select it again.".into(),
                    );
                }
                let upload = Upload {
                    project,
                    document,
                    version,
                    transfer,
                    name: name.clone(),
                    length: bytes.len(),
                    sha256: sha(&bytes),
                };
                let output = work(Operation::Upload { file: upload }, Some(&bytes))?.output;
                Ok(Some(match output {
                    Output::Uploaded { id, revision } => Output::UploadSelected {
                        source: privacy::Source {
                            id,
                            revision,
                            // Initial document version is 1. Each accepted revision
                            // increments the submitted version under the same transaction.
                            version: version.map_or(Some(1), |old| old.checked_add(1))
                                .ok_or("Invalid Office document version.")?,
                        },
                        name,
                    },
                    other => other,
                }))
            }
            WorkAction::SaveDownload { id, revision, kind, pdf } => {
                if pdf && !matches!(kind, FileKind::Processed) {
                    return Err("Only processed Office text can be saved as a fresh PDF.".into());
                }
                let response = work(
                    Operation::Download {
                        id: id.clone(),
                        revision,
                        kind,
                    },
                    None,
                )?;
                let (
                    Output::File {
                        name,
                        length,
                        sha256,
                        ..
                    },
                    Some(bytes),
                ) = (response.output, response.bytes)
                else {
                    return Err("The Office did not return the requested file.".into());
                };
                if bytes.len() != length || sha(&bytes) != sha256 {
                    return Err("Office download integrity check failed.".into());
                }
                // Use only the host-authorized processed revision, never the original.
                let (name, bytes) = if pdf {
                    let text = std::str::from_utf8(&bytes)
                        .map_err(|_| "Processed Office text is not valid UTF-8.")?;
                    let rendered = crate::protection::render_fresh_document(text, "pdf")?;
                    ("veil-processed.pdf".to_string(), Zeroizing::new(rendered))
                } else {
                    (name, bytes)
                };
                let format = file_format(&name)?;
                let Some(path) = app
                    .dialog()
                    .file()
                    .add_filter("Office document", &[format])
                    .set_file_name(&name)
                    .blocking_save_file()
                else {
                    return Ok(Some(Output::DownloadSaved { outcome: crate::protection::SaveOutcome::Cancelled }));
                };
                let path = path
                    .into_path()
                    .map_err(|_| "Choose a local destination for the Office file.")?;
                if !path
                    .extension()
                    .and_then(|ext| ext.to_str())
                    .is_some_and(|ext| ext.eq_ignore_ascii_case(format))
                {
                    return Err("Keep the Office file's original extension.".into());
                }
                // The picker can remain open after the host revokes access or
                // replaces a publication. Revalidate before writing even a temp file.
                if pdf {
                    let check = work(Operation::VerifyProcessedDownload { id, revision, sha256 }, None)?;
                    if !matches!(check.output, Output::ProcessedDownloadVerified) || check.bytes.is_some() {
                        return Err("The Office did not confirm this processed revision.".into());
                    }
                }
                let outcome = crate::protection::save_output(&path, &bytes, &docx, |pending| {
                    crate::protection::publish_output(pending, &path)
                })?;
                Ok(Some(Output::DownloadSaved { outcome }))
            }
        }
    })
    .await
    .map_err(|_| "The Office workspace operation could not complete.")?
}

#[tauri::command]
pub async fn office_detect(
    app: tauri::AppHandle,
    office: tauri::State<'_, OfficeState>,
    engine: tauri::State<'_, crate::engine::EngineState>,
    source: Source,
    entities: Vec<String>,
    language: String,
) -> Result<serde_json::Value, String> {
    let state = Arc::clone(&office.0);
    let root = crate::engine::engine_root(&app)?;
    let scan = engine.reserve_scan()?;
    tauri::async_runtime::spawn_blocking(move || {
        let transfer = state
            .lock()
            .map_err(|_| "The Office service is unavailable.")?
            .work(Operation::AnalysisSource { source }, None)?;
        let text = privacy::unpack_text(transfer)?;
        let options = crate::protection::DetectionOptions {
            language,
            ..Default::default()
        };
        scan.run(&root, text, entities, vec![], options, None)
    })
    .await
    .map_err(|_| "The Office detection task stopped unexpectedly.".to_string())?
}

#[cfg(test)]
mod office_format_tests {
    #[test]
    fn unsupported_tables_cannot_enter_the_plain_text_scan_path() {
        for name in ["cells.csv", "data.XLSX", "slides.pptx"] {
            assert!(super::file_format(name).is_err());
        }
        assert_eq!(super::file_format("report.PDF").unwrap(), "pdf");
    }
}
