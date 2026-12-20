use super::{content::ContentKind, *};

const PASSWORD: &str = "OfficeDemo39";
const REPLACEMENT: &str = "NewOffice739";

#[test]
fn office_v3_migration_keeps_existing_accounts_and_documents() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("bootstrap.v1");
    let store = create(&path);
    store.conn.execute_batch(
        "INSERT INTO clients(id,name) VALUES ('client','Fictional client');
         INSERT INTO projects(id,client_id,name) VALUES ('project','client','Fictional project');
         INSERT INTO documents(id,project_id,name) VALUES ('document','project','fictional.txt');
         INSERT INTO document_revisions VALUES ('document',1,'host',1);
         DROP TABLE office_device_sessions;
         DROP TABLE office_devices;
         PRAGMA user_version=3;",
    ).unwrap();
    drop(store);
    assert!(Store::open_device_host(&path).is_err());
    let store = Store::open(&path, PASSWORD).unwrap();
    assert_eq!(store.verify("host", PASSWORD).unwrap(), "host");
    let filename: String = store.conn.query_row(
        "SELECT name FROM documents JOIN document_revisions ON id=document_id WHERE id='document'",
        [], |row| row.get(0),
    ).unwrap();
    assert_eq!(filename, "fictional.txt");
    assert!(store.devices().unwrap().is_empty());
    store.enable_device_host().unwrap();
    drop(store);
    assert!(Store::open_device_host(&path).is_ok());
}

#[test]
fn new_passwords_require_letters_and_digits_but_existing_passwords_work() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("bootstrap.v1");
    let mut office = create(&path);
    for invalid in [
        "OnlyLettersx",
        "123456789012",
        "Short123",
        "LongerOffice123",
        "OfficeDem!39",
    ] {
        assert!(password_hash(invalid).is_err());
    }
    let legacy = "Fictional existing office passphrase";
    let salt = SaltString::encode_b64(&random::<16>().unwrap()).unwrap();
    let hash = Argon2::default()
        .hash_password(legacy.as_bytes(), &salt)
        .unwrap()
        .to_string();
    office
        .conn
        .execute(
            "UPDATE users SET password_hash=?1 WHERE username='host'",
            [hash],
        )
        .unwrap();
    assert_eq!(office.verify("host", legacy).unwrap(), "host");
    assert!(
        office
            .change_password("host", legacy, "123456789012")
            .is_err()
    );
    assert_eq!(office.verify("host", legacy).unwrap(), "host");
    office.change_password("host", legacy, REPLACEMENT).unwrap();
    assert_eq!(office.verify("host", REPLACEMENT).unwrap(), "host");
}

fn create(path: &Path) -> Store {
    let (certificate, key) = super::super::network::certificate().unwrap();
    Store::create(
        path,
        "Example Office",
        "Casey Host",
        "host",
        PASSWORD,
        certificate,
        key,
    )
    .unwrap()
}

#[test]
fn migrates_v1_relational_database_without_replacing_its_rows_or_pairing() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("bootstrap.v1");
    let office = create(&path);
    let pairing = office.data.certificate.clone();
    office
        .conn
        .execute_batch(
            "DROP TABLE office_device_sessions;
        DROP TABLE office_devices;
        DROP TABLE privacy_receipts;
        DROP TABLE privacy_alias_sources;
        DROP TABLE pseudonym_counters;
        DROP INDEX identity_alias_lookup;
        DROP TABLE upload_receipts;
        ALTER TABLE clients DROP COLUMN version;
        ALTER TABLE documents DROP COLUMN version;
        PRAGMA user_version=1;
        INSERT INTO clients(id,name) VALUES ('legacy','Legacy client');",
        )
        .unwrap();
    drop(office);
    let migrated = Store::open(&path, PASSWORD).unwrap();
    assert_eq!(migrated.data.certificate, pairing);
    assert_eq!(
        migrated
            .conn
            .pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        VERSION
    );
    assert_eq!(
        migrated
            .conn
            .query_row(
                "SELECT name,version FROM clients WHERE id='legacy'",
                [],
                |r| Ok((r.get::<_, String>(0)?, r.get::<_, u32>(1)?))
            )
            .unwrap(),
        ("Legacy client".into(), 1)
    );
}

