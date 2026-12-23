use rusqlite::{OptionalExtension, params};
use uuid::Uuid;

use super::content::{ContentKind, insert_content};
use super::{DENIED, Permission, Result, Role, Store, audit, db, employee_row, label, now};
use crate::office::workspace::{
    Assignment, Entry, FILE_LIMIT, FileKind, Kind, Operation, Output, PAGE, Revision, Transfer,
    Upload, file_format, sha,
};

const CONFLICT: &str = "This Office item changed on another computer. Refresh and try again.";

const DOC_ACCESS: &str = "
    WITH grants AS (
      SELECT project_id, max(permission='view_original') AS vo,
             max(permission='download_original') AS dl, max(permission='view_processed') AS vp,
             max(permission='edit_document') AS ed, max(permission='delete_document') AS del,
             max(permission='restore_identity') AS ri
        FROM project_permissions WHERE username=?1 GROUP BY project_id
    ), access AS (
      SELECT d.id,d.project_id,d.name,d.version,d.archived_at IS NOT NULL AS archived,
             (?2=0 AND g.vo) AS vo, (?2=0 AND g.dl) AS dl, g.vp AS vp,
             (?2=0 AND g.ed) AS ed, (?2=0 AND g.del) AS del, (?2=0 AND g.ri) AS ri
        FROM documents d JOIN grants g USING(project_id)
        JOIN projects p ON p.id=d.project_id JOIN clients c ON c.id=p.client_id
       WHERE p.archived_at IS NULL AND c.archived_at IS NULL
    ), visible AS (
      SELECT a.*, CASE WHEN a.vo OR a.dl THEN a.name ELSE 'Processed document ' || substr(a.id,1,8) END AS public_name, (
        SELECT max(r.revision) FROM document_revisions r WHERE r.document_id=a.id AND
          (a.vo OR a.dl OR (a.vp AND EXISTS (SELECT 1 FROM document_content b
            WHERE b.document_id=a.id AND b.revision=r.revision AND b.kind='processed')))
      ) AS revision FROM access a
    )";

