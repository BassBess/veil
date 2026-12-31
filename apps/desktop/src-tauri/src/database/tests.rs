use super::*;
use crate::{
    protection::{self, DetectionRule},
    review::ReviewedEntity,
    vault_storage::UnlockedVault,
};
use rusqlite::Connection;
use std::io::{Seek, SeekFrom};

const PASSPHRASE: &str = "synthetic test passphrase";
const CHANGED_PASSPHRASE: &str = "different synthetic passphrase";
const CANARY: &str = "SYNTHETIC_SQLCIPHER_PRIVATE_2026";

fn fresh(path: &Path) -> Vault {
    Vault::open(
        path.into(),
        inspect(path).unwrap(),
        PASSPHRASE,
        true,
        Mode::Passphrase,
    )
    .unwrap()
}

fn reopen(path: &Path, password: &str) -> Result<Vault> {
    Vault::open(
        path.into(),
        inspect(path)?,
        password,
        false,
        Mode::Passphrase,
    )
}

fn entity(id: &str, value: &str, start: usize, category: &str) -> ReviewedEntity {
    ReviewedEntity {
        id: id.into(),
        entity_type: category.into(),
        text: value.into(),
        start,
        end: start + value.chars().count(),
    }
}

fn process(
    vault: &mut Vault,
    project: &str,
    text: &str,
    entities: Vec<ReviewedEntity>,
) -> Result<protection::ProcessedRecord> {
    let approved = protection::approved_detections(text, entities, "pseudonymize")?;
    vault.repo.process(project, text.into(), approved, None)
}

fn has_canary(bytes: &[u8]) -> bool {
    bytes
        .windows(CANARY.len())
        .any(|window| window == CANARY.as_bytes())
}

#[test]
fn numeric_formatting_variants_preserve_vault_tokens_and_restore_after_reopen() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("formatting.vault");
    let mut vault = fresh(&path);
    let first = "4111 1111 1111 1111";
    let second = "4111-1111-1111-1111";
    let stored = vault.repo.save_mapping("default", "CREDIT_CARD", first).unwrap();
    let source = format!("🧭 {first};{second}");
    let record = process(
        &mut vault,
        "default",
        &source,
        vec![
            entity("one", first, 2, "CREDIT_CARD"),
            entity("two", second, 3 + first.chars().count(), "CREDIT_CARD"),
        ],
    ).unwrap();
    assert_eq!(record.text, format!("🧭 {};CARD_002", stored.pseudonym));
    drop(vault);
    let reopened = reopen(&path, PASSPHRASE).unwrap();
    assert_eq!(reopened.repo.restore("default", &record.id).unwrap(), source);
}

#[test]
fn cipher_only_round_trip_and_private_journal() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("identities.vault");
    let mut vault = fresh(&path);
    let conn = &mut vault.repo.0;
    let cipher: String = conn
        .pragma_query_value(None, "cipher_version", |r| r.get(0))
        .unwrap();
    assert!(cipher.starts_with("4."));
    let identity = vault
        .repo
        .save_mapping("default", "PERSON", CANARY)
        .unwrap();
    let record = process(&mut vault, "default", CANARY, vec![entity("canary", CANARY, 0, "PERSON")]).unwrap();
    let generation = vault.bootstrap.generation;
    let db = database_path(&path, generation).unwrap();
    let journal = db.with_extension("db-journal");
    {
        let tx = vault.repo.0.transaction().unwrap();
        tx.execute("DELETE FROM pseudonym_mappings", []).unwrap();
        tx.execute("DELETE FROM processing_history", []).unwrap();
        assert!(!has_canary(&fs::read(&journal).unwrap()));
        tx.rollback().unwrap();
    }
    assert!(!journal.exists());
    assert!(!db.with_extension("db-wal").exists());
    assert!(!db.with_extension("db-shm").exists());
    let file = fs::read(&db).unwrap();
    assert!(!file.starts_with(b"SQLite format 3\0"));
    assert!(!has_canary(&file));
    assert!(!has_canary(&fs::read(&path).unwrap()));
    assert!(reopen(&path, PASSPHRASE).is_err());
    assert!(
        Connection::open(&db)
            .unwrap()
            .query_row("SELECT * FROM projects", [], |_| Ok(()))
            .is_err()
    );
    assert!(connection::open(&db, generation, &[0; 32], false).is_err());
    drop(vault);
    assert!(reopen(&path, "incorrect synthetic password").is_err());
    let vault = reopen(&path, PASSPHRASE).unwrap();
    assert_eq!(vault.repo.preview_restoration("default", &record.id, vec![0]).unwrap(), CANARY);
    assert_eq!(
        vault
            .repo
            .mapping("default", &identity.id)
            .unwrap()
            .original,
        CANARY
    );
    connection::verify(&vault.repo.0).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(fs::metadata(&db).unwrap().permissions().mode() & 0o077, 0);
        assert_eq!(
            fs::metadata(db.parent().unwrap())
                .unwrap()
                .permissions()
                .mode()
                & 0o077,
            0
        );
    }
}

#[test]
fn tampering_and_missing_bootstrap_are_never_reinitialized() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("identities.vault");
    let vault = fresh(&path);
    let db = database_path(&path, vault.bootstrap.generation).unwrap();
    let before = fs::read(&path).unwrap();
    drop(vault);
    let mut file = fs::OpenOptions::new().write(true).open(&db).unwrap();
    file.seek(SeekFrom::Start(64)).unwrap();
    file.write_all(&[!fs::read(&db).unwrap()[64]]).unwrap();
    drop(file);
    let damaged = fs::read(&db).unwrap();
    assert!(reopen(&path, PASSPHRASE).is_err());
    assert_eq!(fs::read(&path).unwrap(), before);
    assert_eq!(fs::read(&db).unwrap(), damaged);
    fs::remove_file(&path).unwrap();
    assert!(inspect(&path).is_err());
    assert_eq!(fs::read(&db).unwrap(), damaged);
}

