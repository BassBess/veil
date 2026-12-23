use serde::{Deserialize, Serialize};
use std::{
    fs::{File, OpenOptions},
    io::Read,
    path::Path,
    time::Duration,
};
use tauri_plugin_dialog::DialogExt;

const MAX_FILE_BYTES: u64 = 100 * 1024 * 1024;

#[derive(Debug, Serialize)]
pub struct DocumentError {
    code: String,
    message: String,
}
impl DocumentError {
    pub(crate) fn message(&self) -> &str { &self.message }
    pub(crate) fn new(code: &str, message: &str) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub(crate) struct TableLayout {
    complete: bool,
    cells: Vec<TableCell>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
struct TableCell {
    table: usize,
    row: usize,
    column: usize,
    start: usize,
    end: usize,
}

#[derive(Debug, Deserialize, Serialize)]
pub struct ParsedDocument {
    pub(crate) text: String,
    file_name: String,
    file_type: String,
    pages: Option<u32>,
    pub(crate) warnings: Vec<String>,
    #[serde(default)]
    pub(crate) source_id: Option<String>,
    #[serde(default)]
    pdf_layout_export: bool,
    #[serde(default)]
    pdf_layout_reason: Option<String>,
    pdf_layout_limits: Option<PdfLayoutLimits>,
    #[serde(default, skip_serializing)]
    structure: Option<TableLayout>,
}

#[derive(Debug, Deserialize, Serialize)]
struct PdfLayoutLimits {
    replacements: usize,
    max_code_point: u32,
}

fn requested_file_limit(max_file_mb: Option<u64>) -> Result<u64, DocumentError> {
    let mb = max_file_mb.unwrap_or(100);
    if !(1..=100).contains(&mb) {
        return Err(DocumentError::new(
            "invalid_limit",
            "Choose an import limit between 1 and 100 MB.",
        ));
    }
    Ok((mb * 1024 * 1024).min(MAX_FILE_BYTES))
}

#[cfg(test)]
fn validate_file(path: &Path) -> Result<(), DocumentError> {
    open_document(path, MAX_FILE_BYTES).map(drop)
}

pub(crate) fn open_document(path: &Path, max_file_bytes: u64) -> Result<File, DocumentError> {
    let extension = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if !matches!(extension.as_str(), "txt" | "docx" | "pdf" | "csv" | "xlsx" | "pptx") {
        return Err(DocumentError::new(
            "unsupported_type",
            "Choose a TXT, DOCX, PDF, CSV, XLSX, or PPTX document.",
        ));
    }
    let (file, metadata) = open_regular_file(path)?;
    if metadata.len() > max_file_bytes {
        return Err(DocumentError::new(
            "file_too_large",
            &format!(
                "The file exceeds your {} MB import limit. Change it in Settings (maximum 100 MB).",
                max_file_bytes / (1024 * 1024)
            ),
        ));
    }
    if metadata.len() == 0 {
        return Err(DocumentError::new("empty_file", "The selected file is empty."));
    }
    Ok(file)
}

// Capture identity from the opened file, independent of filename spelling or
// subsequent renames. Filesystems without usable IDs still get the path guard.
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) struct FileIdentity {
    volume: u64,
    index: u128,
}

pub(crate) fn file_identity(file: &File) -> Option<FileIdentity> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        let metadata = file.metadata().ok()?;
        let index = metadata.ino();
        (index != 0).then_some(FileIdentity { volume: metadata.dev(), index: index.into() })
    }
    #[cfg(windows)]
    {
        use std::os::windows::io::AsRawHandle;
        use windows_sys::Win32::Storage::FileSystem::{FILE_ID_INFO, FileIdInfo, GetFileInformationByHandleEx};
        let mut info = FILE_ID_INFO::default();
        // The handle stays open for the call and the output is a writable FILE_ID_INFO.
        let success = unsafe {
            GetFileInformationByHandleEx(file.as_raw_handle(), FileIdInfo,
                (&mut info as *mut FILE_ID_INFO).cast(), std::mem::size_of::<FILE_ID_INFO>() as u32)
        };
        let index = u128::from_le_bytes(info.FileId.Identifier);
        (success != 0 && index != 0).then_some(FileIdentity { volume: info.VolumeSerialNumber, index })
    }
    #[cfg(not(any(unix, windows)))]
    { let _ = file; None }
}