impl Store {
    pub(in crate::office) fn work(&mut self, actor: &str, op: Operation) -> Result<Transfer> {
        let employee = self.employee(actor)?;
        if employee.state != "active" {
            return Err(DENIED.into());
        }
        let output = match op {
            Operation::Browse {
                kind,
                parent,
                query,
                archived,
                offset,
            } => self.browse(
                actor,
                employee.role,
                kind,
                parent.as_deref(),
                &query,
                archived,
                offset,
            )?,
            Operation::CreateClient { name } => {
                self.require_admin(actor)?;
                let id = Uuid::new_v4().to_string();
                let tx = db(self.conn.transaction())?;
                db(tx.execute(
                    "INSERT INTO clients(id,name) VALUES (?1,?2)",
                    params![id, label(&name)?],
                ))?;
                audit(&tx, Some(actor), "client_created")?;
                db(tx.commit())?;
                Output::Saved { id }
            }
            Operation::UpdateClient {
                id,
                name,
                version,
                archived,
            } => {
                self.require_admin(actor)?;
                let tx = db(self.conn.transaction())?;
                let changed = db(tx.execute(
                    "UPDATE clients SET name=?1,archived_at=?2,version=version+1
                    WHERE id=?3 AND version=?4",
                    params![label(&name)?, archived.then(now), id, version],
                ))?;
                if changed != 1 {
                    return Err(CONFLICT.into());
                }
                audit(
                    &tx,
                    Some(actor),
                    if archived {
                        "client_archived"
                    } else {
                        "client_updated"
                    },
                )?;
                db(tx.commit())?;
                Output::Saved { id }
            }
            Operation::CreateProject { client, name } => {
                self.require_admin(actor)?;
                let id = Uuid::new_v4().to_string();
                let tx = db(self.conn.transaction())?;
                let changed = db(tx.execute(
                    "INSERT INTO projects(id,client_id,name)
                    SELECT ?1,id,?2 FROM clients WHERE id=?3 AND archived_at IS NULL",
                    params![id, label(&name)?, client],
                ))?;
                if changed != 1 {
                    return Err("Select an active Office client.".into());
                }
                audit(&tx, Some(actor), "project_created")?;
                db(tx.commit())?;
                Output::Saved { id }
            }
            Operation::RenameProject { id, expected, name } => {
                self.require_admin(actor)?;
                let name = label(&name)?;
                let tx = db(self.conn.transaction())?;
                let client: String = db(tx.query_row(
                    "SELECT p.client_id FROM projects p JOIN clients c ON c.id=p.client_id
                     WHERE p.id=?1 AND p.name=?2 AND p.archived_at IS NULL AND c.archived_at IS NULL",
                    params![id, expected],
                    |row| row.get(0),
                ).optional())?.ok_or(CONFLICT)?;
                if name != expected {
                    let duplicate: bool = db(tx.query_row(
                        "SELECT EXISTS(SELECT 1 FROM projects WHERE client_id=?1 AND name=?2)",
                        params![client, name],
                        |row| row.get(0),
                    ))?;
                    if duplicate {
                        return Err(
                            "A project with this name already exists for this client.".into()
                        );
                    }
                    db(tx.execute("UPDATE projects SET name=?1 WHERE id=?2", params![name, id]))?;
                    audit(&tx, Some(actor), "project_renamed")?;
                }
                db(tx.commit())?;
                Output::Saved { id }
            }
            Operation::Project { id } => {
                let item = db(self.conn.query_row("SELECT p.id,p.client_id,p.name FROM projects p JOIN clients c ON c.id=p.client_id
                    WHERE p.id=?1 AND p.archived_at IS NULL AND c.archived_at IS NULL AND (?2 OR EXISTS
                    (SELECT 1 FROM project_memberships m WHERE m.project_id=p.id AND m.username=?3))",
                    params![id,employee.role==Role::Admin,actor],
                    |r| Ok(basic(r.get(0)?,Some(r.get(1)?),r.get(2)?,1,false))).optional())?.ok_or(DENIED)?;
                Output::Project {
                    item: self.project_access(actor, employee.role, item),
                }
            }
            Operation::Members { project } => self.assignments(actor, employee.role, &project)?,
            Operation::Assign {
                project,
                username,
                expected,
                permissions,
            } => {
                self.assign(
                    actor,
                    employee.role,
                    &project,
                    &username,
                    expected.as_deref(),
                    permissions.as_deref(),
                )?;
                self.assignments(actor, employee.role, &project)?
            }
            Operation::Upload { file } => self.prepare_upload(actor, &file)?,
            Operation::UpdateDocument {
                id,
                name,
                version,
                archived,
            } => self.edit_document(actor, &id, &name, version, archived)?,
            Operation::History { id, offset } => self.history(actor, &id, offset, employee.role)?,
            Operation::Preview { id, revision, kind } => {
                let kind = match kind {
                    FileKind::Original => ContentKind::Extracted,
                    FileKind::Processed => ContentKind::Processed,
                };
                let bytes = self.read_content(actor, &id, revision, kind, false)?;
                let text =
                    std::str::from_utf8(&bytes).map_err(|_| "This Office preview is not text.")?;
                let end = text
                    .char_indices()
                    .nth(8_000)
                    .map(|(i, _)| i)
                    .unwrap_or(text.len());
                Output::Preview {
                    text: text[..end].to_owned(),
                    truncated: end != text.len(),
                }
            }
            Operation::Download { id, revision, kind } => {
                return self.download(actor, &id, revision, kind);
            }
            Operation::AnalysisSource { source } => return self.analysis_source(actor, &source),
            Operation::IdentityCandidates { source, span } => {
                self.identity_candidates(actor, &source, &span)?
            }
            Operation::DiscardPublication { .. } => return Err("An Office session is required.".into()),
            Operation::Publish { review } => self.prepare_publication(actor, &review)?,
            Operation::Restore { id, revision } => {
                return self.restore_publication(actor, &id, revision);
            }
            Operation::Settings => Output::Settings {
                overview: self.overview(actor)?,
            },
            Operation::RenameOffice { expected, name } => {
                self.rename_office(actor, &expected, &name)?;
                Output::Settings {
                    overview: self.overview(actor)?,
                }
            }
            Operation::Activity { before } => {
                let (events, next) = self.activity(actor, before)?;
                Output::Activity { events, next }
            }
        };
        Ok(output.into())
    }

