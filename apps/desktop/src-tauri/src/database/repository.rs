use super::{DbResult, Result, read_integer, write_integer};
use crate::identity_links::LinkedMentions;
use crate::protection::{self, DetectionRule, ProcessedRecord, ProjectSummary, SavedIdentity};
use crate::review::ReviewedEntity;
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use std::collections::{HashMap, hash_map::Entry};

#[derive(serde::Serialize)]
pub struct HistoryEntry {
    pub(crate) id: String,
    mode: String,
    count: usize,
    pub(super) position: usize,
}

pub struct Repository(pub(super) Connection);

impl Repository {
    pub fn projects(&self) -> Result<Vec<ProjectSummary>> {
        let mut stmt = self
            .0
            .prepare(
                "SELECT p.project_id, p.name,
                    (SELECT count(*) FROM processing_history h WHERE h.project_id=p.project_id),
                    (SELECT count(*) FROM pseudonym_mappings m WHERE m.project_id=p.project_id)
             FROM projects p ORDER BY p.position",
            )
            .vault()?;
        let rows = stmt
            .query_map([], |r| {
                Ok(ProjectSummary {
                    id: r.get(0)?,
                    name: r.get(1)?,
                    documents: read_integer(r, 2)?,
                    identities: read_integer(r, 3)?,
                })
            })
            .vault()?;
        rows.collect::<rusqlite::Result<_>>().vault()
    }

    pub fn create_project(&mut self, name: String) -> Result<String> {
        let name = name.trim();
        let key = protection::project_name_key(name)?;
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .vault()?;
        if tx
            .query_row("SELECT count(*) FROM projects", [], |r| r.get::<_, i64>(0))
            .vault()?
            > 100
        {
            return Err("The Vault supports up to 100 projects".into());
        }
        if tx
            .query_row("SELECT 1 FROM projects WHERE name_key=?1", [&key], |_| {
                Ok(())
            })
            .optional()
            .vault()?
            .is_some()
        {
            return Err("A project with this name already exists".into());
        }
        let last: i64 = tx
            .query_row("SELECT max(position) FROM projects", [], |r| r.get(0))
            .vault()?;
        let position = last.checked_add(1).ok_or("Vault ordering is exhausted")?;
        let id = uuid::Uuid::new_v4().to_string();
        tx.execute(
            "INSERT INTO projects VALUES (?1,?2,?3,?4)",
            params![id, name, key, position],
        )
        .vault()?;
        tx.commit().vault()?;
        Ok(id)
    }