pub(crate) fn destination_identity(path: &Path) -> Option<FileIdentity> {
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        options.access_mode(0); // Query metadata, even if another program reads the file.
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.custom_flags(libc::O_NONBLOCK);
    }
    file_identity(&options.open(path).ok()?)
}

pub(crate) fn open_regular_file(path: &Path) -> Result<(File, std::fs::Metadata), DocumentError> {
    if std::fs::symlink_metadata(path).is_ok_and(|m| !m.is_file()) {
        return Err(DocumentError::new("invalid_file", "Select a regular document file. Symbolic links are unsupported."));
    }
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        options.custom_flags(0x0020_0000); // FILE_FLAG_OPEN_REPARSE_POINT
    }
    let file = options.open(path).map_err(|error| match error.kind() {
        std::io::ErrorKind::NotFound => DocumentError::new(
            "missing_file",
            "The selected file no longer exists. Select it again.",
        ),
        _ => DocumentError::new(
            "unreadable_file",
            "Veil cannot read this file. Check its permissions or choose another copy.",
        ),
    })?;
    let metadata = file.metadata().map_err(|_| {
        DocumentError::new("unreadable_file", "Unable to read document information.")
    })?;
    if !metadata.is_file() {
        return Err(DocumentError::new(
            "invalid_file",
            "Select a regular document file.",
        ));
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if metadata.file_attributes() & 0x400 != 0 {
            return Err(DocumentError::new("invalid_file", "Select a regular file without a reparse point."));
        }
    }
    Ok((file, metadata))
}

#[cfg(test)]
fn parse_path(path: &Path) -> Result<ParsedDocument, DocumentError> {
    import_path_with_limit(path, MAX_FILE_BYTES, &crate::docx::DocxState::default())
}

pub(crate) fn parse_snapshot(
    file_name: &str,
    data: &[u8],
    max_file_bytes: u64,
) -> Result<ParsedDocument, DocumentError> {
    parse_snapshot_with_layout(file_name, data, max_file_bytes, false)
}

fn parse_snapshot_with_layout(
    file_name: &str,
    data: &[u8],
    max_file_bytes: u64,
    pdf_layout: bool,
) -> Result<ParsedDocument, DocumentError> {
    let request = serde_json::json!({"action": "parse_snapshot", "file_name": file_name,
        "size": data.len(), "max_file_bytes": max_file_bytes, "include_structure": true,
        "pdf_layout": pdf_layout});
    let mut bytes = serde_json::to_vec(&request)
        .map_err(|_| DocumentError::new("invalid_request", "Unable to prepare the parsing request."))?;
    bytes.reserve(data.len() + 1);
    bytes.push(b'\n');
    bytes.extend_from_slice(data);
    let command = crate::engine_command()
        .map_err(|message| DocumentError::new("engine_unavailable", &message))?;
    let response = crate::process::run_bytes(command, bytes, MAX_FILE_BYTES as usize + 8192,
        4_000_000, Duration::from_secs(90)).map_err(|message| {
        if message == crate::process::TIMEOUT {
            DocumentError::new("timeout", "Parsing took too long. Try a smaller or simpler document.")
        } else {
            DocumentError::new("engine_failed", &message)
        }
    })?;
    if let Some(error) = response.get("error") {
        return Err(DocumentError::new(
            error["code"].as_str().unwrap_or("parse_failed"),
            error["message"]
                .as_str()
                .unwrap_or("The document could not be parsed."),
        ));
    }
    let document: ParsedDocument =
        serde_json::from_value(response["document"].clone()).map_err(|_| {
            DocumentError::new(
                "invalid_response",
                "The local parser returned incomplete document data.",
            )
        })?;
    if document.text.len() > 500_000 {
        return Err(DocumentError::new(
            "text_too_large",
            "Extracted text exceeds the 500,000-byte limit.",
        ));
    }
    Ok(document)
}

