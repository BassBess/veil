use std::{
    fs::{self, File},
    io::{Read, Seek, Write},
    path::{Path, PathBuf},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

use aes_gcm::{
    Aes256Gcm, KeyInit, Nonce,
    aead::{Aead, Payload},
};
use rusqlite::{Connection, params};
use serde::Serialize;
use sha2::{Digest, Sha256};
use zeroize::Zeroizing;

use super::{
    APP_ID, Result, Store, VERSION, audit, backup_passphrase_check, connection, db, key, now,
    random,
};

const MAGIC: &[u8; 8] = b"VEILOBK1";
const HEADER: usize = 76;
const WRAPPED_KEY: usize = 48;
const MAX_DATABASE: u64 = 4 * 1024 * 1024 * 1024;
const CANCELLED: &str = "Office backup operation cancelled.";

#[derive(Serialize)]
pub struct Verification {
    pub office: String,
    pub database_bytes: u64,
    pub staged_directory: Option<PathBuf>,
}

fn check_cancel(cancel: &AtomicBool) -> Result<()> {
    if cancel.load(Ordering::Relaxed) {
        Err(CANCELLED.into())
    } else {
        Ok(())
    }
}

fn cancellable<T>(
    conn: &mut Connection,
    cancel: &Arc<AtomicBool>,
    operation: impl FnOnce(&Connection) -> Result<T>,
) -> Result<T> {
    let flag = Arc::clone(cancel);
    db(conn.progress_handler(10_000, Some(move || flag.load(Ordering::Relaxed))))?;
    let result = operation(conn);
    let cleared = db(conn.progress_handler(0, None::<fn() -> bool>));
    check_cancel(cancel)?;
    cleared?;
    result
}

fn ensure_space(path: &Path, bytes: u64) -> Result<()> {
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;
        let path: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
        let mut available = 0;
        let ok = unsafe {
            GetDiskFreeSpaceExW(
                path.as_ptr(),
                &mut available,
                std::ptr::null_mut(),
                std::ptr::null_mut(),
            )
        };
        if ok == 0 {
            return Err("Could not check free space at the Office backup location.".into());
        }
        if available < bytes {
            return Err("The Office backup location does not have enough free space.".into());
        }
    }
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        let path = std::ffi::CString::new(path.as_os_str().as_bytes())
            .map_err(|_| "Invalid Office backup path.")?;
        let mut statistics = std::mem::MaybeUninit::<libc::statvfs>::uninit();
        if unsafe { libc::statvfs(path.as_ptr(), statistics.as_mut_ptr()) } != 0 {
            return Err("Could not check free space at the Office backup location.".into());
        }
        let statistics = unsafe { statistics.assume_init() };
        if (statistics.f_bavail as u64).saturating_mul(statistics.f_frsize as u64) < bytes {
            return Err("The Office backup location does not have enough free space.".into());
        }
    }
    #[cfg(not(any(windows, unix)))]
    let _ = (path, bytes);
    Ok(())
}

fn export_snapshot(
    conn: &mut Connection,
    path: &Path,
    snapshot_key: &[u8; 32],
    cancel: &Arc<AtomicBool>,
) -> Result<()> {
    let mut encoded = Zeroizing::new(Vec::with_capacity(67));
    encoded.extend_from_slice(b"x'");
    for byte in snapshot_key {
        write!(&mut *encoded, "{byte:02x}").map_err(|_| "Could not prepare the backup key.")?;
    }
    encoded.push(b'\'');
    let password =
        std::str::from_utf8(&encoded).map_err(|_| "Could not prepare the backup key.")?;
    let file_name = path
        .to_str()
        .ok_or("Choose a folder with a valid Office backup path.")?;
    conn.execute(
        "ATTACH DATABASE ?1 AS office_copy KEY ?2",
        params![file_name, password],
    )
    .map_err(|_| "Could not attach encrypted Office backup storage.")?;
    let result = cancellable(conn, cancel, |conn| {
        conn.query_row("SELECT sqlcipher_export('office_copy')", [], |_| Ok(()))
            .map_err(|_| "Could not export the encrypted Office snapshot.")?;
        db(conn.execute_batch(&format!(
            "PRAGMA office_copy.application_id={APP_ID}; PRAGMA office_copy.user_version={VERSION};"
        )))?;
        Ok(())
    });
    let detach = db(conn.execute_batch("DETACH DATABASE office_copy"));
    result.and(detach)
}

