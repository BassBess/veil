use std::{
    collections::{BTreeMap, HashMap},
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::Path,
    time::{SystemTime, UNIX_EPOCH},
};

use aes_gcm::{
    Aes256Gcm, KeyInit, Nonce,
    aead::{Aead, OsRng, Payload, rand_core::RngCore},
};
use argon2::{
    Algorithm, Argon2, Params, Version,
    password_hash::{PasswordHash, PasswordHasher, PasswordVerifier, SaltString},
};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use rusqlite::{Connection, OpenFlags, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use zeroize::Zeroizing;

pub(super) mod backup;
mod content;
mod management;
mod privacy;
#[cfg(all(test, any(windows, target_os = "macos")))]
mod tests;
mod workspace;

pub use management::{OfficeEvent, OfficeOverview};

const MAGIC: &[u8; 8] = b"VEILOFF1";
const LIMIT: u64 = 1024 * 1024;
const MAX_ACCOUNTS: u32 = 100;
const MAX_INVITES: u32 = 100;
const INVITE_LIFETIME: i64 = 24 * 60 * 60;
const APP_ID: i64 = 0x564f4643;
mod devices;
pub(super) use devices::{Device, DeviceLogin};

const VERSION: i64 = 4;
const DENIED: &str = "Office access denied.";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    Admin,
    Member,
    Reviewer,
}

impl Role {
    fn as_str(self) -> &'static str {
        match self {
            Self::Admin => "admin",
            Self::Member => "member",
            Self::Reviewer => "reviewer",
        }
    }
    fn parse(value: &str) -> rusqlite::Result<Self> {
        match value {
            "admin" => Ok(Self::Admin),
            "member" => Ok(Self::Member),
            "reviewer" => Ok(Self::Reviewer),
            _ => Err(rusqlite::Error::InvalidQuery),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Permission {
    ViewOriginal,
    DownloadOriginal,
    ViewProcessed,
    EditDocument,
    RestoreIdentity,
    DeleteDocument,
    ManageProjectMembers,
}

impl Permission {
    const ALL: [Self; 7] = [
        Self::ViewOriginal,
        Self::DownloadOriginal,
        Self::ViewProcessed,
        Self::EditDocument,
        Self::RestoreIdentity,
        Self::DeleteDocument,
        Self::ManageProjectMembers,
    ];
    pub fn as_str(self) -> &'static str {
        match self {
            Self::ViewOriginal => "view_original",
            Self::DownloadOriginal => "download_original",
            Self::ViewProcessed => "view_processed",
            Self::EditDocument => "edit_document",
            Self::RestoreIdentity => "restore_identity",
            Self::DeleteDocument => "delete_document",
            Self::ManageProjectMembers => "manage_project_members",
        }
    }
}

#[derive(Debug, Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum EmployeeAction {
    Suspend,
    Reactivate,
    Remove,
    SetRole { role: Role },
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Employee {
    pub username: String,
    pub display_name: String,
    pub role: Role,
    pub state: String,
    pub host_owner: bool,
}

#[derive(Clone, Deserialize, Serialize)]
struct Account {
    pub display_name: String,
    hash: String,
}

#[derive(Clone, Deserialize, Serialize)]
struct Data {
    name: String,
    admin: String,
    certificate: Vec<u8>,
    private_key: Zeroizing<Vec<u8>>,
    accounts: BTreeMap<String, Account>,
    invites: BTreeMap<String, Invitation>,
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Invitation {
    pub id: String,
    pub expires_at: i64,
}

pub(super) struct HostIdentity {
    pub name: String,
    pub admin: String,
    pub certificate: Vec<u8>,
    pub private_key: Zeroizing<Vec<u8>>,
}

pub(super) struct Store {
    conn: rusqlite::Connection,
    _lock: File,
    recent_sessions: HashMap<String, i64>,
    enrollment: Option<devices::Enrollment>,
    publication_previews: HashMap<uuid::Uuid, privacy::PublicationPreview>,

    pub data: HostIdentity,
}

pub(super) fn now() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs() as i64
}

pub(super) fn random<const N: usize>() -> Result<[u8; N], String> {
    let mut bytes = [0; N];
    OsRng
        .try_fill_bytes(&mut bytes)
        .map_err(|_| "Secure random generator is unavailable.")?;
    Ok(bytes)
}

pub(super) fn secret() -> Result<String, String> {
    Ok(URL_SAFE_NO_PAD.encode(random::<32>()?))
}

pub(super) fn digest(value: &str) -> String {
    URL_SAFE_NO_PAD.encode(Sha256::digest(value.as_bytes()))
}

pub(super) fn username(value: &str) -> Result<String, String> {
    let value = value.trim().to_ascii_lowercase();
    if !(3..=48).contains(&value.len())
        || !value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'.'))
    {
        return Err(
            "Use 3–48 letters, digits, dots, underscores or hyphens for the username.".into(),
        );
    }
    Ok(value)
}