    pub fn rename_project(&mut self, project: &str, name: &str) -> Result<String> {
        if project == "default" {
            return Err("The General project cannot be renamed".into());
        }
        let name = name.trim();
        let key = protection::project_name_key(name)?;
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .vault()?;
        let duplicate: bool = tx
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM projects WHERE name_key=?1 AND project_id<>?2)",
                params![key, project],
                |r| r.get(0),
            )
            .vault()?;
        if duplicate {
            return Err("A project with this name already exists".into());
        }
        let changed = tx
            .execute(
                "UPDATE projects SET name=?1, name_key=?2 WHERE project_id=?3",
                params![name, key, project],
            )
            .vault()?;
        if changed != 1 {
            return Err("Project not found. Select an existing project.".into());
        }
        tx.commit().vault()?;
        Ok(name.into())
    }

    pub fn delete_project(&mut self, project: &str, confirmation: &str) -> Result<()> {
        if project == "default" {
            return Err("The General project cannot be deleted".into());
        }
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .vault()?;
        let name: String = tx
            .query_row(
                "SELECT name FROM projects WHERE project_id=?1",
                [project],
                |r| r.get(0),
            )
            .optional()
            .vault()?
            .ok_or("Project not found. Select an existing project.")?;
        if name != confirmation {
            return Err("Type the project name exactly to confirm deletion".into());
        }
        tx.execute("DELETE FROM projects WHERE project_id=?1", [project])
            .vault()?;
        tx.commit().vault()
    }

    pub fn mappings(&self, project: &str) -> Result<Vec<SavedIdentity>> {
        require_project(&self.0, project)?;
        let mut stmt = self
            .0
            .prepare(
                "SELECT mapping_id, category_code, original_value, pseudonym
            FROM pseudonym_mappings WHERE project_id=?1 ORDER BY position",
            )
            .vault()?;
        let rows = stmt.query_map([project], mapping_row).vault()?;
        rows.collect::<rusqlite::Result<_>>().vault()
    }

    pub fn mapping(&self, project: &str, id: &str) -> Result<SavedIdentity> {
        require_project(&self.0, project)?;
        self.0
            .query_row(
                "SELECT mapping_id,category_code,original_value,pseudonym
            FROM pseudonym_mappings WHERE project_id=?1 AND mapping_id=?2",
                [project, id],
                mapping_row,
            )
            .optional()
            .vault()?
            .ok_or_else(|| "Saved identity not found".into())
    }

    pub fn save_mapping(
        &mut self,
        project: &str,
        category: &str,
        original: &str,
    ) -> Result<SavedIdentity> {
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .vault()?;
        require_project(&tx, project)?;
        let identity = save_mapping(&tx, project, category, original, "")?;
        tx.commit().vault()?;
        Ok(identity)
    }

    pub fn delete_mapping(&mut self, project: &str, id: &str) -> Result<()> {
        require_project(&self.0, project)?;
        if self
            .0
            .execute(
                "DELETE FROM pseudonym_mappings WHERE project_id=?1 AND mapping_id=?2",
                [project, id],
            )
            .vault()?
            == 0
        {
            return Err("Saved mapping not found in this project".into());
        }
        Ok(())
    }

    #[cfg(test)]
    pub fn process(
        &mut self,
        project: &str,
        text: String,
        approved: Vec<ReviewedEntity>,
        operation_id: Option<uuid::Uuid>,
    ) -> Result<ProcessedRecord> {
        self.process_linked(project, text, approved, operation_id, LinkedMentions::default())
    }

    #[cfg(test)]
    pub(crate) fn process_linked(
        &mut self,
        project: &str,
        text: String,
        approved: Vec<ReviewedEntity>,
        operation_id: Option<uuid::Uuid>,
        links: LinkedMentions,
    ) -> Result<ProcessedRecord> {
        self.process_with_pseudonyms(project, text, approved, operation_id, links, HashMap::new())
            .map(|preview| preview.record)
    }

    pub(crate) fn process_with_pseudonyms(
        &mut self,
        project: &str,
        text: String,
        approved: Vec<ReviewedEntity>,
        operation_id: Option<uuid::Uuid>,
        links: LinkedMentions,
        pseudonyms: HashMap<String, String>,
    ) -> Result<crate::export_review::Preview> {
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .vault()?;
        require_project(&tx, project)?;
        let operation_id = operation_id.map(|id| id.to_string());
        if let Some(id) = &operation_id {
            if tx
                .query_row(
                    "SELECT 1 FROM processing_history WHERE record_id=?1",
                    [id],
                    |_| Ok(()),
                )
                .optional()
                .vault()?
                .is_some()
            {
                return Err("This processing request was already saved".into());
            }
        }
        if tx
            .query_row(
                "SELECT count(*) FROM processing_history WHERE project_id=?1",
                [project],
                |r| r.get::<_, i64>(0),
            )
            .vault()?
            >= 100
        {
            return Err("Document history is full. Delete a document in Vault history to free a slot. Saved identities are kept.".into());
        }
        for (alias, representative) in links.aliases(&approved) {
            let current = existing_mapping(&tx, project, &representative.entity_type, &representative.text)?;
            if current.as_ref().is_some_and(|identity| text.contains(&identity.pseudonym)) {
                return Err("A linked Vault token already appears in the source. Remove the link or edit the source.".into());
            }
            if let Some(previous) = existing_mapping(&tx, project, &alias.entity_type, &alias.text)?
                && current.as_ref().is_none_or(|identity| identity.id != previous.id)
            {
                return Err("A linked occurrence already has a separate Vault identity. Remove the link to preserve its saved token.".into());
            }
        }
        let mut allocation = Vec::with_capacity(approved.len());
        let mut mapped = HashMap::new();
        let mut tokens = Vec::with_capacity(approved.len());
        for entity in &approved {
            if links.separate(entity) {
                let token = allocate_token(&tx, &entity.entity_type, &text)?;
                allocation.push((None, None));
                tokens.push(token);
                continue;
            }
            let mapping = links.representative(entity, &approved);
            let category = protection::canonical_category(&mapping.entity_type);
            let (original, normalized) = protection::mapping_value(category, &mapping.text)?;
            let identity = match mapped.entry((category.to_owned(), normalized)) {
                Entry::Occupied(entry) => entry.into_mut(),
                Entry::Vacant(entry) => {
                    let identity = save_mapping_for_key(&tx, project, category, original, &entry.key().1, &text)?;
                    entry.insert(identity)
                }
            };
            allocation.push((Some(identity.id.clone()), links.group_ordinal(entity)));
            tokens.push(identity.pseudonym.clone());
        }
        let overrides = document_pseudonyms(&approved, tokens.clone(), &pseudonyms)?;
        for ((item, allocated), token) in approved.iter().zip(tokens).zip(&overrides) {
            if token == &allocated || !protection::allocated_token(token) { continue; }
            let prior_separate = links.separate(item) && tx.query_row(
                "SELECT EXISTS(SELECT 1 FROM replacement_occurrences o
                 JOIN processing_history h USING(record_id)
                 WHERE h.project_id=?1 AND h.original_text=?2 AND o.source_start=?3
                 AND o.source_end=?4 AND o.token=?5 AND o.historical_mapping_id IS NULL)",
                params![project, text, write_integer(item.start)?, write_integer(item.end)?, token],
                |row| row.get::<_, bool>(0),
            ).vault()?;
            if !prior_separate { return Err("Use a different pseudonym. This token syntax is reserved.".into()); }
        }
        let tokens = overrides;
        let mut tokens = tokens.into_iter();
        let mut record = protection::render_processed(&text, &approved, "pseudonymize", |_| {
            Ok(tokens.next().expect("one token per approved occurrence"))
        })?;
        if let Some(id) = operation_id {
            record.id = id;
        }
        let position = next_position(
            &tx,
            "SELECT max(position) FROM processing_history WHERE project_id=?1",
            project,
        )?;
        tx.execute(
            "INSERT INTO processing_history
                (record_id,project_id,mode,processed_text,original_text,replacement_count,position,ledger_complete)
                VALUES (?1,?2,?3,?4,?5,?6,?7,1)",
            params![
                record.id,
                project,
                record.mode,
                record.text,
                text,
                write_integer(record.count)?,
                position
            ],
        )
        .vault()?;
        super::occurrences::insert(&tx, &text, &record, &approved, allocation)?;
        let verification = crate::export_review::verify_preview(&text, &record)?;
        #[cfg(all(test, target_os = "linux"))]
        crate::foundation_tests::crash_checkpoint("history-before-commit");
        tx.commit().vault()?;
        Ok(crate::export_review::Preview { record, verification })
    }

    pub fn history_index(&self, project: &str) -> Result<Vec<HistoryEntry>> {
        require_project(&self.0, project)?;
        let mut stmt = self.0.prepare(
            "SELECT record_id,mode,replacement_count,position FROM processing_history
             WHERE project_id=?1 ORDER BY position DESC"
        ).vault()?;
        let entries = stmt.query_map([project], |row| Ok(HistoryEntry {
            id: row.get(0)?, mode: row.get(1)?, count: read_integer(row, 2)?,
            position: read_integer(row, 3)?,
        })).vault()?;
        entries.collect::<rusqlite::Result<_>>().vault()
    }

    #[cfg(test)]
    pub fn records(&self, project: &str) -> Result<Vec<ProcessedRecord>> {
        require_project(&self.0, project)?;
        let mut stmt = self
            .0
            .prepare(
                "SELECT record_id,mode,processed_text,replacement_count
            FROM processing_history WHERE project_id=?1 ORDER BY position DESC",
            )
            .vault()?;
        let rows = stmt
            .query_map([project], history_row)
            .vault()?;
        rows.collect::<rusqlite::Result<_>>().vault()
    }

    pub fn require_project(&self, project: &str) -> Result<()> {
        require_project(&self.0, project)
    }

    pub fn record(&self, project: &str, id: &str) -> Result<ProcessedRecord> {
        self.0.query_row(
            "SELECT record_id,mode,processed_text,replacement_count
             FROM processing_history WHERE project_id=?1 AND record_id=?2",
            [project, id], history_row,
        ).optional().vault()?.ok_or_else(|| "The record is no longer in the Vault".into())
    }

    pub fn restore(&self, project: &str, id: &str) -> Result<String> {
        require_project(&self.0, project)?;
        self.0
            .query_row(
                "SELECT original_text FROM processing_history WHERE project_id=?1 AND record_id=?2",
                [project, id],
                |r| r.get::<_, Option<String>>(0),
            )
            .optional()
            .vault()?
            .ok_or("The record is no longer in the vault")?
            .ok_or_else(|| "Anonymized records cannot be restored".into())
    }

    pub fn delete_record(&mut self, project: &str, id: &str) -> Result<()> {
        require_project(&self.0, project)?;
        let deleted = self.0
            .execute(
                "DELETE FROM processing_history WHERE project_id=?1 AND record_id=?2",
                [project, id],
            )
            .vault()?;
        if deleted == 0 {
            return Err("The record is no longer in the Vault".into());
        }
        Ok(())
    }

    pub fn clear_history(&mut self, project: &str) -> Result<()> {
        require_project(&self.0, project)?;
        self.0
            .execute(
                "DELETE FROM processing_history WHERE project_id=?1",
                [project],
            )
            .vault()?;
        Ok(())
    }

    pub fn rules(&self, project: &str) -> Result<Vec<DetectionRule>> {
        require_project(&self.0, project)?;
        let mut stmt = self.0.prepare("SELECT phrase,category_code FROM detection_rules WHERE project_id=?1 ORDER BY position").vault()?;
        let rows = stmt
            .query_map([project], |r| {
                Ok(DetectionRule {
                    phrase: r.get(0)?,
                    entity_type: r.get(1)?,
                })
            })
            .vault()?;
        rows.collect::<rusqlite::Result<_>>().vault()
    }

    pub fn replace_rules(&mut self, project: &str, rules: &[DetectionRule]) -> Result<()> {
        protection::validate_rules(rules)?;
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .vault()?;
        require_project(&tx, project)?;
        tx.execute("DELETE FROM detection_rules WHERE project_id=?1", [project])
            .vault()?;
        insert_rules(&tx, project, rules)?;
        tx.commit().vault()
    }

    pub fn reset(&mut self) -> Result<()> {
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .vault()?;
        tx.execute_batch(
            "DELETE FROM projects WHERE project_id <> 'default';
            DELETE FROM pseudonym_mappings; DELETE FROM processing_history;
            DELETE FROM detection_rules; DELETE FROM pseudonym_counters;",
        )
        .vault()?;
        tx.commit().vault()
    }
}