    fn browse(
        &self,
        actor: &str,
        role: Role,
        kind: Kind,
        parent: Option<&str>,
        query: &str,
        archived: bool,
        offset: u32,
    ) -> Result<Output> {
        let admin = role == Role::Admin;
        let reviewer = role == Role::Reviewer;
        let query = query.trim();
        if query.len() > 120 {
            return Err("Use up to 120 UTF-8 bytes to search.".into());
        }
        let mut entries = match kind {
            Kind::Client => {
                let mut stmt = db(self.conn.prepare("SELECT c.id,c.name,c.version,c.archived_at IS NOT NULL
                    FROM clients c WHERE (?1 OR c.archived_at IS NULL) AND instr(lower(c.name),lower(?2))>0
                    AND (?3 OR (c.archived_at IS NULL AND EXISTS(SELECT 1 FROM projects p JOIN project_memberships m ON m.project_id=p.id
                    WHERE p.client_id=c.id AND p.archived_at IS NULL AND m.username=?4)))
                    ORDER BY lower(c.name),c.id LIMIT 26 OFFSET ?5"))?;
                let rows = db(stmt.query_map(
                    params![archived, query, admin, actor, offset],
                    |row| {
                        let mut entry =
                            basic(row.get(0)?, None, row.get(1)?, row.get(2)?, row.get(3)?);
                        entry.manage = admin;
                        Ok(entry)
                    },
                ))?;
                db(rows.collect::<rusqlite::Result<Vec<_>>>())?
            }
            Kind::Project => {
                let mut stmt = db(self.conn.prepare("SELECT p.id,p.client_id,p.name
                    FROM projects p JOIN clients c ON c.id=p.client_id
                    WHERE p.archived_at IS NULL AND c.archived_at IS NULL AND (?1 IS NULL OR p.client_id=?1)
                    AND instr(lower(p.name),lower(?2))>0
                    AND (?3 OR EXISTS (SELECT 1 FROM project_memberships m WHERE m.project_id=p.id AND m.username=?4))
                    ORDER BY lower(p.name),p.id LIMIT 26 OFFSET ?5"))?;
                let rows = db(stmt
                    .query_map(params![parent, query, admin, actor, offset], |row| {
                        Ok(basic(row.get(0)?, Some(row.get(1)?), row.get(2)?, 1, false))
                    }))?;
                let mut entries = db(rows.collect::<rusqlite::Result<Vec<_>>>())?;
                entries
                    .drain(..)
                    .map(|entry| self.project_access(actor, role, entry))
                    .collect()
            }
            Kind::Document => {
                let sql = format!("{DOC_ACCESS}
                    SELECT v.id,v.project_id,v.public_name,CASE WHEN v.vo OR v.dl OR v.ed OR v.del THEN v.version ELSE 0 END,v.archived,v.revision,
                    CASE WHEN v.vo OR v.dl THEN r.author END, CASE WHEN v.vo OR v.dl THEN r.created_at END,v.vo,v.dl,v.ed,v.del,
                    v.vp AND EXISTS(SELECT 1 FROM document_content b WHERE b.document_id=v.id AND b.revision=v.revision AND b.kind='processed')
                    FROM visible v JOIN document_revisions r ON r.document_id=v.id AND r.revision=v.revision
                    WHERE (?3 IS NULL OR v.project_id=?3) AND instr(lower(v.public_name),lower(?4))>0
                      AND (NOT v.archived OR (?5 AND v.del))
                    ORDER BY lower(v.public_name),v.id LIMIT 26 OFFSET ?6");
                let mut stmt = db(self.conn.prepare(&sql))?;
                let rows = db(stmt.query_map(
                    params![actor, reviewer, parent, query, archived, offset],
                    |row| {
                        let mut item = basic(
                            row.get(0)?,
                            Some(row.get(1)?),
                            row.get(2)?,
                            row.get(3)?,
                            row.get(4)?,
                        );
                        item.revision = row.get(5)?;
                        item.author = row.get(6)?;
                        item.uploaded_at = row.get(7)?;
                        item.original_view = row.get(8)?;
                        item.original_download = row.get(9)?;
                        item.edit = row.get(10)?;
                        item.archive = row.get(11)?;
                        item.processed_view = row.get(12)?;
                        Ok(item)
                    },
                ))?;
                db(rows.collect::<rusqlite::Result<Vec<_>>>())?
            }
        };
        let more = entries.len() > PAGE;
        entries.truncate(PAGE);
        Ok(Output::Entries {
            items: entries,
            more,
        })
    }

    fn project_access(&self, actor: &str, role: Role, mut entry: Entry) -> Entry {
        entry.manage = role == Role::Admin
            || self
                .authorize(actor, &entry.id, Permission::ManageProjectMembers)
                .is_ok();
        entry.original_view = self.authorize(actor, &entry.id, Permission::ViewOriginal).is_ok();
        entry.edit = self
            .authorize(actor, &entry.id, Permission::EditDocument)
            .is_ok();
        entry
    }

    fn manage_project(&self, actor: &str, role: Role, project: &str) -> Result<()> {
        if role != Role::Admin {
            return self.authorize(actor, project, Permission::ManageProjectMembers);
        }
        let active: bool = db(self.conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM projects p JOIN clients c ON c.id=p.client_id
            WHERE p.id=?1 AND p.archived_at IS NULL AND c.archived_at IS NULL)",
            [project],
            |r| r.get(0),
        ))?;
        if active { Ok(()) } else { Err(DENIED.into()) }
    }

    fn grants(&self, project: &str, user: &str) -> Result<Option<Vec<Permission>>> {
        let member: bool = db(self.conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM project_memberships WHERE project_id=?1 AND username=?2)",
            params![project, user],
            |r| r.get(0),
        ))?;
        if !member {
            return Ok(None);
        }
        let mut query = db(self.conn.prepare(
            "SELECT permission FROM project_permissions WHERE project_id=?1 AND username=?2",
        ))?;
        let rows: Vec<String> =
            db(db(query.query_map(params![project, user], |row| row.get(0)))?.collect())?;
        Ok(Some(
            Permission::ALL
                .into_iter()
                .filter(|permission| rows.iter().any(|name| name == permission.as_str()))
                .collect(),
        ))
    }

    fn assignments(&self, actor: &str, role: Role, project: &str) -> Result<Output> {
        self.manage_project(actor, role, project)?;
        let mut stmt = db(self.conn.prepare("SELECT username,display_name,role,state FROM users u WHERE state='active' AND
            (?1 OR EXISTS(SELECT 1 FROM project_memberships WHERE project_id=?2 AND username=u.username)) ORDER BY username LIMIT 100"))?;
        let employees = db(db(
            stmt.query_map(params![role == Role::Admin, project], employee_row)
        )?
        .collect::<rusqlite::Result<Vec<_>>>())?;
        let items = employees
            .into_iter()
            .map(|employee| {
                let permissions = self.grants(project, &employee.username)?;
                Ok(Assignment {
                    employee,
                    permissions,
                })
            })
            .collect::<Result<Vec<_>>>()?;
        Ok(Output::Members { items })
    }

    fn assign(
        &mut self,
        actor: &str,
        role: Role,
        project: &str,
        user: &str,
        expected: Option<&[Permission]>,
        permissions: Option<&[Permission]>,
    ) -> Result<()> {
        self.manage_project(actor, role, project)?;
        let target = self.employee(user)?;
        let requested = permissions.unwrap_or_default();
        if target.state != "active"
            || requested.len() > Permission::ALL.len()
            || (target.role == Role::Reviewer
                && requested.iter().any(|p| *p != Permission::ViewProcessed))
        {
            return Err(DENIED.into());
        }
        let before = self.grants(project, user)?;
        let canonical = expected.map(|grants| {
            Permission::ALL
                .into_iter()
                .filter(|permission| grants.contains(permission))
                .collect::<Vec<_>>()
        });
        if before != canonical {
            return Err(CONFLICT.into());
        }
        if role != Role::Admin {
            let before = before.ok_or(DENIED)?;
            if user == actor
                || target.role == Role::Admin
                || before.iter().chain(requested).any(|permission| {
                    *permission == Permission::ManageProjectMembers
                        || self.authorize(actor, project, *permission).is_err()
                })
            {
                return Err(DENIED.into());
            }
        }
        let tx = db(self.conn.transaction())?;
        db(tx.execute(
            "DELETE FROM project_permissions WHERE project_id=?1 AND username=?2",
            params![project, user],
        ))?;
        if permissions.is_some() {
            db(tx.execute(
                "INSERT INTO project_memberships VALUES (?1,?2) ON CONFLICT DO NOTHING",
                params![project, user],
            ))?;
            for permission in requested {
                db(tx.execute(
                    "INSERT INTO project_permissions VALUES (?1,?2,?3) ON CONFLICT DO NOTHING",
                    params![project, user, permission.as_str()],
                ))?;
            }
        } else {
            db(tx.execute(
                "DELETE FROM project_memberships WHERE project_id=?1 AND username=?2",
                params![project, user],
            ))?;
        }
        audit(&tx, Some(actor), "project_assignment_changed")?;
        db(tx.commit())
    }

    fn fingerprint(file: &Upload) -> Result<[u8; 32]> {
        serde_json::to_vec(file)
            .map(|data| sha(&data))
            .map_err(|_| "Invalid Office upload.".into())
    }

    fn prepare_upload(&self, actor: &str, file: &Upload) -> Result<Output> {
        self.authorize(actor, &file.project, Permission::EditDocument)?;
        let format = file_format(&file.name)?;
        if file.length == 0
            || file.length > FILE_LIMIT
            || file.document.is_some() != file.version.is_some()
        {
            return Err(
                "Select a nonempty Office file of up to 8 MiB and a current revision.".into(),
            );
        }
        let receipt: Option<(Vec<u8>,String,u32)> = db(self.conn.query_row(
            "SELECT request_hash,document_id,revision FROM upload_receipts WHERE actor=?1 AND transfer=?2",
            params![actor,file.transfer.to_string()], |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional())?;
        if let Some((hash, id, revision)) = receipt {
            if Self::fingerprint(file)?[..] != hash {
                return Err("This upload identifier was already used for a different file.".into());
            }
            return Ok(Output::Uploaded { id, revision });
        }
        if let Some(id) = &file.document {
            let (name,version): (String,u32) = db(self.conn.query_row(
                "SELECT name,version FROM documents WHERE id=?1 AND project_id=?2 AND archived_at IS NULL",
                params![id,file.project], |r| Ok((r.get(0)?,r.get(1)?))).optional())?.ok_or(DENIED)?;
            if file.version != Some(version) {
                return Err(CONFLICT.into());
            }
            if file_format(&name)? != format {
                return Err("Use the same file format for this document revision.".into());
            }
        }
        Ok(Output::UploadReady)
    }

    pub(in crate::office) fn finish_upload(
        &mut self,
        actor: &str,
        file: &Upload,
        bytes: &[u8],
        extracted: &str,
        warnings: &[String],
    ) -> Result<Output> {
        let ready = self.prepare_upload(actor, file)?;
        if !matches!(ready, Output::UploadReady) {
            return Ok(ready);
        }
        if bytes.len() != file.length || sha(bytes) != file.sha256 {
            return Err("Office upload integrity check failed.".into());
        }
        let tx = db(self.conn.transaction())?;
        let (id, revision) = if let Some(id) = &file.document {
            let changed = db(tx.execute(
                "UPDATE documents SET version=version+1 WHERE id=?1 AND project_id=?2
                AND version=?3 AND archived_at IS NULL",
                params![id, file.project, file.version],
            ))?;
            if changed != 1 {
                return Err(CONFLICT.into());
            }
            let revision = db(tx.query_row(
                "SELECT coalesce(max(revision),0)+1 FROM document_revisions WHERE document_id=?1",
                [id],
                |r| r.get(0),
            ))?;
            (id.clone(), revision)
        } else {
            let id = Uuid::new_v4().to_string();
            db(tx.execute(
                "INSERT INTO documents(id,project_id,name) VALUES (?1,?2,?3)",
                params![id, file.project, file.name],
            ))?;
            (id, 1)
        };
        db(tx.execute(
            "INSERT INTO document_revisions VALUES (?1,?2,?3,?4)",
            params![id, revision, actor, now()],
        ))?;
        insert_content(&tx, &id, revision, ContentKind::Original, bytes)?;
        insert_content(
            &tx,
            &id,
            revision,
            ContentKind::Extracted,
            extracted.as_bytes(),
        )?;
        if !warnings.is_empty() {
            db(tx.execute_batch(
                "CREATE TABLE IF NOT EXISTS extraction_warnings (
                    document_id TEXT NOT NULL, revision INTEGER NOT NULL, warnings TEXT NOT NULL,
                    PRIMARY KEY(document_id, revision),
                    FOREIGN KEY(document_id, revision)
                        REFERENCES document_revisions(document_id, revision) ON DELETE CASCADE
                );",
            ))?;
            let json = serde_json::to_string(warnings)
                .map_err(|_| "Unable to save document warnings.")?;
            db(tx.execute(
                "INSERT INTO extraction_warnings(document_id, revision, warnings) VALUES (?1,?2,?3)",
                params![id, revision, json],
            ))?;
        }
        db(tx.execute(
            "INSERT INTO upload_receipts VALUES (?1,?2,?3,?4,?5)",
            params![
                actor,
                file.transfer.to_string(),
                &Self::fingerprint(file)?[..],
                id,
                revision
            ],
        ))?;
        audit(&tx, Some(actor), "document_uploaded")?;
        db(tx.commit())?;
        Ok(Output::Uploaded { id, revision })
    }

    fn edit_document(
        &mut self,
        actor: &str,
        id: &str,
        name: &str,
        version: u32,
        archived: bool,
    ) -> Result<Output> {
        let (project, old, was_archived): (String, String, bool) = db(self
            .conn
            .query_row(
                "SELECT project_id,name,archived_at IS NOT NULL FROM documents WHERE id=?1",
                [id],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )
            .optional())?
        .ok_or(DENIED)?;
        if name != old || archived == was_archived {
            self.authorize(actor, &project, Permission::EditDocument)?;
        }
        if archived != was_archived {
            self.authorize(actor, &project, Permission::DeleteDocument)?;
        }
        if file_format(name)? != file_format(&old)? {
            return Err("Keep the document's original file extension.".into());
        }
        let tx = db(self.conn.transaction())?;
        let changed=db(tx.execute("UPDATE documents SET name=?1,archived_at=?2,version=version+1 WHERE id=?3 AND version=?4",
            params![name,archived.then(now),id,version]))?;
        if changed != 1 {
            return Err(CONFLICT.into());
        }
        audit(
            &tx,
            Some(actor),
            if archived {
                "document_archived"
            } else if was_archived {
                "document_recovered"
            } else {
                "document_renamed"
            },
        )?;
        db(tx.commit())?;
        Ok(Output::Saved { id: id.into() })
    }

    fn history(&self, actor: &str, id: &str, offset: u32, role: Role) -> Result<Output> {
        let sql=format!("{DOC_ACCESS}
          SELECT r.revision,CASE WHEN v.vo OR v.dl THEN r.author END,
           CASE WHEN v.vo OR v.dl THEN r.created_at END,(v.vo OR v.dl),
           v.vp AND EXISTS(SELECT 1 FROM document_content b WHERE b.document_id=v.id AND b.revision=r.revision AND b.kind='processed'),
           v.vp AND v.ri AND EXISTS(SELECT 1 FROM document_content b WHERE b.document_id=v.id AND b.revision=r.revision AND b.kind='restoration')
          FROM visible v JOIN document_revisions r ON r.document_id=v.id
          WHERE v.id=?3 AND NOT v.archived AND (v.vo OR v.dl OR
           (v.vp AND EXISTS(SELECT 1 FROM document_content b WHERE b.document_id=v.id AND b.revision=r.revision AND b.kind='processed')))
          ORDER BY r.revision DESC LIMIT 26 OFFSET ?4");
        let mut stmt = db(self.conn.prepare(&sql))?;
        let mut revisions = db(db(stmt.query_map(
            params![actor, role == Role::Reviewer, id, offset],
            |r| {
                Ok(Revision {
                    number: r.get(0)?,
                    author: r.get(1)?,
                    created_at: r.get(2)?,
                    original: r.get(3)?,
                    processed: r.get(4)?,
                    restorable: r.get(5)?,
                })
            },
        ))?
        .collect::<rusqlite::Result<Vec<_>>>())?;
        let more = revisions.len() > PAGE;
        revisions.truncate(PAGE);
        Ok(Output::History { revisions, more })
    }

    fn download(&self, actor: &str, id: &str, revision: u32, kind: FileKind) -> Result<Transfer> {
        let content = match kind {
            FileKind::Original => ContentKind::Original,
            FileKind::Processed => ContentKind::Processed,
        };
        let bytes = self.read_content(actor, id, revision, content, true)?;
        if bytes.len() > FILE_LIMIT {
            return Err("This Office file exceeds the download limit.".into());
        }
        let name: String =
            db(self
                .conn
                .query_row("SELECT name FROM documents WHERE id=?1", [id], |r| r.get(0)))?;
        let name = match kind {
            FileKind::Original => name,
            FileKind::Processed => "veil-processed.txt".into(),
        };
        audit(&self.conn, Some(actor), "document_downloaded")?;
        Ok(Transfer {
            output: Output::File {
                warnings: Vec::new(),
                name,
                length: bytes.len(),
                sha256: sha(&bytes),
            },
            bytes: Some(bytes),
        })
    }
}

fn basic(id: String, parent: Option<String>, name: String, version: u32, archived: bool) -> Entry {
    Entry {
        id,
        parent,
        name,
        version,
        archived,
        revision: None,
        author: None,
        uploaded_at: None,
        original_view: false,
        original_download: false,
        processed_view: false,
        edit: false,
        archive: false,
        manage: false,
    }
}
