use crate::export_review::{Preview, ReviewExports, verify_preview};
use crate::identity_links::{LinkedMentions, confirmed_links};
use crate::protection::{CATEGORIES, next_token, process_document};
use crate::review::{ReviewedEntity, validate_spans};

const SEED: u64 = 0x56e1_2026_1129_0006;

fn next(state: &mut u64) -> usize {
    *state ^= *state << 13;
    *state ^= *state >> 7;
    *state ^= *state << 17;
    (*state >> 32) as usize
}

#[test]
fn reviewed_unicode_offsets_match_an_independent_reference_for_500_seeded_documents() {
    let atoms = ["é", "e\u{301}", "👩‍🔬", "👨‍👩‍👧‍👦", "مُ", "\u{200f}س", "東京", "😀", "\n", ", ", "א"];
    let mut state = SEED;
    for case in 0..500 {
        let mut source = String::new();
        let mut reference = String::new();
        let mut approved = Vec::new();
        for index in 0..(5 + next(&mut state) % 35) {
            let gap = atoms[next(&mut state) % atoms.len()];
            source.push_str(gap);
            reference.push_str(gap);
            if next(&mut state) % 3 == 0 {
                continue;
            }
            let spelling = format!("X{case}-{index}{}", atoms[next(&mut state) % 8]);
            let start = source.chars().count();
            source.push_str(&spelling);
            approved.push(ReviewedEntity {
                id: index.to_string(),
                entity_type: "PERSON".into(),
                start,
                end: source.chars().count(),
                text: spelling,
            });
            reference.push_str(&format!("PERSON_{:03}", approved.len()));
        }
        approved.reverse(); // Transport can submit items in review order.
        let valid = validate_spans(&source, approved.clone()).unwrap();
        let result = process_document(&source, &valid, &LinkedMentions::default()).unwrap();
        assert_eq!(result.text, reference, "seed {SEED:x}, case {case}");
        assert_eq!(result.count, valid.len());
        assert_eq!(verify_preview(&source, &result).unwrap().exact, 0);
        if let Some(item) = approved.first().cloned() {
            approved.push(ReviewedEntity { id: "overlap".into(), ..item });
            assert!(validate_spans(&source, approved).is_err(), "case {case}");
        }
    }
}

#[test]
fn all_builtin_taxonomy_categories_aliases_and_allowed_custom_codes_are_manual() {
    let mut source = String::new();
    let mut spans = Vec::new();
    let mut expected = String::new();
    for (index, (code, prefix)) in CATEGORIES.iter().map(|value| (value.code.as_str(), value.prefix.as_str()))
        .chain([("CUSTOM_ROOM_CODE", "CUSTOM_ROOM_CODE"), ("PER", "PERSON")]).enumerate()
    {
        let start = source.chars().count();
        let text = format!("Fixture {index}™");
        source.push_str(&text);
        spans.push(ReviewedEntity {
            id: format!("manual-{index}"), entity_type: code.into(), text, start, end: source.chars().count(),
        });
        let serial = if code == "PER" { 2 } else { 1 };
        expected.push_str(&format!("{prefix}_{serial:03}"));
    }
    let spans = validate_spans(&source, spans).unwrap();
    assert_eq!(process_document(&source, &spans, &LinkedMentions::default()).unwrap().text, expected);
}

#[test]
fn stale_links_and_preview_authorization_fail_closed() {
    let source = "😀 Morgan Example saw Morgan Example. Morgan Example.";
    let value = "Morgan Example";
    let first = crate::identity_links::tests::occurrence(source, value, 0, "PERSON");
    let second = crate::identity_links::tests::occurrence(source, value, 1, "PERSON");
    let proposals = crate::identity_links::propose_identity_links(
        source.into(), vec![first.clone(), second.clone()], None).unwrap();
    let approved = validate_spans(source, vec![first, second]).unwrap();
    let ids = [proposals[0].id.clone()];
    assert!(confirmed_links(source, "another-project", &approved, &ids).is_err());
    let links = confirmed_links(source, "default", &approved, &ids).unwrap();
    let record = process_document(source, &approved, &links).unwrap();
    assert_eq!(record.text, "😀 PERSON_001 saw PERSON_002. Morgan Example.");
    let report = verify_preview(source, &record).unwrap();
    assert_eq!(report.exact, 1);
    assert_eq!(&record.text[report.offsets_utf8[0]..], "Morgan Example.");
    let exports = ReviewExports::default();
    let revision = exports.revision().unwrap();
    let id = record.id.clone();
    exports.process(revision, || Ok(Preview { record: record.clone(), verification: report })).unwrap();
    exports.while_current(&id, || Ok(())).unwrap();
    exports.invalidate(None).unwrap();
    assert!(exports.while_current::<()>(&id, || panic!("stale work must not run")).is_err());
    assert!(exports.process(revision, || Ok(Preview {
        verification: verify_preview(source, &record).unwrap(), record,
    })).is_err());
}

