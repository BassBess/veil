use std::collections::BTreeMap;

use rusqlite::params;
use serde::{Deserialize, Serialize};

use super::{Result, Store, audit, db, label, now};

const ACTIVE_SECONDS: i64 = 90;
const PAGE: usize = 30;

#[derive(Deserialize, Serialize)]
pub struct ActiveEmployee {
    username: String,
    display_name: String,
    last_seen: i64,
    hosting: bool,
}

#[derive(Deserialize, Serialize)]
pub struct OfficeOverview {
    name: String,
    database_bytes: u64,
    document_bytes: i64,
    active_employees: Vec<ActiveEmployee>,
}

#[derive(Deserialize, Serialize)]
pub struct OfficeEvent {
    id: i64,
    occurred_at: i64,
    actor: Option<String>,
    event: String,
}

impl Store {
    pub(super) fn note_session(&mut self, key: String, time: i64) {
        self.recent_sessions
            .retain(|_, last_seen| *last_seen >= time - ACTIVE_SECONDS);
        self.recent_sessions.insert(key, time);
    }

    pub(super) fn overview(&self, actor: &str) -> Result<OfficeOverview> {
        self.require_admin(actor)?;
        let time = now();
        let admin = self.employee(&self.data.admin)?;
        let mut active = BTreeMap::from([(
            admin.username.clone(),
            ActiveEmployee {
                username: admin.username,
                display_name: admin.display_name,
                last_seen: time,
                hosting: true,
            },
        )]);
        let mut stmt = db(self.conn.prepare(
            "SELECT s.token_hash,u.username,u.display_name FROM sessions s JOIN users u USING(username)
             WHERE s.expires_at>?1 AND u.state='active' AND u.username<>?2",
        ))?;
        let rows = db(stmt.query_map(params![time, self.data.admin], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        }))?;
        for row in rows {
            let (hash, username, display_name) = db(row)?;
            if let Some(&last_seen) = self
                .recent_sessions
                .get(&hash)
                .filter(|&&seen| seen >= time - ACTIVE_SECONDS)
            {
                let employee = active.entry(username.clone()).or_insert(ActiveEmployee {
                    username,
                    display_name,
                    last_seen,
                    hosting: false,
                });
                employee.last_seen = employee.last_seen.max(last_seen);
            }
        }
        let path = self
            .conn
            .path()
            .ok_or("Office storage path is unavailable.")?;
        let database_bytes = std::fs::metadata(path)
            .map_err(|_| "Could not inspect Office database size.")?
            .len();
        let document_bytes = db(self.conn.query_row(
            "SELECT coalesce(sum(length(payload)),0) FROM document_content",
            [],
            |r| r.get(0),
        ))?;
        Ok(OfficeOverview {
            name: self.data.name.clone(),
            database_bytes,
            document_bytes,
            active_employees: active.into_values().collect(),
        })
    }

    pub(super) fn rename_office(&mut self, actor: &str, expected: &str, name: &str) -> Result<()> {
        self.require_admin(actor)?;
        if self.data.name != expected {
            return Err("The Office name changed. Refresh the settings before editing.".into());
        }
        let name = label(name)?;
        if self.data.name == name {
            return Ok(());
        }
        let tx = db(self.conn.transaction())?;
        db(tx.execute("UPDATE offices SET name=?1 WHERE id=1", [&name]))?;
        audit(&tx, Some(actor), "office_renamed")?;
        db(tx.commit())?;
        self.data.name = name;
        Ok(())
    }

    pub(super) fn activity(
        &self,
        actor: &str,
        before: Option<i64>,
    ) -> Result<(Vec<OfficeEvent>, Option<i64>)> {
        self.require_admin(actor)?;
        let mut stmt = db(self.conn.prepare(
            "SELECT id,occurred_at,actor,event FROM audit_events WHERE id<?1 ORDER BY id DESC LIMIT ?2",
        ))?;
        let mut events = db(db(stmt.query_map(
            params![before.unwrap_or(i64::MAX), (PAGE + 1) as i64],
            |r| {
                Ok(OfficeEvent {
                    id: r.get(0)?,
                    occurred_at: r.get(1)?,
                    actor: r.get(2)?,
                    event: r.get(3)?,
                })
            },
        ))?
        .collect::<rusqlite::Result<Vec<_>>>())?;
        let next = (events.len() > PAGE).then(|| events[PAGE - 1].id);
        events.truncate(PAGE);
        Ok((events, next))
    }
}