fn verify_connection(conn: &mut Connection, cancel: &Arc<AtomicBool>) -> Result<String> {
    cancellable(conn, cancel, |conn| {
        let integrity: String = db(conn.pragma_query_value(None, "integrity_check", |r| r.get(0)))?;
        let mut foreign = db(conn.prepare("PRAGMA foreign_key_check"))?;
        let mut cipher = db(conn.prepare("PRAGMA cipher_integrity_check"))?;
        if integrity != "ok"
            || db(db(foreign.query([]))?.next())?.is_some()
            || db(db(cipher.query([]))?.next())?.is_some()
        {
            return Err("The encrypted Office backup failed its database integrity checks.".into());
        }
        db(conn.query_row("SELECT name FROM offices WHERE id=1", [], |r| r.get(0)))
    })
}

fn transfer(
    source: &mut impl Read,
    output: &mut impl Write,
    length: u64,
    cancel: &AtomicBool,
) -> Result<[u8; 32]> {
    let mut reader = source.take(length);
    let mut hasher = Sha256::new();
    let mut buffer = vec![0u8; 128 * 1024];
    loop {
        check_cancel(cancel)?;
        let count = reader
            .read(&mut buffer)
            .map_err(|_| "Could not read the encrypted Office snapshot.")?;
        if count == 0 {
            break;
        }
        output
            .write_all(&buffer[..count])
            .map_err(|_| "Could not write the Office backup. Check available storage.")?;
        hasher.update(&buffer[..count]);
    }
    if reader.limit() != 0 {
        return Err("The Office backup was truncated.".into());
    }
    Ok(hasher.finalize().into())
}