impl Store {
    pub(in crate::office) fn test_processed(
        &mut self,
        actor: &str,
        id: &str,
        revision: u32,
    ) -> Result<()> {
        self.put_content(
            actor,
            id,
            revision,
            ContentKind::Processed,
            b"Fictional processed output",
        )
    }

    pub(in crate::office) fn test_assign(&self, user: &str) {
        self.conn
            .execute_batch(
                "INSERT INTO clients(id,name) VALUES ('c','Fictional client');
            INSERT INTO projects(id,client_id,name) VALUES ('p','c','Fictional project');",
            )
            .unwrap();
        self.conn
            .execute("INSERT INTO project_memberships VALUES ('p',?1)", [user])
            .unwrap();
    }
}

#[test]
fn migrates_a_v1_office_with_unchanged_certificate_accounts_and_invite() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("bootstrap.v1");
    let (certificate, private_key) = super::super::network::certificate().unwrap();
    let account = || Account {
        display_name: "Casey Example".into(),
        hash: password_hash(PASSWORD).unwrap(),
    };
    let unused = secret().unwrap();
    let data = Data {
        name: "Old Office".into(),
        admin: "host".into(),
        certificate: certificate.clone(),
        private_key,
        accounts: [("host".into(), account()), ("employee".into(), account())].into(),
        invites: [(
            digest(&unused),
            Invitation {
                id: "before-migration".into(),
                expires_at: now() + 600,
            },
        )]
        .into(),
    };
    let salt = random::<16>().unwrap();
    let nonce = random::<12>().unwrap();
    let key = key(PASSWORD, &salt).unwrap();
    let mut header = MAGIC.to_vec();
    header.extend(salt);
    let cipher = Aes256Gcm::new_from_slice(key.as_ref()).unwrap();
    let plain = Zeroizing::new(serde_json::to_vec(&data).unwrap());
    let ciphertext = cipher
        .encrypt(
            Nonce::from_slice(&nonce),
            Payload {
                msg: &plain,
                aad: &header,
            },
        )
        .unwrap();
    header.extend(nonce);
    header.extend(ciphertext);
    fs::write(&path, header).unwrap();
    assert!(Store::open(&path, "incorrect").is_err());
    assert!(path.exists());
    assert!(!temp.path().join("storage.v1").exists());
    let mut office = Store::open(&path, PASSWORD).unwrap();
    assert_eq!(office.data.certificate, certificate);
    assert!(!path.exists());
    assert_eq!(office.verify("employee", PASSWORD).unwrap(), "employee");
    assert_eq!(office.employee("employee").unwrap().role, Role::Member);
    office
        .register(&unused, "another", "Test Employee", PASSWORD)
        .unwrap();
    assert!(
        office
            .register(&unused, "replay", "Test Replay", PASSWORD)
            .is_err()
    );
    drop(office);
    assert_eq!(
        Store::open(&path, PASSWORD).unwrap().data.certificate,
        certificate
    );
}

