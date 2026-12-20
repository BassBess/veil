use super::{
    DbResult, Result, read_integer,
    repository::{Repository, ensure_category},
    write_integer,
};
use crate::protection::ProcessedRecord;
use crate::review::{MAX_REVIEW_ITEMS, ReviewedEntity};
use rusqlite::{Connection, OptionalExtension, Row, params};
use serde::Serialize;
use std::collections::HashSet;

const PAGE_SIZE: usize = 25;
const INVALID_LEDGER: &str = "The saved occurrences do not match this document.";

#[derive(Serialize)]
pub(crate) struct Occurrence {
    ordinal: usize,
    original: String,
    source_start: usize,
    source_end: usize,
    output_start: usize,
    output_end: usize,
    category: String,
    token: String,
    historical_mapping_id: Option<String>,
    group_ordinal: Option<usize>,
    live_mapping: bool,
    document_token: bool,
}

#[derive(Serialize)]
#[serde(tag = "availability", rename_all = "snake_case")]
pub(crate) enum OccurrencePage {
    Unavailable,
    Complete {
        count: usize,
        items: Vec<Occurrence>,
        previous: Option<usize>,
        next: Option<usize>,
    },
}

pub(super) fn insert(
    conn: &Connection,
    source: &str,
    record: &ProcessedRecord,
    approved: &[ReviewedEntity],
    allocation: Vec<(Option<String>, Option<usize>)>,
) -> Result<()> {
    if approved.len() != allocation.len() || approved.len() != record.export_replacements.len() {
        return Err(INVALID_LEDGER.into());
    }
    let mut occurrences = Vec::with_capacity(approved.len());
    let mut categories = HashSet::new();
    let (mut source_end, mut output_end) = (0, 0);
    for (ordinal, ((entity, replacement), (mapping, group))) in approved
        .iter()
        .zip(&record.export_replacements)
        .zip(allocation)
        .enumerate()
    {
        if (entity.start, entity.end, &entity.text)
            != (replacement.start, replacement.end, &replacement.text)
        {
            return Err(INVALID_LEDGER.into());
        }
        let output_start = output_end + (entity.start - source_end);
        output_end = output_start + replacement.replacement.chars().count();
        source_end = entity.end;
        if categories.insert(&entity.entity_type) {
            ensure_category(conn, &entity.entity_type)?;
        }
        occurrences.push(Occurrence {
            ordinal,
            original: entity.text.clone(),
            source_start: entity.start,
            source_end,
            output_start,
            output_end,
            category: entity.entity_type.clone(),
            token: replacement.replacement.clone(),
            historical_mapping_id: mapping,
            group_ordinal: group,
            live_mapping: false,
            document_token: false,
        });
    }
    reconcile(source, &record.text, &occurrences, &[], false)?;
    let mut stmt = conn
        .prepare(
            "INSERT INTO replacement_occurrences
        VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11)",
        )
        .vault()?;
    for entry in occurrences {
        stmt.execute(params![
            record.id,
            write_integer(entry.ordinal)?,
            entry.original,
            write_integer(entry.source_start)?,
            write_integer(entry.source_end)?,
            write_integer(entry.output_start)?,
            write_integer(entry.output_end)?,
            entry.category,
            entry.token,
            entry.historical_mapping_id,
            entry.group_ordinal.map(write_integer).transpose()?,
        ])
        .vault()?;
    }
    Ok(())
}

const SELECT_OCCURRENCES: &str = "SELECT o.ordinal, o.original_value, o.source_start, o.source_end,
    o.output_start, o.output_end, o.category_code, o.token, o.historical_mapping_id, o.group_ordinal,
    EXISTS (SELECT 1 FROM pseudonym_mappings m WHERE m.mapping_id=o.historical_mapping_id
        AND m.project_id=?1 AND m.pseudonym=o.token),
    EXISTS (SELECT 1 FROM pseudonym_mappings m WHERE m.mapping_id=o.historical_mapping_id
        AND m.project_id=?1 AND m.pseudonym<>o.token)
    FROM replacement_occurrences o
    WHERE o.record_id=(SELECT record_id FROM processing_history
        WHERE project_id=?1 AND record_id=?2 AND ledger_complete=1)
        AND o.ordinal>=?3
    ORDER BY o.ordinal LIMIT ?4";