pub(super) fn insert_rules(
    conn: &Connection,
    project: &str,
    rules: &[DetectionRule],
) -> Result<()> {
    let mut stmt = conn
        .prepare("INSERT INTO detection_rules VALUES (?1,?2,?3,?4)")
        .vault()?;
    for (position, rule) in rules.iter().enumerate() {
        let category = ensure_category(conn, &rule.entity_type)?;
        stmt.execute(params![project, write_integer(position)?, rule.phrase, category])
        .vault()?;
    }
    Ok(())
}

fn require_project(conn: &Connection, project: &str) -> Result<()> {
    conn.query_row(
        "SELECT 1 FROM projects WHERE project_id=?1",
        [project],
        |_| Ok(()),
    )
    .optional()
    .vault()?
    .ok_or_else(|| "Project not found. Select an existing project.".into())
}

fn next_position(conn: &Connection, sql: &str, project: &str) -> Result<i64> {
    conn.query_row(sql, [project], |r| r.get::<_, Option<i64>>(0))
        .vault()?
        .unwrap_or(-1)
        .checked_add(1)
        .ok_or_else(|| "Vault ordering is exhausted".into())
}

fn history_row(row: &rusqlite::Row<'_>) -> rusqlite::Result<ProcessedRecord> {
    Ok(ProcessedRecord {
        id: row.get(0)?,
        mode: row.get(1)?,
        text: row.get(2)?,
        count: read_integer(row, 3)?,
        export_replacements: Vec::new(),
    })
}