fn label(value: &str) -> Result<String, String> {
    let value = value.trim();
    if value.is_empty() || value.len() > 120 || value.chars().any(char::is_control) {
        return Err("Enter a name of up to 120 UTF-8 bytes without control characters.".into());
    }
    Ok(value.into())
}

fn backup_passphrase_check(password: &str) -> Result<(), String> {
    if password.chars().count() < 12 || password.len() > 256 || password.trim().is_empty() {
        return Err("Use a password of at least 12 characters and at most 256 UTF-8 bytes.".into());
    }
    Ok(())
}

fn password_hash(password: &str) -> Result<String, String> {
    if password.len() != 12
        || !password.bytes().all(|byte| byte.is_ascii_alphanumeric())
        || !password.bytes().any(|byte| byte.is_ascii_alphabetic())
        || !password.bytes().any(|byte| byte.is_ascii_digit())
    {
        return Err("Use exactly 12 characters with at least one letter and one digit. Use only A–Z, a–z, and 0–9.".into());
    }
    let salt =
        SaltString::encode_b64(&random::<16>()?).map_err(|_| "Could not encode password salt.")?;
    Argon2::default()
        .hash_password(password.as_bytes(), &salt)
        .map(|hash| hash.to_string())
        .map_err(|_| "Could not hash the password.".into())
}

fn key(password: &str, salt: &[u8; 16]) -> Result<Zeroizing<[u8; 32]>, String> {
    if password.len() > 256 {
        return Err("Office password is too long.".into());
    }
    let mut key = Zeroizing::new([0; 32]);
    Argon2::new(
        Algorithm::Argon2id,
        Version::V0x13,
        Params::new(19 * 1024, 2, 1, Some(32)).expect("fixed Office v1 key parameters"),
    )
    .hash_password_into(password.as_bytes(), salt, key.as_mut())
    .map_err(|_| "Could not derive the Office encryption key.")?;
    Ok(key)
}

fn acquire(path: &Path) -> Result<File, String> {
    let dir = path.parent().ok_or("Invalid Office storage path.")?;
    fs::create_dir_all(dir).map_err(|_| "Could not create the Office storage directory.")?;
    let lock = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(dir.join("host.lock"))
        .map_err(|_| "Could not access the Office lock.")?;
    lock.try_lock()
        .map_err(|_| "Another Veil instance holds this Office storage lock.")?;
    Ok(lock)
}

type Result<T, E = String> = std::result::Result<T, E>;

fn db<T>(result: rusqlite::Result<T>) -> Result<T> {
    result.map_err(|_| "The encrypted Office database operation failed.".into())
}

fn location(path: &Path) -> &Path {
    path.parent().expect("Office bootstrap path has a parent")
}

fn open_legacy(path: &Path, password: &str) -> Result<Data> {
    let mut blob = Vec::new();
    File::open(path)
        .map_err(|_| "Could not open the Office bootstrap.")?
        .take(LIMIT + 1)
        .read_to_end(&mut blob)
        .map_err(|_| "Could not read the Office bootstrap.")?;
    if blob.len() < 52 || blob.len() as u64 > LIMIT || &blob[..8] != MAGIC {
        return Err("Unsupported or damaged Office bootstrap.".into());
    }
    let salt = blob[8..24].try_into().unwrap();
    let key = key(password, salt)?;
    let cipher = Aes256Gcm::new_from_slice(key.as_ref()).expect("fixed key length");
    let plain = Zeroizing::new(
        cipher
            .decrypt(
                Nonce::from_slice(&blob[24..36]),
                Payload {
                    msg: &blob[36..],
                    aad: &blob[..24],
                },
            )
            .map_err(|_| "The Office password is incorrect or its data is damaged.")?,
    );
    let data: Data =
        serde_json::from_slice(&plain).map_err(|_| "Invalid Office bootstrap data.")?;
    if !data.accounts.contains_key(&data.admin) || data.accounts.len() > MAX_ACCOUNTS as usize {
        return Err("The Office bootstrap has invalid accounts.".into());
    }
    Ok(data)
}