#[test]
fn literal_prefix_collisions_and_counter_exhaustion_are_deterministic() {
    assert_eq!(next_token(0, "PERSON", "PERSON_0010 PERSON_002").unwrap(), (3, "PERSON_003".into()));
    assert!(next_token(i64::MAX, "PERSON", "").is_err());
    let span = ReviewedEntity { id: "x".repeat(129), entity_type: "PERSON".into(),
        text: "a".into(), start: 0, end: 1 };
    assert!(validate_spans("a", vec![span]).is_err());
    assert!(validate_spans("a\0b", vec![]).is_err());
}

#[cfg(target_os = "linux")]
pub(crate) fn crash_checkpoint(name: &str) {
    if std::env::var("VEIL_FIXTURE_CRASH_CHECKPOINT").as_deref() != Ok(name) {
        return;
    }
    let barrier = std::env::var_os("VEIL_FIXTURE_CRASH_BARRIER").expect("fixture barrier");
    std::fs::write(barrier, []).expect("publish fixture barrier");
    loop {
        std::thread::park();
    }
}

#[cfg(target_os = "linux")]
pub(crate) fn fixture_at(test: &str, stage: &str, root: &std::path::Path) -> std::process::Command {
    use std::process::{Command, Stdio};
    let mut command = Command::new(std::env::current_exe().unwrap());
    command.args(["--exact", test, "--include-ignored"])
        .env("VEIL_FIXTURE_CRASH_CHECKPOINT", stage)
        .env("VEIL_FIXTURE_CRASH_BARRIER", root.join("barrier"))
        .env("VEIL_FIXTURE_CRASH_ROOT", root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    command
}

#[cfg(target_os = "linux")]
pub(crate) fn kill_fixture_at(test: &str, stage: &str, root: &std::path::Path) {
    use std::time::{Duration, Instant};
    let barrier = root.join("barrier");
    let mut child = fixture_at(test, stage, root).spawn().unwrap();
    let deadline = Instant::now() + Duration::from_secs(15);
    let found = loop {
        if barrier.exists() {
            break true;
        }
        if Instant::now() >= deadline || child.try_wait().unwrap().is_some() {
            break false;
        }
        std::thread::sleep(Duration::from_millis(10));
    };
    let _ = child.kill();
    let status = child.wait().unwrap();
    assert!(found, "fixture child failed to reach {stage}: {status}");
    use std::os::unix::process::ExitStatusExt;
    assert_eq!(status.signal(), Some(libc::SIGKILL));
    std::fs::remove_file(barrier).unwrap();
}

#[cfg(target_os = "linux")]
#[test]
fn interrupted_export_and_rename_failure_preserve_the_prior_destination() {
    use crate::protection::{publish_output, save_output};
    use std::fs;
    use std::path::PathBuf;

    const OLD: &[u8] = b"old synthetic result";
    const NEW: &[u8] = b"new synthetic result";
    if let Some(root) = std::env::var_os("VEIL_FIXTURE_CRASH_ROOT") {
        let path = PathBuf::from(root).join("export.txt");
        save_output(&path, NEW, &crate::docx::DocxState::default(), |pending| {
            publish_output(pending, &path)
        }).unwrap();
        return;
    }
    let root = tempfile::tempdir().unwrap();
    let path = root.path().join("export.txt");
    for stage in ["export-pre-rename", "export-post-rename"] {
        fs::write(&path, OLD).unwrap();
        kill_fixture_at(
            "foundation_tests::interrupted_export_and_rename_failure_preserve_the_prior_destination",
            stage, root.path(),
        );
        let expected = if stage == "export-pre-rename" { OLD } else { NEW };
        assert_eq!(fs::read(&path).unwrap(), expected);
    }
    let directory = root.path().join("destination.txt");
    fs::create_dir(&directory).unwrap();
    fs::write(directory.join("preserve"), OLD).unwrap();
    assert!(save_output(&directory, NEW, &crate::docx::DocxState::default(),
                        |pending| publish_output(pending, &directory)).is_err());
    assert_eq!(fs::read(directory.join("preserve")).unwrap(), OLD);
}