#[test]
fn repository_ordering_constraints_scopes_and_deletion() {
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("identities.vault"));
    let first = vault.repo.create_project(" Étude ".into()).unwrap();
    assert!(vault.repo.create_project("ÉTUDE".into()).is_err());
    let second = vault.repo.create_project("العربية".into()).unwrap();
    let rules = vec![
        DetectionRule {
            phrase: "سري".into(),
            entity_type: "INDIRECT_IDENTIFIER".into()
        };
        2
    ];
    vault.repo.replace_rules(&first, &rules).unwrap();
    assert_eq!(vault.repo.rules(&first).unwrap().len(), 2);
    assert!(vault.repo.rules(&second).unwrap().is_empty());

    let original = "  سارة    Quill ";
    let a = vault.repo.save_mapping(&first, "PERSON", original).unwrap();
    let same = vault
        .repo
        .save_mapping(&first, "PERSON", "سارة quill")
        .unwrap();
    let other = vault
        .repo
        .save_mapping(&second, "PERSON", "سارة quill")
        .unwrap();
    assert_eq!(a.id, same.id);
    assert_eq!(same.original, original.trim());
    assert_eq!(a.pseudonym, "PERSON_001");
    assert_eq!(other.pseudonym, "PERSON_002");
    let upper = vault
        .repo
        .save_mapping(&first, "EMAIL_ADDRESS", "A@example.test")
        .unwrap();
    let lower = vault
        .repo
        .save_mapping(&first, "EMAIL_ADDRESS", "a@example.test")
        .unwrap();
    assert_ne!(upper.id, lower.id);
    let source = "😀 سارة quill  ";
    let record = process(
        &mut vault,
        &first,
        source,
        vec![entity("first", "سارة quill", 2, "PERSON")],
    )
    .unwrap();
    let next = process(
        &mut vault,
        &first,
        "Avery met PERSON_003",
        vec![entity("next", "Avery", 0, "PERSON")],
    )
    .unwrap();
    assert_eq!(next.text, "PERSON_004 met PERSON_003");
    assert_eq!(vault.repo.records(&first).unwrap()[0].id, next.id);
    assert_eq!(vault.repo.restore(&first, &record.id).unwrap(), source);
    assert!(vault.repo.restore(&second, &record.id).is_err());
    assert!(vault.repo.delete_mapping(&second, &a.id).is_err());
    vault.repo.delete_mapping(&first, &a.id).unwrap();
    assert_eq!(vault.repo.restore(&first, &record.id).unwrap(), source);

    let conn = &vault.repo.0;
    assert!(
        conn.execute("DELETE FROM projects WHERE project_id='default'", [])
            .is_err()
    );
    assert!(
        conn.execute(
            "UPDATE projects SET name='changed' WHERE project_id='default'",
            []
        )
        .is_err()
    );
    assert!(
        conn.execute(
            "INSERT OR REPLACE INTO projects VALUES ('default','General','general',0)",
            []
        )
        .is_err()
    );
    assert!(
        conn.execute(
            "INSERT INTO projects VALUES ('default','Other','other',10)",
            []
        )
        .is_err()
    );
    assert!(
        conn.execute(
            "INSERT INTO detection_rules VALUES ('missing',0,'bad','PERSON')",
            []
        )
        .is_err()
    );
    assert!(
        conn.execute(
            "INSERT INTO detection_rules VALUES ('default',0,'bad','MISSING')",
            []
        )
        .is_err()
    );
    assert!(
        conn.execute(
            "INSERT INTO pseudonym_mappings VALUES ('new','default','PERSON','other','other',?1,0)",
            [&other.pseudonym]
        )
        .is_err()
    );
    assert!(conn.execute("INSERT INTO pseudonym_mappings VALUES ('new',?1,'PERSON','duplicate','سارة quill','PERSON_100',1)", [&second]).is_err());

    assert!(vault.repo.rename_project("default", "Another name").is_err());
    assert!(vault.repo.rename_project(&first, "العربية").is_err());
    assert_eq!(vault.repo.rename_project(&first, " Case Study ").unwrap(), "Case Study");
    assert!(vault.repo.create_project("case study".into()).is_err());
    assert_eq!(vault.repo.rules(&first).unwrap().len(), 2);
    assert!(vault.repo.projects().unwrap().iter().any(|project| project.id == first && project.name == "Case Study"));
    assert!(vault.repo.delete_project(&first, "Étude").is_err());
    vault.repo.delete_project(&first, "Case Study").unwrap();
    for table in [
        "pseudonym_mappings",
        "processing_history",
        "detection_rules",
    ] {
        // Fixed table names above, never command inputs.
        let sql = format!("SELECT count(*) FROM {table} WHERE project_id=?1");
        assert_eq!(
            vault
                .repo
                .0
                .query_row(&sql, [&first], |r| r.get::<_, i64>(0))
                .unwrap(),
            0
        );
    }
    assert_eq!(
        vault
            .repo
            .save_mapping("default", "PERSON", "Avery")
            .unwrap()
            .pseudonym,
        "PERSON_005"
    );
    assert_eq!(vault.repo.projects().unwrap()[1].id, second);
    vault.repo.reset().unwrap();
    assert_eq!(vault.repo.projects().unwrap().len(), 1);
    assert_eq!(
        vault
            .repo
            .save_mapping("default", "PERSON", "Avery")
            .unwrap()
            .pseudonym,
        "PERSON_001"
    );
}

#[test]
fn failed_protection_rolls_back_mappings_counters_and_history() {
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("identities.vault"));
    assert!(
        process(
            &mut vault,
            "default",
            "Avery ",
            vec![
                entity("a", "Avery", 0, "PERSON"),
                entity("b", " ", 5, "PERSON"),
            ]
        )
        .is_err()
    );
    assert!(vault.repo.mappings("default").unwrap().is_empty());
    assert!(vault.repo.records("default").unwrap().is_empty());
    assert_eq!(
        vault
            .repo
            .0
            .query_row("SELECT count(*) FROM pseudonym_counters", [], |r| r
                .get::<_, i64>(0))
            .unwrap(),
        0
    );
    let record = process(
        &mut vault,
        "default",
        "Avery",
        vec![entity("a", "Avery", 0, "PERSON")],
    )
    .unwrap();
    assert_eq!(record.text, "PERSON_001");
    vault.repo.clear_history("default").unwrap();
    assert!(vault.repo.restore("default", &record.id).is_err());
    assert_eq!(vault.repo.mappings("default").unwrap().len(), 1);
}

#[test]
fn serialized_concurrent_requests_reuse_one_mapping() {
    let temp = tempfile::tempdir().unwrap();
    let vault = std::sync::Mutex::new(fresh(&temp.path().join("identities.vault")));
    std::thread::scope(|threads| {
        let workers: Vec<_> = (0..8)
            .map(|_| {
                threads.spawn(|| {
                    vault
                        .lock()
                        .unwrap()
                        .repo
                        .save_mapping("default", "PERSON", "Same Synthetic Name")
                        .unwrap()
                })
            })
            .collect();
        let identities: Vec<_> = workers
            .into_iter()
            .map(|worker| worker.join().unwrap())
            .collect();
        assert!(
            identities
                .iter()
                .all(|item| item.id == identities[0].id && item.pseudonym == "PERSON_001")
        );
    });
}

#[test]
fn passphrase_change_keeps_data_and_rejects_old_metadata_tampering() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("identities.vault");
    let mut vault = fresh(&path);
    let id = vault
        .repo
        .save_mapping("default", "PERSON", "Synthetic")
        .unwrap()
        .id;
    let before = fs::read(&path).unwrap();
    assert!(vault.change_protection(Mode::Passphrase, "short").is_err());
    assert_eq!(fs::read(&path).unwrap(), before);
    let generation = vault.bootstrap.generation;
    vault
        .change_protection(Mode::Passphrase, CHANGED_PASSPHRASE)
        .unwrap();
    assert_eq!(vault.bootstrap.generation, generation);
    drop(vault);
    assert!(reopen(&path, PASSPHRASE).is_err());
    let mut vault = reopen(&path, CHANGED_PASSPHRASE).unwrap();
    assert_eq!(
        vault.repo.mapping("default", &id).unwrap().original,
        "Synthetic"
    );
    vault.bootstrap.generation = Uuid::new_v4();
    assert!(vault.bootstrap.unwrap(CHANGED_PASSPHRASE).is_err());
}

