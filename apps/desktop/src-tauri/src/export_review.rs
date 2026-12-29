//! In-memory export authorization and known-value checks for reviewed output.
use crate::docx::Replacement;
use crate::protection::ProcessedRecord;
use aho_corasick::AhoCorasick;
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;
use std::sync::{Arc, Mutex};

const MAX_REPORTED_MATCHES: usize = 100;
const MAX_SCANNED_MATCHES: usize = 10_000;

#[derive(Clone, Default, Deserialize, Serialize)]
pub struct Verification {
    pub exact: usize,
    #[serde(default)]
    pub ambiguous_numeric: usize,
    pub token_matches: usize,
    pub variant_advisory: bool,
    pub limited: bool,
    pub offsets_utf8: Vec<usize>,
    #[serde(skip)]
    pub sample: Vec<String>,
}

impl Verification {
    pub fn needs_confirmation(&self) -> bool {
        self.exact != 0 || self.token_matches != 0 || self.variant_advisory || self.limited
    }
}

pub struct KnownValues {
    exact: Option<AhoCorasick>,
    variants: Option<AhoCorasick>,
}

fn folded(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase()
}

impl KnownValues {
    pub fn new(replacements: &[Replacement]) -> Result<Self, String> {
        let originals: BTreeSet<_> = replacements.iter().map(|item| item.text.trim())
            .filter(|text| !text.is_empty()).collect();
        let normalized: BTreeSet<_> = originals.iter().filter(|value| value.chars().count() >= 4)
            .map(|value| folded(value)).collect();
        let exact = if originals.is_empty() { None } else { Some(AhoCorasick::new(originals)
            .map_err(|_| "Unable to check known values in the output.")?) };
        let variants = if normalized.is_empty() { None } else { Some(AhoCorasick::new(normalized)
            .map_err(|_| "Unable to check normalized values in the output.")?) };
        Ok(Self { exact, variants })
    }

    pub fn check(&self, text: &str, replacements: &[Replacement]) -> Verification {
        let mut report = Verification::default();
        let mut generated = Vec::with_capacity(replacements.len());
        let mut source_cursor = 0;
        let mut output_cursor = 0;
        for item in replacements {
            output_cursor += item.start - source_cursor;
            // This path uses the byte projections created by verify_preview.
            generated.push(output_cursor..output_cursor + item.replacement.len());
            output_cursor += item.replacement.len();
            source_cursor = item.end;
        }
        let word = |c: char| c.is_alphanumeric() || c == '_';
        let mut exact_by_value = std::collections::HashMap::<String, usize>::new();
        if let Some(matcher) = &self.exact {
            for (index, hit) in matcher.find_overlapping_iter(text).enumerate() {
                if index == MAX_SCANNED_MATCHES {
                    report.limited = true;
                    break;
                }
                let cursor = generated.partition_point(|range| range.end <= hit.start());
                let value = &text[hit.start()..hit.end()];
                let inside_word = (value.starts_with(word) && text[..hit.start()].ends_with(word))
                    || (value.ends_with(word) && text[hit.end()..].starts_with(word));
                if inside_word {
                    continue;
                }
                if value.chars().take(4).count() == 4 {
                    *exact_by_value.entry(folded(value)).or_default() += 1;
                }
                if generated.get(cursor).is_some_and(|range| range.start < hit.end()) {
                    report.token_matches += 1;
                } else {
                    report.exact += 1;
                    if value.chars().count() <= 3 && value.chars().all(|c| c.is_numeric()) {
                        report.ambiguous_numeric += 1;
                    }
                    if report.offsets_utf8.len() < MAX_REPORTED_MATCHES {
                        report.offsets_utf8.push(hit.start());
                    }
                    if report.sample.len() < 8 {
                        let value = value.chars().take(80).map(|ch| if ch.is_control() { ' ' } else { ch }).collect::<String>();
                        let value = format!("{} · {}", hit.start(), value);
                        report.sample.push(value);
                    }
                }
            }
        }
        // Subtract exact hits per folded value. An exact hit for one name
        // must never suppress a case/spacing variant elsewhere.
        if let Some(matcher) = &self.variants {
            let normalized = folded(text);
            for (index, hit) in matcher.find_overlapping_iter(&normalized).enumerate() {
                if index == MAX_SCANNED_MATCHES {
                    report.limited = true;
                    break;
                }
                let value = &normalized[hit.start()..hit.end()];
                if (value.starts_with(word) && normalized[..hit.start()].ends_with(word))
                    || (value.ends_with(word) && normalized[hit.end()..].starts_with(word)) {
                    continue;
                }
                if let Some(count) = exact_by_value.get_mut(value).filter(|n| **n > 0) {
                    *count -= 1;
                } else {
                    report.variant_advisory = true;
                    break;
                }
            }
        }
        report
    }
}

pub fn verify_preview(source: &str, record: &ProcessedRecord) -> Result<Verification, String> {
    let mut offsets: Vec<_> = source.char_indices().map(|(index, _)| index).collect();
    offsets.push(source.len());
    let mut bytes = Vec::with_capacity(record.count);
    let mut cursor = 0;
    let mut expected = String::new();
    for item in &record.export_replacements {
        let Some((&start, &end)) = offsets.get(item.start).zip(offsets.get(item.end)) else {
            return Err("Reviewed replacements no longer match the source.".into());
        };
        if start < cursor || start >= end || &source[start..end] != item.text.as_str() {
            return Err("Reviewed replacements no longer match the source.".into());
        }
        expected.push_str(&source[cursor..start]);
        expected.push_str(&item.replacement);
        bytes.push(Replacement { start, end, ..item.clone() });
        cursor = end;
    }
    expected.push_str(&source[cursor..]);
    if expected != record.text {
        return Err("The reviewed replacements could not be verified.".into());
    }
    Ok(KnownValues::new(&bytes)?.check(&record.text, &bytes))
}

