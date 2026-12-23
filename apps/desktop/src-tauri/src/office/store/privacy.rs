use std::collections::HashMap;

use rusqlite::{Connection, OptionalExtension, params};
use uuid::Uuid;
use zeroize::Zeroizing;

use crate::{
    office::{
        privacy::{self, Identity, Mode, Occurrence, Publish, Review, Source, Span},
        workspace::{Output, Transfer, sha},
    },
    protection::identity_key,
    review::MAX_SOURCE_BYTES,
};

use super::{
    Permission, Result, Store, audit,
    content::{ContentKind, insert_content},
    db,
};

const CONFLICT: &str = "This Office document changed. Refresh its history before reviewing again.";

pub(super) struct PublicationPreview {
    expires: std::time::Instant,
    actor: String,
    session_scope: String,
    source: Source,
    request_id: Uuid,
    review_hash: [u8; 32],
    output_hash: [u8; 32],
}

fn matching_tokens(
    conn: &Connection,
    project: &str,
    category: &str,
    alias: &str,
    limit: u32,
) -> Result<Vec<String>> {
    let mut stmt = db(conn.prepare_cached(
        "SELECT DISTINCT m.token FROM identity_aliases a JOIN identities i
            ON i.project_id=a.project_id AND i.id=a.identity_id
          JOIN pseudonym_mappings m ON m.project_id=i.project_id AND m.identity_id=i.id
          WHERE a.project_id=?1 AND a.alias=?2 AND i.category=?3 ORDER BY m.token LIMIT ?4",
    ))?;
    db(db(stmt.query_map(params![project, alias, category, limit], |r| r.get(0)))?
        .collect::<rusqlite::Result<Vec<String>>>())
}

impl Store {
    pub(in crate::office) fn discard_publication(&mut self, actor: &str, scope: &str, id: Uuid) {
        if self.publication_previews.get(&id)
            .is_some_and(|preview| preview.actor == actor && preview.session_scope == scope)
        {
            self.publication_previews.remove(&id);
        }
    }

    fn review_project(&self, actor: &str, source: &Source) -> Result<String> {
        let project = self.document_project(&source.id)?;
        self.authorize(actor, &project, Permission::ViewOriginal)?;
        self.authorize(actor, &project, Permission::EditDocument)?;
        Ok(project)
    }