#[test]
fn legacy_migration_reopens_exact_data_and_preserves_recovery() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("identities.vault");
    let mut old = UnlockedVault::open(path.clone(), PASSPHRASE, true).unwrap();
    let (project, mapping_id, record_id, absent_id) = old
        .update(|data| {
            let project = data.create_project("Synthetic Project".into())?;
            let mut child = SessionVault::default();
            let source = "سارة met PERSON_001.\n ";
            let record = child.process(
                source.into(),
                vec![entity("a", "سارة", 0, "PERSON")],
                "pseudonymize",
            )?;
            let mapping = child.pseudonyms[0].id.clone();
            child.rules = vec![
                DetectionRule {
                    phrase: "معلومات".into(),
                    entity_type: "INDIRECT_IDENTIFIER".into()
                };
                2
            ];
            let absent_id = Uuid::new_v4().to_string();
            child.records.push(
                serde_json::from_value(serde_json::json!({
                    "public": {"id":absent_id,"mode":"anonymize","text":"LEGACY_001","count":1}
                }))
                .unwrap(),
            );
            child.counters.insert("PERSON".into(), 1);
            data.projects[0].data = child;
            data.counters.insert("PERSON".into(), 50);
            Ok((project, mapping, record.id, absent_id))
        })
        .unwrap();
    drop(old);
    let encrypted = fs::read(&path).unwrap();
    assert!(reopen(&path, "wrong synthetic password").is_err());
    assert_eq!(fs::read(&path).unwrap(), encrypted);
    // Simulate interruption after a recovery copy and private generation were staged.
    preserve_legacy(&path).unwrap();
    let root = generation_root(&path).unwrap();
    create_private_directory(&root, false).unwrap();
    create_private_directory(&root.join(Uuid::new_v4().to_string()), false).unwrap();
    let mut vault = reopen(&path, PASSPHRASE).unwrap();
    assert_eq!(
        vault.repo.mapping(&project, &mapping_id).unwrap().pseudonym,
        "PERSON_002"
    );
    assert_eq!(
        vault.repo.restore(&project, &record_id).unwrap(),
        "سارة met PERSON_001.\n "
    );
    assert!(vault.repo.restore(&project, &absent_id).is_err());
    let (legacy_export, residual) = vault.repo.history_export(&project, &record_id).unwrap();
    assert_eq!(legacy_export, vault.repo.record(&project, &record_id).unwrap().text);
    assert!(residual.is_none());
    assert_eq!(vault.repo.rules(&project).unwrap().len(), 2);
    assert_eq!(
        vault
            .repo
            .save_mapping("default", "PERSON", "Synthetic Later")
            .unwrap()
            .pseudonym,
        "PERSON_051"
    );
    assert_eq!(
        fs::read(path.with_extension("vault.legacy-recovery")).unwrap(),
        encrypted
    );
    assert!(!inspect(&path).unwrap().needs_migration());
    let generation = vault.bootstrap.generation;
    drop(vault);
    assert_eq!(
        reopen(&path, PASSPHRASE).unwrap().bootstrap.generation,
        generation
    );
}

#[test]
fn migration_duplicate_and_publication_failure_preserve_old_vault() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("identities.vault");
    let mut old = UnlockedVault::open(path.clone(), PASSPHRASE, true).unwrap();
    old.update(|data| {
        let first = data.save_identity("PERSON", "Synthetic", "")?;
        let mut duplicate = first;
        duplicate.id = Uuid::new_v4().to_string();
        data.pseudonyms.push(duplicate);
        Ok(())
    })
    .unwrap();
    drop(old);
    let before = fs::read(&path).unwrap();
    assert!(
        matches!(reopen(&path, PASSPHRASE), Err(error) if error.contains("migration invariant"))
    );
    assert_eq!(fs::read(&path).unwrap(), before);
    let blocked = temp.path().join("blocked");
    fs::create_dir(&blocked).unwrap();
    let bootstrap =
        Bootstrap::wrap(Uuid::new_v4(), &[7; 32], Mode::Passphrase, PASSPHRASE).unwrap();
    assert!(publish_bootstrap(&blocked, &bootstrap).is_err());
    assert!(blocked.is_dir());
    assert_eq!(fs::read(&path).unwrap(), before);
}

#[test]
fn vault_category_catalog_matches_the_shared_taxonomy() {
    let temp = tempfile::tempdir().unwrap();
    let vault = fresh(&temp.path().join("identities.vault"));
    let mut stmt = vault
        .repo
        .0
        .prepare("SELECT code,token_prefix FROM pii_categories")
        .unwrap();
    let sql = stmt
        .query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))
        .unwrap()
        .collect::<rusqlite::Result<std::collections::HashMap<_, _>>>()
        .unwrap();
    let expected: std::collections::HashMap<_, _> = protection::CATEGORIES.iter()
        .map(|entry| (entry.code.clone(), entry.prefix.clone()))
        .collect();
    assert_eq!(sql, expected);
}

#[cfg(any(windows, target_os = "macos"))]
#[test]
fn legacy_account_and_system_formats_and_binding() {
    let temp = tempfile::tempdir().unwrap();
    for required in [false, true] {
        let path = temp.path().join(format!("{required}.vault"));
        let mut old = UnlockedVault::open_account_with_auth(path.clone(), false, required).unwrap();
        old.update(|data| data.save_identity("PERSON", "Synthetic account fixture", ""))
            .unwrap();
        drop(old);
        #[cfg(windows)]
        if !required {
            let mut envelope: serde_json::Value =
                serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
            let fields = envelope.as_object_mut().unwrap();
            let wrapped = fields.remove("account_key").unwrap();
            fields.insert("windows_key".into(), wrapped);
            fields.remove("account_platform");
            fs::write(&path, serde_json::to_vec(&envelope).unwrap()).unwrap();
        }
        let mode = if required {
            Mode::System
        } else {
            Mode::Account
        };
        let snapshot = inspect(&path).unwrap();
        assert!(snapshot.mode() == Some(mode));
        // Native dialog is tested at the command/platform boundary. Here we
        // exercise the authenticated reader/wrapper after the dialog succeeds.
        let mut vault = Vault::open(path.clone(), snapshot, "", false, mode).unwrap();
        assert_eq!(vault.repo.mappings("default").unwrap().len(), 1);
        assert!(vault.mode() == mode);
        if let bootstrap::Protection::Account {
            authentication_required,
            ..
        } = &mut vault.bootstrap.protection
        {
            *authentication_required = !required;
        }
        assert!(vault.bootstrap.unwrap("").is_err());
    }
}

#[test]
fn request_id_retries_and_history_capacity_leave_counters_unchanged() {
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("identities.vault"));
    let request = Uuid::new_v4();
    let submit = |vault: &mut Vault| {
        let spans = protection::approved_detections(
            "Avery",
            vec![entity("a", "Avery", 0, "PERSON")],
            "pseudonymize",
        )
        .unwrap();
        vault
            .repo
            .process("default", "Avery".into(), spans, Some(request))
    };
    assert_eq!(submit(&mut vault).unwrap().id, request.to_string());
    assert!(matches!(submit(&mut vault), Err(error) if error.contains("already saved")));
    vault.repo.0.execute_batch("WITH RECURSIVE slots(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM slots WHERE i<99)
        INSERT INTO processing_history SELECT 'synthetic-'||i,'default','pseudonymize','synthetic',NULL,1,i,0 FROM slots;").unwrap();
    assert!(
        process(
            &mut vault,
            "default",
            "Different",
            vec![entity("a", "Different", 0, "PERSON")]
        )
        .is_err()
    );
    assert_eq!(vault.repo.mappings("default").unwrap().len(), 1);
    assert_eq!(vault.repo.records("default").unwrap().len(), 100);
    assert_eq!(
        vault
            .repo
            .save_mapping("default", "PERSON", "Later")
            .unwrap()
            .pseudonym,
        "PERSON_002"
    );
}

