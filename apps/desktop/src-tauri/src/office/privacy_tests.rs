use super::*;
use crate::office::privacy::{
    Identity, Mode, Publish, Replacement, Review, Source, Span, unpack_text,
};

struct EmployeeClient {
    pairing: Pairing,
    session: Zeroizing<String>,
}

impl EmployeeClient {
    fn work(&self, operation: Operation, body: Option<&[u8]>) -> Result<Transfer, String> {
        self.pairing.work(self.session.clone(), operation, body)
    }

    fn upload(&self, project: &str, text: &str) -> Source {
        let file = upload_file(project, None, "fictional.txt", text.as_bytes());
        let result = self
            .work(Operation::Upload { file }, Some(text.as_bytes()))
            .unwrap();
        let Output::Uploaded { id, revision } = result.output else {
            panic!("expected a document")
        };
        Source {
            id,
            revision,
            version: 1,
        }
    }

    fn publish(&self, source: &Source, review: Review) -> Result<Transfer, String> {
        let (header, body) = publication(source, review);
        let review = self.confirm_preview(header, &body)?;
        self.work(Operation::Publish { review }, Some(&body))
    }

    fn confirm_preview(&self, mut review: Publish, body: &[u8]) -> Result<Publish, String> {
        review.preview = true;
        let response = self.work(Operation::Publish { review: review.clone() }, Some(body))?;
        let Output::PublicationPreview { confirmation, .. } = response.output else {
            return Err("Expected Office publication preview".into());
        };
        review.preview = false;
        review.confirmation = Some(confirmation);
        Ok(review)
    }

    fn processed(&self, source: &Source) -> String {
        unpack_text(
            self.work(
                Operation::Download {
                    id: source.id.clone(),
                    revision: source.revision,
                    kind: FileKind::Processed,
                },
                None,
            )
            .unwrap(),
        )
        .unwrap()
    }

    fn restore(&self, source: &Source) -> Result<String, String> {
        unpack_text(self.work(
            Operation::Restore {
                id: source.id.clone(),
                revision: source.revision,
            },
            None,
        )?)
    }

    fn matches(&self, source: &Source, span: Span) -> Vec<String> {
        let result = self
            .work(
                Operation::IdentityCandidates {
                    source: source.clone(),
                    span,
                },
                None,
            )
            .unwrap();
        let Output::IdentityCandidates { tokens, .. } = result.output else {
            panic!("expected project matches")
        };
        tokens
    }
}

fn publication(source: &Source, review: Review) -> (Publish, Vec<u8>) {
    let body = serde_json::to_vec(&review).unwrap();
    let header = Publish {
        source: source.clone(),
        request_id: uuid::Uuid::new_v4(),
        length: body.len(),
        sha256: sha(&body),
        preview: false,
        confirmation: None,
    };
    (header, body)
}

fn employee(host: &Host, role: Role, name: &str) -> EmployeeClient {
    let pairing = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    let (_, invitation) = host.invite_as(role).unwrap();
    let session = connect(&pairing, register(&invitation, name));
    EmployeeClient { pairing, session }
}

fn project(admin: &EmployeeClient, client: &str, name: &str) -> String {
    let project = saved(
        admin
            .work(
                Operation::CreateProject {
                    client: client.into(),
                    name: name.into(),
                },
                None,
            )
            .unwrap(),
    );
    let grants = vec![
        Permission::ViewOriginal,
        Permission::ViewProcessed,
        Permission::EditDocument,
    ];
    for (username, permissions) in [
        ("writer", grants.clone()),
        ("second", grants),
        ("reviewer", vec![Permission::ViewProcessed]),
        (
            "restorer",
            vec![Permission::ViewProcessed, Permission::RestoreIdentity],
        ),
    ] {
        admin
            .work(
                Operation::Assign {
                    project: project.clone(),
                    username: username.into(),
                    expected: None,
                    permissions: Some(permissions),
                },
                None,
            )
            .unwrap();
    }
    project
}

fn occurrence(text: &str, value: &str, index: usize, category: &str) -> Span {
    let (byte, _) = text.match_indices(value).nth(index).unwrap();
    let start = text[..byte].chars().count();
    Span {
        start,
        end: start + value.chars().count(),
        category: category.into(),
    }
}