fn connection(dir: &Path, create: bool, key: &[u8; 32]) -> Result<Connection> {
    let path = dir.join("office.db");
    let options = OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let mut conn = db(Connection::open_with_flags(
        path,
        if create {
            options | OpenFlags::SQLITE_OPEN_CREATE
        } else {
            options
        },
    ))?;
    let version: String = db(conn.pragma_query_value(None, "cipher_version", |row| row.get(0)))?;
    if !version.starts_with("4.") {
        return Err("Office requires SQLCipher 4.".into());
    }
    // SQLCipher's raw-key syntax avoids copies in SQL statement or error strings.
    let mut encoded = Zeroizing::new(Vec::with_capacity(67));
    encoded.extend_from_slice(b"x'");
    for byte in key {
        write!(&mut *encoded, "{byte:02x}").map_err(|_| "Could not prepare Office key.")?;
    }
    encoded.push(b'\'');
    let result = unsafe {
        rusqlite::ffi::sqlite3_key(conn.handle(), encoded.as_ptr().cast(), encoded.len() as i32)
    };
    if result != rusqlite::ffi::SQLITE_OK {
        return Err("Could not unlock Office storage.".into());
    }
    let logging = db(conn.query_row("PRAGMA cipher_log_level=NONE", [], |row| {
        row.get::<_, String>(0)
    }))?;
    if logging != "NONE" {
        return Err("Could not disable Office SQLCipher diagnostics.".into());
    }
    db(conn.execute_batch("PRAGMA cipher_compatibility=4; PRAGMA cipher_memory_security=ON;"))?;
    conn.query_row("SELECT count(*) FROM sqlite_schema", [], |row| {
        row.get::<_, i64>(0)
    })
    .map_err(|_| "The encrypted Office database could not be authenticated.")?;
    db(conn.execute_batch(
        "PRAGMA foreign_keys=ON;
        PRAGMA synchronous=EXTRA; PRAGMA temp_store=MEMORY; PRAGMA secure_delete=ON;
        PRAGMA trusted_schema=OFF;",
    ))?;
    use rusqlite::types::ValueRef;
    let memory_secure = db(conn.query_row("PRAGMA cipher_memory_security", [], |row| {
        Ok(matches!(
            row.get_ref(0)?,
            ValueRef::Integer(1) | ValueRef::Text(b"1" | b"on" | b"ON")
        ))
    }))?;
    if !memory_secure {
        return Err("Could not enable Office SQLCipher memory security.".into());
    }
    for (name, expected) in [
        ("foreign_keys", 1),
        ("trusted_schema", 0),
        ("temp_store", 2),
        ("synchronous", 3),
    ] {
        let value: i64 = conn
            .pragma_query_value(None, name, |row| row.get(0))
            .map_err(|_| format!("Could not verify Office database setting {name}."))?;
        if value != expected {
            return Err("Required Office database security settings are unavailable.".into());
        }
    }
    let journal: String = db(conn.pragma_query_value(None, "journal_mode", |row| row.get(0)))?;
    if journal != "delete" {
        return Err("Unsupported Office database journal mode.".into());
    }
    if !create {
        let id: i64 = db(conn.pragma_query_value(None, "application_id", |r| r.get(0)))?;
        let version: i64 = db(conn.pragma_query_value(None, "user_version", |r| r.get(0)))?;
        if id != APP_ID || !(1..=VERSION).contains(&version) {
            return Err("Unsupported Office database version.".into());
        }
        if version < VERSION {
            let tx = db(conn.transaction())?;
            if version == 1 {
                db(tx.execute_batch(include_str!("workspace.sql")))?;
            }
            if version < 3 {
                db(tx.execute_batch(include_str!("privacy.sql")))?;
            }
            db(tx.execute_batch(include_str!("devices.sql")))?;
            db(tx.pragma_update(None, "user_version", VERSION))?;
            db(tx.commit())?;
        }
    }
    Ok(conn)
}