impl Store {
    pub(in crate::office) fn create_backup(
        &mut self,
        path: &Path,
        passphrase: &str,
        cancel: &Arc<AtomicBool>,
    ) -> Result<()> {
        backup_passphrase_check(passphrase)?;
        check_cancel(cancel)?;
        let parent = path.parent().ok_or("Choose an Office backup folder.")?;
        let source = self
            .conn
            .path()
            .ok_or("Office storage path is unavailable.")?;
        let estimate = fs::metadata(source)
            .map_err(|_| "Could not check Office storage.")?
            .len();
        if estimate > MAX_DATABASE {
            return Err("Office backups support up to 4 GiB of database data.".into());
        }
        ensure_space(
            parent,
            estimate.saturating_mul(2).saturating_add(1024 * 1024),
        )?;
        let staging =
            tempfile::tempdir_in(parent).map_err(|_| "Could not stage the encrypted backup.")?;
        let snapshot = staging.path().join("office.db");
        drop(
            File::create_new(&snapshot)
                .map_err(|_| "Could not create the encrypted snapshot file.")?,
        );
        let db_key = Zeroizing::new(random::<32>()?);
        export_snapshot(&mut self.conn, &snapshot, &db_key, cancel)?;
        let mut snapshot_conn = connection(staging.path(), false, &db_key)?;
        verify_connection(&mut snapshot_conn, cancel)?;
        db(snapshot_conn.close().map_err(|(_, error)| error))?;

        let mut source =
            File::open(snapshot).map_err(|_| "Could not open the encrypted snapshot.")?;
        let length = source
            .metadata()
            .map_err(|_| "Could not measure the backup.")?
            .len();
        if length == 0 || length > MAX_DATABASE {
            return Err("Office backups support up to 4 GiB of database data.".into());
        }
        let mut output = tempfile::NamedTempFile::new_in(parent)
            .map_err(|_| "Could not open the backup destination.")?;
        output
            .write_all(&[0; HEADER + WRAPPED_KEY])
            .map_err(|_| "Could not prepare the backup file.")?;
        let digest = transfer(&mut source, &mut output, length, cancel)?;
        let salt = random::<16>()?;
        let nonce = random::<12>()?;
        let mut header = [0u8; HEADER];
        header[..8].copy_from_slice(MAGIC);
        header[8..24].copy_from_slice(&salt);
        header[24..36].copy_from_slice(&nonce);
        header[36..44].copy_from_slice(&length.to_le_bytes());
        header[44..].copy_from_slice(&digest);
        let wrapping_key = key(passphrase, &salt)?;
        let wrapped = Aes256Gcm::new_from_slice(wrapping_key.as_ref())
            .map_err(|_| "Invalid backup key.")?
            .encrypt(
                Nonce::from_slice(&nonce),
                Payload {
                    msg: db_key.as_ref(),
                    aad: &header,
                },
            )
            .map_err(|_| "Could not encrypt the Office backup key.")?;
        check_cancel(cancel)?;
        output
            .rewind()
            .and_then(|_| output.write_all(&header))
            .and_then(|_| output.write_all(&wrapped))
            .and_then(|_| output.as_file().sync_all())
            .map_err(|_| "Could not sync the Office backup file.")?;
        let tx = db(self.conn.transaction())?;
        db(tx.execute(
            "INSERT INTO backup_metadata VALUES (?1,?2,?3,?4)",
            params![
                uuid::Uuid::new_v4().to_string(),
                now(),
                self.data.admin,
                &digest[..]
            ],
        ))?;
        audit(&tx, Some(&self.data.admin), "office_backup_created")?;
        output.persist_noclobber(path).map_err(
            |_| "Could not save the Office backup. Choose a new file name in a writable folder.",
        )?;
        tx.commit().map_err(|_| {
            "The backup was saved, but Veil could not record it in Office activity.".into()
        })
    }
}

fn clear_recovered_access(conn: &Connection) -> Result<()> {
    db(conn.execute_batch(
        "DELETE FROM sessions; DELETE FROM invitations; UPDATE offices SET recovery_hash=NULL;",
    ))?;
    // Restoring a snapshot must not silently resurrect device enrollment.
    let has_devices: bool = db(conn.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name='office_devices')",
        [], |row| row.get(0),
    ))?;
    if has_devices {
        db(conn.execute_batch("DELETE FROM office_device_sessions; DELETE FROM office_devices;"))?;
    }
    Ok(())
}