#[test]
fn content_is_encrypted_integrity_checked_and_project_scoped() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("bootstrap.v1");
    let mut office = create(&path);
    let (_, token) = office.invite("host", Role::Reviewer).unwrap();
    office
        .register(&token, "reviewer", "Test Reviewer", PASSWORD)
        .unwrap();
    office.conn.execute_batch(
        "INSERT INTO clients(id,name) VALUES ('c','Fictional client');
         INSERT INTO projects(id,client_id,name) VALUES ('p','c','Fictional project'), ('q','c','Second project');
         INSERT INTO project_memberships VALUES ('p','host'), ('p','reviewer');
         INSERT INTO documents(id,project_id,name) VALUES ('d','p','Fictional note'), ('e','q','Other note');
         INSERT INTO document_revisions VALUES ('d',1,'host',1), ('e',1,'host',1);").unwrap();
    assert!(
        office
            .authorize("host", "p", Permission::RestoreIdentity)
            .is_err()
    );
    assert!(
        office
            .authorize("reviewer", "p", Permission::ViewProcessed)
            .is_err()
    );
    office
        .grant("host", "p", "host", Permission::EditDocument, true)
        .unwrap();
    office
        .grant("host", "p", "host", Permission::ViewOriginal, true)
        .unwrap();
    office
        .grant("host", "p", "reviewer", Permission::ViewProcessed, true)
        .unwrap();
    assert!(
        office
            .grant("host", "p", "reviewer", Permission::ViewOriginal, true)
            .is_err()
    );
    assert!(
        office
            .grant("reviewer", "p", "host", Permission::RestoreIdentity, true)
            .is_err()
    );
    let original = b"Fictional original private text.";
    office
        .put_content("host", "d", 1, ContentKind::Original, original)
        .unwrap();
    office
        .put_content("host", "d", 1, ContentKind::Processed, b"PERSON_001")
        .unwrap();
    assert!(
        office
            .put_content("host", "e", 1, ContentKind::Original, original)
            .is_err()
    );
    assert!(
        office
            .put_content("host", "d", 1, ContentKind::Original, original)
            .is_err()
    );
    assert_eq!(
        office
            .read_content("host", "d", 1, ContentKind::Original, false)
            .unwrap()
            .as_slice(),
        original
    );
    assert!(
        office
            .read_content("host", "d", 1, ContentKind::Original, true)
            .is_err()
    );
    assert!(
        office
            .read_content("reviewer", "d", 1, ContentKind::Original, false)
            .is_err()
    );
    assert_eq!(
        office
            .read_content("reviewer", "d", 1, ContentKind::Processed, false)
            .unwrap()
            .as_slice(),
        b"PERSON_001"
    );
    assert!(
        office
            .read_content("reviewer", "e", 1, ContentKind::Processed, false)
            .is_err()
    );
    let bytes = fs::read(temp.path().join("storage.v1/office.db")).unwrap();
    assert!(!bytes.starts_with(b"SQLite format 3"));
    assert!(!bytes.windows(original.len()).any(|bytes| bytes == original));
    office.conn.execute("UPDATE document_content SET sha256=zeroblob(32) WHERE document_id='d' AND kind='processed'", []).unwrap();
    assert!(
        office
            .read_content("reviewer", "d", 1, ContentKind::Processed, false)
            .unwrap_err()
            .contains("integrity")
    );
    office
        .grant("host", "p", "reviewer", Permission::ViewProcessed, false)
        .unwrap();
    assert!(
        office
            .read_content("reviewer", "d", 1, ContentKind::Processed, false)
            .is_err()
    );
}

#[test]
fn administrator_recovery_is_single_use_and_fails_closed_without_os_key() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("bootstrap.v1");
    let mut office = create(&path);
    let old = office.issue_recovery().unwrap();
    let token = office.issue_recovery().unwrap();
    let session = office.start_session("host").unwrap();
    assert!(
        office
            .manage("host", "host", EmployeeAction::Remove)
            .is_err()
    );
    drop(office);
    assert!(Store::recover(&path, &old, REPLACEMENT).is_err());
    Store::recover(&path, &token, REPLACEMENT).unwrap();
    assert!(Store::recover(&path, &token, PASSWORD).is_err());
    assert!(Store::open(&path, PASSWORD).is_err());
    let mut office = Store::open(&path, REPLACEMENT).unwrap();
    assert!(office.session(&session).unwrap().is_none());
    drop(office);
    fs::write(temp.path().join("storage.v1/protected-key"), b"invalid").unwrap();
    assert!(Store::open(&path, REPLACEMENT).is_err());
    assert!(Store::recover(&path, &token, PASSWORD).is_err());
}