// The Vault's default allocation defines which occurrences share an identity.
// Custom tokens belong to this history record and leave those allocations intact.
fn document_pseudonyms(
    approved: &[ReviewedEntity],
    tokens: Vec<String>,
    pseudonyms: &HashMap<String, String>,
) -> Result<Vec<String>> {
    if pseudonyms.is_empty() {
        return Ok(tokens);
    }
    let mut overrides = HashMap::new();
    let mut matched = 0;
    for (entity, token) in approved.iter().zip(&tokens) {
        let Some(value) = pseudonyms.get(&entity.id) else { continue };
        matched += 1;
        let value = value.trim();
        if !protection::valid_custom_token(value) {
            return Err("Choose a pseudonym of 1–64 characters without brackets or reserved prefixes.".into());
        }
        if overrides.insert(token.as_str(), value).is_some_and(|previous| previous != value) {
            return Err("Linked occurrences have different custom pseudonyms. Assign them the same pseudonym and try again.".into());
        }
    }
    if matched != pseudonyms.len() {
        return Err("A custom pseudonym no longer matches an accepted occurrence.".into());
    }
    let mut used = HashMap::new();
    tokens.iter().map(|token| {
        let value = overrides.get(token.as_str()).copied().unwrap_or(token);
        if used.insert(value, token).is_some_and(|previous| previous != token) {
            return Err("Choose a different pseudonym. Two separate identities in this document cannot share a pseudonym.".into());
        }
        Ok(value.to_owned())
    }).collect()
}