// Retain the authorized byte snapshot for original-layout exports.
pub(crate) fn import_path_with_limit(
    path: &Path,
    max_file_bytes: u64,
    source_state: &crate::docx::DocxState,
) -> Result<ParsedDocument, DocumentError> {
    let file = open_document(path, max_file_bytes)?;
    let name = path.file_name().and_then(|name| name.to_str()).ok_or_else(||
        DocumentError::new("invalid_path", "The document name is not valid Unicode. Rename the file and try again.")
    )?;
    let before = file.metadata().map_err(|_| DocumentError::new("unreadable_file", "Unable to read document information."))?;
    let mut bytes = Vec::new();
    (&file).take(max_file_bytes + 1).read_to_end(&mut bytes)
        .map_err(|_| DocumentError::new("unreadable_file", "Unable to read the selected document."))?;
    if bytes.len() as u64 > max_file_bytes {
        return Err(DocumentError::new("file_too_large", "The document exceeds the selected import limit."));
    }
    let after = file.metadata().map_err(|_| DocumentError::new("unreadable_file", "Unable to read document information."))?;
    if before.len() != bytes.len() as u64 || before.modified().ok() != after.modified().ok() {
        return Err(DocumentError::new("stale_file", "The file changed during import. Select it again."));
    }
    let mut document = parse_snapshot_with_layout(name, &bytes, max_file_bytes, true)?;
    let structure = document.structure.take();
    use crate::docx::LayoutFormat;
    let layout_format = match document.file_type.as_str() {
        "docx" => Some(LayoutFormat::Word),
        "csv" => Some(LayoutFormat::Csv),
        "xlsx" => Some(LayoutFormat::Spreadsheet),
        "pptx" => Some(LayoutFormat::Presentation),
        "pdf" if document.pdf_layout_export => Some(LayoutFormat::Pdf),
        _ => None,
    };
    document.pdf_layout_export = layout_format == Some(LayoutFormat::Pdf);
    document.source_id = Some(source_state.remember_import(
        path, file_identity(&file), bytes, document.text.clone(), layout_format, structure)
        .map_err(|message| DocumentError::new("source_unavailable", &message))?);
    Ok(document)
}

// Paths originate in the native picker, never arbitrary paths supplied by web content.
#[tauri::command]
pub async fn parse_document(
    app: tauri::AppHandle,
    max_file_mb: Option<u64>,
    interface_language: Option<String>,
    source_state: tauri::State<'_, crate::docx::DocxState>,
) -> Result<Option<ParsedDocument>, DocumentError> {
    let source_state = source_state.inner().clone();
    let max_file_bytes = requested_file_limit(max_file_mb)?;
    tauri::async_runtime::spawn_blocking(move || {
        let french = interface_language.as_deref() == Some("fr");
        let selected = app
            .dialog()
            .file()
            .set_title(if french { "Ouvrir un document" } else { "Open document" })
            .add_filter("Documents", &["txt", "docx", "pdf", "csv", "xlsx", "pptx"])
            .blocking_pick_file();
        let Some(selected) = selected else {
            return Ok(None);
        };
        let path = selected
            .into_path()
            .map_err(|_| DocumentError::new("invalid_path", "Select a local document file."))?;
        let document = import_path_with_limit(&path, max_file_bytes, &source_state)?;
        use tauri::Manager;
        app.state::<crate::export_review::ReviewExports>().invalidate(None)
            .map_err(|message| DocumentError::new("source_unavailable", &message))?;
        Ok(Some(document))
    })
    .await
    .map_err(|_| {
        DocumentError::new(
            "engine_failed",
            "The document import task stopped unexpectedly.",
        )
    })?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    #[test]
    fn rejects_unsupported_extension() {
        assert_eq!(
            validate_file(Path::new("report.exe")).unwrap_err().code,
            "unsupported_type"
        );
    }
    #[test]
    fn rejects_missing_file() {
        assert_eq!(
            validate_file(Path::new("/nonexistent-veil-document.txt"))
                .unwrap_err()
                .code,
            "missing_file"
        );
    }
    struct Fixture(std::path::PathBuf);
    impl Fixture {
        fn new(extension: &str, content: &[u8]) -> Self {
            let nonce = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos();
            let path = std::env::temp_dir().join(format!(
                "veil-{}-{nonce}-مستند.{extension}",
                std::process::id()
            ));
            let mut file = std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&path)
                .unwrap();
            file.write_all(content).unwrap();
            Self(path)
        }
    }
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = std::fs::remove_file(&self.0);
        }
    }
    #[test]
    fn rejects_empty_file() {
        let file = Fixture::new("txt", b"");
        assert_eq!(validate_file(&file.0).unwrap_err().code, "empty_file");
    }
    #[test]
    fn rejects_oversized_file() {
        let file = Fixture::new("txt", b"x");
        std::fs::OpenOptions::new()
            .write(true)
            .open(&file.0)
            .unwrap()
            .set_len(MAX_FILE_BYTES + 1)
            .unwrap();
        assert_eq!(validate_file(&file.0).unwrap_err().code, "file_too_large");
    }
    #[test]
    fn accepts_uppercase_extension() {
        let file = Fixture::new("TXT", b"hello");
        assert!(validate_file(&file.0).is_ok());
    }
    #[test]
    #[ignore = "requires engines/python/.venv with requirements installed"]
    fn imported_text_reaches_existing_detection() {
        let file = Fixture::new("txt", b"Contact john@example.com");
        let document = parse_path(&file.0).unwrap();
        assert_eq!(document.file_type, "txt");
        assert!(document.file_name.contains("مستند"));
        let result = super::super::detect_default(document.text, vec!["EMAIL_ADDRESS".into()]).unwrap();
        assert!(
            result["detections"]
                .as_array()
                .unwrap()
                .iter()
                .any(|item| item["text"] == "john@example.com")
        );
    }
    #[test]
    #[ignore = "requires engines/python/.venv with requirements installed"]
    fn propagates_structured_parser_error() {
        let file = Fixture::new("docx", b"not a valid document");
        assert_eq!(parse_path(&file.0).unwrap_err().code, "invalid_file");
    }
}