fn provision(path: &Path, data: &Data, device_host: bool) -> Result<()> {
    let dir = location(path);
    let stage = tempfile::Builder::new()
        .prefix(".office-stage-")
        .tempdir_in(dir)
        .map_err(|_| "Could not stage Office storage.")?;
    let key = Zeroizing::new(random::<32>()?);
    let wrapped = crate::account_key::protect(key.as_ref())
        .map_err(|_| "Could not protect the Office key with this OS account.")?;
    let mut out = File::create(stage.path().join("protected-key"))
        .map_err(|_| "Could not store the protected Office key.")?;
    out.write_all(&wrapped)
        .and_then(|_| out.sync_all())
        .map_err(|_| "Could not save the protected Office key.")?;
    drop(out);
    let mut conn = connection(stage.path(), true, &key)?;
    let tx = db(conn.transaction())?;
    db(tx.execute_batch(include_str!("schema.sql")))?;
    db(tx.execute_batch(include_str!("workspace.sql")))?;
    db(tx.execute_batch(include_str!("privacy.sql")))?;
    db(tx.execute_batch(include_str!("devices.sql")))?;
    if device_host {
        db(tx.execute(
            "INSERT INTO office_settings VALUES ('device_host', '1')",
            [],
        ))?;
    }
    db(tx.pragma_update(None, "application_id", APP_ID))?;
    db(tx.pragma_update(None, "user_version", VERSION))?;
    for (username, account) in &data.accounts {
        let role = if *username == data.admin {
            Role::Admin
        } else {
            Role::Member
        };
        db(tx.execute(
            "INSERT INTO users(username, display_name, password_hash, role) VALUES (?1,?2,?3,?4)",
            params![username, account.display_name, account.hash, role.as_str()],
        ))?;
    }
    db(tx.execute(
        "INSERT INTO offices(id,name,host_user,certificate,private_key) VALUES (1,?1,?2,?3,?4)",
        params![
            data.name,
            data.admin,
            data.certificate,
            data.private_key.as_slice()
        ],
    ))?;
    for (digest, invitation) in &data.invites {
        if invitation.expires_at > now() {
            db(tx.execute(
                "INSERT INTO invitations VALUES (?1,?2,'member',?3)",
                params![invitation.id, digest, invitation.expires_at],
            ))?;
        }
    }
    db(tx.commit())?;
    db(conn.close().map_err(|(_, failure)| failure))?;
    #[cfg(unix)]
    File::open(stage.path())
        .and_then(|file| file.sync_all())
        .map_err(|_| "Could not sync Office storage.")?;
    fs::rename(stage.path(), dir.join("storage.v1"))
        .map_err(|_| "Could not publish Office storage.")?;
    #[cfg(unix)]
    File::open(dir)
        .and_then(|file| file.sync_all())
        .map_err(|_| "Could not sync Office storage.")?;
    Ok(())
}

fn reopen(path: &Path, lock: File) -> Result<Store> {
    let dir = location(path).join("storage.v1");
    let mut wrapped = Vec::new();
    File::open(dir.join("protected-key"))
        .map_err(|_| "Office key is missing.")?
        .take(64 * 1024 + 1)
        .read_to_end(&mut wrapped)
        .map_err(|_| "Office key is unreadable.")?;
    if wrapped.is_empty() || wrapped.len() > 64 * 1024 {
        return Err("Invalid protected Office key.".into());
    }
    let key = Zeroizing::new(
        crate::account_key::unprotect(&wrapped)
            .map_err(|_| "Use the OS account that created the Office database.")?,
    );
    let key: &[u8; 32] = key
        .as_slice()
        .try_into()
        .map_err(|_| "Invalid Office key.")?;
    let conn = connection(&dir, false, key)?;
    let data = db(conn.query_row(
        "SELECT name,host_user,certificate,private_key FROM offices WHERE id=1",
        [],
        |r| {
            Ok(HostIdentity {
                name: r.get(0)?,
                admin: r.get(1)?,
                certificate: r.get(2)?,
                private_key: Zeroizing::new(r.get(3)?),
            })
        },
    ))?;
    Ok(Store {
        conn,
        _lock: lock,
        recent_sessions: HashMap::new(),
        enrollment: None,
        publication_previews: HashMap::new(),
        data,
    })
}

fn audit(conn: &Connection, actor: Option<&str>, event: &'static str) -> Result<()> {
    db(conn.execute(
        "INSERT INTO audit_events(occurred_at,actor,event) VALUES (?1,?2,?3)",
        params![now(), actor, event],
    ))?;
    Ok(())
}

impl Store {
    pub fn exists(path: &Path) -> Result<bool> {
        let check = |path: &Path| {
            path.try_exists()
                .map_err(|_| "Could not check Office storage.".to_string())
        };
        Ok(check(&location(path).join("storage.v1"))? || check(path)?)
    }

    pub fn create(
        path: &Path,
        name: &str,
        display_name: &str,
        admin: &str,
        password: &str,
        certificate: Vec<u8>,
        private_key: Zeroizing<Vec<u8>>,
    ) -> Result<Self> {
        Self::create_with_hash(
            path,
            name,
            display_name,
            admin,
            password_hash(password)?,
            certificate,
            private_key,
            false,
        )
    }

    pub fn create_device_host(
        path: &Path,
        name: &str,
        display_name: &str,
        certificate: Vec<u8>,
        private_key: Zeroizing<Vec<u8>>,
    ) -> Result<Self> {
        Self::create_with_hash(
            path,
            name,
            display_name,
            "host",
            devices::disabled_password()?,
            certificate,
            private_key,
            true,
        )
    }

    fn create_with_hash(
        path: &Path,
        name: &str,
        display_name: &str,
        admin: &str,
        hash: String,
        certificate: Vec<u8>,
        private_key: Zeroizing<Vec<u8>>,
        device_host: bool,
    ) -> Result<Self> {
        let lock = acquire(path)?;
        if Self::exists(path)? {
            return Err("An Office already exists on this device.".into());
        }
        let admin = username(admin)?;
        let account = Account {
            display_name: label(display_name)?,
            hash,
        };
        let seed = Data {
            name: label(name)?,
            admin: admin.clone(),
            certificate,
            private_key,
            accounts: [(admin, account)].into(),
            invites: BTreeMap::new(),
        };
        provision(path, &seed, device_host)?;
        reopen(path, lock)
    }