#[test]
fn future_schema_and_temporary_materialization_are_checked() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("identities.vault");
    let vault = fresh(&path);
    let conn = &vault.repo.0;
    conn.execute_batch("CREATE TEMP TABLE materialized(text TEXT);")
        .unwrap();
    conn.execute("INSERT INTO temp.materialized VALUES (?1)", [CANARY])
        .unwrap();
    assert_eq!(
        conn.query_row(
            "SELECT file FROM pragma_database_list WHERE name='temp'",
            [],
            |r| r.get::<_, String>(0)
        )
        .unwrap(),
        ""
    );
    conn.pragma_update(None, "user_version", 999).unwrap();
    drop(vault);
    assert!(matches!(reopen(&path, PASSPHRASE), Err(error) if error.contains("schema")));
}

#[test]
fn version_one_vault_migrates_without_changing_existing_tokens_or_history() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("phase-one.vault");
    let generation = Uuid::new_v4();
    let key = Zeroizing::new([0x61; 32]);
    let location = database_path(&path, generation).unwrap();
    fs::create_dir_all(location.parent().unwrap()).unwrap();
    connection::make_version_one_fixture(&location, generation, &key).unwrap();
    let bootstrap = Bootstrap::wrap(generation, &key, Mode::Passphrase, PASSPHRASE).unwrap();
    publish_bootstrap(&path, &bootstrap).unwrap();

    let mut vault = reopen(&path, PASSPHRASE).unwrap();
    assert_eq!(vault.repo.restore("default", "fixture-record").unwrap(), "Mira Vale");
    assert!(matches!(vault.repo.occurrences("default", "fixture-record", 0).unwrap(),
        occurrences::OccurrencePage::Unavailable));
    assert!(vault.repo.preview_restoration("default", "fixture-record", vec![0]).is_err());
    assert_eq!(vault.repo.mappings("default").unwrap()[0].id, "fixture-mapping");
    assert_eq!(vault.repo.mappings("default").unwrap()[0].pseudonym, "PERSON_001");
    let source = "🧭 AB1234567 badge:X7 X7";
    let record = process(&mut vault, "default", source, vec![
        entity("passport", "AB1234567", 2, "CUSTOM_PASSPORT"),
        entity("badge-1", "X7", 18, "CUSTOM_PROJECT_BADGE"),
        entity("badge-2", "X7", 21, "CUSTOM_PROJECT_BADGE"),
    ]).unwrap();
    assert_eq!(record.text, "🧭 PASSPORT_001 badge:CUSTOM_PROJECT_BADGE_001 CUSTOM_PROJECT_BADGE_001");
    let repeated = process(&mut vault, "default", "X7", vec![entity("again", "X7", 0, "CUSTOM_PROJECT_BADGE")]).unwrap();
    assert_eq!(repeated.text, "CUSTOM_PROJECT_BADGE_001");
    let second_project = vault.repo.create_project("Second fictional project".into()).unwrap();
    let separate = process(&mut vault, &second_project, "X7", vec![entity("separate", "X7", 0, "CUSTOM_PROJECT_BADGE")]).unwrap();
    assert_eq!(separate.text, "CUSTOM_PROJECT_BADGE_002");
    vault.repo.replace_rules("default", &[DetectionRule {
        phrase: "X7".into(), entity_type: "CUSTOM_PROJECT_BADGE".into(),
    }]).unwrap();
    drop(vault);

    let vault = reopen(&path, PASSPHRASE).unwrap();
    assert_eq!(vault.repo.restore("default", &record.id).unwrap(), source);
    assert_eq!(vault.repo.restore("default", &repeated.id).unwrap(), "X7");
    assert_eq!(vault.repo.restore(&second_project, &separate.id).unwrap(), "X7");
    assert_eq!(vault.repo.rules("default").unwrap()[0].entity_type, "CUSTOM_PROJECT_BADGE");
    assert_eq!(vault.repo.restore("default", "fixture-record").unwrap(), "Mira Vale");
}

#[test]
fn linked_review_round_trips_without_persisting_the_alias() {
    use crate::identity_links::{confirmed_links, propose_identity_links};
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("linked.vault");
    let mut vault = fresh(&path);
    let text = "🧪 Éva O’Neill signed.\nO’NEILL also replied. PERSON_001";
    let alias_start = text[..text.find("O’NEILL").unwrap()].chars().count();
    let spans = vec![entity("a", "Éva O’Neill", 2, "PERSON"),
                     entity("b", "O’NEILL", alias_start, "FAMILY_NAME")];
    let proposals = propose_identity_links(text.into(), spans.clone(), None).unwrap();
    let links = confirmed_links(text, "default", &spans, &[proposals[0].id.clone()]).unwrap();
    let operation = Uuid::new_v4();
    let record = vault.repo.process_linked("default", text.into(), spans.clone(), Some(operation), links).unwrap();
    assert_eq!(record.text, "🧪 PERSON_002 signed.\nPERSON_002 also replied. PERSON_001");
    assert_eq!(record.export_replacements[1].text, "O’NEILL");
    assert_eq!(record.export_replacements[1].start, alias_start);
    assert_eq!(record.export_replacements[1].replacement, "PERSON_002");
    assert_eq!(vault.repo.mappings("default").unwrap().len(), 1);
    let links = confirmed_links(text, "default", &spans, &[proposals[0].id.clone()]).unwrap();
    assert!(matches!(vault.repo.process_linked("default", text.into(), spans, Some(operation), links),
                     Err(error) if error.contains("already saved")));
    let other = vault.repo.create_project("Another project".into()).unwrap();
    assert!(vault.repo.restore(&other, &record.id).is_err());
    drop(vault);
    assert_eq!(reopen(&path, PASSPHRASE).unwrap().repo.restore("default", &record.id).unwrap(), text);
}

#[test]
fn linked_review_refuses_preexisting_distinct_mappings_and_rolls_back() {
    use crate::identity_links::{confirmed_links, propose_identity_links};
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("conflict.vault"));
    let text = "Eva Vale met Vale.";
    let spans = vec![entity("a", "Eva Vale", 0, "PERSON"), entity("b", "Vale", 13, "FAMILY_NAME")];
    let saved = vault.repo.save_mapping("default", "FAMILY_NAME", "Vale").unwrap();
    let full = vault.repo.save_mapping("default", "PERSON", "Eva Vale").unwrap();
    let proposals = propose_identity_links(text.into(), spans.clone(), None).unwrap();
    let links = confirmed_links(text, "default", &spans, &[proposals[0].id.clone()]).unwrap();
    let attempt = vault.repo.process_linked("default", text.into(), spans, None, links);
    assert!(matches!(attempt, Err(error) if error.contains("separate Vault identity")));
    assert!(vault.repo.records("default").unwrap().is_empty());
    let mappings = vault.repo.mappings("default").unwrap();
    assert_eq!(mappings.len(), 2);
    assert_eq!(mappings[0].pseudonym, saved.pseudonym);
    assert_eq!(mappings[1].pseudonym, full.pseudonym);
}

#[test]
fn a_confirmed_same_spelling_exception_reserves_distinct_tokens_without_saved_mappings() {
    use crate::identity_links::{confirmed_links, propose_identity_links};
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("distinct.vault"));
    let text = "Alex Martin and Alex Martin";
    let spans = vec![entity("a", "Alex Martin", 0, "PERSON"), entity("b", "Alex Martin", 16, "PERSON")];
    let proposals = propose_identity_links(text.into(), spans.clone(), None).unwrap();
    let links = confirmed_links(text, "default", &spans, &[proposals[0].id.clone()]).unwrap();
    let record = vault.repo.process_linked("default", text.into(), spans, None, links).unwrap();
    assert_eq!(record.text, "PERSON_001 and PERSON_002");
    assert_eq!(vault.repo.restore("default", &record.id).unwrap(), text);
    assert!(vault.repo.mappings("default").unwrap().is_empty());
    assert_eq!(vault.repo.save_mapping("default", "PERSON", "Alex Martin").unwrap().pseudonym, "PERSON_003");
}