fn pseudonyms(replacements: Vec<(Span, Identity)>) -> Review {
    Review {
        mode: Mode::Pseudonymize,
        replacements: replacements
            .into_iter()
            .map(|(span, identity)| Replacement {
                span,
                identity: Some(identity),
            })
            .collect(),
    }
}

#[test]
fn shared_pseudonyms_and_restoration_work_across_independent_tls_clients() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("office/bootstrap.v1");
    let host = Host::start(listener(), setup(&path)).unwrap();
    let pairing = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    let admin = EmployeeClient {
        session: connect(&pairing, login("admin", ADMIN)),
        pairing,
    };
    let writer = employee(&host, Role::Member, "writer");
    let second = employee(&host, Role::Member, "second");
    let reviewer = employee(&host, Role::Reviewer, "reviewer");
    let restorer = employee(&host, Role::Member, "restorer");
    let client = saved(
        admin
            .work(
                Operation::CreateClient {
                    name: "Example Client".into(),
                },
                None,
            )
            .unwrap(),
    );
    let matter = project(&admin, &client, "Shared project");
    let unrelated = project(&admin, &client, "Unrelated project");

    let original = "🌱 Maya Chen. Maya Chen. Literal PERSON_001.";
    let a = writer.upload(&matter, original);
    assert_eq!(
        unpack_text(
            writer
                .work(Operation::AnalysisSource { source: a.clone() }, None)
                .unwrap()
        )
        .unwrap(),
        original
    );
    assert!(
        reviewer
            .work(Operation::AnalysisSource { source: a.clone() }, None)
            .is_err()
    );
    assert!(
        admin
            .work(Operation::AnalysisSource { source: a.clone() }, None)
            .is_err()
    );
    let name = || occurrence(original, "Maya Chen", 0, "PERSON");
    let (header, body) = publication(
        &a,
        pseudonyms(vec![
            (
                occurrence(original, "Maya Chen", 1, "PERSON"),
                Identity::Earlier {
                    start: name().start,
                },
            ),
            (name(), Identity::New),
        ]),
    );
    assert!(
        reviewer
            .work(
                Operation::Publish {
                    review: header.clone()
                },
                Some(&body)
            )
            .is_err()
    );
    let mut corrupt = body.clone();
    corrupt[0] = b'!';
    assert!(
        writer
            .work(
                Operation::Publish {
                    review: header.clone()
                },
                Some(&corrupt)
            )
            .is_err()
    );
    assert!(
        reviewer
            .work(
                Operation::Download {
                    id: a.id.clone(),
                    revision: 1,
                    kind: FileKind::Processed
                },
                None
            )
            .is_err()
    );
    assert!(writer.work(Operation::Publish { review: header.clone() }, Some(&body)).is_err());
    let header = writer.confirm_preview(header, &body).unwrap();
    writer
        .work(
            Operation::Publish {
                review: header.clone(),
            },
            Some(&body),
        )
        .unwrap();
    writer
        .work(Operation::Publish { review: header }, Some(&body))
        .unwrap();
    assert_eq!(
        reviewer.processed(&a),
        "🌱 [PERSON_001]. [PERSON_001]. Literal PERSON_001."
    );
    assert!(reviewer.restore(&a).is_err());
    assert!(writer.restore(&a).is_err());
    assert!(admin.restore(&a).is_err());
    assert_eq!(restorer.restore(&a).unwrap(), original);
    assert!(
        matches!(reviewer.work(Operation::History { id: a.id.clone(), offset: 0 }, None).unwrap().output,
        Output::History { revisions, .. } if revisions.len() == 1 && revisions[0].processed
            && !revisions[0].original && !revisions[0].restorable && revisions[0].author.is_none())
    );
    assert!(
        matches!(restorer.work(Operation::History { id: a.id.clone(), offset: 0 }, None).unwrap().output,
        Output::History { revisions, .. } if revisions[0].restorable && !revisions[0].original)
    );

    let other = "M. Chen met Maya Chen.";
    let b = second.upload(&matter, other);
    let short = || occurrence(other, "M. Chen", 0, "PERSON");
    let long = || occurrence(other, "Maya Chen", 0, "PERSON");
    let existing = |token: &str| Identity::Existing {
        token: token.into(),
    };
    assert_eq!(second.matches(&b, long()), ["PERSON_001"]);
    assert!(
        reviewer
            .work(
                Operation::IdentityCandidates {
                    source: b.clone(),
                    span: long()
                },
                None
            )
            .is_err()
    );
    assert!(second.matches(&b, short()).is_empty());
    second
        .publish(
            &b,
            pseudonyms(vec![
                (short(), existing("PERSON_001")),
                (long(), Identity::New),
            ]),
        )
        .unwrap();
    assert_eq!(reviewer.processed(&b), "[PERSON_001] met [PERSON_002].");
    assert!(
        matches!(second.publish(&b, pseudonyms(vec![(long(), Identity::New)])),
        Err(error) if error.contains("changed"))
    );
    let corrected = Source {
        version: 2,
        ..b.clone()
    };
    assert_eq!(second.matches(&corrected, short()), ["PERSON_001"]);
    second
        .publish(
            &corrected,
            pseudonyms(vec![
                (short(), Identity::New),
                (long(), existing("PERSON_002")),
            ]),
        )
        .unwrap();
    assert_eq!(reviewer.processed(&b), "[PERSON_003] met [PERSON_002].");
    assert_eq!(restorer.restore(&b).unwrap(), other);
    assert_eq!(
        second.matches(
            &Source {
                version: 3,
                ..b.clone()
            },
            short()
        ),
        ["PERSON_003"]
    );

    let c = second.upload(&unrelated, other);
    assert!(second.matches(&c, long()).is_empty());
    assert!(
        second
            .publish(&c, pseudonyms(vec![(long(), existing("PERSON_002"))]))
            .is_err()
    );
    second
        .publish(&c, pseudonyms(vec![(long(), Identity::New)]))
        .unwrap();
    assert_eq!(reviewer.processed(&c), "M. Chen met [PERSON_001].");

    let d = writer.upload(&matter, "Avery Example.");
    let e = second.upload(&matter, "Jordan Example.");
    // Both previews reserve the same next token in rolled-back transactions.
    // Race their commits and require the loser to review a fresh preview.
    let new_person = |name: &str| {
        pseudonyms(vec![(occurrence(&format!("{name}."), name, 0, "PERSON"), Identity::New)])
    };
    let (left, left_body) = publication(&d, new_person("Avery Example"));
    let (right, right_body) = publication(&e, new_person("Jordan Example"));
    let left = writer.confirm_preview(left, &left_body).unwrap();
    let right = second.confirm_preview(right, &right_body).unwrap();
    let (a_result, b_result) = thread::scope(|scope| {
        let a = scope.spawn(|| writer.work(Operation::Publish { review: left }, Some(&left_body)));
        let b = scope.spawn(|| second.work(Operation::Publish { review: right }, Some(&right_body)));
        (a.join().unwrap(), b.join().unwrap())
    });
    let (error, client, source, name) = match (a_result, b_result) {
        (Ok(_), Err(error)) => (error, &second, &e, "Jordan Example"),
        (Err(error), Ok(_)) => (error, &writer, &d, "Avery Example"),
        _ => panic!("exactly one competing preview must commit"),
    };
    assert_eq!(error, "The Office processed copy changed. Generate a new preview.");
    client.publish(source, new_person(name)).unwrap();
    let mut tokens = [reviewer.processed(&d), reviewer.processed(&e)];
    tokens.sort();
    assert_eq!(tokens, ["[PERSON_004].", "[PERSON_005]."]);

    let f = writer.upload(&matter, "Alex Example.");
    writer
        .publish(
            &f,
            Review {
                mode: Mode::Anonymize,
                replacements: vec![Replacement {
                    span: occurrence("Alex Example.", "Alex Example", 0, "PERSON"),
                    identity: None,
                }],
            },
        )
        .unwrap();
    assert_eq!(reviewer.processed(&f), "[PERSON].");
    assert!(restorer.restore(&f).is_err());
    assert!(
        writer
            .matches(
                &Source { version: 2, ..f },
                occurrence("Alex Example.", "Alex Example", 0, "PERSON")
            )
            .is_empty()
    );

    let address = host.pairing.address;
    drop(host);
    let _host = Host::start(
        network::listener(address).unwrap(),
        Store::open(&path, ADMIN).unwrap(),
    )
    .unwrap();
    let reviewer = EmployeeClient {
        session: connect(&reviewer.pairing, login("reviewer", MEMBER)),
        pairing: reviewer.pairing,
    };
    assert_eq!(reviewer.processed(&b), "[PERSON_003] met [PERSON_002].");
}