fn occurrence(row: &Row<'_>) -> rusqlite::Result<Occurrence> {
    Ok(Occurrence {
        ordinal: read_integer(row, 0)?,
        original: row.get(1)?,
        source_start: read_integer(row, 2)?,
        source_end: read_integer(row, 3)?,
        output_start: read_integer(row, 4)?,
        output_end: read_integer(row, 5)?,
        category: row.get(6)?,
        token: row.get(7)?,
        historical_mapping_id: row.get(8)?,
        group_ordinal: row
            .get::<_, Option<i64>>(9)?
            .map(|value| {
                usize::try_from(value)
                    .map_err(|_| rusqlite::Error::IntegralValueOutOfRange(9, value))
            })
            .transpose()?,
        live_mapping: row.get(10)?,
        document_token: row.get(11)?,
    })
}

impl Repository {
    fn occurrence_rows(
        &self,
        project: &str,
        id: &str,
        start: usize,
        limit: usize,
    ) -> Result<Vec<Occurrence>> {
        let mut stmt = self.0.prepare(SELECT_OCCURRENCES).vault()?;
        let rows = stmt
            .query_map(
                params![project, id, write_integer(start)?, write_integer(limit)?],
                occurrence,
            )
            .vault()?;
        let entries: Vec<_> = rows.collect::<rusqlite::Result<_>>().vault()?;
        if entries
            .iter()
            .enumerate()
            .any(|(index, row)| row.ordinal != start + index)
        {
            return Err(INVALID_LEDGER.into());
        }
        Ok(entries)
    }

    pub(crate) fn occurrences(
        &self,
        project: &str,
        id: &str,
        start: usize,
    ) -> Result<OccurrencePage> {
        let (complete, count) = self
            .0
            .query_row(
                "SELECT ledger_complete, replacement_count FROM processing_history
             WHERE project_id=?1 AND record_id=?2",
                [project, id],
                |r| Ok((r.get::<_, bool>(0)?, read_integer(r, 1)?)),
            )
            .optional()
            .vault()?
            .ok_or("The record is no longer in the Vault")?;
        if !complete {
            return Ok(OccurrencePage::Unavailable);
        }
        if start >= count || count > MAX_REVIEW_ITEMS {
            return Err("Invalid history occurrence page".into());
        }
        let items = self.occurrence_rows(project, id, start, PAGE_SIZE)?;
        if items.len() != PAGE_SIZE.min(count - start) {
            return Err(INVALID_LEDGER.into());
        }
        let end = start + items.len();
        Ok(OccurrencePage::Complete {
            items,
            count,
            previous: (start > 0).then_some(start.saturating_sub(PAGE_SIZE)),
            next: (end < count).then_some(end),
        })
    }

    #[cfg(test)]
    pub(crate) fn history_export_text(&self, project: &str, id: &str) -> Result<String> {
        self.history_export(project, id).map(|(text, _)| text)
    }

    pub(crate) fn history_export(
        &self, project: &str, id: &str,
    ) -> Result<(String, Option<crate::export_review::Verification>)> {
        let (record, source) = self.history_document(project, id)?;
        let report = source.as_deref().map(|source| crate::export_review::verify_preview(source, &record)).transpose()?;
        Ok((record.text, report))
    }

    pub(crate) fn history_document(
        &self, project: &str, id: &str,
    ) -> Result<(ProcessedRecord, Option<String>)> {
        let (source, processed, count, can_bracket) = self
            .0
            .query_row(
                "SELECT original_text, processed_text, replacement_count,
                        ledger_complete AND mode='pseudonymize'
                 FROM processing_history WHERE project_id=?1 AND record_id=?2",
                [project, id],
                |r| Ok((r.get::<_, Option<String>>(0)?, r.get::<_, String>(1)?,
                         read_integer(r, 2)?, r.get::<_, bool>(3)?)),
            )
            .optional()
            .vault()?
            .ok_or("The record is no longer in the Vault")?;
        if !can_bracket {
            return Ok((ProcessedRecord {
                id: id.into(), mode: "pseudonymize".into(), count, text: processed,
                export_replacements: vec![],
            }, None));
        }
        let source = source.ok_or(INVALID_LEDGER)?;
        let occurrences = self.occurrence_rows(project, id, 0, MAX_REVIEW_ITEMS + 1)?;
        if count > MAX_REVIEW_ITEMS || occurrences.len() != count {
            return Err(INVALID_LEDGER.into());
        }
        let text = reconcile(&source, &processed, &occurrences, &[], true)?;
        let record = ProcessedRecord {
            id: id.to_owned(),
            mode: "pseudonymize".into(),
            count,
            text,
            export_replacements: occurrences.into_iter().map(|entry| crate::docx::Replacement {
                start: entry.source_start,
                end: entry.source_end,
                text: entry.original,
                replacement: format!("[{}]", entry.token),
            }).collect(),
        };
        Ok((record, Some(source)))
    }