#[test]
fn a_literal_saved_token_rolls_back_new_mappings_history_and_counters() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("collision.vault");
    let mut vault = fresh(&path);
    let existing = vault.repo.save_mapping("default", "PERSON", "Morgan Example").unwrap();
    let source = "Avery, Morgan Example and PERSON_001.";
    let spans = vec![entity("new", "Avery", 0, "PERSON"), entity("old", "Morgan Example", 7, "PERSON")];
    assert!(matches!(process(&mut vault, "default", source, spans), Err(error) if error.contains("already appears")));
    assert!(vault.repo.records("default").unwrap().is_empty());
    assert_eq!(vault.repo.mappings("default").unwrap().len(), 1);
    assert_eq!(existing.pseudonym, "PERSON_001");
    assert_eq!(vault.repo.save_mapping("default", "PERSON", "Avery").unwrap().pseudonym, "PERSON_002");
}

#[test]
fn publication_fault_preserves_old_credential_and_quiescent_backup_restores() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("source").join("identities.vault");
    let other = directory.path().join("backup").join("identities.vault");
    let snapshot = inspect(&path).unwrap();
    FAIL_BOOTSTRAP_PUBLICATION.set(true);
    assert!(Vault::open(path.clone(), snapshot, PASSPHRASE, true, Mode::Passphrase).is_err());
    assert!(!path.exists());
    let mut vault = fresh(&path);
    let source = "🧪 مَرْحَبًا Morgan Example e\u{301}";
    let offset = source[..source.find("Morgan").unwrap()].chars().count();
    let record = process(&mut vault, "default", source, vec![entity("m", "Morgan Example", offset, "PERSON")]).unwrap();
    let generation = vault.bootstrap.generation;
    let bootstrap_before = fs::read(&path).unwrap();
    FAIL_BOOTSTRAP_PUBLICATION.set(true);
    assert!(vault.change_protection(Mode::Passphrase, CHANGED_PASSPHRASE).is_err());
    assert_eq!(fs::read(&path).unwrap(), bootstrap_before);
    vault.verify_integrity().unwrap();
    drop(vault);

    // Hold Veil's OS lock during the copy of the closed encrypted files.
    let _guard = vault_storage::acquire_lock(&path).unwrap();
    let db = database_path(&other, generation).unwrap();
    fs::create_dir_all(db.parent().unwrap()).unwrap();
    fs::copy(&path, &other).unwrap();
    fs::copy(database_path(&path, generation).unwrap(), &db).unwrap();
    assert!(!fs::read(&db).unwrap().windows(source.len()).any(|candidate| candidate == source.as_bytes()));
    assert!(reopen(&other, CHANGED_PASSPHRASE).is_err());
    let backup = reopen(&other, PASSPHRASE).unwrap();
    backup.verify_integrity().unwrap();
    assert_eq!(backup.repo.restore("default", &record.id).unwrap(), source);
}

#[cfg(target_os = "linux")]
#[test]
fn publication_and_history_survive_abrupt_process_death() {
    use crate::foundation_tests::kill_fixture_at;
    use std::path::PathBuf;

    const ORIGINAL: &str = "🧭 Fictional Example e\u{301}";
    const NAME: &str = "Fictional Example";
    if let Some(root) = std::env::var_os("VEIL_FIXTURE_CRASH_ROOT") {
        let path = PathBuf::from(root).join("fixture.vault");
        let stage = std::env::var("VEIL_FIXTURE_CRASH_CHECKPOINT").unwrap();
        if stage == "generation-synced" {
            fresh(&path);
        } else {
            let mut vault = reopen(&path, PASSPHRASE).unwrap();
            if stage == "history-before-commit" {
                process(&mut vault, "default", ORIGINAL, vec![entity("pending", NAME, 2, "PERSON")]).unwrap();
            } else {
                vault.change_protection(Mode::Passphrase, CHANGED_PASSPHRASE).unwrap();
            }
        }
        return;
    }
    let temp = tempfile::tempdir().unwrap();
    let first_run = temp.path().join("first-run");
    fs::create_dir(&first_run).unwrap();
    let first_path = first_run.join("fixture.vault");
    let test = "database::tests::publication_and_history_survive_abrupt_process_death";
    kill_fixture_at(test, "generation-synced", &first_run);
    assert!(!first_path.exists());
    assert!(inspect(&first_path).is_err(), "an unpublished generation requires recovery");
    assert_eq!(fs::read_dir(generation_root(&first_path).unwrap()).unwrap().count(), 1);
    let path = temp.path().join("fixture.vault");
    let mut vault = fresh(&path);
    let project = vault.repo.create_project("Unrelated".into()).unwrap();
    let record = process(&mut vault, &project, ORIGINAL, vec![entity("kept", NAME, 2, "PERSON")]).unwrap();
    drop(vault);
    for (stage, now, rejected) in [
        ("history-before-commit", PASSPHRASE, CHANGED_PASSPHRASE),
        ("bootstrap-before-rename", PASSPHRASE, CHANGED_PASSPHRASE),
        ("bootstrap-after-rename", CHANGED_PASSPHRASE, PASSPHRASE),
    ] {
        kill_fixture_at(test, stage, temp.path());
        assert!(reopen(&path, rejected).is_err());
        let vault = reopen(&path, now).unwrap();
        vault.verify_integrity().unwrap();
        assert!(vault.repo.records("default").unwrap().is_empty());
        assert!(vault.repo.mappings("default").unwrap().is_empty());
        assert_eq!(vault.repo.restore(&project, &record.id).unwrap(), ORIGINAL);
        assert_eq!(vault.repo.preview_restoration(&project, &record.id, vec![0]).unwrap(), ORIGINAL);
        let entries: i64 = vault.repo.0.query_row("SELECT count(*) FROM replacement_occurrences", [], |r| r.get(0)).unwrap();
        assert_eq!(entries, 1);
    }
    assert_eq!(fs::read_dir(generation_root(&path).unwrap()).unwrap().count(), 1);
}

