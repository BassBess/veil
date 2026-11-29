use serde::{Deserialize, Serialize};
use std::collections::HashSet;

pub(crate) const MAX_SOURCE_BYTES: usize = 500_000;
pub(crate) const MAX_REVIEW_ITEMS: usize = 20_000;
const MAX_ID_BYTES: usize = 128;
const MAX_REVIEW_BYTES: usize = 4_000_000;

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ReviewedEntity {
    pub id: String,
    pub entity_type: String,
    pub text: String,
    pub start: usize,
    pub end: usize,
}

pub(crate) fn supported_entity(entity_type: &str) -> bool {
    crate::protection::category_prefix(crate::protection::canonical_category(entity_type)).is_some()
}


pub(crate) fn custom_entity(entity_type: &str) -> bool {
    let Some(code) = entity_type.strip_prefix("CUSTOM_") else {
        return false;
    };
    code.len() <= 32
        && code.as_bytes().first().is_some_and(u8::is_ascii_uppercase)
        && code.split('_').all(|part| {
            !part.is_empty()
                && part.bytes().all(|byte| byte.is_ascii_uppercase() || byte.is_ascii_digit())
        })
}

#[tauri::command]
pub fn validate_reviewed_detections(
    text: String,
    detections: Vec<ReviewedEntity>,
) -> Result<Vec<ReviewedEntity>, String> {
    validate_spans(&text, detections)
}

pub(crate) fn validate_spans(
    text: &str,
    detections: Vec<ReviewedEntity>,
) -> Result<Vec<ReviewedEntity>, String> {
    if text.len() > MAX_SOURCE_BYTES || text.contains('\0') {
        return Err("Text exceeds the size limit or contains a NUL character".into());
    }
    if detections.len() > MAX_REVIEW_ITEMS {
        return Err("Too many reviewed detections".into());
    }

    let mut offsets: Vec<usize> = text.char_indices().map(|(offset, _)| offset).collect();
    offsets.push(text.len());
    let mut approved = detections;
    let mut ids = HashSet::new();
    let mut review_bytes = 0usize;

    for entity in &mut approved {
        review_bytes = review_bytes.saturating_add(entity.id.len())
            .saturating_add(entity.entity_type.len()).saturating_add(entity.text.len());
        if review_bytes > MAX_REVIEW_BYTES {
            return Err("Reviewed detections exceed the size limit".into());
        }
        if entity.id.len() > MAX_ID_BYTES || entity.id.trim().is_empty()
            || entity.id.chars().any(char::is_control) || !ids.insert(entity.id.as_str())
        {
            return Err("Invalid or duplicate detection ID".into());
        }
        if entity.entity_type.len() > 64
            || (!supported_entity(&entity.entity_type) && !custom_entity(&entity.entity_type))
        {
            return Err("Unsupported entity category".into());
        }
        if entity.start >= entity.end || entity.end >= offsets.len() {
            return Err("Invalid detection position".into());
        }
        if text[offsets[entity.start]..offsets[entity.end]] != entity.text {
            return Err("Detection no longer matches the text".into());
        }

        let canonical = crate::protection::canonical_category(&entity.entity_type);
        if canonical != entity.entity_type {
            entity.entity_type = canonical.into();
        }
    }

    // Compatibility: review order is normalized to source order.
    approved.sort_by_key(|entity| entity.start);

    if approved.windows(2).any(|pair| pair[0].end > pair[1].start) {
        return Err("Approved detections overlap".into());
    }

    Ok(approved)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entity(text: &str, start: usize, end: usize) -> ReviewedEntity {
        ReviewedEntity {
            id: "test-1".into(),
            entity_type: "PERSON".into(),
            text: text.into(),
            start,
            end,
        }
    }

    #[test]
    fn accepts_valid_detection() {
        let result = validate_reviewed_detections(
            "John Smith lives here".into(),
            vec![entity("John Smith", 0, 10)],
        );

        assert!(result.is_ok());
    }

    #[test]
    fn rejects_wrong_text() {
        let result =
            validate_reviewed_detections("John Smith".into(), vec![entity("Jane Smith", 0, 10)]);

        assert!(result.is_err());
    }

    #[test]
    fn supports_unicode_positions() {
        let result = validate_reviewed_detections("😀مرحبا".into(), vec![entity("مرحبا", 1, 6)]);

        assert!(result.is_ok());
    }

    #[test]
    fn rejects_overlapping_detections() {
        let mut second = entity("Smith", 5, 10);
        second.id = "test-2".into();

        let result = validate_reviewed_detections(
            "John Smith".into(),
            vec![entity("John Smith", 0, 10), second],
        );

        assert!(result.is_err());
    }
}

#[cfg(test)]
mod additional_tests {
    use super::*;

    fn entity(id: &str, value: &str, start: usize, end: usize) -> ReviewedEntity {
        ReviewedEntity {
            id: id.into(),
            entity_type: "PERSON".into(),
            text: value.into(),
            start,
            end,
        }
    }

    #[test]
    fn rejects_duplicate_ids() {
        let result = validate_reviewed_detections(
            "John Smith".into(),
            vec![entity("same", "John", 0, 4), entity("same", "Smith", 5, 10)],
        );
        assert!(result.is_err());
    }

    #[test]
    fn rejects_unsupported_category() {
        let mut item = entity("1", "John", 0, 4);
        item.entity_type = "UNKNOWN".into();

        assert!(validate_reviewed_detections("John".into(), vec![item],).is_err());
    }

    #[test]
    fn rejects_out_of_bounds_positions() {
        assert!(
            validate_reviewed_detections("John".into(), vec![entity("1", "John", 0, 100)],)
                .is_err()
        );
    }

    #[test]
    fn accepts_adjacent_detections() {
        assert!(
            validate_reviewed_detections(
                "John Smith".into(),
                vec![entity("1", "John", 0, 4), entity("2", " Smith", 4, 10),],
            )
            .is_ok()
        );
    }

    #[test]
    fn rejects_empty_detection_id() {
        assert!(
            validate_reviewed_detections("John".into(), vec![entity("", "John", 0, 4)],).is_err()
        );
    }
}

#[cfg(test)]
mod review_submission_tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn returns_reviewed_spans_in_document_order_with_their_ids_and_categories() {
        // The reviewer kept the second mention and corrected the category of "Acme".
        // A leading emoji occupies one Python/Rust character and two JS code units.
        let document = "\u{1f600} Mira met Mira at Acme";
        let submitted = json!([
            {"id":"manual-1","entity_type":"ORGANIZATION","text":"Acme","start":19,"end":23},
            {"id":"auto-2","entity_type":"PERSON","text":"Mira","start":11,"end":15}
        ]);
        let reviewed = serde_json::from_value(submitted.clone()).unwrap();
        let validated = validate_reviewed_detections(document.into(), reviewed).unwrap();

        assert_eq!(
            serde_json::to_value(validated).unwrap(),
            json!([submitted[1], submitted[0]])
        );
    }

    #[test]
    fn rejects_the_entire_submission_when_one_reviewed_span_is_stale() {
        let submitted = json!([
            {"id":"auto-1","entity_type":"PERSON","text":"Mira","start":0,"end":4},
            {"id":"manual-1","entity_type":"ORGANIZATION","text":"Acme","start":8,"end":12}
        ]);
        let reviewed = serde_json::from_value(submitted).unwrap();
        // The second span is still in bounds after the edit, but refers to different text.
        let result = validate_reviewed_detections("Mira at Nova".into(), reviewed);

        assert_eq!(result.unwrap_err(), "Detection no longer matches the text");
    }
}
