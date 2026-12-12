use std::{
    collections::BTreeMap,
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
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
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use zeroize::Zeroizing;

const MAGIC: &[u8; 8] = b"VEILOFF1";
const LIMIT: u64 = 1024 * 1024;
const MAX_ACCOUNTS: usize = 100;
const MAX_INVITES: usize = 100;
const INVITE_LIFETIME: u64 = 24 * 60 * 60;

#[derive(Clone, Deserialize, Serialize)]
pub(super) struct Account {
    pub display_name: String,
    hash: String,
}

#[derive(Clone, Deserialize, Serialize)]
pub(super) struct Data {
    pub name: String,
    pub admin: String,
    pub certificate: Vec<u8>,
    pub private_key: Zeroizing<Vec<u8>>,
    accounts: BTreeMap<String, Account>,
    invites: BTreeMap<String, Invitation>,
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Invitation {
    pub id: String,
    pub expires_at: u64,
}

pub(super) struct Store {
    path: PathBuf,
    _lock: File,
    salt: [u8; 16],
    key: Zeroizing<[u8; 32]>,
    pub data: Data,
}

pub(super) fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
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

fn password_check(password: &str) -> Result<(), String> {
    if password.chars().count() < 12 || password.len() > 256 || password.trim().is_empty() {
        return Err("Use a password of at least 12 characters and at most 256 UTF-8 bytes.".into());
    }
    Ok(())
}

fn password_hash(password: &str) -> Result<String, String> {
    password_check(password)?;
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

impl Store {
    pub fn create(
        path: &Path,
        name: &str,
        display_name: &str,
        admin: &str,
        password: &str,
        certificate: Vec<u8>,
        private_key: Zeroizing<Vec<u8>>,
    ) -> Result<Self, String> {
        let lock = acquire(path)?;
        if path
            .try_exists()
            .map_err(|_| "Could not check Office storage.")?
        {
            return Err(
                "An Office already exists on this device. Start that Office instead.".into(),
            );
        }
        let name = label(name)?;
        let admin = username(admin)?;
        let account = Account {
            display_name: label(display_name)?,
            hash: password_hash(password)?,
        };
        let salt = random()?;
        let store = Self {
            path: path.into(),
            _lock: lock,
            salt,
            key: key(password, &salt)?,
            data: Data {
                name,
                admin: admin.clone(),
                certificate,
                private_key,
                accounts: [(admin, account)].into(),
                invites: BTreeMap::new(),
            },
        };
        store.save(&store.data, false)?;
        Ok(store)
    }

    pub fn open(path: &Path, password: &str) -> Result<Self, String> {
        let lock = acquire(path)?;
        let mut blob = Vec::new();
        File::open(path)
            .map_err(|_| "Could not open the Office bootstrap.")?
            .take(LIMIT + 1)
            .read_to_end(&mut blob)
            .map_err(|_| "Could not read the Office bootstrap.")?;
        if blob.len() < 52 || blob.len() as u64 > LIMIT || &blob[..8] != MAGIC {
            return Err("Unsupported or damaged Office bootstrap.".into());
        }
        let salt: [u8; 16] = blob[8..24].try_into().unwrap();
        let key = key(password, &salt)?;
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
        let data = serde_json::from_slice(&plain).map_err(|_| "Invalid Office bootstrap data.")?;
        Ok(Self {
            path: path.into(),
            _lock: lock,
            salt,
            key,
            data,
        })
    }

    fn save(&self, data: &Data, replace: bool) -> Result<(), String> {
        let plain =
            Zeroizing::new(serde_json::to_vec(data).map_err(|_| "Could not encode Office data.")?);
        let mut header = MAGIC.to_vec();
        header.extend(self.salt);
        let nonce = random::<12>()?;
        let cipher = Aes256Gcm::new_from_slice(self.key.as_ref()).expect("fixed key length");
        let encrypted = cipher
            .encrypt(
                Nonce::from_slice(&nonce),
                Payload {
                    msg: &plain,
                    aad: &header,
                },
            )
            .map_err(|_| "Could not encrypt Office data.")?;
        if (header.len() + nonce.len() + encrypted.len()) as u64 > LIMIT {
            return Err("Office bootstrap storage is full.".into());
        }
        let error = |_| "Could not save the encrypted Office bootstrap.".to_string();
        let mut out =
            tempfile::NamedTempFile::new_in(self.path.parent().unwrap()).map_err(error)?;
        out.write_all(&header)
            .and_then(|_| out.write_all(&nonce))
            .and_then(|_| out.write_all(&encrypted))
            .and_then(|_| out.as_file().sync_all())
            .map_err(error)?;
        if replace {
            out.persist(&self.path)
        } else {
            out.persist_noclobber(&self.path)
        }
        .map_err(|_| "Could not publish the encrypted Office bootstrap.")?;
        Ok(())
    }

    fn commit(&mut self, next: Data) -> Result<(), String> {
        self.save(&next, true)?;
        self.data = next;
        Ok(())
    }

    pub fn invitations(&self) -> Vec<Invitation> {
        self.data
            .invites
            .values()
            .filter(|invite| invite.expires_at > now())
            .cloned()
            .collect()
    }

    pub fn invite(&mut self) -> Result<(Invitation, String), String> {
        let time = now();
        let mut next = self.data.clone();
        next.invites.retain(|_, invite| invite.expires_at > time);
        if next.invites.len() >= MAX_INVITES {
            return Err("Revoke an outstanding invitation before issuing another.".into());
        }
        let token = secret()?;
        let invitation = Invitation {
            id: uuid::Uuid::new_v4().to_string(),
            expires_at: time + INVITE_LIFETIME,
        };
        next.invites.insert(digest(&token), invitation.clone());
        self.commit(next)?;
        Ok((invitation, token))
    }

    pub fn revoke(&mut self, id: &str) -> Result<(), String> {
        let mut next = self.data.clone();
        next.invites.retain(|_, invite| invite.id != id);
        self.commit(next)
    }

    #[cfg(test)]
    pub(super) fn expire_invitations(&mut self) {
        for item in self.data.invites.values_mut() {
            item.expires_at = 0;
        }
    }

    pub fn register(
        &mut self,
        token: &str,
        user: &str,
        display_name: &str,
        password: &str,
    ) -> Result<String, String> {
        let invite = digest(token);
        if !self
            .data
            .invites
            .get(&invite)
            .is_some_and(|item| item.expires_at > now())
        {
            return Err("This invitation is invalid, expired or already used.".into());
        }
        let user = username(user)?;
        if self.data.accounts.contains_key(&user) {
            return Err("This Office username is already in use.".into());
        }
        if self.data.accounts.len() >= MAX_ACCOUNTS {
            return Err("The Office bootstrap account limit was reached.".into());
        }
        let account = Account {
            display_name: label(display_name)?,
            hash: password_hash(password)?,
        };
        let mut next = self.data.clone();
        next.accounts.insert(user.clone(), account);
        next.invites.remove(&invite);
        self.commit(next)?;
        Ok(user)
    }

    pub fn verify(&self, user: &str, password: &str) -> Result<String, String> {
        let user = username(user).unwrap_or_default();
        let account = self.data.accounts.get(&user);
        let candidate = account.unwrap_or(&self.data.accounts[&self.data.admin]);
        let valid = password.len() <= 256
            && PasswordHash::new(&candidate.hash).is_ok_and(|hash| {
                Argon2::default()
                    .verify_password(password.as_bytes(), &hash)
                    .is_ok()
            });
        if valid && account.is_some() {
            return Ok(user);
        }
        Err("Invalid Office username or password.".into())
    }

    pub fn display_name(&self, user: &str) -> &str {
        &self.data.accounts[user].display_name
    }
}