#[test]
fn occurrence_history_reopens_and_restores_independent_aliases_and_literal_tokens() {
    use crate::identity_links::{confirmed_links, propose_identity_links, tests::occurrence};
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("fixture.vault");
    let mut vault = fresh(&path);
    let project = vault.repo.create_project("Fictional".into()).unwrap();
    let source = "🧪 Éva Vale\r\nDr. Vale; E. Vale; Vale; PERSON_001; س🧭X";
    let approved = vec![
        occurrence(source, "Éva Vale", 0, "PERSON"),
        occurrence(source, "Dr. Vale", 0, "PERSON"),
        occurrence(source, "E. Vale", 0, "PERSON"),
        occurrence(source, "Vale", 3, "FAMILY_NAME"),
        occurrence(source, "س🧭", 0, "CUSTOM_SYNTHETIC"),
        occurrence(source, "X", 0, "CUSTOM_RECORD"),
    ];
    let proposals = propose_identity_links(source.into(), approved.clone(), Some(project.clone())).unwrap();
    let links = confirmed_links(source, &project, &approved, &[proposals[0].id.clone()]).unwrap();
    let record = vault.repo.process_linked(&project, source.into(), approved, None, links).unwrap();
    assert_eq!(record.text, "🧪 PERSON_002\r\nPERSON_002; PERSON_002; PERSON_002; PERSON_001; CUSTOM_SYNTHETIC_001CUSTOM_RECORD_001");
    assert!(vault.repo.occurrences("default", &record.id, 0).is_err());
    assert!(vault.repo.preview_restoration("default", &record.id, vec![0]).is_err());
    let mapping = vault.repo.mappings(&project).unwrap().into_iter().find(|row| row.entity_type == "PERSON").unwrap();
    vault.repo.delete_mapping(&project, &mapping.id).unwrap();
    drop(vault);
    let mut vault = reopen(&path, PASSPHRASE).unwrap();
    let page = serde_json::to_value(vault.repo.occurrences(&project, &record.id, 0).unwrap()).unwrap();
    let items = page["items"].as_array().unwrap();
    assert_eq!(items.len(), 6);
    assert_eq!(items[3]["category"], "FAMILY_NAME");
    for item in &items[..4] {
        assert_eq!(item["group_ordinal"], 0);
        assert_eq!(item["historical_mapping_id"], mapping.id);
        assert_eq!(item["live_mapping"], false);
    }
    assert_eq!(items[0]["source_start"], 2);
    assert_eq!(items[0]["source_end"], 11);
    assert_eq!(items[0]["output_start"], 2);
    assert_eq!(items[0]["output_end"], 12);
    for (ordinal, expected) in [
        (0, "🧪 Éva Vale\r\nPERSON_002; PERSON_002; PERSON_002; PERSON_001; CUSTOM_SYNTHETIC_001CUSTOM_RECORD_001"),
        (2, "🧪 PERSON_002\r\nPERSON_002; E. Vale; PERSON_002; PERSON_001; CUSTOM_SYNTHETIC_001CUSTOM_RECORD_001"),
        (5, "🧪 PERSON_002\r\nPERSON_002; PERSON_002; PERSON_002; PERSON_001; CUSTOM_SYNTHETIC_001X"),
    ] {
        assert_eq!(vault.repo.preview_restoration(&project, &record.id, vec![ordinal]).unwrap(), expected);
    }
    for bad in [vec![], vec![0, 0], vec![6], vec![usize::MAX]] {
        assert!(vault.repo.preview_restoration(&project, &record.id, bad).is_err());
    }
    assert_eq!(vault.repo.preview_restoration(&project, &record.id, vec![5, 1, 2, 3, 4, 0]).unwrap(), source);
    assert_eq!(vault.repo.record(&project, &record.id).unwrap().text, record.text);
    assert_eq!(vault.repo.restore(&project, &record.id).unwrap(), source);
    vault.repo.0.execute("UPDATE replacement_occurrences SET output_start=3 WHERE record_id=?1 AND ordinal=0", [&record.id]).unwrap();
    assert!(vault.repo.preview_restoration(&project, &record.id, vec![2]).is_err());
    vault.repo.delete_project(&project, "Fictional").unwrap();
    let entries: i64 = vault.repo.0.query_row("SELECT count(*) FROM replacement_occurrences", [], |r| r.get(0)).unwrap();
    assert_eq!(entries, 0);
    vault.verify_integrity().unwrap();
}

#[test]
fn delete_one_history_record_keeps_other_records_and_identities() {
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("fixture.vault"));
    let other = vault.repo.create_project("Other project".into()).unwrap();
    let target = process(&mut vault, "default", "Maya", vec![entity("maya", "Maya", 0, "PERSON")]).unwrap();
    let keep = process(&mut vault, "default", "Ari", vec![entity("ari", "Ari", 0, "PERSON")]).unwrap();
    let separate = process(&mut vault, &other, "Jules", vec![entity("jules", "Jules", 0, "PERSON")]).unwrap();

    let initial = vault.repo.history_index("default").unwrap();
    assert_eq!(initial.iter().map(|entry| entry.id.as_str()).collect::<Vec<_>>(), [&keep.id[..], &target.id[..]]);
    assert_eq!(vault.repo.history_index(&other).unwrap()[0].id, separate.id);
    assert!(vault.repo.record(&other, &target.id).is_err());
    assert!(vault.repo.delete_record(&other, &target.id).is_err());
    assert_eq!(vault.repo.restore("default", &target.id).unwrap(), "Maya");
    vault.repo.delete_record("default", &target.id).unwrap();
    assert!(vault.repo.restore("default", &target.id).is_err());
    assert!(vault.repo.preview_restoration("default", &target.id, vec![0]).is_err());
    let remaining = vault.repo.history_index("default").unwrap();
    assert_eq!(remaining.len(), 1);
    assert_eq!(remaining[0].id, keep.id);
    assert_eq!(remaining[0].position, initial[0].position);
    assert_eq!(vault.repo.restore("default", &keep.id).unwrap(), "Ari");
    assert_eq!(vault.repo.restore(&other, &separate.id).unwrap(), "Jules");
    assert_eq!(vault.repo.mappings("default").unwrap().len(), 2);
    let entries: i64 = vault.repo.0.query_row(
        "SELECT count(*) FROM replacement_occurrences WHERE record_id=?1",
        [&target.id],
        |row| row.get(0),
    ).unwrap();
    assert_eq!(entries, 0);
}

#[test]
fn occurrence_pages_cover_the_review_and_source_limits() {
    use crate::review::{MAX_REVIEW_ITEMS, MAX_SOURCE_BYTES};
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("fixture.vault"));
    let source = format!("{}{}", "X".repeat(MAX_REVIEW_ITEMS), " ".repeat(MAX_SOURCE_BYTES - MAX_REVIEW_ITEMS));
    let approved = (0..MAX_REVIEW_ITEMS).map(|i| entity(&format!("span-{i}"), "X", i, "CUSTOM_FIXTURE")).collect();
    let record = process(&mut vault, "default", &source, approved).unwrap();
    let page = serde_json::to_value(vault.repo.occurrences("default", &record.id, MAX_REVIEW_ITEMS - 1).unwrap()).unwrap();
    assert_eq!(page["count"], MAX_REVIEW_ITEMS);
    assert_eq!(page["items"].as_array().unwrap().len(), 1);
    assert!(page["next"].is_null());
    let all = (0..MAX_REVIEW_ITEMS).collect();
    assert_eq!(vault.repo.preview_restoration("default", &record.id, all).unwrap(), source);
    vault.repo.clear_history("default").unwrap();
    assert!(vault.repo.preview_restoration("default", &record.id, vec![0]).is_err());
    assert_eq!(vault.repo.mappings("default").unwrap().len(), 1);
}

#[test]
fn repeated_names_can_pool_or_keep_explicitly_distinct_occurrence_tokens() {
    use crate::identity_links::{confirmed_links, propose_identity_links, tests::occurrence};
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("fixture.vault"));
    let source = "Alex Vale met Alex Vale.";
    let approved = (0..2).map(|i| occurrence(source, "Alex Vale", i, "PERSON")).collect::<Vec<_>>();
    let pooled = process(&mut vault, "default", source, approved.clone()).unwrap();
    assert_eq!(pooled.text, "PERSON_001 met PERSON_001.");
    assert_eq!(vault.repo.preview_restoration("default", &pooled.id, vec![1]).unwrap(), "PERSON_001 met Alex Vale.");
    let split = propose_identity_links(source.into(), approved.clone(), None).unwrap();
    let links = confirmed_links(source, "default", &approved, &[split[0].id.clone()]).unwrap();
    let record = vault.repo.process_linked("default", source.into(), approved, None, links).unwrap();
    assert_eq!(record.text, "PERSON_002 met PERSON_003.");
    let page = serde_json::to_value(vault.repo.occurrences("default", &record.id, 0).unwrap()).unwrap();
    for entry in page["items"].as_array().unwrap() {
        assert!(entry["historical_mapping_id"].is_null());
        assert!(entry["group_ordinal"].is_null());
    }
    assert_eq!(vault.repo.preview_restoration("default", &record.id, vec![0]).unwrap(), "Alex Vale met PERSON_003.");
}