#[test]
#[ignore = "requires the local Python engine and English recognizers"]
fn authorized_office_snapshot_runs_through_local_engine_before_publication() {
    let temp = tempfile::tempdir().unwrap();
    let host = Host::start(listener(), setup(&temp.path().join("office/bootstrap.v1"))).unwrap();
    let pairing = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    let admin = EmployeeClient {
        session: connect(&pairing, login("admin", ADMIN)),
        pairing,
    };
    let writer = employee(&host, Role::Member, "writer");
    let _second = employee(&host, Role::Member, "second");
    let reviewer = employee(&host, Role::Reviewer, "reviewer");
    let restorer = employee(&host, Role::Member, "restorer");
    let client = saved(
        admin
            .work(
                Operation::CreateClient {
                    name: "Example Client".into(),
                },
                None,
            )
            .unwrap(),
    );
    let project = project(&admin, &client, "Sample");
    let original = "Fictional patient: Maya Chen. Email maya.chen@example.org.";
    let source = writer.upload(&project, original);
    let text = unpack_text(
        writer
            .work(
                Operation::AnalysisSource {
                    source: source.clone(),
                },
                None,
            )
            .unwrap(),
    )
    .unwrap();
    let local_models = temp.path().join("employee-engine");
    fs::create_dir(&local_models).unwrap();
    let outcome = crate::engine::EngineState::default()
        .detect(
            &local_models,
            text,
            vec!["PERSON".into(), "EMAIL_ADDRESS".into()],
            vec![],
            Default::default(),
            None,
        )
        .unwrap();
    let hits = outcome["detections"].as_array().unwrap();
    let replacements = ["Maya Chen", "maya.chen@example.org"].map(|value| {
        let hit = hits
            .iter()
            .find(|hit| hit["text"] == value)
            .expect("missing fictional detection");
        let span = Span {
            start: hit["start"].as_u64().unwrap() as usize,
            end: hit["end"].as_u64().unwrap() as usize,
            category: hit["entity_type"].as_str().unwrap().into(),
        };
        (span, Identity::New)
    });
    writer
        .publish(&source, pseudonyms(Vec::from(replacements)))
        .unwrap();
    let processed = reviewer.processed(&source);
    assert!(processed.contains("PERSON_001") && processed.contains("EMAIL_001"));
    assert!(!processed.contains("Maya Chen") && !processed.contains("maya.chen@example.org"));
    assert_eq!(restorer.restore(&source).unwrap(), original);
}