fn mapping_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<SavedIdentity> {
    Ok(SavedIdentity {
        id: r.get(0)?,
        entity_type: r.get(1)?,
        original: r.get(2)?,
        pseudonym: r.get(3)?,
    })
}

pub(super) fn ensure_category<'a>(conn: &Connection, category: &'a str) -> Result<&'a str> {
    let category = protection::canonical_category(category);
    if crate::review::custom_entity(category) {
        conn.execute("INSERT INTO pii_categories VALUES (?1, ?1) ON CONFLICT(code) DO NOTHING",
                     [category]).vault()?;
    }
    Ok(category)
}

fn save_mapping(
    conn: &Connection,
    project: &str,
    category: &str,
    value: &str,
    source: &str,
) -> Result<SavedIdentity> {
    let category = protection::canonical_category(category);
    let (original, normalized) = protection::mapping_value(category, value)?;
    save_mapping_for_key(conn, project, category, original, &normalized, source)
}

fn save_mapping_for_key(
    conn: &Connection,
    project: &str,
    category: &str,
    original: &str,
    normalized: &str,
    source: &str,
) -> Result<SavedIdentity> {
    if let Some(identity) = mapping_by_key(conn, project, category, normalized)? {
        if source.contains(&identity.pseudonym) {
            return Err("A saved Vault token already appears in the source. Edit the source or explicitly separate the occurrence.".into());
        }
        return Ok(identity);
    }
    let pseudonym = allocate_token(conn, category, source)?;
    let identity = SavedIdentity {
        id: uuid::Uuid::new_v4().to_string(),
        entity_type: category.into(),
        original: original.into(),
        pseudonym,
    };
    let position = next_position(
        conn,
        "SELECT max(position) FROM pseudonym_mappings WHERE project_id=?1",
        project,
    )?;
    conn.execute(
        "INSERT INTO pseudonym_mappings VALUES (?1,?2,?3,?4,?5,?6,?7)",
        params![
            identity.id,
            project,
            category,
            original,
            normalized,
            identity.pseudonym,
            position
        ],
    )
    .vault()?;
    Ok(identity)
}

fn allocate_token(conn: &Connection, category: &str, source: &str) -> Result<String> {
    ensure_category(conn, category)?;
    let prefix: String = conn
        .query_row(
            "SELECT token_prefix FROM pii_categories WHERE code=?1",
            [category],
            |r| r.get(0),
        )
        .vault()?;
    let counter = conn
        .query_row(
            "SELECT high_water FROM pseudonym_counters WHERE category_code=?1",
            [category],
            |r| r.get::<_, i64>(0),
        )
        .optional()
        .vault()?
        .unwrap_or_default();
    let (counter, pseudonym) = protection::next_token(counter, &prefix, source)?;
    conn.execute(
        "INSERT INTO pseudonym_counters VALUES (?1,?2)
        ON CONFLICT(category_code) DO UPDATE SET high_water=excluded.high_water",
        params![category, counter],
    )
    .vault()?;
    Ok(pseudonym)
}

fn existing_mapping(conn: &Connection, project: &str, category: &str, value: &str)
    -> Result<Option<SavedIdentity>> {
    let category = protection::canonical_category(category);
    let (_, normalized) = protection::mapping_value(category, value)?;
    mapping_by_key(conn, project, category, &normalized)
}

fn mapping_by_key(conn: &Connection, project: &str, category: &str, normalized: &str)
    -> Result<Option<SavedIdentity>> {
    conn.query_row(
        "SELECT mapping_id,category_code,original_value,pseudonym
         FROM pseudonym_mappings WHERE project_id=?1 AND category_code=?2 AND normalized_value=?3",
        params![project, category, normalized], mapping_row,
    ).optional().vault()
}