#[test]
fn occurrence_commit_failure_and_reset_leave_no_partial_history() {
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("fixture.vault"));
    vault.repo.0.execute_batch("CREATE TEMP TRIGGER bad_ledger_commit AFTER INSERT ON replacement_occurrences
        BEGIN UPDATE replacement_occurrences SET group_ordinal=99 WHERE record_id=NEW.record_id; END;").unwrap();
    let source = "Fictional Fixture";
    let rows = vec![entity("full", source, 0, "PERSON")];
    assert!(process(&mut vault, "default", source, rows.clone()).is_err());
    assert!(vault.repo.records("default").unwrap().is_empty());
    assert!(vault.repo.mappings("default").unwrap().is_empty());
    vault.repo.0.execute("DROP TRIGGER bad_ledger_commit", []).unwrap();
    let pages: i64 = vault.repo.0.pragma_query_value(None, "page_count", |row| row.get(0)).unwrap();
    vault.repo.0.pragma_update(None, "max_page_count", pages).unwrap();
    let large_source = format!("{source}{}", " ".repeat(300_000));
    assert!(process(&mut vault, "default", &large_source, rows.clone()).is_err());
    assert!(vault.repo.records("default").unwrap().is_empty());
    assert!(vault.repo.mappings("default").unwrap().is_empty());
    vault.repo.0.pragma_update(None, "max_page_count", 1_000_000).unwrap();
    let record = process(&mut vault, "default", source, rows).unwrap();
    assert_eq!(record.text, "PERSON_001");
    vault.repo.reset().unwrap();
    assert!(vault.repo.occurrences("default", &record.id, 0).is_err());
    vault.verify_integrity().unwrap();
}

#[cfg(target_os = "linux")]
#[test]
fn denied_bootstrap_write_and_failed_commit_keep_existing_vault() {
    use std::os::unix::fs::PermissionsExt;

    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("fixture.vault");
    let mut vault = fresh(&path);
    let record = process(&mut vault, "default", "Fictional Example",
                         vec![entity("first", "Fictional Example", 0, "PERSON")]).unwrap();
    let bootstrap = fs::read(&path).unwrap();
    let permissions = root.path().metadata().unwrap().permissions();
    fs::set_permissions(root.path(), fs::Permissions::from_mode(0o500)).unwrap();
    let error = vault.change_protection(Mode::Passphrase, CHANGED_PASSPHRASE);
    fs::set_permissions(root.path(), permissions).unwrap();
    assert!(error.is_err());
    assert_eq!(fs::read(&path).unwrap(), bootstrap);
    {
        let tx = vault.repo.0.transaction().unwrap();
        tx.pragma_update(None, "defer_foreign_keys", "ON").unwrap();
        tx.execute("UPDATE processing_history SET project_id='fixture-missing-project'", []).unwrap();
        assert!(tx.commit().is_err());
    }
    drop(vault);
    assert!(reopen(&path, CHANGED_PASSPHRASE).is_err());
    let vault = reopen(&path, PASSPHRASE).unwrap();
    vault.verify_integrity().unwrap();
    assert_eq!(vault.repo.restore("default", &record.id).unwrap(), "Fictional Example");
}

#[test]
fn randomized_reviewed_unicode_occurrences_restore_after_reopen() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("randomized-occurrences.vault");
    let mut vault = fresh(&path);
    let mut state = 7_303_u64;
    let words = ["Mira", "نور", "A\u{301}lex", "Iñés", "نُور", "Aïcha"];
    let separators = [" · ", " — ", " 💠 ", "\n", " | ", "؛ "];
    let mut saved = Vec::new();
    for document in 0..24 {
        let mut source = format!("Case {document} PERSON_001 ");
        let mut reviewed = Vec::new();
        for step in 0..(4 + document % 5) {
            state = state.wrapping_mul(6_364_136_223_846_793_005).wrapping_add(1);
            let word = words[((state >> 33) as usize) % words.len()];
            let separator = separators[((state >> 25) as usize) % separators.len()];
            let start = source.chars().count();
            source.push_str(word);
            source.push_str(separator);
            reviewed.push(entity(&format!("span-{step}"), word, start, "PERSON"));
        }
        let record = process(&mut vault, "default", &source, reviewed).unwrap();
        assert!(record.text.contains("PERSON_001"));
        saved.push((source, record.id, record.count));
    }
    drop(vault);
    let reopened = reopen(&path, PASSPHRASE).unwrap();
    for (source, id, count) in saved {
        assert_eq!(reopened.repo.restore("default", &id).unwrap(), source);
        let selections = (0..count).rev().collect();
        assert_eq!(reopened.repo.preview_restoration("default", &id, selections).unwrap(), source);
    }
}

#[test]
fn document_pseudonyms_update_linked_mentions_and_keep_prior_exports_restorable() {
    use crate::export_review::ReviewExports;
    use crate::identity_links::{confirmed_links, propose_identity_links, tests::occurrence};
    use std::collections::HashMap;

    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("document.vault");
    let mut vault = fresh(&path);
    let source = "🧪 Mira Vale met Jules Vale.\nMira Vale returned the blue ledger. Mira filed it.";
    let mut approved = vec![
        occurrence(source, "Mira Vale", 0, "PERSON"),
        occurrence(source, "Jules Vale", 0, "PERSON"),
        occurrence(source, "Mira Vale", 1, "PERSON"),
        occurrence(source, "Mira", 2, "GIVEN_NAME"),
    ];
    let proposals = propose_identity_links(source.into(), approved.clone(), None).unwrap();
    let confirmed = vec![proposals.iter().find(|proposal| !proposal.separate).unwrap().id.clone()];
    let links = confirmed_links(source, "default", &approved, &confirmed).unwrap();
    let original = vault.repo.process_linked("default", source.into(), approved.clone(), None, links).unwrap();
    assert_eq!(original.text, "🧪 PERSON_001 met PERSON_002.\nPERSON_001 returned the blue ledger. PERSON_001 filed it.");

    approved.insert(3, occurrence(source, "blue ledger", 0, "INDIRECT_IDENTIFIER"));
    let edits = HashMap::from([
        (approved[2].id.clone(), " Rowan Quinn ".into()),
        (approved[3].id.clone(), "Project Lantern".into()),
    ]);
    let exports = ReviewExports::default();
    let revision = exports.revision().unwrap();
    let edited = exports.process(revision, || {
        let links = confirmed_links(source, "default", &approved, &confirmed)?;
        vault.repo.process_with_pseudonyms("default", source.into(), approved.clone(), None, links, edits)
    }).unwrap();
    let edited_id = &edited.record.id;
    let export = exports.preview(edited_id).unwrap();
    assert_eq!(export.record.text, "🧪 Rowan Quinn met PERSON_002.\nRowan Quinn returned the Project Lantern. Rowan Quinn filed it.");
    assert_eq!(export.record.export_replacements.iter().map(|replacement| replacement.replacement.as_str()).collect::<Vec<_>>(),
        ["Rowan Quinn", "PERSON_002", "Rowan Quinn", "Project Lantern", "Rowan Quinn"]);
    assert!(!export.verification.needs_confirmation());
    assert_eq!(vault.repo.history_export_text("default", edited_id).unwrap(),
        "🧪 [Rowan Quinn] met [PERSON_002].\n[Rowan Quinn] returned the [Project Lantern]. [Rowan Quinn] filed it.");

    let links = confirmed_links(source, "default", &approved, &confirmed).unwrap();
    let conflicting = HashMap::from([(approved[0].id.clone(), "PERSON_002".into())]);
    let attempt = exports.process(revision, || {
        vault.repo.process_with_pseudonyms("default", source.into(), approved, None, links, conflicting)
    });
    assert!(matches!(attempt, Err(error) if error.contains("separate identities")));
    assert!(exports.preview(edited_id).is_ok());
    assert_eq!(vault.repo.records("default").unwrap().len(), 2);
    let mappings = vault.repo.mappings("default").unwrap();
    assert!(mappings.iter().any(|mapping| mapping.original == "Mira Vale" && mapping.pseudonym == "PERSON_001"));
    assert!(mappings.iter().all(|mapping| mapping.pseudonym != "Rowan Quinn"));
    drop(vault);

    let reopened = reopen(&path, PASSPHRASE).unwrap();
    for (id, count) in [(&original.id, 4), (edited_id, 5)] {
        assert_eq!(reopened.repo.restore("default", id).unwrap(), source);
        assert_eq!(reopened.repo.preview_restoration("default", id, (0..count).collect()).unwrap(), source);
    }
    let page = serde_json::to_value(reopened.repo.occurrences("default", edited_id, 0).unwrap()).unwrap();
    assert_eq!(page["items"][0]["document_token"], true);
}