#[test]
fn office_extraction_warnings_follow_the_authorized_source() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("office/bootstrap.v1");
    let host = Host::start(listener(), setup(&path)).unwrap();
    let pairing = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    let admin = EmployeeClient {
        session: connect(&pairing, login("admin", ADMIN)),
        pairing,
    };
    let writer = employee(&host, Role::Member, "writer");
    let _second = employee(&host, Role::Member, "second");
    let reviewer = employee(&host, Role::Reviewer, "reviewer");
    let _restorer = employee(&host, Role::Member, "restorer");
    let client = saved(
        admin
            .work(
                Operation::CreateClient {
                    name: "Example Client".into(),
                },
                None,
            )
            .unwrap(),
    );
    let matter = project(&admin, &client, "Shared project");
    let text = "Extracted text";
    let file = upload_file(&matter, None, "sample.pdf", text.as_bytes());
    let expected = vec!["Check the original for scanned pages.".to_owned()];
    let result = host.with_store(|store| {
        store.finish_upload("writer", &file, text.as_bytes(), text, &expected)
    }).unwrap();
    let Output::Uploaded { id, revision } = result else {
        panic!("expected uploaded revision")
    };
    let source = Source { id, revision, version: 1 };
    assert!(reviewer.work(Operation::AnalysisSource { source: source.clone() }, None).is_err());
    let transfer = writer.work(Operation::AnalysisSource { source }, None).unwrap();
    assert!(matches!(&transfer.output, Output::File { warnings, .. } if warnings == &expected));
    assert_eq!(unpack_text(transfer).unwrap(), text);
}
