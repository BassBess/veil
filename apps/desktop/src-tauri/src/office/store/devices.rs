use rusqlite::{OptionalExtension, params};
use serde::Serialize;
use zeroize::Zeroizing;

use super::{Result, Store, acquire, audit, db, digest, label, now, reopen, secret};

const ENROLLMENT_SECONDS: i64 = 10 * 60;
const REQUEST_SECONDS: i64 = 24 * 60 * 60;

pub(super) struct Enrollment {
    code: Zeroizing<String>,
    expires_at: i64,
}

#[derive(Serialize)]
pub(crate) struct Device {
    id: String,
    username: Option<String>,
    display_name: String,
    device_name: String,
    state: String,
}

pub(crate) enum DeviceLogin {
    Pending,
    Approved {
        username: String,
        session: Zeroizing<String>,
    },
}

pub(super) fn disabled_password() -> Result<String> {
    // The account has no user-chosen password. Discard a random secret after hashing it.
    use argon2::{Argon2, PasswordHasher, password_hash::SaltString};
    let password = Zeroizing::new(secret()?);
    let salt = SaltString::encode_b64(&super::random::<16>()?)
        .map_err(|_| "Could not encode password salt.")?;
    Argon2::default()
        .hash_password(password.as_bytes(), &salt)
        .map(|hash| hash.to_string())
        .map_err(|_| "Could not protect the Office account.".into())
}

fn valid_token(token: &str) -> bool {
    token.len() == 43
        && token
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
}

impl Store {
    #[cfg(test)]
    pub(crate) fn review_fixture_devices(&mut self, code: &str) -> Result<()> {
        let id = |byte: &str| db(self.conn.query_row("SELECT id FROM office_devices WHERE token_hash=?1",
            [digest(&byte.repeat(43))], |row| row.get::<_,String>(0)));
        let approved = id("a")?;
        let declined = id("b")?;
        self.approve_device(&approved, None)?;
        self.block_device(&declined, false)?;
        self.enrollment.as_mut().unwrap().expires_at = now() - 1;
        assert_eq!(digest(code), digest(&self.enrollment.as_ref().unwrap().code));
        Ok(())
    }

    #[cfg(test)]
    pub(crate) fn revoke_fixture_device(&mut self) -> Result<()> {
        let id: String = db(self.conn.query_row("SELECT id FROM office_devices WHERE state='approved'", [], |row| row.get(0)))?;
        self.block_device(&id, true)
    }

    pub(crate) fn open_device_host(path: &std::path::Path) -> Result<Self> {
        if !super::location(path).join("storage.v1").is_dir() {
            return Err("Start this Office with its existing administrator password once.".into());
        }
        let store = reopen(path, acquire(path)?)?;
        if !store.device_host_enabled()? {
            return Err("Start this Office with its existing administrator password once.".into());
        }
        db(store.conn.execute("DELETE FROM sessions", []))?;
        Ok(store)
    }

