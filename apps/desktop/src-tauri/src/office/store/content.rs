use rusqlite::{Connection, OptionalExtension, params};
use sha2::{Digest, Sha256};
use zeroize::Zeroizing;

use super::{DENIED, Permission, Result, Store, audit, db};

const MAX_CONTENT_BYTES: usize = 100 * 1024 * 1024;

#[derive(Clone, Copy)]
pub(in crate::office) enum ContentKind {
    Original,
    Extracted,
    Processed,
    Restoration,
}

impl ContentKind {
    pub(super) fn as_str(self) -> &'static str {
        match self {
            Self::Original => "original",
            Self::Extracted => "extracted",
            Self::Processed => "processed",
            Self::Restoration => "restoration",
        }
    }

    fn read_permission(self, download: bool) -> Permission {
        match self {
            Self::Original if download => Permission::DownloadOriginal,
            Self::Original | Self::Extracted => Permission::ViewOriginal,
            Self::Processed => Permission::ViewProcessed,
            Self::Restoration => Permission::RestoreIdentity,
        }
    }
}

impl Store {
    pub(super) fn document_project(&self, document: &str) -> Result<String> {
        db(self
            .conn
            .query_row(
                "SELECT project_id FROM documents WHERE id=?1 AND archived_at IS NULL",
                [document],
                |row| row.get(0),
            )
            .optional())?
        .ok_or_else(|| DENIED.into())
    }

    #[cfg(all(test, any(windows, target_os = "macos")))]
    pub(in crate::office) fn put_content(
        &mut self,
        actor: &str,
        document: &str,
        revision: u32,
        kind: ContentKind,
        bytes: &[u8],
    ) -> Result<()> {
        let project = self.document_project(document)?;
        self.authorize(actor, &project, Permission::EditDocument)?;
        insert_content(&self.conn, document, revision, kind, bytes)
    }

    pub(in crate::office) fn read_content(
        &self,
        actor: &str,
        document: &str,
        revision: u32,
        kind: ContentKind,
        download: bool,
    ) -> Result<Zeroizing<Vec<u8>>> {
        let project = self.document_project(document)?;
        self.authorize(actor, &project, kind.read_permission(download))?;
        let bytes = self.checked_content(document, revision, kind)?;
        if matches!(kind, ContentKind::Restoration) {
            audit(&self.conn, Some(actor), "restoration_record_read")?;
        }
        Ok(bytes)
    }

    pub(super) fn checked_content(
        &self,
        document: &str,
        revision: u32,
        kind: ContentKind,
    ) -> Result<Zeroizing<Vec<u8>>> {
        let (digest, bytes): (Vec<u8>, Vec<u8>) = db(self.conn.query_row(
            "SELECT sha256,payload FROM document_content WHERE document_id=?1 AND revision=?2 AND kind=?3",
            params![document, revision, kind.as_str()],
            |row| Ok((row.get(0)?, row.get(1)?)),
        ).optional())?.ok_or(DENIED)?;
        let bytes = Zeroizing::new(bytes);
        if Sha256::digest(&*bytes)[..] != digest {
            return Err("Office document content failed its integrity check.".into());
        }
        Ok(bytes)
    }
}

pub(super) fn insert_content(
    conn: &Connection,
    document: &str,
    revision: u32,
    kind: ContentKind,
    bytes: &[u8],
) -> Result<()> {
    if bytes.len() > MAX_CONTENT_BYTES {
        return Err("Office content exceeds 100 MiB.".into());
    }
    let sha = Sha256::digest(bytes);
    db(conn.execute(
        "INSERT INTO document_content(document_id,revision,kind,sha256,payload) VALUES (?1,?2,?3,?4,?5)",
        params![document, revision, kind.as_str(), &sha[..], bytes],
    ))?;
    Ok(())
}