    fn check_source(&self, source: &Source) -> Result<()> {
        let current: bool = db(self.conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM documents d JOIN document_revisions r
               ON r.document_id=d.id WHERE d.id=?1 AND d.version=?2 AND r.revision=?3)",
            params![source.id, source.version, source.revision],
            |row| row.get(0),
        ))?;
        if current {
            Ok(())
        } else {
            Err(CONFLICT.into())
        }
    }

    fn source_bytes(&self, actor: &str, source: &Source) -> Result<Zeroizing<Vec<u8>>> {
        self.check_source(source)?;
        let bytes = self.read_content(
            actor,
            &source.id,
            source.revision,
            ContentKind::Extracted,
            false,
        )?;
        if bytes.len() > MAX_SOURCE_BYTES || bytes.contains(&0) {
            return Err(
                "Office review supports up to 500,000 UTF-8 bytes of extracted text.".into(),
            );
        }
        Ok(bytes)
    }

    pub(in crate::office) fn analysis_source(
        &self,
        actor: &str,
        source: &Source,
    ) -> Result<Transfer> {
        self.review_project(actor, source)?;
        let bytes = self.source_bytes(actor, source)?;
        let mut transfer = privacy::text_transfer(bytes, "veil-source.txt");
        // Older stores and uploads without parser warnings have no warning rows.
        let available: bool = db(self.conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name='extraction_warnings')",
            [],
            |row| row.get(0),
        ))?;
        if available {
            let stored: Option<String> = db(self.conn.query_row(
                "SELECT warnings FROM extraction_warnings WHERE document_id=?1 AND revision=?2",
                params![source.id, source.revision],
                |row| row.get(0),
            ).optional())?;
            if let (Some(json), Output::File { warnings, .. }) = (stored, &mut transfer.output) {
                *warnings = serde_json::from_str(&json)
                    .map_err(|_| "Unable to read document warnings.")?;
            }
        }
        Ok(transfer)
    }

    pub(in crate::office) fn identity_candidates(
        &self,
        actor: &str,
        source: &Source,
        span: &Span,
    ) -> Result<Output> {
        let project = self.review_project(actor, source)?;
        let bytes = self.source_bytes(actor, source)?;
        let text = std::str::from_utf8(&bytes).map_err(|_| "Invalid Office source text.")?;
        let (start, end) = privacy::range(span, &privacy::scalars(text))?;
        let (category, _) = privacy::category(&span.category)?;
        let alias = Zeroizing::new(identity_key(category, &text[start..end]));
        let mut tokens = matching_tokens(&self.conn, &project, category, &alias, 16)?;
        let more = tokens.len() > 15;
        tokens.truncate(15);
        Ok(Output::IdentityCandidates { tokens, more })
    }

    pub(in crate::office) fn prepare_publication(
        &self,
        actor: &str,
        request: &Publish,
    ) -> Result<Output> {
        if request.length == 0 || request.length > privacy::REVIEW_BYTES {
            return Err("The Office review exceeds the allowed size.".into());
        }
        self.review_project(actor, &request.source)?;
        let previous: Option<(Vec<u8>, String, u32)> = db(self.conn.query_row(
            "SELECT request_hash,document_id,revision FROM privacy_receipts WHERE actor=?1 AND request_id=?2",
            params![actor, request.request_id.to_string()],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        ).optional())?;
        if let Some((hash, id, revision)) = previous {
            if request.preview { return Err("This review was already published.".into()); }
            if hash == publication_hash(request)
                && id == request.source.id
                && revision == request.source.revision
            {
                return Ok(Output::Uploaded { id, revision });
            }
            return Err("This Office review identifier was already used.".into());
        }
        self.check_source(&request.source)?;
        Ok(Output::ReviewReady)
    }

    pub(in crate::office) fn finish_publication(
        &mut self,
        actor: &str,
        request: &Publish,
        body: &[u8],
        session_scope: &str,
    ) -> Result<Transfer> {
        let ready = self.prepare_publication(actor, request)?;
        if !matches!(ready, Output::ReviewReady) {
            return Ok(ready.into());
        }
        if body.len() != request.length || sha(body) != request.sha256 {
            return Err("Office review transfer failed its integrity check.".into());
        }
        let now = std::time::Instant::now();
        self.publication_previews.retain(|_, preview| preview.expires > now);
        let authorized = if request.preview {
            None
        } else {
            let authorized = request.confirmation.and_then(|id| self.publication_previews.get(&id))
                .filter(|preview| {
                    preview.actor == actor && preview.session_scope == session_scope
                        && preview.request_id == request.request_id && preview.review_hash == request.sha256
                        && preview.source.id == request.source.id && preview.source.version == request.source.version
                        && preview.source.revision == request.source.revision
                }).ok_or("Review and confirm a current Office publication preview.")?;
            Some(authorized.output_hash)
        };
        let mut review: Review =
            serde_json::from_slice(body).map_err(|_| "Invalid Office review.")?;
        if review.replacements.is_empty() || review.replacements.len() > privacy::REVIEW_ITEMS {
            return Err("Approve between 1 and 1,000 replacements per Office review.".into());
        }
        let source = &request.source;
        let project = self.review_project(actor, source)?;
        let bytes = self.source_bytes(actor, source)?;
        let text = std::str::from_utf8(&bytes).map_err(|_| "Invalid Office source text.")?;
        let offsets = privacy::scalars(text);
        review
            .replacements
            .sort_unstable_by_key(|row| row.span.start);
        let tx = db(self.conn.transaction())?;
        let changed = db(tx.execute(
            "UPDATE documents SET version=version+1 WHERE id=?1 AND version=?2 AND archived_at IS NULL",
            params![source.id, source.version],
        ))?;
        if changed != 1 {
            return Err(CONFLICT.into());
        }
        let mut previous_tokens = HashMap::new();
        for row in &review.replacements {
            if matches!(row.identity, Some(Identity::Auto)) {
                let (start, end) = privacy::range(&row.span, &offsets)?;
                let (category, _) = privacy::category(&row.span.category)?;
                let alias = Zeroizing::new(identity_key(category, &text[start..end]));
                previous_tokens.insert(row.span.start, matching_tokens(&tx, &project, category, &alias, 2)?);
            }
        }
        clear_source_aliases(&tx, source)?;

        let mut output = Zeroizing::new(String::with_capacity(text.len()));
        let mut ledger = Vec::new();
        let mut verification_replacements = Vec::new();
        let mut approved = HashMap::<usize, (String, String, String)>::new();
        let mut cursor = 0;
        for row in &review.replacements {
            let (start, end) = privacy::range(&row.span, &offsets)?;
            if start < cursor {
                return Err("Approved Office replacements overlap.".into());
            }
            let original = &text[start..end];
            if original.trim().is_empty() {
                return Err("Approved Office replacements must contain text.".into());
            }
            output.push_str(&text[cursor..start]);
            cursor = end;
            let (category, prefix) = privacy::category(&row.span.category)?;
            let output_start = output.len();
            match review.mode {
                Mode::Anonymize => {
                    if row.identity.is_some() {
                        return Err("Anonymized output must use placeholders.".into());
                    }
                    crate::protection::push_display_pseudonym(&mut output, prefix);
                }
                Mode::Pseudonymize => {
                    let alias = Zeroizing::new(identity_key(category, original));
                    let (id, token) = match row
                        .identity
                        .as_ref()
                        .ok_or("Confirm each approved identity.")?
                    {
                        Identity::Auto => {
                            let mut tokens = previous_tokens.remove(&row.span.start).unwrap_or_default();
                            tokens.extend(matching_tokens(&tx, &project, category, &alias, 2)?);
                            tokens.sort_unstable();
                            tokens.dedup();
                            match tokens.as_slice() {
                                [] => allocate(&tx, &project, category, prefix)?,
                                [token] if matches!(category, "EMAIL_ADDRESS" | "IBAN") =>
                                    find_identity(&tx, &project, category, token)?,
                                _ => return Err(format!(
                                    "Confirm the identity at position {}. This value matches an existing project identity.",
                                    row.span.start + 1
                                )),
                            }
                        }
                        Identity::New => allocate(&tx, &project, category, prefix)?,
                        Identity::Existing { token } => {
                            find_identity(&tx, &project, category, token)?
                        }
                        Identity::Earlier { start } => {
                            let (_, id, token) = approved
                                .get(start)
                                .filter(|(kind, _, _)| kind == category)
                                .ok_or(
                                    "Link to an earlier approved occurrence of the same category.",
                                )?;
                            (id.clone(), token.clone())
                        }
                    };
                    db(tx.execute(
                        "INSERT OR IGNORE INTO identity_aliases VALUES (?1,?2,?3)",
                        params![project, id, &*alias],
                    ))?;
                    db(tx.execute(
                        "INSERT OR IGNORE INTO privacy_alias_sources VALUES (?1,?2,?3,?4,?5)",
                        params![project, id, &*alias, source.id, source.revision],
                    ))?;
                    crate::protection::push_display_pseudonym(&mut output, &token);
                    approved.insert(row.span.start, (category.into(), id, token));
                    ledger.push(Occurrence {
                        start: output_start,
                        end: output.len(),
                        original: original.into(),
                    });
                }
            }
            verification_replacements.push(crate::docx::Replacement {
                start: row.span.start, end: row.span.end, text: original.into(),
                replacement: output[output_start..].into(),
            });
        }
        output.push_str(&text[cursor..]);

        let output_hash = sha(output.as_bytes());
        if request.preview {
            let record = crate::protection::ProcessedRecord {
                id: String::new(), mode: "office".into(), count: verification_replacements.len(),
                text: output.to_string(), export_replacements: verification_replacements,
            };
            let verification = crate::export_review::verify_preview(text, &record)?;
            let preview = PublicationPreview {
                expires: now + std::time::Duration::from_secs(300),
                actor: actor.into(), session_scope: session_scope.into(), source: source.clone(),
                request_id: request.request_id, review_hash: request.sha256, output_hash,
            };
            db(tx.rollback())?;
            if self.publication_previews.len() >= 64 {
                return Err("Too many Office previews are active. Wait for an earlier preview to expire.".into());
            }
            let confirmation = Uuid::new_v4();
            self.publication_previews.insert(confirmation, preview);
            let bytes = Zeroizing::new(output.as_bytes().to_vec());
            return Ok(Transfer {
                output: Output::PublicationPreview {
                    confirmation, length: bytes.len(), sha256: output_hash, verification,
                },
                bytes: Some(bytes),
            });
        }
        if authorized != Some(output_hash) {
            return Err("The Office processed copy changed. Generate a new preview.".into());
        }

        db(tx.execute(
            "DELETE FROM document_content WHERE document_id=?1 AND revision=?2
             AND kind IN ('processed','restoration')",
            params![source.id, source.revision],
        ))?;
        insert_content(
            &tx,
            &source.id,
            source.revision,
            ContentKind::Processed,
            output.as_bytes(),
        )?;
        if !ledger.is_empty() {
            let ledger = Zeroizing::new(
                serde_json::to_vec(&ledger).map_err(|_| "Invalid restoration record.")?,
            );
            insert_content(
                &tx,
                &source.id,
                source.revision,
                ContentKind::Restoration,
                &ledger,
            )?;
        }
        db(tx.execute(
            "INSERT INTO privacy_receipts VALUES (?1,?2,?3,?4,?5)",
            params![
                actor,
                request.request_id.to_string(),
                &publication_hash(request)[..],
                source.id,
                source.revision
            ],
        ))?;
        let event = match review.mode {
            Mode::Anonymize => "document_anonymized",
            Mode::Pseudonymize => "document_pseudonymized",
        };
        audit(&tx, Some(actor), event)?;
        db(tx.commit())?;
        if let Some(confirmation) = request.confirmation {
            self.publication_previews.remove(&confirmation);
        }
        Ok(Output::Uploaded {
            id: source.id.clone(),
            revision: source.revision,
        }.into())
    }

    pub(in crate::office) fn restore_publication(
        &self,
        actor: &str,
        id: &str,
        revision: u32,
    ) -> Result<Transfer> {
        let project = self.document_project(id)?;
        self.authorize(actor, &project, Permission::RestoreIdentity)?;
        let processed = self.read_content(actor, id, revision, ContentKind::Processed, false)?;
        let ledger = self.checked_content(id, revision, ContentKind::Restoration)?;
        let entries: Vec<Occurrence> =
            serde_json::from_slice(&ledger).map_err(|_| "Invalid restoration record.")?;
        let text = std::str::from_utf8(&processed).map_err(|_| "Invalid processed Office text.")?;
        let mut restored = Zeroizing::new(Vec::with_capacity(text.len()));
        let mut cursor = 0;
        for row in entries {
            let context = text
                .get(cursor..row.start)
                .ok_or("Invalid restoration range.")?;
            if row.start >= row.end || text.get(row.start..row.end).is_none() {
                return Err("Invalid restoration range.".into());
            }
            restored.extend_from_slice(context.as_bytes());
            restored.extend_from_slice(row.original.as_bytes());
            cursor = row.end;
        }
        restored.extend_from_slice(&text.as_bytes()[cursor..]);
        audit(&self.conn, Some(actor), "document_identities_restored")?;
        Ok(privacy::text_transfer(restored, "veil-restored.txt"))
    }
}

