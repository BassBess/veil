use super::{Connection, Result, VERSION, db, params};
use std::collections::HashMap;

// The connection is still private to the opener. Rebuild only the parent table,
// retaining project IDs so no document, grant or identity has to be reassigned.
pub(super) fn upgrade(conn: &mut Connection, version: i64) -> Result<()> {
    db(conn.pragma_update(None, "foreign_keys", false))?;
    if db(conn.pragma_query_value(None, "foreign_keys", |row| row.get::<_, bool>(0)))? {
        return Err("Could not prepare the Office database upgrade.".into());
    }
    let result = migrate(conn, version);
    db(conn.pragma_update(None, "foreign_keys", true))?;
    if !db(conn.pragma_query_value(None, "foreign_keys", |row| row.get::<_, bool>(0)))? {
        return Err("Could not restore Office database constraints.".into());
    }
    result
}

fn migrate(conn: &mut Connection, version: i64) -> Result<()> {
    let tx = db(conn.transaction())?;
    if version == 1 {
        db(tx.execute_batch(include_str!("../workspace.sql")))?;
    }
    if version < 3 {
        db(tx.execute_batch(include_str!("../privacy.sql")))?;
    }
    if version < 4 {
        db(tx.execute_batch(include_str!("../devices.sql")))?;
    }
    db(tx.execute_batch(
        "CREATE TABLE projects_flat (
        id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, archived_at INTEGER
    )",
    ))?;
    {
        let mut stmt = db(tx.prepare(
            "SELECT p.id,p.name,coalesce(p.archived_at,c.archived_at)
             FROM projects p JOIN clients c ON c.id=p.client_id
             ORDER BY coalesce(p.archived_at,c.archived_at) IS NOT NULL,p.id",
        ))?;
        let mut rows = db(stmt.query([]))?;
        let mut counts = HashMap::<String, usize>::new();
        while let Some(row) = db(rows.next())? {
            let id: String = db(row.get(0))?;
            let original: String = db(row.get(1))?;
            let archived: Option<i64> = db(row.get(2))?;
            let count = counts.entry(original.clone()).or_default();
            let name = loop {
                *count += 1;
                if *count == 1 {
                    break original;
                }
                let suffix = format!(" ({count})");
                let mut base = original.clone();
                while base.len() + suffix.len() > 120 {
                    base.pop();
                }
                let candidate = base + &suffix;
                // Reserve original names even for rows later in the migration.
                let taken: bool = db(tx.query_row(
                    "SELECT EXISTS(SELECT 1 FROM projects WHERE name=?1)
                     OR EXISTS(SELECT 1 FROM projects_flat WHERE name=?1)",
                    [&candidate],
                    |row| row.get(0),
                ))?;
                if !taken {
                    break candidate;
                }
            };
            db(tx.execute(
                "INSERT INTO projects_flat VALUES (?1,?2,?3)",
                params![id, name, archived],
            ))?;
        }
    }
    let complete: bool = db(tx.query_row(
        "SELECT (SELECT count(*) FROM projects)=(SELECT count(*) FROM projects_flat)",
        [],
        |row| row.get(0),
    ))?;
    if !complete {
        return Err("The Office upgrade could not preserve every project.".into());
    }
    db(tx.execute_batch(
        "DROP TABLE projects;
        ALTER TABLE projects_flat RENAME TO projects;
        DROP TABLE clients;",
    ))?;
    if db(db(tx.prepare("PRAGMA foreign_key_check"))?.exists([]))? {
        return Err("The Office upgrade found broken project references.".into());
    }
    db(tx.pragma_update(None, "user_version", VERSION))?;
    db(tx.commit())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn legacy(version: i64) -> Connection {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(include_str!("../schema.sql")).unwrap();
        conn.execute_batch(include_str!("legacy_projects.sql"))
            .unwrap();
        if version >= 2 {
            conn.execute_batch(include_str!("../workspace.sql"))
                .unwrap();
            conn.execute_batch(
                "ALTER TABLE clients ADD COLUMN version INTEGER NOT NULL DEFAULT 1;",
            )
            .unwrap();
        }
        if version >= 3 {
            conn.execute_batch(include_str!("../privacy.sql")).unwrap();
        }
        if version >= 4 {
            conn.execute_batch(include_str!("../devices.sql")).unwrap();
        }
        conn.pragma_update(None, "user_version", version).unwrap();
        conn.execute_batch("
            PRAGMA foreign_keys=ON;
            INSERT INTO users(username,display_name,password_hash,role) VALUES ('owner','Owner','fixture','admin');
            INSERT INTO offices VALUES (1,'Demo','owner',X'00',X'00',NULL);
            INSERT INTO clients(id,name,archived_at) VALUES ('a','A',NULL),('b','B',10);
            INSERT INTO projects(id,client_id,name) VALUES ('1','b','Case'),('2','a','Case'),('3','a','Case (2)');
            INSERT INTO documents(id,project_id,name) VALUES ('d','1','note.txt');
            INSERT INTO document_revisions VALUES ('d',1,'owner',1);
            INSERT INTO project_memberships VALUES ('2','owner');
            INSERT INTO project_permissions VALUES ('2','owner','view_original');
            INSERT INTO identities VALUES ('1','token','PERSON');
        ").unwrap();
        conn
    }

    #[test]
    fn all_supported_schemas_upgrade_to_flat_projects() {
        for version in 1..=4 {
            let mut conn = legacy(version);
            upgrade(&mut conn, version).unwrap();
            assert_eq!(
                conn.query_row("PRAGMA user_version", [], |row| row.get::<_, i64>(0))
                    .unwrap(),
                VERSION
            );
            conn.prepare(
                "SELECT p.name,d.version FROM projects p JOIN documents d ON d.project_id=p.id",
            )
            .unwrap();
            for table in ["office_devices", "pseudonym_counters", "upload_receipts"] {
                conn.prepare(&format!("SELECT * FROM {table}")).unwrap();
            }
        }
    }

    #[test]
    fn preserves_references_archives_and_distinct_names() {
        let mut conn = legacy(4);
        upgrade(&mut conn, 4).unwrap();
        let project: (String, i64) = conn
            .query_row(
                "SELECT p.name,p.archived_at FROM documents d JOIN projects p ON d.project_id=p.id
             JOIN identities i ON i.project_id=p.id WHERE d.id='d' AND i.id='token'",
                [],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .unwrap();
        assert_eq!(project, ("Case (3)".into(), 10));
        let name: String = conn
            .query_row(
                "SELECT name FROM projects p JOIN project_permissions g ON p.id=g.project_id
             WHERE g.username='owner' AND p.archived_at IS NULL",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(name, "Case");
        assert!(conn.prepare("SELECT * FROM clients").is_err());
        assert!(
            conn.execute("DELETE FROM projects WHERE id='1'", [])
                .is_err()
        );
    }

    #[test]
    fn failed_upgrade_rolls_back() {
        let mut conn = legacy(4);
        conn.execute_batch("PRAGMA foreign_keys=OFF; UPDATE documents SET project_id='missing'; PRAGMA foreign_keys=ON;").unwrap();
        assert!(upgrade(&mut conn, 4).is_err());
        assert_eq!(
            conn.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            4
        );
        assert_eq!(
            conn.query_row("SELECT count(*) FROM clients", [], |r| r.get::<_, i64>(0))
                .unwrap(),
            2
        );
        assert!(
            conn.query_row("PRAGMA foreign_keys", [], |r| r.get::<_, bool>(0))
                .unwrap()
        );
    }
}