pub(in crate::office) fn restore_backup(
    file: &Path,
    destination: Option<&Path>,
    passphrase: &str,
    cancel: &Arc<AtomicBool>,
) -> Result<Verification> {
    check_cancel(cancel)?;
    let (mut source, metadata) =
        crate::documents::open_regular_file(file).map_err(|error| error.message().to_owned())?;
    let mut header = [0u8; HEADER];
    let mut wrapped_key = [0u8; WRAPPED_KEY];
    source
        .read_exact(&mut header)
        .and_then(|_| source.read_exact(&mut wrapped_key))
        .map_err(|_| "The Office backup header is incomplete.")?;
    if &header[..8] != MAGIC {
        return Err("This file is not a supported Office backup.".into());
    }
    let length = u64::from_le_bytes(header[36..44].try_into().unwrap());
    if length == 0
        || length > MAX_DATABASE
        || metadata.len() != length + (HEADER + WRAPPED_KEY) as u64
    {
        return Err("The Office backup has an invalid length.".into());
    }
    let wrapping_key = key(passphrase, header[8..24].try_into().unwrap())?;
    let snapshot_key = Zeroizing::new(
        Aes256Gcm::new_from_slice(wrapping_key.as_ref())
            .map_err(|_| "Invalid backup key.")?
            .decrypt(
                Nonce::from_slice(&header[24..36]),
                Payload {
                    msg: &wrapped_key,
                    aad: &header,
                },
            )
            .map_err(|_| "The backup passphrase is incorrect or the Office backup is damaged.")?,
    );
    let snapshot_key: &[u8; 32] = snapshot_key
        .as_slice()
        .try_into()
        .map_err(|_| "Invalid Office snapshot key.")?;

    let parent = destination
        .map(Path::to_path_buf)
        .unwrap_or_else(std::env::temp_dir);
    ensure_space(&parent, length.saturating_add(1024 * 1024))?;
    let stage = tempfile::Builder::new()
        .prefix("veil-office-recovery-")
        .tempdir_in(parent)
        .map_err(|_| "Could not create an isolated Office recovery folder.")?;
    let storage = stage.path().join("storage.v1");
    fs::create_dir(&storage).map_err(|_| "Could not create Office recovery storage.")?;
    let mut snapshot = File::create_new(storage.join("office.db"))
        .map_err(|_| "Could not stage the Office database.")?;
    let digest = transfer(&mut source, &mut snapshot, length, cancel)?;
    let mut trailing = [0u8; 1];
    if header[44..] != digest
        || source
            .read(&mut trailing)
            .map_err(|_| "Could not finish reading the Office backup.")?
            != 0
    {
        return Err("The Office backup failed its file integrity check.".into());
    }
    snapshot
        .sync_all()
        .map_err(|_| "Could not sync the staged Office database.")?;
    drop(snapshot);
    let mut conn = connection(&storage, false, snapshot_key)?;
    let office = verify_connection(&mut conn, cancel)?;
    let staged_directory = if destination.is_some() {
        let sealed_key = crate::account_key::protect(snapshot_key)
            .map_err(|_| "Could not protect the recovered Office key with this OS account.")?;
        let mut file = File::create_new(storage.join("protected-key"))
            .map_err(|_| "Could not stage the recovered Office key.")?;
        file.write_all(&sealed_key)
            .and_then(|_| file.sync_all())
            .map_err(|_| "Could not sync the recovered Office key.")?;
        let tx = db(conn.transaction())?;
        clear_recovered_access(&tx)?;
        let admin: String =
            db(tx.query_row("SELECT host_user FROM offices WHERE id=1", [], |r| r.get(0)))?;
        audit(&tx, Some(&admin), "office_backup_restored")?;
        db(tx.commit())?;
        db(conn.close().map_err(|(_, error)| error))?;
        check_cancel(cancel)?;
        Some(stage.keep())
    } else {
        None
    };
    Ok(Verification {
        office,
        database_bytes: length,
        staged_directory,
    })
}

#[cfg(all(test, any(windows, target_os = "macos")))]
mod tests {
    use super::*;
    use crate::office::{network, store::Role};