    pub fn open(path: &Path, password: &str) -> Result<Self> {
        let lock = acquire(path)?;
        if !location(path)
            .join("storage.v1")
            .try_exists()
            .map_err(|_| "Could not check Office storage.")?
        {
            let data = open_legacy(path, password)?;
            provision(path, &data, false)?;
        }
        let store = reopen(path, lock)?;
        store.verify(&store.data.admin, password)?;
        // A successfully migrated bootstrap must not leave an older copy of the TLS private key.
        match fs::remove_file(path) {
            Ok(()) => {}
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => {}
            Err(_) => return Err("Office migrated but could not remove the old bootstrap. Close other programs using it and try again.".into()),
        }
        db(store.conn.execute("DELETE FROM sessions", []))?;
        Ok(store)
    }

    pub fn invitations(&self) -> Result<Vec<Invitation>> {
        let mut stmt = db(self.conn.prepare(
            "SELECT id,expires_at FROM invitations WHERE expires_at>?1 ORDER BY expires_at,id",
        ))?;
        let rows = db(stmt.query_map([now()], |r| {
            Ok(Invitation {
                id: r.get(0)?,
                expires_at: r.get(1)?,
            })
        }))?;
        db(rows.collect())
    }

    pub fn invite(&mut self, actor: &str, role: Role) -> Result<(Invitation, String)> {
        self.require_admin(actor)?;
        if role == Role::Admin {
            return Err("Invite an employee before assigning administrator access.".into());
        }
        let time = now();
        let tx = db(self.conn.transaction())?;
        db(tx.execute("DELETE FROM invitations WHERE expires_at<=?1", [time]))?;
        let count: u32 = db(tx.query_row("SELECT count(*) FROM invitations", [], |r| r.get(0)))?;
        if count >= MAX_INVITES {
            return Err("Revoke an outstanding invitation before issuing another.".into());
        }
        let token = secret()?;
        let invite = Invitation {
            id: uuid::Uuid::new_v4().to_string(),
            expires_at: time + INVITE_LIFETIME,
        };
        db(tx.execute(
            "INSERT INTO invitations VALUES (?1,?2,?3,?4)",
            params![invite.id, digest(&token), role.as_str(), invite.expires_at],
        ))?;
        audit(&tx, Some(actor), "invitation_created")?;
        db(tx.commit())?;
        Ok((invite, token))
    }

    pub fn revoke(&mut self, actor: &str, id: &str) -> Result<()> {
        self.require_admin(actor)?;
        let tx = db(self.conn.transaction())?;
        db(tx.execute("DELETE FROM invitations WHERE id=?1", [id]))?;
        audit(&tx, Some(actor), "invitation_revoked")?;
        db(tx.commit())
    }

    #[cfg(all(test, any(windows, target_os = "macos")))]
    pub(super) fn expire_invitations(&mut self) {
        self.conn
            .execute("UPDATE invitations SET expires_at=0", [])
            .unwrap();
    }

