use crate::protection::{SaveOutcome, finish_save};
use base64::Engine;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use std::path::{Path, PathBuf};
use tauri::Manager;
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use zeroize::Zeroizing;

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Replacement {
    pub start: usize,
    pub end: usize,
    pub text: String,
    pub replacement: String,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum LayoutFormat {
    Word,
    Pdf,
    Csv,
    Spreadsheet,
    Presentation,
}

pub(crate) struct Source {
    id: String,
    bytes: Zeroizing<Vec<u8>>,
    text: Zeroizing<String>,
    original: Option<(PathBuf, Option<crate::documents::FileIdentity>)>,
    layout_format: Option<LayoutFormat>,
    structure: Option<([u8; 32], crate::documents::TableLayout)>,
}

#[derive(Clone, Default)]
pub struct DocxState(Arc<Mutex<Option<Arc<Source>>>>);

impl DocxState {
    #[cfg(test)]
    fn remember(&self, bytes: Vec<u8>, text: String) -> Result<String, String> {
        self.store(None, bytes, text, Some(LayoutFormat::Word), None)
    }

    pub(crate) fn remember_import(
        &self, path: &Path, identity: Option<crate::documents::FileIdentity>,
        bytes: Vec<u8>, text: String, layout_format: Option<LayoutFormat>,
        structure: Option<crate::documents::TableLayout>,
    ) -> Result<String, String> {
        let name = path.file_name().ok_or("The imported document is unavailable")?;
        let parent = path.parent().and_then(|parent| parent.canonicalize().ok())
            .ok_or("The imported document folder is unavailable")?;
        self.store(Some((parent.join(name), identity)), bytes, text, layout_format, structure)
    }

    fn store(
        &self, original: Option<(PathBuf, Option<crate::documents::FileIdentity>)>, bytes: Vec<u8>, text: String, layout_format: Option<LayoutFormat>,
        structure: Option<crate::documents::TableLayout>,
    ) -> Result<String, String> {
        let id = uuid::Uuid::new_v4().to_string();
        let structure = structure.map(|layout| (Sha256::digest(text.as_bytes()).into(), layout));
        let source = Source {
            id: id.clone(),
            bytes: Zeroizing::new(if layout_format.is_some() { bytes } else { Vec::new() }),
            text: Zeroizing::new(text),
            original,
            layout_format,
            structure,
        };
        *self.0.lock().map_err(|_| "The imported document is unavailable")? = Some(Arc::new(source));
        Ok(id)
    }

    pub(crate) fn imported_text(&self, id: &str) -> Result<Zeroizing<String>, String> {
        self.0.lock().map_err(|_| "The imported document is unavailable")?
            .as_ref().filter(|source| source.id == id)
            .map(|source| source.text.clone())
            .ok_or_else(|| "Import the source again before restoring it.".into())
    }

    pub(crate) fn table_layout(
        &self, source_id: Option<&str>, text: &str,
    ) -> Result<Option<crate::documents::TableLayout>, String> {
        let Some(source_id) = source_id else {
            return Ok(None);
        };
        let source = self.0.lock().map_err(|_| "The imported document is unavailable")?;
        let digest: [u8; 32] = Sha256::digest(text.as_bytes()).into();
        Ok(source.as_ref()
            .filter(|source| source.id == source_id)
            .and_then(|source| source.structure.as_ref())
            .filter(|(expected, _)| *expected == digest)
            .map(|(_, layout)| layout.clone()))
    }

    pub(crate) fn clear(&self, id: Option<&str>) -> Result<(), String> {
        let mut current = self.0.lock().map_err(|_| "The imported document is unavailable")?;
        if id.is_none() || current.as_ref().is_some_and(|source| Some(source.id.as_str()) == id) {
            *current = None;
        }
        Ok(())
    }

    pub(crate) fn ensure_destination(&self, destination: &Path) -> Result<(), String> {
        let current = self.0.lock().map_err(|_| "The imported document is unavailable")?;
        if let Some((original, identity)) = current.as_ref().and_then(|source| source.original.as_ref()) {
            let parent = destination.parent().and_then(|parent| parent.canonicalize().ok())
                .ok_or("The output folder is unavailable")?;
            let path = parent.join(destination.file_name().ok_or("Choose an output filename")?);
            let same = &path == original || path.canonicalize().is_ok_and(|path| &path == original);
            let same = same || identity.is_some_and(|id| crate::documents::destination_identity(&path) == Some(id));
            if same {
                return Err("Choose a different destination to preserve the original document.".into());
            }
        }
        Ok(())
    }

    fn source(&self, id: &str) -> Result<Arc<Source>, String> {
        self.layout_source(id, LayoutFormat::Word)
    }

    fn layout_source(&self, id: &str, format: LayoutFormat) -> Result<Arc<Source>, String> {
        self.0.lock().map_err(|_| "The imported document is unavailable")?
            .as_ref().filter(|source| source.id == id && source.layout_format == Some(format)).cloned()
            .ok_or_else(|| "Import and process the original document again before exporting.".into())
    }
}

#[tauri::command]
pub fn clear_docx_source(
    source_id: String,
    state: tauri::State<'_, DocxState>,
    exports: tauri::State<'_, crate::export_review::ReviewExports>,
) -> Result<(), String> {
    state.clear(Some(&source_id))?;
    exports.clear_pdf_source(&source_id)
}

fn validate_output(original: &str, output: &str, replacements: &[Replacement]) -> Result<(), String> {
    if original.len() > 500_000 || output.len() > 5_000_000 || replacements.is_empty() {
        return Err("Process the imported document before exporting.".into());
    }
    let chars: Vec<char> = original.chars().collect();
    let mut expected = String::new();
    let mut cursor = 0;
    for item in replacements {
        if item.start < cursor || item.start >= item.end || item.end > chars.len()
            || item.replacement.is_empty() || item.replacement.chars().count() > 1000
            || item.replacement.chars().any(|ch| ch.is_control() && !matches!(ch, '\t' | '\r' | '\n'))
            || chars[item.start..item.end].iter().collect::<String>() != item.text {
            return Err("The replacements no longer match the document. Process it again.".into());
        }
        expected.extend(chars[cursor..item.start].iter());
        expected.push_str(&item.replacement);
        cursor = item.end;
    }
    expected.extend(chars[cursor..].iter());
    if expected != output {
        return Err("The replacements do not match the processed preview. Process it again.".into());
    }
    Ok(())
}

#[derive(Deserialize)]
struct PackageReview {
    text: ZeroizingString,
    limited: bool,
    #[serde(rename = "opaque")]
    _opaque: bool,
    parts: Vec<(usize, String)>,
}

#[derive(Deserialize)]
struct ZeroizingString(String);

impl Drop for ZeroizingString {
    fn drop(&mut self) {
        use zeroize::Zeroize;
        self.0.zeroize();
    }
}

fn confirm_package(
    app: &tauri::AppHandle, format: LayoutFormat, package: &PackageReview,
    report: &crate::export_review::Verification, converted: u64, french: bool,
) -> bool {
    let detail = match (format, french) {
        (LayoutFormat::Word, false) => "Properties, notes, revisions, objects and links can remain.",
        (LayoutFormat::Spreadsheet, false) => "Formulas, cached values, names, links, comments and hidden content can remain. Formulas may recalculate.",
        (_, false) => "Notes, masters, media, charts and links can remain. Long replacements can clip.",
        (LayoutFormat::Word, true) => "Les propriétés, notes, révisions, objets et liens peuvent subsister.",
        (LayoutFormat::Spreadsheet, true) => "Les formules, valeurs mises en cache, noms, liens, commentaires et contenus masqués peuvent subsister. Les formules peuvent être recalculées.",
        (_, true) => "Les notes, masques, médias, graphiques et liens peuvent subsister. Les remplacements longs peuvent être tronqués.",
    };
    let limited = package.limited || report.limited;
    let locations: std::collections::BTreeSet<_> = report.offsets_utf8.iter().filter_map(|offset| {
        let index = package.parts.partition_point(|(start, _)| start <= offset);
        package.parts.get(index.saturating_sub(1)).map(|(_, part)| {
            part.chars().filter(|ch| !ch.is_control()).take(100).collect::<String>()
        })
    }).collect();
    let locations = locations.into_iter().take(12).collect::<Vec<_>>().join(", ");
    let message = if french {
        format!("{detail}\n\nValeurs connues dans le XML et les noms ou commentaires ZIP inspectés : {}. Emplacements : {locations}. Variante possible : {}. Recherche limitée : {}. Les médias et autres composants binaires sont hors du contrôle textuel. Cellules numériques ou logiques converties en texte : {converted}. Continuer ?", report.exact, if report.variant_advisory { "oui" } else { "non" }, if limited { "oui" } else { "non" })
    } else {
        format!("{detail}\n\nKnown-value matches in inspected XML and ZIP names or comments: {}. Locations: {locations}. Possible normalized variant: {}. Search limited: {limited}. Media and other binary components are outside text inspection. Numeric or logical cells converted to text: {converted}. Continue saving?", report.exact, report.variant_advisory)
    };
    let safer = if french {
        "Cette copie supprime les propriétés principales et les miniatures du fichier. Elle peut conserver des données sensibles. Pour les exclure, annulez et exportez le texte révisé dans un nouveau fichier."
    } else {
        "This copy removes core properties and package thumbnails. It can retain sensitive source data. To omit original package parts, cancel and export a new file from reviewed text."
    };
    app.dialog().message(format!("{safer}\n\n{message}")).title(if french { "Copie avec mise en forme" } else { "Formatting-preserving copy" })
        .kind(MessageDialogKind::Warning).buttons(MessageDialogButtons::YesNo).blocking_show()
}

fn render_docx(source: &Source, replacements: &[Replacement]) -> Result<(Vec<u8>, PackageReview), String> {
    let request = serde_json::json!({
        "action": "export_docx",
        "source_docx": base64::engine::general_purpose::STANDARD.encode(&*source.bytes),
        "text": &*source.text,
        "replacements": replacements,
        "inspect": true,
    });
    let response = crate::process::run(crate::engine_command()?, &request, 145_000_000,
        180_000_000, Duration::from_secs(90))?;
    if let Some(error) = response.get("error") {
        return Err(error["message"].as_str().unwrap_or("Word export failed").into());
    }
    let docx = base64::engine::general_purpose::STANDARD.decode(
        response["docx"].as_str().ok_or("Missing Word export output")?
    ).map_err(|_| "Invalid Word export output")?;
    if !docx.starts_with(b"PK\x03\x04") {
        return Err("The exporter did not return a Word document.".into());
    }
    let review = serde_json::from_value(response["package"].clone())
        .map_err(|_| "Unable to inspect the formatting-preserving output.")?;
    Ok((docx, review))
}

#[tauri::command]
pub async fn export_processed_docx(
    app: tauri::AppHandle,
    source_id: String,
    record_id: String,
    interface_language: Option<String>,
    open_after_save: Option<bool>,
    state: tauri::State<'_, DocxState>,
) -> Result<SaveOutcome, String> {
    let state = state.inner().clone();
    let source = state.source(&source_id)?;
    let preview = app.state::<crate::export_review::ReviewExports>().preview(&record_id)?;
    validate_output(&source.text, &preview.record.text, &preview.record.export_replacements)?;
    tauri::async_runtime::spawn_blocking(move || {
        let french = interface_language.as_deref() == Some("fr");
        if !crate::protection::confirm_export(&app, &preview.record.mode, preview.record.count, Some(&preview.verification), french) {
            return Ok(SaveOutcome::Cancelled);
        }
        let (bytes, package) = render_docx(&source, &preview.record.export_replacements)?;
        let known = crate::export_review::KnownValues::new(&preview.record.export_replacements)?;
        let report = known.check(&package.text.0, &[]);
        if !confirm_package(&app, LayoutFormat::Word, &package, &report, 0, french) {
            return Ok(SaveOutcome::Cancelled);
        }
        let Some(file) = app.dialog().file().add_filter("Word document", &["docx"])
            .set_file_name("veil-formatted.docx").blocking_save_file() else {
                return Ok(SaveOutcome::Cancelled);
            };
        let path = crate::protection::output_path(file, "docx")?;
        let exports = app.state::<crate::export_review::ReviewExports>();
        let outcome = crate::protection::save_output(&path, &bytes, &state, |pending| {
            state.source(&source_id)?;
            exports.while_current(&record_id, || crate::protection::publish_output(pending, &path))
        })?;
        Ok(finish_save(outcome, &path, open_after_save == Some(true)))
    }).await.map_err(|_| "The Word export task stopped unexpectedly".to_string())?
}

fn render_native(
    source: &Source, format: &str, replacements: &[Replacement],
) -> Result<(Vec<u8>, serde_json::Value), String> {
    let request = serde_json::json!({
        "action": "export_native",
        "format": format,
        "source": base64::engine::general_purpose::STANDARD.encode(&*source.bytes),
        "text": &*source.text,
        "replacements": replacements,
    });
    let response = crate::process::run(crate::engine_command()?, &request, 145_000_000,
        180_000_000, Duration::from_secs(90))?;
    if let Some(error) = response.get("error") {
        return Err(error["message"].as_str().unwrap_or("Same-format export failed.").into());
    }
    let bytes = base64::engine::general_purpose::STANDARD.decode(
        response["document"].as_str().ok_or("Missing document export output")?
    ).map_err(|_| "Invalid document export output")?;
    Ok((bytes, response))
}

#[tauri::command]
pub async fn export_processed_native(
    app: tauri::AppHandle,
    source_id: String,
    record_id: String,
    format: String,
    interface_language: Option<String>,
    open_after_save: Option<bool>,
    state: tauri::State<'_, DocxState>,
) -> Result<SaveOutcome, String> {
    let layout = match format.as_str() {
        "csv" => LayoutFormat::Csv,
        "xlsx" => LayoutFormat::Spreadsheet,
        "pptx" => LayoutFormat::Presentation,
        _ => return Err("Choose CSV, Excel, or PowerPoint export.".into()),
    };
    let state = state.inner().clone();
    let source = state.layout_source(&source_id, layout)?;
    let preview = app.state::<crate::export_review::ReviewExports>().preview(&record_id)?;
    validate_output(&source.text, &preview.record.text, &preview.record.export_replacements)?;
    tauri::async_runtime::spawn_blocking(move || {
        let french = interface_language.as_deref() == Some("fr");
        if !crate::protection::confirm_export(&app, &preview.record.mode, preview.record.count, Some(&preview.verification), french) {
            return Ok(SaveOutcome::Cancelled);
        }
        let (bytes, response) = render_native(&source, &format, &preview.record.export_replacements)?;
        if layout != LayoutFormat::Csv {
            if !bytes.starts_with(b"PK\x03\x04") {
                return Err("The exporter did not return a valid Office package.".into());
            }
            let package: PackageReview = serde_json::from_value(response["package"].clone())
                .map_err(|_| "Unable to inspect the formatting-preserving output.")?;
            let known = crate::export_review::KnownValues::new(&preview.record.export_replacements)?;
            let report = known.check(&package.text.0, &[]);
            let inputs = response["xlsx_inputs_converted_to_text"].as_u64().unwrap_or(0);
            if !confirm_package(&app, layout, &package, &report, inputs, french) {
                return Ok(SaveOutcome::Cancelled);
            }
        }
        let Some(file) = app.dialog().file().add_filter(&format.to_uppercase(), &[format.as_str()])
            .set_file_name(format!("veil-formatted.{format}")).blocking_save_file() else {
                return Ok(SaveOutcome::Cancelled);
            };
        let path = crate::protection::output_path(file, &format)?;
        let exports = app.state::<crate::export_review::ReviewExports>();
        let outcome = crate::protection::save_output(&path, &bytes, &state, |pending| {
            state.layout_source(&source_id, layout)?;
            exports.while_current(&record_id, || crate::protection::publish_output(pending, &path))
        })?;
        Ok(finish_save(outcome, &path, open_after_save == Some(true)))
    }).await.map_err(|_| "The same-format export task stopped unexpectedly".to_string())?
}

#[derive(Default, Deserialize)]
struct PdfLayoutReview {
    unreviewed_pages: Vec<u32>,
    image_pages: Vec<u32>,
    spacing_only: bool,
    removed_links: usize,
    #[serde(default)]
    tags_removed: bool,
    exact_text_match: bool,
    displaced_pages: Vec<u32>,
    changed_pages: Vec<u32>,
    graphics_pages: Vec<u32>,
    substituted_pages: Vec<u32>,
}

fn pdf_layout_confirmation(
    review: &PdfLayoutReview, report: &crate::export_review::Verification, french: bool,
) -> Option<String> {
    fn pages(numbers: &[u32]) -> String {
        numbers.iter().take(30).map(u32::to_string).collect::<Vec<_>>().join(", ")
    }
    let mut message = String::new();
    if !review.unreviewed_pages.is_empty() {
        let hint = if french { "Pages sans texte sélectionnable" } else { "Pages without selectable text" };
        message.push_str(&format!("\n{hint} ({})", pages(&review.unreviewed_pages)));
    }
    if !review.graphics_pages.is_empty() {
        let hint = if french { "Graphismes conservés hors contrôle textuel" } else { "Graphics retained outside text inspection" };
        message.push_str(&format!("\n{hint} ({})", pages(&review.graphics_pages)));
    }
    if !review.substituted_pages.is_empty() {
        let hint = if french { "Polices de remplacement utilisées" } else { "Fallback fonts used" };
        message.push_str(&format!("\n{hint} ({})", pages(&review.substituted_pages)));
    }
    if review.removed_links > 0 {
        let hint = if french { "Liens supprimés" } else { "Links removed" };
        message.push_str(&format!("\n{hint} ({})", review.removed_links));
    }
    if report.needs_confirmation() {
        let hint = if french {
            "La vérification du texte extrait indique des valeurs connues restantes ou des limites de recherche."
        } else {
            "The extracted-text check found remaining known values or reached its search limit."
        };
        message.push_str(&format!("\n{hint}"));
    }
    if review.tags_removed {
        let notice = if french {
            "La copie perd les balises d’accessibilité, les textes alternatifs, le texte invisible et les pièces jointes."
        } else {
            "This copy removes accessibility tags, alternative text, invisible text and attachments."
        };
        message.push_str(&format!("\n{notice}"));
    }
    if !review.image_pages.is_empty() {
        let images = review.image_pages.iter().take(30).map(u32::to_string).collect::<Vec<_>>().join(", ");
        let hint = if french {
            "Des images peuvent conserver des informations sensibles. Utilisez un PDF créé à partir du texte révisé pour les exclure. Pages concernées (30 premières)"
        } else {
            "Images may still show sensitive information. Choose a PDF from reviewed text to omit them. Image pages (first 30)"
        };
        message.push_str(&format!("\n{hint} ({images})"));
    }
    if review.spacing_only {
        message.push_str(if french {
            "\nLes espaces ou sauts de ligne diffèrent. Pour une restauration exacte, utilisez l’historique du Coffre."
        } else {
            "\nSpacing or line breaks differ. Use Vault history for exact restoration."
        });
    } else if !review.exact_text_match {
        message.push_str(if french {
            "\nLe texte extrait de ce PDF diffère du texte révisé. Pour une restauration exacte, utilisez l’historique du Coffre."
        } else {
            "\nText extracted from this PDF differs from the reviewed text. Use Vault history for exact restoration."
        });
    }
    if !review.displaced_pages.is_empty() {
        let pages = review.displaced_pages.iter().take(30).map(u32::to_string).collect::<Vec<_>>().join(", ");
        let hint = if french {
            "Certains remplacements figurent dans une marge distincte. Pour conserver leur contexte, choisissez un PDF à partir du texte révisé."
        } else {
            "Some replacements are in a separate margin. Choose a fresh PDF to keep them in context."
        };
        message.push_str(&format!("\n{hint} ({pages})"));
    }
    if message.is_empty() {
        return None;
    }
    let prompt = if french { "Enregistrer cette copie ?" } else { "Save this copy?" };
    Some(format!("{}\n\n{prompt}", message.trim_start()))
}

pub(crate) type PdfPreviewSlot = Arc<Mutex<Option<Arc<VerifiedPdf>>>>;

pub(crate) struct VerifiedPdf {
    source_id: String,
    pub(crate) bytes: Zeroizing<Vec<u8>>,
    scope: PdfLayoutReview,
    report: crate::export_review::Verification,
}

fn verified_pdf(
    app: &tauri::AppHandle, source: &Source, preview: &crate::export_review::Preview,
) -> Result<Arc<VerifiedPdf>, String> {
    let exports = app.state::<crate::export_review::ReviewExports>();
    let slot = exports.pdf_preview_slot(&preview.record.id, &source.id)?;
    let mut artifact = slot.lock().map_err(|_| "PDF preview state is unavailable.")?;
    exports.while_current(&preview.record.id, || Ok(()))?;
    if let Some(pdf) = artifact.as_ref().filter(|pdf| pdf.source_id == source.id) {
        return Ok(pdf.clone());
    }
    let replacements = &preview.record.export_replacements;
    let request = serde_json::json!({
        "action": "export_pdf_layout",
        "source_pdf": base64::engine::general_purpose::STANDARD.encode(&*source.bytes),
        "text": &*source.text,
        "replacements": replacements,
    });
    let response = crate::process::run(crate::engine_command()?, &request, 145_000_000,
        145_000_000, Duration::from_secs(90))?;
    if let Some(error) = response.get("error") {
        return Err(error["message"].as_str().unwrap_or("PDF layout export failed.").into());
    }
    let bytes = Zeroizing::new(base64::engine::general_purpose::STANDARD.decode(
        response["pdf"].as_str().ok_or("Missing PDF export output.")?
    ).map_err(|_| "Invalid PDF export output.")?);
    if !bytes.starts_with(b"%PDF-") || bytes.len() > 100 * 1024 * 1024 {
        return Err("The exporter did not return a supported PDF.".into());
    }
    let scope = serde_json::from_value(serde_json::json!({
        "unreviewed_pages": response["unreviewed_pages"],
        "image_pages": response["image_pages"],
        "spacing_only": response["spacing_only"],
        "removed_links": response["removed_links"],
        "tags_removed": response["tags_removed"].as_bool().unwrap_or(false),
        "exact_text_match": response["exact_text_match"],
        "displaced_pages": response["displaced_pages"],
        "changed_pages": response["changed_pages"],
        "graphics_pages": response["graphics_pages"],
        "substituted_pages": response["substituted_pages"],
    })).map_err(|_| "The PDF exporter did not report which pages were reviewed.")?;
    let inspected = response["inspected_text"].as_str().ok_or("Missing PDF inspection report.")?;
    let known = crate::export_review::KnownValues::new(replacements)?;
    let mut report = known.check(inspected, &[]);
    report.limited |= response["inspection_limited"].as_bool().ok_or("Missing PDF inspection scope.")?;
    let pdf = Arc::new(VerifiedPdf { source_id: source.id.clone(), bytes, scope, report });
    exports.while_current(&preview.record.id, || {
        *artifact = Some(pdf.clone());
        Ok(pdf)
    })
}

pub(crate) fn fresh_pdf(
    exports: &crate::export_review::ReviewExports, record_id: &str,
) -> Result<Arc<VerifiedPdf>, String> {
    let preview = exports.preview(record_id)?;
    let slot = exports.fresh_pdf_slot(record_id)?;
    let mut current = slot.lock().map_err(|_| "PDF preview state is unavailable.")?;
    exports.while_current(record_id, || Ok(()))?;
    if let Some(pdf) = current.as_ref() {
        return Ok(pdf.clone());
    }
    let bytes = crate::protection::render_fresh_document(&preview.record.text, "pdf")?;
    let pdf = Arc::new(VerifiedPdf {
        source_id: String::new(),
        bytes: Zeroizing::new(bytes),
        scope: PdfLayoutReview::default(),
        report: preview.verification.clone(),
    });
    exports.while_current(record_id, || {
        *current = Some(pdf.clone());
        Ok(pdf)
    })
}

fn raster_pdf_page(pdf: &VerifiedPdf, page: u32) -> Result<serde_json::Value, String> {
    let mut request = serde_json::to_vec(&serde_json::json!({
        "action": "preview_verified_pdf", "page": page, "size": pdf.bytes.len(),
        "unreviewed_pages": pdf.scope.unreviewed_pages,
    })).map_err(|_| "Unable to prepare PDF preview.")?;
    request.push(b'\n');
    request.extend_from_slice(&pdf.bytes);
    let mut response = crate::process::run_bytes(crate::engine_command()?, request,
        100 * 1024 * 1024 + 8192, 8_000_000, Duration::from_secs(30))?;
    if let Some(error) = response.get("error") {
        return Err(error["message"].as_str().unwrap_or("PDF preview failed.").into());
    }
    let fields = response.as_object_mut().ok_or("Invalid PDF page preview response.")?;
    fields.insert("image_pages".into(), serde_json::json!(pdf.scope.image_pages));
    fields.insert("spacing_only".into(), pdf.scope.spacing_only.into());
    if !pdf.source_id.is_empty() {
        fields.insert("exact_text_match".into(), pdf.scope.exact_text_match.into());
    }
    fields.insert("displaced_pages".into(), serde_json::json!(pdf.scope.displaced_pages));
    fields.insert("changed_pages".into(), serde_json::json!(pdf.scope.changed_pages));
    Ok(response)
}

#[tauri::command]
pub async fn preview_processed_pdf_page(
    app: tauri::AppHandle,
    source_id: Option<String>,
    record_id: String,
    page: u32,
    state: tauri::State<'_, DocxState>,
) -> Result<serde_json::Value, String> {
    let Some(source_id) = source_id else {
        return tauri::async_runtime::spawn_blocking(move || {
            let exports = app.state::<crate::export_review::ReviewExports>();
            let pdf = fresh_pdf(&exports, &record_id)?;
            let response = raster_pdf_page(&pdf, page)?;
            exports.while_current(&record_id, || Ok(response))
        }).await.map_err(|_| "The fresh PDF preview task stopped unexpectedly.".to_string())?;
    };
    let state = state.inner().clone();
    let source = state.layout_source(&source_id, LayoutFormat::Pdf)?;
    let preview = app.state::<crate::export_review::ReviewExports>().preview(&record_id)?;
    validate_output(&source.text, &preview.record.text, &preview.record.export_replacements)?;
    tauri::async_runtime::spawn_blocking(move || {
        let pdf = verified_pdf(&app, &source, &preview)?;
        let response = raster_pdf_page(&pdf, page)?;
        state.layout_source(&source_id, LayoutFormat::Pdf)?;
        app.state::<crate::export_review::ReviewExports>()
            .while_current(&record_id, || Ok(response))
    }).await.map_err(|_| "The PDF preview task stopped unexpectedly.".to_string())?
}

#[tauri::command]
pub async fn export_processed_pdf_layout(
    app: tauri::AppHandle,
    source_id: String,
    record_id: String,
    interface_language: Option<String>,
    open_after_save: Option<bool>,
    state: tauri::State<'_, DocxState>,
) -> Result<SaveOutcome, String> {
    let state = state.inner().clone();
    let source = state.layout_source(&source_id, LayoutFormat::Pdf)?;
    let preview = app.state::<crate::export_review::ReviewExports>().preview(&record_id)?;
    validate_output(&source.text, &preview.record.text, &preview.record.export_replacements)?;
    tauri::async_runtime::spawn_blocking(move || {
        let french = interface_language.as_deref() == Some("fr");
        if !crate::protection::confirm_export(&app, &preview.record.mode, preview.record.count, Some(&preview.verification), french) {
            return Ok(SaveOutcome::Cancelled);
        }
        let pdf = verified_pdf(&app, &source, &preview)?;
        let exports = app.state::<crate::export_review::ReviewExports>();
        exports.while_current(&record_id, || Ok(()))?;
        if let Some(message) = pdf_layout_confirmation(&pdf.scope, &pdf.report, french) {
            if !app.dialog().message(message)
                .title(if french { "PDF avec mise en page originale" } else { "PDF with original layout" })
                .kind(MessageDialogKind::Warning).buttons(MessageDialogButtons::YesNo).blocking_show()
            {
                return Ok(SaveOutcome::Cancelled);
            }
        }
        exports.while_current(&record_id, || Ok(()))?;
        let Some(file) = app.dialog().file().add_filter("PDF document", &["pdf"])
            .set_file_name("veil-formatted.pdf").blocking_save_file() else {
                return Ok(SaveOutcome::Cancelled);
            };
        let path = crate::protection::output_path(file, "pdf")?;
        let outcome = crate::protection::save_output(&path, &pdf.bytes, &state, |pending| {
            state.layout_source(&source_id, LayoutFormat::Pdf)?;
            exports.while_current(&record_id, || crate::protection::publish_output(pending, &path))
        })?;
        Ok(finish_save(outcome, &path, open_after_save == Some(true)))
    }).await.map_err(|_| "The PDF layout export task stopped unexpectedly.".to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tagged_layout_confirmations_warn_about_accessibility_loss() {
        let report = crate::export_review::Verification::default();
        let review = PdfLayoutReview { tags_removed: true, ..Default::default() };
        assert!(pdf_layout_confirmation(&review, &report, false).unwrap().contains("accessibility tags"));
        assert!(pdf_layout_confirmation(&review, &report, true).unwrap().contains("accessibilité"));
        let plain = PdfLayoutReview { exact_text_match: true, ..Default::default() };
        assert!(pdf_layout_confirmation(&plain, &report, false).is_none());
        let changed = PdfLayoutReview { substituted_pages: vec![2], graphics_pages: vec![3], ..plain };
        let warning = pdf_layout_confirmation(&changed, &report, false).unwrap();
        assert!(warning.contains("Fallback fonts used (2)"));
        assert!(warning.contains("Graphics retained outside text inspection (3)"));
    }

    fn replacement() -> Replacement {
        Replacement { start: 2, end: 6, text: "John".into(), replacement: "PERSON_001".into() }
    }

    #[cfg(any(unix, windows))]
    #[test]
    fn destination_identity_rejects_hard_links_after_the_original_is_renamed() {
        let directory = tempfile::tempdir().unwrap();
        let original = directory.path().join("Fictional été 原文.txt");
        let alias = directory.path().join("Fictional alias.txt");
        let moved = directory.path().join("Fictional moved.txt");
        std::fs::write(&original, "Fictional original").unwrap();
        std::fs::hard_link(&original, &alias).unwrap();
        let identity = crate::documents::destination_identity(&original);
        assert!(identity.is_some());
        let state = DocxState::default();
        state.remember_import(&original, identity, vec![], "Fictional original".into(), None, None).unwrap();
        #[cfg(windows)]
        {
            let case_alias = directory.path().join("FICTIONAL ÉTÉ 原文.TXT");
            if case_alias.exists() {
                assert!(state.ensure_destination(&case_alias).is_err());
            }
            let slash_alias = original.to_str().unwrap().replace('\\', "/");
            assert!(state.ensure_destination(Path::new(&slash_alias)).is_err());
        }
        std::fs::rename(&original, &moved).unwrap();
        assert!(state.ensure_destination(&original).is_err());
        assert!(state.ensure_destination(&moved).is_err());
        assert!(state.ensure_destination(&alias).is_err());
        assert!(state.ensure_destination(&directory.path().join("Fictional result.txt")).is_ok());
    }

    #[test]
    fn output_matches_exact_unicode_occurrences() {
        assert!(validate_output("😀 John met John", "😀 PERSON_001 met John", &[replacement()]).is_ok());
        assert!(validate_output("😀 John met John", "😀 PERSON_001 met PERSON_001", &[replacement()]).is_err());
    }

    #[test]
    fn rejects_stale_overlapping_and_invalid_replacements() {
        let item = replacement();
        assert!(validate_output("😀 Jane", "😀 PERSON_001", &[item.clone()]).is_err());
        assert!(validate_output("😀 John", "😀 PERSON_001", &[item.clone(), item.clone()]).is_err());
        assert!(validate_output("😀 John", "😀 PERSON_001", &[Replacement { end: 100, ..item }]).is_err());
    }

    #[test]
    fn clearing_old_source_cannot_clear_new_import() {
        let state = DocxState::default();
        let old = state.remember(vec![1], "old".into()).unwrap();
        let new = state.remember(vec![2], "new".into()).unwrap();
        state.clear(Some(&old)).unwrap();
        assert!(state.source(&old).is_err());
        assert_eq!(&*state.source(&new).unwrap().text, "new");
        state.clear(Some(&new)).unwrap();
        assert!(state.source(&new).is_err());
    }

    #[test]
    #[ignore = "requires the local Python DOCX dependency"]
    fn original_snapshot_exports_after_source_file_is_removed() {
        let directory = tempfile::tempdir().unwrap();
        let original_path = directory.path().join("original.docx");
        let output_path = directory.path().join("protected.docx");
        let engine = crate::engine_command().unwrap();
        let create = std::process::Command::new(engine.get_program())
            .env("PYTHONUTF8", "1")
            .args(["-c", r#"
from docx import Document
from docx.shared import Pt
import sys
document = Document()
document.sections[0].header.paragraphs[0].text = 'Confidential'
paragraph = document.add_paragraph()
run = paragraph.add_run('John ')
run.bold = True
run.font.name = 'Arial'
run.font.size = Pt(14)
paragraph.add_run('Smith').italic = True
document.sections[0].footer.paragraphs[0].text = 'Footer'
document.save(sys.argv[1])
"#]).arg(&original_path).output().unwrap();
        assert!(create.status.success(), "{}", String::from_utf8_lossy(&create.stderr));
        let state = DocxState::default();
        let imported = crate::documents::import_path_with_limit(&original_path, 20 * 1024 * 1024, &state).unwrap();
        std::fs::remove_file(&original_path).unwrap();
        let start = imported.text.find("John Smith").unwrap();
        let mut vault = crate::protection::SessionVault::default();
        let record = vault.process(imported.text.clone(), vec![crate::review::ReviewedEntity {
            id: "selected-person".into(), entity_type: "PERSON".into(), text: "John Smith".into(),
            start, end: start + 10,
        }], "anonymize").unwrap();
        validate_output(&imported.text, &record.text, &record.export_replacements).unwrap();
        // Replacement metadata is transient and does not change saved record format.
        assert!(serde_json::to_value(&record).unwrap().get("export_replacements").is_none());
        let source = state.source(imported.source_id.as_deref().unwrap()).unwrap();
        std::fs::write(&output_path, render_docx(&source, &record.export_replacements).unwrap().0).unwrap();
        let check = std::process::Command::new(engine.get_program())
            .env("PYTHONUTF8", "1")
            .args(["-c", r#"
from docx import Document
from docx.shared import Pt
import sys
document = Document(sys.argv[1])
assert document.paragraphs[0].text == 'PERSON_001'
run = document.paragraphs[0].runs[0]
assert run.bold and run.font.name == 'Arial' and run.font.size == Pt(14)
assert document.sections[0].header.paragraphs[0].text == 'Confidential'
assert document.sections[0].footer.paragraphs[0].text == 'Footer'
"#]).arg(&output_path).output().unwrap();
        assert!(check.status.success(), "{}", String::from_utf8_lossy(&check.stderr));
    }

}

#[cfg(test)]
#[test]
fn imported_layout_is_bound_to_source_and_canonical_text() {
    let state = DocxState::default();
    let layout = serde_json::from_value(serde_json::json!({"complete":true, "cells":[
        {"table":0,"row":0,"column":0,"start":0,"end":11},
        {"table":0,"row":1,"column":0,"start":12,"end":20}
    ]})).unwrap();
    let source = "Employee ID\nZX-12345";
    let id = state.store(None, Vec::new(), source.into(), None, Some(layout)).unwrap();
    assert!(state.table_layout(Some(&id), source).unwrap().is_some());
    assert!(state.table_layout(Some(&id), "Employee ID\nZX-12346").unwrap().is_none());
    assert!(state.table_layout(Some("different-import"), source).unwrap().is_none());
    assert!(state.table_layout(None, source).unwrap().is_none());
    state.clear(Some(&id)).unwrap();
    assert!(state.table_layout(Some(&id), source).unwrap().is_none());
}

#[cfg(test)]
mod format_tests;