    pub(crate) fn preview_restoration(
        &self,
        project: &str,
        id: &str,
        mut selected: Vec<usize>,
    ) -> Result<String> {
        if selected.is_empty() || selected.len() > MAX_REVIEW_ITEMS {
            return Err("Select one or more valid saved occurrences".into());
        }
        let (source, processed, count) = self
            .0
            .query_row(
                "SELECT original_text, processed_text, replacement_count FROM processing_history
             WHERE project_id=?1 AND record_id=?2 AND ledger_complete=1",
                [project, id],
                |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        read_integer(r, 2)?,
                    ))
                },
            )
            .optional()
            .vault()?
            .ok_or("Saved occurrences are unavailable for this document")?;
        selected.sort_unstable();
        if selected.windows(2).any(|pair| pair[0] == pair[1])
            || selected[selected.len() - 1] >= count
        {
            return Err("Invalid or duplicate history occurrence".into());
        }
        let occurrences = self.occurrence_rows(project, id, 0, MAX_REVIEW_ITEMS + 1)?;
        if count > MAX_REVIEW_ITEMS || occurrences.len() != count {
            return Err(INVALID_LEDGER.into());
        }
        reconcile(&source, &processed, &occurrences, &selected, false)
    }
}

// The source and output must agree both inside and between saved spans. Coordinates
// are Unicode scalars on disk. Byte positions are used only after these lookups.
fn reconcile(
    source: &str,
    processed: &str,
    occurrences: &[Occurrence],
    selected: &[usize],
    bracket_tokens: bool,
) -> Result<String> {
    fn byte_offsets(text: &str) -> Vec<usize> {
        text.char_indices()
            .map(|(offset, _)| offset)
            .chain([text.len()])
            .collect()
    }
    let source_bytes = byte_offsets(source);
    let output_bytes = byte_offsets(processed);
    let mut preview = String::new();
    let mut selection = selected.iter().peekable();
    let (mut source_cursor, mut output_cursor) = (0, 0);
    for (ordinal, entry) in occurrences.iter().enumerate() {
        let [Some(&ss), Some(&se), Some(&os), Some(&oe)] = [
            source_bytes.get(entry.source_start),
            source_bytes.get(entry.source_end),
            output_bytes.get(entry.output_start),
            output_bytes.get(entry.output_end),
        ] else {
            return Err(INVALID_LEDGER.into());
        };
        if ordinal != entry.ordinal
            || !(source_cursor <= ss && ss < se && output_cursor <= os && os < oe)
            || source[source_cursor..ss] != processed[output_cursor..os]
            || source[ss..se] != entry.original
            || processed[os..oe] != entry.token
            || entry.group_ordinal.is_some_and(|group| {
                occurrences.get(group).is_none_or(|representative| {
                    representative.group_ordinal != Some(group)
                        || representative.token != entry.token
                        || representative.historical_mapping_id != entry.historical_mapping_id
                })
            })
        {
            return Err(INVALID_LEDGER.into());
        }
        if bracket_tokens || !selected.is_empty() {
            preview.push_str(&processed[output_cursor..os]);
            if selection.peek() == Some(&&ordinal) {
                preview.push_str(&entry.original);
                selection.next();
            } else if bracket_tokens {
                crate::protection::push_display_pseudonym(&mut preview, &entry.token);
            } else {
                preview.push_str(&entry.token);
            }
        }
        (source_cursor, output_cursor) = (se, oe);
    }
    if source[source_cursor..] != processed[output_cursor..] || selection.next().is_some() {
        return Err(INVALID_LEDGER.into());
    }
    if bracket_tokens || !selected.is_empty() {
        preview.push_str(&processed[output_cursor..]);
    }
    Ok(preview)
}