#[derive(Default)]
pub struct DroppedDocuments(std::sync::Mutex<Option<(std::path::PathBuf, std::time::Instant)>>);

impl DroppedDocuments {
    pub fn authorize(&self, paths: Vec<std::path::PathBuf>) {
        if let Ok(mut allowed) = self.0.lock() {
            *allowed = if paths.len() == 1 {
                paths.into_iter().next().map(|path| (path, std::time::Instant::now()))
            } else {
                None
            };
        }
    }

    pub(crate) fn consume(&self, path: &std::path::Path) -> Result<(), DocumentError> {
        let mut allowed = self
            .0
            .lock()
            .map_err(|_| DocumentError::new("drop_unavailable", "Unable to read dropped files"))?;
        if !allowed.take().is_some_and(|(authorized, time)| authorized == path && time.elapsed() < Duration::from_secs(30)) {
            return Err(DocumentError::new(
                "invalid_drop",
                "Drop the document into Veil again.",
            ));
        }
        Ok(())
    }
}

#[tauri::command]
pub async fn parse_dropped_document(
    app: tauri::AppHandle,
    path: String,
    max_file_mb: Option<u64>,
    dropped: tauri::State<'_, DroppedDocuments>,
    source_state: tauri::State<'_, crate::docx::DocxState>,
) -> Result<ParsedDocument, DocumentError> {
    let path = std::path::PathBuf::from(path);
    dropped.consume(&path)?;
    let source_state = source_state.inner().clone();
    let max_file_bytes = requested_file_limit(max_file_mb)?;
    tauri::async_runtime::spawn_blocking(move || {
        let document = import_path_with_limit(&path, max_file_bytes, &source_state)?;
        use tauri::Manager;
        app.state::<crate::export_review::ReviewExports>().invalidate(None)
            .map_err(|message| DocumentError::new("source_unavailable", &message))?;
        Ok(document)
    }).await
        .map_err(|_| {
            DocumentError::new(
                "engine_failed",
                "The document import task stopped unexpectedly",
            )
        })?
}

#[cfg(test)]
mod dropped_tests {
    use super::*;
    #[test]
    fn accepts_only_an_actual_native_drop_once() {
        let dropped = DroppedDocuments::default();
        let path = std::path::PathBuf::from("test.pdf");
        assert!(dropped.consume(&path).is_err());
        dropped.authorize(vec![path.clone()]);
        assert!(dropped.consume(&path).is_ok());
        assert!(dropped.consume(&path).is_err());
    }
}

#[cfg(test)]
mod import_limit_tests {
    use super::*;
    #[test]
    fn import_limit_defaults_and_bounds() {
        assert_eq!(requested_file_limit(None).unwrap(), MAX_FILE_BYTES);
        assert_eq!(requested_file_limit(Some(20)).unwrap(), 20 * 1024 * 1024);
        assert!(requested_file_limit(Some(0)).is_err());
        assert!(requested_file_limit(Some(101)).is_err());
        assert!(requested_file_limit(Some(u64::MAX)).is_err());
    }
    #[test]
    fn larger_document_requires_selected_limit() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("large.pdf");
        std::fs::File::create(&path)
            .unwrap()
            .set_len(21 * 1024 * 1024)
            .unwrap();
        assert_eq!(
            open_document(&path, requested_file_limit(Some(20)).unwrap())
                .unwrap_err()
                .code,
            "file_too_large"
        );
        assert!(open_document(&path, requested_file_limit(Some(50)).unwrap()).is_ok());
    }
}