#[derive(Default)]
pub struct ReviewExports(Mutex<ExportSession>);

#[derive(Default)]
struct ExportSession {
    version: u64,
    preview: Option<Arc<Preview>>,
    pdf: Option<(String, crate::docx::PdfPreviewSlot)>,
    fresh: crate::docx::PdfPreviewSlot,
}

pub struct Preview {
    pub record: ProcessedRecord,
    pub verification: Verification,
}

impl ReviewExports {
    pub fn revision(&self) -> Result<u64, String> {
        self.0.lock().map(|current| current.version).map_err(|_| "Export state is unavailable.".into())
    }

    pub fn process(&self, version: u64, operation: impl FnOnce() -> Result<Preview, String>) -> Result<Arc<Preview>, String> {
        let mut current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        if current.version != version {
            return Err("The review changed. Process the current review before exporting.".into());
        }
        let preview = Arc::new(operation()?);
        current.preview = Some(preview.clone());
        current.fresh = Default::default();
        current.pdf = None;
        Ok(preview)
    }

    pub fn preview(&self, id: &str) -> Result<Arc<Preview>, String> {
        let current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        current.preview.as_ref().filter(|preview| preview.record.id == id).cloned()
            .ok_or_else(|| "The review changed. Process the current review before exporting.".into())
    }

    pub(crate) fn fresh_pdf_slot(&self, id: &str) -> Result<crate::docx::PdfPreviewSlot, String> {
        let current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        if current.preview.as_ref().is_none_or(|preview| preview.record.id != id) {
            return Err("The review changed. Process the current review before exporting.".into());
        }
        Ok(current.fresh.clone())
    }

    pub(crate) fn pdf_preview_slot(&self, id: &str, source_id: &str) -> Result<crate::docx::PdfPreviewSlot, String> {
        let mut current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        if current.preview.as_ref().is_none_or(|preview| preview.record.id != id) {
            return Err("The review changed. Process the current review before exporting.".into());
        }
        if current.pdf.as_ref().is_none_or(|(source, _)| source != source_id) {
            current.pdf = Some((source_id.to_owned(), Default::default()));
        }
        current.pdf.as_ref().map(|(_, slot)| slot.clone()).ok_or("PDF preview state is unavailable.".into())
    }

    pub(crate) fn clear_pdf_source(&self, source_id: &str) -> Result<(), String> {
        let mut current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        if current.pdf.as_ref().is_some_and(|(source, _)| source == source_id) {
            current.pdf = None;
        }
        Ok(())
    }

    pub fn while_current<T>(&self, id: &str, operation: impl FnOnce() -> Result<T, String>) -> Result<T, String> {
        let current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        if current.preview.as_ref().is_none_or(|preview| preview.record.id != id) {
            return Err("The review changed. Process the current review before exporting.".into());
        }
        operation()
    }

    pub fn while_revision<T>(&self, revision: u64, operation: impl FnOnce() -> Result<T, String>) -> Result<T, String> {
        let current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        if current.version != revision {
            return Err("The workspace changed. Select the record again.".into());
        }
        operation()
    }

    pub fn invalidate(&self, expected: Option<&str>) -> Result<(), String> {
        let mut current = self.0.lock().map_err(|_| "Export state is unavailable.")?;
        if expected.is_none() || current.preview.as_ref().is_some_and(|preview| Some(preview.record.id.as_str()) == expected) {
            current.version = current.version.checked_add(1).ok_or("Export state is unavailable.")?;
            current.preview = None;
            current.fresh = Default::default();
            current.pdf = None;
        }
        Ok(())
    }
}

#[tauri::command]
pub fn invalidate_review_export(state: tauri::State<'_, ReviewExports>, record_id: Option<String>) -> Result<u64, String> {
    state.invalidate(record_id.as_deref())?;
    state.revision()
}

#[cfg(test)]
mod known_value_tests {
    use super::*;

    #[test]
    fn common_numbers_are_classified_without_removing_exact_findings() {
        let known = KnownValues::new(&["5", "Mira Vale", "202-555-0142"].map(|value| Replacement {
            start: 0, end: value.len(), text: value.into(), replacement: "[REDACTED]".into(),
        })).unwrap();
        let report = known.check("5 15 5 55 A5. Mira Vale met Mira Vale. Call 202-555-0142.", &[]);
        assert_eq!(report.exact, 5);
        assert_eq!(report.ambiguous_numeric, 2);
        assert_eq!(report.offsets_utf8.len(), 5);
        assert!(report.needs_confirmation());
    }

    #[test]
    fn exact_and_normalized_hits_are_independent() {
        let known = KnownValues::new(&[Replacement {
            start: 0, end: 9, text: "Mira Vale".into(), replacement: "[PERSON]".into(),
        }]).unwrap();
        assert!(!known.check("Mira Vale", &[]).variant_advisory);
        let both = known.check("Mira Vale met MIRA  VALE", &[]);
        assert_eq!(both.exact, 1);
        assert!(both.variant_advisory);
    }

    #[test]
    fn normalized_candidates_overlap_and_report_truncation() {
        let known = KnownValues::new(&["Mira", "Mirabel"].map(|value| Replacement {
            start: 0, end: value.len(), text: value.into(), replacement: "[PERSON_001]".into(),
        })).unwrap();
        assert!(known.check("mirabel", &[]).variant_advisory);
        let bounded = known.check(&("amirax ".repeat(MAX_SCANNED_MATCHES) + "mirabel"), &[]);
        assert!(bounded.limited);
        assert!(bounded.needs_confirmation());
    }
}