    pub fn register(
        &mut self,
        token: &str,
        user: &str,
        display_name: &str,
        password: &str,
    ) -> Result<String> {
        let user = username(user)?;
        let hash = digest(token);
        let tx = db(self.conn.transaction())?;
        let role: String = db(tx
            .query_row(
                "SELECT role FROM invitations WHERE token_hash=?1 AND expires_at>?2",
                params![hash, now()],
                |r| r.get(0),
            )
            .optional())?
        .ok_or("This invitation is invalid, expired or already used.")?;
        let found: bool = db(tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM users WHERE username=?1)",
            [&user],
            |r| r.get(0),
        ))?;
        if found {
            return Err("This Office username is already in use.".into());
        }
        let count: u32 = db(tx.query_row(
            "SELECT count(*) FROM users WHERE state<>'removed'",
            [],
            |r| r.get(0),
        ))?;
        if count >= MAX_ACCOUNTS {
            return Err("The Office account limit was reached.".into());
        }
        db(tx.execute(
            "INSERT INTO users(username,display_name,password_hash,role) VALUES (?1,?2,?3,?4)",
            params![user, label(display_name)?, password_hash(password)?, role],
        ))?;
        db(tx.execute("DELETE FROM invitations WHERE token_hash=?1", [hash]))?;
        audit(&tx, Some(&user), "employee_registered")?;
        db(tx.commit())?;
        Ok(user)
    }

    pub fn verify(&self, user: &str, password: &str) -> Result<String> {
        let user = username(user).unwrap_or_default();
        let hash: Option<String> = db(self
            .conn
            .query_row(
                "SELECT password_hash FROM users WHERE username=?1 AND state='active'",
                [&user],
                |r| r.get(0),
            )
            .optional())?;
        let candidate = match &hash {
            Some(hash) => hash.clone(),
            None => db(self.conn.query_row(
                "SELECT password_hash FROM users WHERE username=?1",
                [&self.data.admin],
                |r| r.get(0),
            ))?,
        };
        let valid = password.len() <= 256
            && PasswordHash::new(&candidate).is_ok_and(|hash| {
                Argon2::default()
                    .verify_password(password.as_bytes(), &hash)
                    .is_ok()
            });
        if valid && hash.is_some() {
            return Ok(user);
        }
        audit(&self.conn, None, "authentication_failed")?;
        Err("Invalid Office username or password.".into())
    }

    pub fn employee(&self, user: &str) -> Result<Employee> {
        db(self.conn.query_row(
            "SELECT username,display_name,role,state FROM users WHERE username=?1",
            [user],
            employee_row,
        ))
    }

    pub fn employees(&self, actor: &str) -> Result<Vec<Employee>> {
        self.require_admin(actor)?;
        let mut stmt = db(self.conn.prepare("SELECT username,display_name,role,state FROM users WHERE state<>'removed' ORDER BY username"))?;
        let rows = db(stmt.query_map([], employee_row))?;
        let mut employees: Vec<Employee> = db(rows.collect())?;
        for employee in &mut employees {
            employee.host_owner = employee.username == self.data.admin;
        }
        Ok(employees)
    }

    pub(super) fn require_admin(&self, actor: &str) -> Result<()> {
        let employee = self.employee(actor)?;
        if employee.role == Role::Admin && employee.state == "active" {
            Ok(())
        } else {
            Err(DENIED.into())
        }
    }

    pub fn manage(&mut self, actor: &str, target: &str, action: EmployeeAction) -> Result<()> {
        self.require_admin(actor)?;
        let target = username(target)?;
        if target == self.data.admin {
            return Err(
                "The host administrator account must remain active and retain its role.".into(),
            );
        }
        if target == actor {
            return Err("Ask another Office administrator to change your account.".into());
        }
        let employee = self.employee(&target)?;
        if employee.state == "removed" {
            return Err("That employee was removed.".into());
        }
        let tx = db(self.conn.transaction())?;
        let event = match action {
            EmployeeAction::Suspend => {
                db(tx.execute(
                    "UPDATE users SET state='suspended' WHERE username=?1",
                    [&target],
                ))?;
                "employee_suspended"
            }
            EmployeeAction::Reactivate => {
                db(tx.execute(
                    "UPDATE users SET state='active' WHERE username=?1",
                    [&target],
                ))?;
                "employee_reactivated"
            }
            EmployeeAction::Remove => {
                db(tx.execute(
                    "UPDATE users SET state='removed',password_hash=NULL WHERE username=?1",
                    [&target],
                ))?;
                db(tx.execute(
                    "DELETE FROM project_memberships WHERE username=?1",
                    [&target],
                ))?;
                "employee_removed"
            }
            EmployeeAction::SetRole { role } => {
                db(tx.execute(
                    "UPDATE users SET role=?1 WHERE username=?2",
                    params![role.as_str(), target],
                ))?;
                db(tx.execute(
                    "DELETE FROM project_permissions WHERE username=?1",
                    [&target],
                ))?;
                "role_changed"
            }
        };
        db(tx.execute("DELETE FROM sessions WHERE username=?1", [&target]))?;
        audit(&tx, Some(actor), event)?;
        db(tx.commit())
    }

    pub fn start_session(&mut self, user: &str) -> Result<String> {
        self.create_session(user, None)
    }

    fn create_session(&mut self, user: &str, device: Option<&str>) -> Result<String> {
        let tx = db(self.conn.transaction())?;
        let time = now();
        db(tx.execute("DELETE FROM sessions WHERE expires_at<=?1", [time]))?;
        let count: u32 = db(tx.query_row("SELECT count(*) FROM sessions", [], |r| r.get(0)))?;
        if count >= 256 {
            return Err("The Office has reached its active session limit.".into());
        }
        let token = secret()?;
        let hash = digest(&token);
        db(tx.execute(
            "INSERT INTO sessions VALUES (?1,?2,?3)",
            params![hash, user, time + 8 * 60 * 60],
        ))?;
        if let Some(device) = device {
            db(tx.execute(
                "INSERT INTO office_device_sessions VALUES (?1,?2)",
                params![hash, device],
            ))?;
        }
        audit(&tx, Some(user), "login")?;
        db(tx.commit())?;
        self.note_session(hash, time);
        Ok(token)
    }

    pub fn session(&mut self, token: &str) -> Result<Option<String>> {
        let time = now();
        let hash = digest(token);
        let user = db(self
            .conn
            .query_row(
                "SELECT u.username FROM sessions s JOIN users u USING(username)
            WHERE s.token_hash=?1 AND s.expires_at>?2 AND u.state='active'",
                params![hash, time],
                |r| r.get(0),
            )
            .optional())?;
        if user.is_some() {
            self.note_session(hash, time);
        }
        Ok(user)
    }

    pub fn logout(&mut self, token: &str) -> Result<()> {
        if let Some(user) = self.session(token)? {
            let tx = db(self.conn.transaction())?;
            db(tx.execute("DELETE FROM sessions WHERE token_hash=?1", [digest(token)]))?;
            audit(&tx, Some(&user), "logout")?;
            db(tx.commit())?;
        }
        Ok(())
    }

    pub fn change_password(&mut self, user: &str, old: &str, new: &str) -> Result<()> {
        self.verify(user, old)?;
        self.set_password(user, new, false)
    }

    fn set_password(&mut self, user: &str, new: &str, recovery: bool) -> Result<()> {
        let hash = password_hash(new)?;
        let tx = db(self.conn.transaction())?;
        db(tx.execute(
            "UPDATE users SET password_hash=?1 WHERE username=?2 AND state='active'",
            params![hash, user],
        ))?;
        db(tx.execute("DELETE FROM sessions WHERE username=?1", [user]))?;
        if recovery {
            db(tx.execute("UPDATE offices SET recovery_hash=NULL WHERE id=1", []))?;
        }
        audit(
            &tx,
            Some(user),
            if recovery {
                "administrator_recovered"
            } else {
                "password_changed"
            },
        )?;
        db(tx.commit())
    }

    pub fn issue_recovery(&mut self) -> Result<String> {
        let token = secret()?;
        let tx = db(self.conn.transaction())?;
        db(tx.execute(
            "UPDATE offices SET recovery_hash=?1 WHERE id=1",
            [digest(&token)],
        ))?;
        audit(&tx, Some(&self.data.admin), "recovery_code_created")?;
        db(tx.commit())?;
        Ok(token)
    }

    pub fn recover(path: &Path, code: &str, password: &str) -> Result<()> {
        let lock = acquire(path)?;
        let mut store = reopen(path, lock)?;
        let valid: bool = db(store.conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM offices WHERE id=1 AND recovery_hash=?1)",
            [digest(code.trim())],
            |r| r.get(0),
        ))?;
        if !valid {
            return Err("Invalid or already used Office recovery code.".into());
        }
        let user = store.data.admin.clone();
        store.set_password(&user, password, true)
    }

    pub fn authorize(&self, user: &str, project: &str, permission: Permission) -> Result<()> {
        let employee = self.employee(user)?;
        if employee.state != "active"
            || (employee.role == Role::Reviewer && !matches!(permission, Permission::ViewProcessed))
        {
            return Err(DENIED.into());
        }
        let allowed: bool = db(self.conn.query_row(
            "SELECT EXISTS(SELECT 1 FROM project_permissions g JOIN projects p ON p.id=g.project_id
             JOIN clients c ON c.id=p.client_id WHERE g.username=?1 AND g.project_id=?2 AND g.permission=?3
              AND p.archived_at IS NULL AND c.archived_at IS NULL)",
            params![user, project, permission.as_str()], |r| r.get(0)))?;
        if allowed { Ok(()) } else { Err(DENIED.into()) }
    }

    pub fn grant(
        &mut self,
        actor: &str,
        project: &str,
        user: &str,
        permission: Permission,
        enabled: bool,
    ) -> Result<()> {
        self.require_admin(actor)?;
        let target = self.employee(user)?;
        if target.state != "active"
            || (enabled
                && target.role == Role::Reviewer
                && !matches!(permission, Permission::ViewProcessed))
        {
            return Err(DENIED.into());
        }
        let tx = db(self.conn.transaction())?;
        if enabled {
            db(tx.execute(
                "INSERT INTO project_permissions VALUES (?1,?2,?3) ON CONFLICT DO NOTHING",
                params![project, user, permission.as_str()],
            ))?;
        } else {
            db(tx.execute("DELETE FROM project_permissions WHERE project_id=?1 AND username=?2 AND permission=?3",
                params![project,user,permission.as_str()]))?;
        }
        audit(&tx, Some(actor), "permission_changed")?;
        db(tx.commit())
    }
}