    pub(crate) fn device_host_enabled(&self) -> Result<bool> {
        db(self.conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM office_settings WHERE key='device_host' AND value='1')",
            [],
            |row| row.get(0),
        ))
    }

    pub(crate) fn enable_device_host(&self) -> Result<()> {
        let tx = db(self.conn.unchecked_transaction())?;
        db(tx.execute(
            "INSERT OR IGNORE INTO office_settings VALUES ('device_host','1')",
            [],
        ))?;
        audit(&tx, Some(&self.data.admin), "device_host_enabled")?;
        db(tx.commit())
    }

    pub(crate) fn change_enrollment(&mut self, open: bool) -> Result<()> {
        self.enrollment = if open {
            Some(Enrollment {
                code: Zeroizing::new(secret()?),
                expires_at: now() + ENROLLMENT_SECONDS,
            })
        } else {
            None
        };
        audit(
            &self.conn,
            Some(&self.data.admin),
            if open {
                "device_enrollment_opened"
            } else {
                "device_enrollment_closed"
            },
        )
    }

    pub(crate) fn enrollment(&self) -> Option<(&str, i64)> {
        self.enrollment
            .as_ref()
            .filter(|window| window.expires_at > now())
            .map(|window| (window.code.as_str(), window.expires_at))
    }

    pub(crate) fn request_device(
        &mut self,
        code: &str,
        token: &str,
        name: &str,
        device: &str,
        account: Option<&str>,
    ) -> Result<()> {
        if !valid_token(token)
            || (account.is_none()
                && !self.enrollment().is_some_and(|(expected, _)| {
                    valid_token(code)
                        && subtle::ConstantTimeEq::ct_eq(code.as_bytes(), expected.as_bytes())
                            .into()
                }))
        {
            return Err(
                "This join code has expired or is invalid. Ask your host for a new code.".into(),
            );
        }
        let hash = digest(token);
        let name = label(name)?;
        let device = label(device)?;
        let time = now();
        let tx = db(self.conn.transaction())?;
        db(tx.execute(
            "DELETE FROM office_devices WHERE state <> 'approved' AND expires_at <= ?1",
            [time],
        ))?;
        let (pending, total): (i64, i64) = db(tx.query_row(
            "SELECT count(*) FILTER (WHERE state='pending'), count(*) FROM office_devices",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        ))?;
        if pending >= 32 || total >= 128 {
            return Err(
                "The Office device list is full. Ask your host to review existing requests.".into(),
            );
        }
        db(tx.execute(
            "INSERT INTO office_devices VALUES (?1,?2,?3,?4,?5,'pending',?6)",
            params![
                uuid::Uuid::new_v4().simple().to_string(),
                hash,
                account,
                name,
                device,
                time + REQUEST_SECONDS
            ],
        ))?;
        audit(&tx, account, "device_requested")?;
        db(tx.commit())
    }

    pub(crate) fn devices(&self) -> Result<Vec<Device>> {
        let mut statement = db(self.conn.prepare(
            "SELECT id,username,display_name,device_name,state FROM office_devices
             WHERE state='approved' OR (state='pending' AND expires_at>?1)
             ORDER BY state DESC, display_name, id",
        ))?;
        let rows = db(statement.query_map([now()], |row| {
            Ok(Device {
                id: row.get(0)?,
                username: row.get(1)?,
                display_name: row.get(2)?,
                device_name: row.get(3)?,
                state: row.get(4)?,
            })
        }))?;
        db(rows.collect())
    }

    pub(crate) fn approve_device(
        &mut self,
        id: &str,
        recovery_account: Option<&str>,
    ) -> Result<()> {
        let tx = db(self.conn.transaction())?;
        let (name, existing): (String, Option<String>) = db(tx.query_row(
            "SELECT display_name,username FROM office_devices WHERE id=?1 AND state='pending' AND expires_at>?2",
            params![id, now()], |row| Ok((row.get(0)?, row.get(1)?)),
        ).optional())?.ok_or("This device request is no longer pending.")?;
        let username = if let Some(username) = existing.as_deref().or(recovery_account) {
            if username == self.data.admin
                || !db(tx.query_row(
                    "SELECT EXISTS(SELECT 1 FROM users WHERE username=?1 AND state='active')",
                    [username],
                    |row| row.get::<_, bool>(0),
                ))?
            {
                return Err("This employee account cannot be enrolled.".into());
            }
            username.to_owned()
        } else {
            let username = format!("employee-{}", uuid::Uuid::new_v4().simple());
            db(tx.execute("INSERT INTO users(username,display_name,password_hash,role) VALUES (?1,?2,?3,'member')",
                params![username, name, disabled_password()?]))?;
            username
        };
        db(tx.execute(
            "UPDATE office_devices SET username=?1,state='approved' WHERE id=?2",
            params![username, id],
        ))?;
        audit(
            &tx,
            Some(&self.data.admin),
            if recovery_account.is_some() && existing.is_none() {
                "replacement_device_approved"
            } else {
                "device_approved"
            },
        )?;
        db(tx.commit())
    }

    pub(crate) fn block_device(&mut self, id: &str, revoke: bool) -> Result<()> {
        let (from, to, event) = if revoke {
            ("approved", "revoked", "device_revoked")
        } else {
            ("pending", "declined", "device_declined")
        };
        let tx = db(self.conn.transaction())?;
        if db(tx.execute(
            "UPDATE office_devices SET state=?1,expires_at=?2 WHERE id=?3 AND state=?4",
            params![to, now() + REQUEST_SECONDS, id, from],
        ))? != 1
        {
            return Err("This device has already been updated.".into());
        }
        db(tx.execute("DELETE FROM sessions WHERE token_hash IN (SELECT token_hash FROM office_device_sessions WHERE device_id=?1)", [id]))?;
        audit(&tx, Some(&self.data.admin), event)?;
        db(tx.commit())
    }

    pub(crate) fn device_login(&mut self, token: &str) -> Result<DeviceLogin> {
        let rejected = "This device is no longer approved. Ask your host for a new join code.";
        if !valid_token(token) {
            return Err(rejected.into());
        }
        let record: Option<(String, String, Option<String>, i64)> = db(self
            .conn
            .query_row(
                "SELECT d.id,d.state,u.username,d.expires_at FROM office_devices d
             LEFT JOIN users u ON d.username=u.username AND u.state='active'
             WHERE d.token_hash=?1",
                [digest(token)],
                |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
            )
            .optional())?;
        match record {
            Some((_, state, _, expiry)) if state == "pending" && expiry > now() => {
                Ok(DeviceLogin::Pending)
            }
            Some((id, state, Some(username), _)) if state == "approved" => {
                let session = Zeroizing::new(self.create_session(&username, Some(&id))?);
                Ok(DeviceLogin::Approved { username, session })
            }
            _ => Err(rejected.into()),
        }
    }
}