#[test]
fn document_pseudonyms_can_edit_one_of_two_explicitly_separate_homonyms() {
    use crate::identity_links::{confirmed_links, propose_identity_links, tests::occurrence};
    use std::collections::HashMap;

    let directory = tempfile::tempdir().unwrap();
    let mut vault = fresh(&directory.path().join("homonyms.vault"));
    let source = "Alex Reed called a different Alex Reed.";
    let approved = (0..2).map(|index| occurrence(source, "Alex Reed", index, "PERSON")).collect::<Vec<_>>();
    let proposals = propose_identity_links(source.into(), approved.clone(), None).unwrap();
    let links = confirmed_links(source, "default", &approved, &[proposals[0].id.clone()]).unwrap();
    let edited = vault.repo.process_with_pseudonyms("default", source.into(), approved.clone(), None, links,
        HashMap::from([(approved[1].id.clone(), "Robin Field".into())])).unwrap();
    assert_eq!(edited.record.text, "PERSON_001 called a different Robin Field.");
    assert_eq!(vault.repo.preview_restoration("default", &edited.record.id, vec![0, 1]).unwrap(), source);
}

#[test]
fn imported_exact_association_checks_complete_project_text_and_keeps_original_spellings() {
    let directory = tempfile::tempdir().unwrap();
    let mut vault = fresh(&directory.path().join("association.vault"));
    let source = "🧪 Mira Vale met MIRA VALE. Mira Vale.";
    let first = entity("first", "Mira Vale", 2, "PERSON");
    let second_start = source[..source.find("MIRA VALE").unwrap()].chars().count();
    let second = entity("second", "MIRA VALE", second_start, "PERSON");
    let one = process(&mut vault, "default", source, vec![first.clone(), second.clone()]).unwrap();
    let two = process(&mut vault, "default", source, vec![first, second]).unwrap();
    let (exported, verification) = vault.repo.history_export("default", &one.id).unwrap();
    assert_eq!(verification.unwrap().exact, 1);
    for mapping in vault.repo.mappings("default").unwrap() {
        vault.repo.delete_mapping("default", &mapping.id).unwrap();
    }
    let plan = crate::protection::restoration_plan(&vault.repo, "default", &exported, "exact", None).unwrap();
    assert_eq!(plan.matches, [two.id, one.id.clone()]);
    let plan = crate::protection::restoration_plan(&vault.repo, "default", &exported, "exact", Some(&one.id)).unwrap();
    assert_eq!(plan.occurrences.iter().map(|item| item.replacement.as_str()).collect::<Vec<_>>(), ["Mira Vale", "MIRA VALE"]);
    let fingerprint = plan.fingerprint.clone();
    let remaining = plan.occurrences[0].text.clone();
    let restored = crate::protection::apply_restoration(&exported, plan, &fingerprint, vec![1]).unwrap();
    assert_eq!(restored.text, format!("🧪 {remaining} met MIRA VALE. Mira Vale."));
    let modified = exported.clone() + ".";
    let modified_plan = crate::protection::restoration_plan(
        &vault.repo, "default", &modified, "exact", Some(&one.id),
    ).unwrap();
    assert!(crate::protection::apply_restoration(&modified, modified_plan, &fingerprint, vec![1]).is_err());
    assert!(crate::protection::restoration_plan(&vault.repo, "default", &(exported.clone() + "."), "exact", None).unwrap().matches.is_empty());
    let other = vault.repo.create_project("Fictional Other".into()).unwrap();
    assert!(crate::protection::restoration_plan(&vault.repo, &other, &exported, "exact", None).unwrap().matches.is_empty());
    vault.repo.clear_history("default").unwrap();
    assert!(crate::protection::restoration_plan(&vault.repo, "default", &exported, "exact", None).unwrap().matches.is_empty());
}


#[test]
fn post_commit_bootstrap_sync_warning_keeps_generation_reopenable() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("fixture.vault");
    FAIL_BOOTSTRAP_SYNC.set(true);
    let vault = fresh(&path);
    assert!(!vault.bootstrap_synced);
    let expected = inspect(&path).unwrap();
    drop(vault);
    let reopened = Vault::open(path, expected, PASSPHRASE, false, Mode::Passphrase);
    assert!(reopened.is_ok());
}

#[test]
#[ignore = "timing fixture with 100 near-limit records"]
fn benchmark_exact_history_discovery() {
    let temp = tempfile::tempdir().unwrap();
    let mut vault = fresh(&temp.path().join("history-timing.vault"));
    let text = format!("Mira {}", "fictional ".repeat(48_000));
    let record = process(&mut vault, "default", &text, vec![entity("mira", "Mira", 0, "PERSON")]).unwrap();
    let reviewed = vault.repo.history_document("default", &record.id).unwrap().0.text;
    let mut count = 1;
    for target in [1, 20, 100] {
        while count < target {
            let other = format!("{} {count}", text);
            process(&mut vault, "default", &other, vec![entity("mira", "Mira", 0, "PERSON")]).unwrap();
            count += 1;
        }
        let started = std::time::Instant::now();
        let matches = protection::restoration_plan(&vault.repo, "default", &reviewed, "exact", None).unwrap();
        let search = started.elapsed();
        let started = std::time::Instant::now();
        let selected = protection::restoration_plan(&vault.repo, "default", &reviewed, "exact", Some(&record.id)).unwrap();
        let direct = started.elapsed();
        assert_eq!(matches.matches, vec![record.id.clone()]);
        assert_eq!(selected.matches, matches.matches);
        assert_eq!(selected.occurrences.len(), 1);
        eprintln!("{count} historical bodies of about {} bytes: discovery {search:?}, selected {direct:?}", text.len());
    }
}