fn employee_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<Employee> {
    Ok(Employee {
        username: r.get(0)?,
        display_name: r.get(1)?,
        role: Role::parse(&r.get::<_, String>(2)?)?,
        state: r.get(3)?,
        host_owner: false,
    })
}

#[cfg(test)]
mod reconnect_loopback {
    use super::*;
    use crate::office::{Action, Client, Office, network::{self, Host, Pairing, Request}};

    #[test]
    fn reconnect_preserves_live_session_and_restart_requires_authentication() {
        let password = "MemberDemo47";
        let password_hash = super::password_hash(password).unwrap();
        let (certificate, private_key) = network::certificate().unwrap();
        let directory = tempfile::tempdir().unwrap();
        let db_path = directory.path().join("office.sqlite");
        {
            let conn = Connection::open(&db_path).unwrap();
            conn.execute_batch(include_str!("schema.sql")).unwrap();
            conn.execute_batch(include_str!("devices.sql")).unwrap();
            conn.execute(
                "INSERT INTO users(username,display_name,password_hash,role) VALUES ('writer','Writer',?1,'admin')",
                [&password_hash],
            ).unwrap();
        }
        let start = |certificate: Vec<u8>, private_key: Zeroizing<Vec<u8>>| {
            let conn = Connection::open(&db_path).unwrap();
            // Store::open clears prior sessions on the platforms with account storage.
            conn.execute_batch("PRAGMA foreign_keys=ON; DELETE FROM sessions;").unwrap();
            let store = Store {
                conn, _lock: tempfile::tempfile().unwrap(), recent_sessions: HashMap::new(),
                enrollment: None, publication_previews: HashMap::new(),
                data: HostIdentity {
                    name: "Fictional Office".into(), admin: "writer".into(), certificate, private_key,
                },
            };
            Host::start(network::listener("127.0.0.1:0".parse().unwrap()).unwrap(), store).unwrap()
        };
        let login = || Request::Login { username: "writer".into(), password: Zeroizing::new(password.into()) };
        let host = start(certificate.clone(), private_key.clone());
        let mut client = Client::connect(host.pairing.clone(), login()).unwrap();
        let live_address = client.pairing.address;
        let closed = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        client.pairing.address = closed.local_addr().unwrap();
        drop(closed);
        client.check();
        assert!(client.warning.is_some() && client.active_session().is_some());
        client.pairing.address = live_address;
        client.check();
        assert!(client.warning.is_none() && client.active_session().is_some());

        let token = Zeroizing::new("a".repeat(43));
        let device_login = || Request::LoginDevice { token: token.clone() };
        let enrollment = host.with_store(|store| {
            store.enable_device_host()?;
            store.change_enrollment(true)?;
            Ok(store.enrollment().unwrap().0.to_owned())
        }).unwrap();
        assert!(matches!(host.pairing.send(Request::RequestDevice {
            code: Zeroizing::new(enrollment), token: token.clone(),
            name: "Fictional Member".into(), device: "Fixture".into(),
        }).unwrap(), crate::office::Reply::DevicePending));
        assert!(Client::connect(host.pairing.clone(), device_login()).is_err());
        let device_id = host.with_store(|store| {
            let id: String = db(store.conn.query_row("SELECT id FROM office_devices", [], |row| row.get(0)))?;
            store.approve_device(&id, None)?;
            Ok(id)
        }).unwrap();
        assert!(Client::connect(host.pairing.clone(), device_login()).is_ok());
        let old_code = host.pairing.code().unwrap();
        drop(host);
        let restarted = start(certificate, private_key);
        client.pairing = Pairing::from_code(&old_code, Some(&restarted.pairing.address.to_string())).unwrap();
        client.check();
        assert!(client.active_session().is_none());
        let mut member = Office::Client(client);
        let status = member.perform(&directory.path().join("client/bootstrap.v1"), Action::Login {
            pairing: String::new(),
            address: Some(restarted.pairing.address.to_string()),
            username: "writer".into(),
            password: Zeroizing::new(password.into()),
        }).unwrap();
        assert_eq!(status.mode, "connected");
        let Office::Client(mut client) = member else { panic!("expected a client") };
        client.check();
        assert!(client.warning.is_none() && client.active_session().is_some());

        let mut device = Client::connect(restarted.pairing.clone(), device_login()).unwrap();
        restarted.with_store(|store| store.block_device(&device_id, true)).unwrap();
        device.check();
        assert!(device.active_session().is_none());
        assert!(Client::connect(restarted.pairing.clone(), device_login()).is_err());
        drop(restarted);
        let (different_certificate, different_key) = network::certificate().unwrap();
        let untrusted = start(different_certificate, different_key);
        client.pairing.address = untrusted.pairing.address;
        assert!(Client::connect(client.pairing, login()).err().unwrap().contains("TLS verification"));
    }
}