fn clear_source_aliases(conn: &Connection, source: &Source) -> Result<()> {
    db(conn.execute(
        "DELETE FROM identity_aliases WHERE (project_id,identity_id,alias) IN (
           SELECT project_id,identity_id,alias FROM privacy_alias_sources where document_id=?1 AND revision=?2
         ) AND NOT EXISTS (SELECT 1 FROM privacy_alias_sources a WHERE
           a.project_id=identity_aliases.project_id AND a.identity_id=identity_aliases.identity_id
           AND a.alias=identity_aliases.alias AND (a.document_id<>?1 OR a.revision<>?2))",
        params![source.id, source.revision],
    ))?;
    db(conn.execute(
        "DELETE FROM privacy_alias_sources WHERE document_id=?1 AND revision=?2",
        params![source.id, source.revision],
    ))?;
    Ok(())
}

fn publication_hash(request: &Publish) -> [u8; 32] {
    let mut data = [0; 40];
    data[..32].copy_from_slice(&request.sha256);
    data[32..36].copy_from_slice(&request.source.version.to_le_bytes());
    data[36..].copy_from_slice(&(request.length as u32).to_le_bytes());
    sha(&data)
}

fn find_identity(
    conn: &Connection,
    project: &str,
    category: &str,
    token: &str,
) -> Result<(String, String)> {
    db(conn
        .query_row(
            "SELECT i.id,m.token FROM pseudonym_mappings m JOIN identities i
         ON i.project_id=m.project_id AND i.id=m.identity_id
         WHERE m.project_id=?1 AND m.token=?2 AND i.category=?3",
            params![project, token, category],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional())?
    .ok_or_else(|| "That token is unavailable for this project and category.".into())
}

fn allocate(
    conn: &Connection,
    project: &str,
    category: &str,
    prefix: &str,
) -> Result<(String, String)> {
    let number: i64 = db(conn.query_row(
        "INSERT INTO pseudonym_counters VALUES (?1,?2,1)
         ON CONFLICT(project_id,prefix) DO UPDATE SET last_number=last_number+1 RETURNING last_number",
        params![project, prefix], |r| r.get(0),
    ))?;
    let token = format!("{prefix}_{number:03}");
    let id = Uuid::new_v4().to_string();
    db(conn.execute(
        "INSERT INTO identities VALUES (?1,?2,?3)",
        params![project, id, category],
    ))?;
    db(conn.execute(
        "INSERT INTO pseudonym_mappings VALUES (?1,?2,?3)",
        params![project, id, token],
    ))?;
    Ok((id, token))
}

#[cfg(test)]
mod publication_preview_tests {
    use super::*;

    #[test]
    fn preview_rolls_back_and_publication_is_bound_and_idempotent() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(include_str!("../schema.sql")).unwrap();
        conn.execute_batch(include_str!("../workspace.sql")).unwrap();
        conn.execute_batch(include_str!("../privacy.sql")).unwrap();
        conn.execute_batch("
            PRAGMA foreign_keys=ON;
            INSERT INTO users(username,display_name,password_hash,role)
                VALUES ('writer','Fictional Writer','fixture','member');
            INSERT INTO offices VALUES (1,'Fictional Office','writer',X'00',X'00',NULL);
            INSERT INTO clients(id,name) VALUES ('client','Fictional Client');
            INSERT INTO projects(id,client_id,name) VALUES ('project','client','Fictional Project');
            INSERT INTO project_memberships VALUES ('project','writer');
            INSERT INTO project_permissions VALUES ('project','writer','view_original'),
                ('project','writer','edit_document');
            INSERT INTO documents(id,project_id,name) VALUES ('fixture','project','fixture.txt');
            INSERT INTO document_revisions VALUES ('fixture',1,'writer',0);
        ").unwrap();
        let mut store = Store {
            conn, _lock: tempfile::tempfile().unwrap(), recent_sessions: HashMap::new(),
            enrollment: None, publication_previews: HashMap::new(),
            data: super::super::HostIdentity {
                name: "Fictional Office".into(), admin: "writer".into(),
                certificate: vec![], private_key: Zeroizing::new(vec![]),
            },
        };
        insert_content(&store.conn, "fixture", 1, ContentKind::Extracted, "🧪 Mira Vale. Mira Vale.".as_bytes()).unwrap();
        let review = Review {
            mode: Mode::Pseudonymize,
            replacements: vec![privacy::Replacement {
                span: Span { category: "PERSON".into(), start: 2, end: 11 },
                identity: Some(Identity::Auto),
            }],
        };
        let body = serde_json::to_vec(&review).unwrap();
        let mut request = Publish {
            source: Source { id: "fixture".into(), version: 1, revision: 1 },
            request_id: Uuid::new_v4(), length: body.len(), sha256: sha(&body),
            preview: false, confirmation: None,
        };
        assert!(store.finish_publication("writer", &request, &body, "session-a").is_err());
        request.preview = true;
        let preview = store.finish_publication("writer", &request, &body, "session-a").unwrap();
        let Output::PublicationPreview { confirmation, verification, .. } = preview.output else {
            panic!("expected a preview");
        };
        store.discard_publication("writer", "different-session", confirmation);
        assert!(store.publication_previews.contains_key(&confirmation));
        let discard = Uuid::new_v4();
        let transient = Publish { request_id: discard, ..request.clone() };
        let Output::PublicationPreview { confirmation: discard_id, .. } =
            store.finish_publication("writer", &transient, &body, "session-a").unwrap().output
        else { panic!("expected transient preview"); };
        store.discard_publication("writer", "session-a", discard_id);
        assert!(!store.publication_previews.contains_key(&discard_id));
        assert_eq!(verification.exact, 1);
        assert_eq!(store.conn.query_row("SELECT count(*) FROM identities", [], |row| row.get::<_, u32>(0)).unwrap(), 0);
        assert!(store.checked_content("fixture", 1, ContentKind::Processed).is_err());
        request.preview = false;
        request.confirmation = Some(confirmation);
        assert!(store.finish_publication("writer", &request, &body, "session-b").is_err());

        store.conn.execute("INSERT INTO pseudonym_counters VALUES ('project','PERSON',1)", []).unwrap();
        assert!(store.finish_publication("writer", &request, &body, "session-a").is_err());
        assert!(store.checked_content("fixture", 1, ContentKind::Processed).is_err());
        store.conn.execute("DELETE FROM pseudonym_counters", []).unwrap();
        store.conn.execute("DELETE FROM project_permissions WHERE permission='edit_document'", []).unwrap();
        assert!(store.finish_publication("writer", &request, &body, "session-a").is_err());
        store.conn.execute("INSERT INTO project_permissions VALUES ('project','writer','edit_document')", []).unwrap();

        for _ in 0..2 {
            assert!(matches!(store.finish_publication("writer", &request, &body, "session-a").unwrap().output, Output::Uploaded { .. }));
        }
        assert_eq!(&*store.checked_content("fixture", 1, ContentKind::Processed).unwrap(), &**preview.bytes.as_ref().unwrap());
        assert_eq!(store.conn.query_row("SELECT count(*) FROM privacy_receipts", [], |row| row.get::<_, u32>(0)).unwrap(), 1);
        let split = |identity| {
            let body = serde_json::to_vec(&Review {
                mode: Mode::Pseudonymize,
                replacements: vec![privacy::Replacement {
                    span: Span { category: "PERSON".into(), start: 13, end: 22 },
                    identity: Some(identity),
                }],
            }).unwrap();
            let request = Publish {
                source: Source { version: 2, ..request.source.clone() },
                request_id: Uuid::new_v4(), length: body.len(), sha256: sha(&body),
                preview: true, confirmation: None,
            };
            (request, body)
        };
        let (automatic, body) = split(Identity::Auto);
        assert!(store.finish_publication("writer", &automatic, &body, "session-a").err().is_some_and(|error| error.contains("Confirm the identity")));
        let (distinct, body) = split(Identity::New);
        assert!(store.finish_publication("writer", &distinct, &body, "session-a").is_ok());

    }
}