    #[test]
    fn encrypted_backup_verifies_and_restores_into_isolated_storage() {
        const ADMIN: &str = "BackupDemo18";
        const PASSPHRASE: &str = "Fictional independent recovery phrase";
        let temp = tempfile::tempdir().unwrap();
        let office_root = temp.path().join("live");
        let path = office_root.join("bootstrap.v1");
        let (cert, private_key) = network::certificate().unwrap();
        let mut store = Store::create(
            &path,
            "Fictional backup Office",
            "Casey Example",
            "admin",
            ADMIN,
            cert.clone(),
            private_key,
        )
        .unwrap();
        let original = "Fictional private project";
        store
            .conn
            .execute(
                "INSERT INTO projects(id,name) VALUES ('fixture',?1)",
                [original],
            )
            .unwrap();
        let token = store.start_session("admin").unwrap();
        store.invite("admin", Role::Member).unwrap();
        store.issue_recovery().unwrap();
        let cancel = Arc::new(AtomicBool::new(false));
        let backup = temp.path().join("office.veiloffice");
        store.create_backup(&backup, PASSPHRASE, &cancel).unwrap();
        let bytes = fs::read(&backup).unwrap();
        assert!(
            !bytes
                .windows(original.len())
                .any(|slice| slice == original.as_bytes())
        );
        assert!(store.create_backup(&backup, PASSPHRASE, &cancel).is_err());
        assert_eq!(fs::read(&backup).unwrap(), bytes);
        assert_eq!(
            restore_backup(&backup, None, PASSPHRASE, &cancel)
                .unwrap()
                .office,
            "Fictional backup Office"
        );
        assert!(restore_backup(&backup, None, "incorrect phrase", &cancel).is_err());
        let corrupt = temp.path().join("corrupt.veiloffice");
        let mut damaged = bytes;
        *damaged.last_mut().unwrap() ^= 1;
        fs::write(&corrupt, damaged).unwrap();
        assert!(restore_backup(&corrupt, None, PASSPHRASE, &cancel).is_err());
        cancel.store(true, Ordering::Relaxed);
        let cancelled = temp.path().join("cancelled.veiloffice");
        assert!(
            store
                .create_backup(&cancelled, PASSPHRASE, &cancel)
                .is_err()
        );
        assert!(!cancelled.exists());
        cancel.store(false, Ordering::Relaxed);
        let staged = restore_backup(&backup, Some(temp.path()), PASSPHRASE, &cancel)
            .unwrap()
            .staged_directory
            .unwrap();
        assert_ne!(staged, office_root);
        let mut recovered = Store::open(&staged.join("bootstrap.v1"), ADMIN).unwrap();
        assert_eq!(recovered.data.certificate, cert);
        let name: String = recovered
            .conn
            .query_row("SELECT name FROM projects WHERE id='fixture'", [], |r| {
                r.get(0)
            })
            .unwrap();
        assert_eq!(name, original);
        assert!(recovered.session(&token).unwrap().is_none());
        assert!(recovered.invitations().unwrap().is_empty());
        assert!(store.session(&token).unwrap().is_some());
        assert_eq!(store.invitations().unwrap().len(), 1);
        let events: i64 = store
            .conn
            .query_row(
                "SELECT count(*) FROM audit_events WHERE event='office_backup_created'",
                [],
                |r| r.get(0),
            )
            .unwrap();
        assert_eq!(events, 1);
        let events: i64 = recovered
            .conn
            .query_row(
                "SELECT count(*) FROM audit_events WHERE event='office_backup_restored'",
                [],
                |r| r.get(0),
            )
            .unwrap();
        assert_eq!(events, 1);
    }
}

#[cfg(test)]
#[test]
fn recovered_access_revokes_snapshot_devices_and_keeps_legacy_compatible() {
    for with_devices in [false, true] {
        let mut conn = Connection::open_in_memory().unwrap();
        conn.execute_batch("
            CREATE TABLE sessions (id TEXT);
            CREATE TABLE invitations (id TEXT);
            CREATE TABLE offices (recovery_hash TEXT);
            INSERT INTO sessions VALUES ('session');
            INSERT INTO invitations VALUES ('invitation');
            INSERT INTO offices VALUES ('fixture');
        ").unwrap();
        if with_devices {
            conn.execute_batch("
                CREATE TABLE office_devices (id TEXT);
                CREATE TABLE office_device_sessions (id TEXT);
                INSERT INTO office_devices VALUES ('device');
                INSERT INTO office_device_sessions VALUES ('link');
            ").unwrap();
        }
        let tx = conn.transaction().unwrap();
        clear_recovered_access(&tx).unwrap();
        tx.commit().unwrap();
        for table in ["sessions", "invitations", "office_devices", "office_device_sessions"]
            .into_iter().take(if with_devices { 4 } else { 2 })
        {
            let count: i64 = conn.query_row(&format!("SELECT count(*) FROM {table}"), [], |row| row.get(0)).unwrap();
            assert_eq!(count, 0);
        }
    }
}
