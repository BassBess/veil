use std::{
    fs, io,
    net::{TcpListener, TcpStream},
    thread,
};

use super::store::{EmployeeAction, Permission, Role};
use zeroize::Zeroizing;

use super::workspace::{FileKind, Kind, Operation, Output, Transfer, Upload, sha};
use super::{
    Action, Client, Office,
    network::{self, Host, Pairing, Reply, Request},
    store::Store,
};

const ADMIN: &str = "AdminDemo247";
const MEMBER: &str = "MemberDemo47";

#[path = "privacy_tests.rs"]
mod privacy_tests;

fn listener() -> TcpListener {
    network::listener(network::local_address("127.0.0.1:0", true).unwrap()).unwrap()
}

fn setup(path: &std::path::Path) -> Store {
    let (cert, key) = network::certificate().unwrap();
    Store::create(
        path,
        "Fictional Office",
        "Morgan Example",
        "admin",
        ADMIN,
        cert,
        key,
    )
    .unwrap()
}

fn register(token: &str, name: &str) -> Request {
    Request::Register {
        invitation: Zeroizing::new(token.into()),
        username: name.into(),
        display_name: "Avery Example".into(),
        password: Zeroizing::new(MEMBER.into()),
    }
}

fn login(name: &str, password: &str) -> Request {
    Request::Login {
        username: name.into(),
        password: Zeroizing::new(password.into()),
    }
}

fn connect(pairing: &Pairing, request: Request) -> Zeroizing<String> {
    match pairing.send(request).unwrap() {
        Reply::SignedIn { session, .. } => session,
        _ => panic!("test sign-in failed"),
    }
}

#[test]
fn device_approval_and_revocation_over_pinned_loopback() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("host/bootstrap.v1");
    let store = setup(&path);
    let listener = listener();
    let host = Host::start(listener, store).unwrap();
    let (code, ids) = host.with_store(|store| {
        store.enable_device_host()?;
        store.change_enrollment(true)?;
        Ok((store.enrollment().unwrap().0.to_owned(), store.devices()?.len()))
    }).unwrap();
    assert_eq!(ids, 0);
    let token = |byte: char| Zeroizing::new(byte.to_string().repeat(43));
    let request = |code: &str, token| Request::RequestDevice {
        code: Zeroizing::new(code.into()), token, name: "Morgan Example".into(), device: "Fictional laptop".into(),
    };
    let pairing = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    assert!(matches!(pairing.send(request("invalid", token('a'))).unwrap(), Reply::Rejected { .. }));
    assert!(matches!(pairing.send(request(&code, token('a'))).unwrap(), Reply::DevicePending));
    assert!(matches!(pairing.send(request(&code, token('b'))).unwrap(), Reply::DevicePending));
    let login_device = |token| Request::LoginDevice { token };
    assert!(matches!(pairing.send(login_device(token('a'))).unwrap(), Reply::DevicePending));
    let devices = host.with_store(|store| store.devices()).unwrap();
    // Match requests by the server record, never by the submitted name.
    host.with_store(|store| store.review_fixture_devices(&code)).unwrap();
    assert_eq!(devices.len(), 2);
    let (identity, session) = match pairing.send(login_device(token('a'))).unwrap() {
        Reply::SignedIn { identity, session } => (identity, session),
        _ => panic!("expected approved device"),
    };
    assert_ne!(identity.username, "admin");
    assert_eq!(identity.role, Role::Member);
    assert!(matches!(pairing.send(Request::Employees { session: session.clone() }).unwrap(), Reply::Rejected { .. }));
    assert!(matches!(pairing.send(login_device(token('b'))).unwrap(), Reply::Rejected { .. }));
    assert!(matches!(pairing.send(request(&code, token('c'))).unwrap(), Reply::Rejected { .. }));
    let second = connect(&pairing, login_device(token('a')));
    assert_ne!(session, second);
    host.with_store(|store| store.revoke_fixture_device()).unwrap();
    for session in [session, second] {
        assert!(matches!(pairing.send(Request::Status { session }).unwrap(), Reply::SessionExpired));
    }
    assert!(matches!(pairing.send(login_device(token('a'))).unwrap(), Reply::Rejected { .. }));
}

fn saved(response: Transfer) -> String {
    match response.output {
        Output::Saved { id } => id,
        _ => panic!("expected saved Office item"),
    }
}

fn upload_file(project: &str, document: Option<(&str, u32)>, name: &str, bytes: &[u8]) -> Upload {
    Upload {
        project: project.into(),
        document: document.map(|(id, _)| id.into()),
        version: document.map(|(_, v)| v),
        transfer: uuid::Uuid::new_v4(),
        name: name.into(),
        length: bytes.len(),
        sha256: sha(bytes),
    }
}

#[test]
fn office_settings_and_audit_are_admin_only_and_persist() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("host/bootstrap.v1");
    let host = Host::start(listener(), setup(&path)).unwrap();
    let pairing = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    let admin = connect(&pairing, login("admin", ADMIN));
    let (_, invitation) = host.invite_as(Role::Member).unwrap();
    let member = connect(&pairing, register(&invitation, "member"));
    let administrative = |operation| pairing.work(admin.clone(), operation, None);
    for operation in [
        Operation::Settings,
        Operation::Activity { before: None },
        Operation::RenameOffice {
            expected: "Fictional Office".into(),
            name: "Denied".into(),
        },
    ] {
        assert!(pairing.work(member.clone(), operation, None).is_err());
    }
    let overview =
        serde_json::to_value(administrative(Operation::Settings).unwrap().output).unwrap();
    assert_eq!(
        overview["overview"]["active_employees"]
            .as_array()
            .unwrap()
            .len(),
        2
    );
    assert!(overview["overview"]["database_bytes"].as_u64().unwrap() > 0);
    assert!(!overview.to_string().contains(member.as_str()));
    assert!(matches!(
        pairing.send(Request::Logout { session: member }).unwrap(),
        Reply::SignedOut
    ));
    let updated = administrative(Operation::RenameOffice {
        expected: "Fictional Office".into(),
        name: "Updated Office".into(),
    })
    .unwrap();
    let update = serde_json::to_value(updated.output).unwrap();
    assert_eq!(update["overview"]["name"], "Updated Office");
    assert_eq!(
        update["overview"]["active_employees"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
    assert!(
        administrative(Operation::RenameOffice {
            expected: "Fictional Office".into(),
            name: "Stale edit".into(),
        })
        .is_err()
    );
    assert!(matches!(
        pairing.send(login("fake-candidate", "invalid")).unwrap(),
        Reply::Rejected { .. }
    ));
    let history = serde_json::to_value(
        administrative(Operation::Activity { before: None })
            .unwrap()
            .output,
    )
    .unwrap();
    let rows = history["events"].as_array().unwrap();
    assert_eq!(rows[0]["event"], "authentication_failed");
    assert!(rows[0]["actor"].is_null());
    assert!(
        rows.iter()
            .any(|row| row["event"] == "office_renamed" && row["actor"] == "admin")
    );
    assert!(rows.iter().any(|row| row["event"] == "logout"));
    assert!(!history.to_string().contains("fake-candidate"));
    drop(host);
    assert_eq!(
        Store::open(&path, ADMIN).unwrap().data.name,
        "Updated Office"
    );
}

#[test]
fn office_workspace_real_tls_filters_metadata_and_commits_atomic_revisions() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("host/bootstrap.v1");
    let host = Host::start(listener(), setup(&path)).unwrap();
    let code = host.pairing.code().unwrap();
    let first = Pairing::from_code(&code, None).unwrap();
    let second = Pairing::from_code(&code, None).unwrap();
    let admin = connect(&first, login("admin", ADMIN));
    let (_, invite) = host.invite_as(Role::Member).unwrap();
    let member = connect(&second, register(&invite, "member"));
    let (_, invite) = host.invite_as(Role::Reviewer).unwrap();
    let reviewer = connect(&second, register(&invite, "reviewer"));
    let admin_work = |operation| first.work(admin.clone(), operation, None).unwrap();
    let project = saved(admin_work(Operation::CreateSharedProject {
        creator_access: false,
        name: "Fictional matter".into(),
    }));
    let browse = |kind, query: &str, archived| Operation::Browse {
        kind,
        parent: None,
        query: query.into(),
        archived,
        offset: 0,
    };
    for kind in [Kind::Project, Kind::Document] {
        assert!(
            matches!(second.work(member.clone(),browse(kind,"",false),None).unwrap().output,Output::Entries {items,..} if items.is_empty())
        );
    }
    let member_permissions = vec![
        Permission::ViewOriginal,
        Permission::DownloadOriginal,
        Permission::EditDocument,
        Permission::DeleteDocument,
    ];
    for (username, permissions) in [
        ("admin", member_permissions.clone()),
        ("member", member_permissions.clone()),
        ("reviewer", vec![Permission::ViewProcessed]),
    ] {
        assert!(matches!(
            admin_work(Operation::Assign {
                project: project.clone(),
                username: username.into(),
                expected: None,
                permissions: Some(permissions)
            })
            .output,
            Output::Members { .. }
        ));
    }
    assert!(
        first
            .work(
                admin.clone(),
                Operation::Assign {
                    project: project.clone(),
                    username: "member".into(),
                    expected: None,
                    permissions: None
                },
                None
            )
            .err()
            .unwrap()
            .contains("changed")
    );
    assert!(
        matches!(second.work(member.clone(),browse(Kind::Project,"ficT",false),None).unwrap().output,Output::Entries {items,..} if items.len()==1)
    );
    let bytes = b"Fictional client note: first revision.";
    let file = upload_file(&project, None, "Fictional.txt", bytes);
    second.interrupt_upload(member.clone(), file.clone(), &bytes[..4]);
    assert!(
        matches!(admin_work(browse(Kind::Document,"",false)).output,Output::Entries {items,..} if items.is_empty())
    );
    assert!(
        second
            .work(
                member.clone(),
                Operation::Upload { file: file.clone() },
                Some(&vec![b'x'; bytes.len()])
            )
            .is_err()
    );
    let id = match second
        .work(
            member.clone(),
            Operation::Upload { file: file.clone() },
            Some(bytes),
        )
        .unwrap()
        .output
    {
        Output::Uploaded { id, revision: 1 } => id,
        _ => panic!("expected first revision"),
    };
    assert!(
        matches!(second.work(member.clone(),Operation::Upload{file:file.clone()},Some(bytes)).unwrap().output,
        Output::Uploaded {id:duplicate,revision:1} if duplicate==id)
    );
    assert!(
        matches!(admin_work(browse(Kind::Document,"fictional",false)).output,Output::Entries{items,..}
        if items.len()==1 && items[0].id==id && items[0].author.as_deref()==Some("member"))
    );
    assert!(
        matches!(second.work(reviewer.clone(),browse(Kind::Document,"Fictional",false),None).unwrap().output,
        Output::Entries {items,..} if items.is_empty())
    );
    assert!(
        matches!(second.work(reviewer.clone(),Operation::History{id:id.clone(),offset:0},None).unwrap().output,
        Output::History {revisions,..} if revisions.is_empty())
    );
    let download = || Operation::Download {
        id: id.clone(),
        revision: 1,
        kind: FileKind::Original,
    };
    assert!(second.work(reviewer.clone(), download(), None).is_err());
    host.with_store(|store| store.test_processed("admin", &id, 1))
        .unwrap();
    assert!(
        matches!(second.work(reviewer.clone(),browse(Kind::Document,"Fictional",false),None).unwrap().output,
        Output::Entries {items,..} if items.is_empty())
    );
    assert!(
        matches!(second.work(reviewer.clone(),browse(Kind::Document,"processed",false),None).unwrap().output,
        Output::Entries {items,..} if items.len()==1 && items[0].id==id && items[0].author.is_none() && items[0].uploaded_at.is_none())
    );
    assert!(
        matches!(second.work(reviewer.clone(),Operation::History{id:id.clone(),offset:0},None).unwrap().output,
        Output::History {revisions,..} if revisions.len()==1 && revisions[0].processed
            && !revisions[0].original && revisions[0].author.is_none() && revisions[0].created_at.is_none())
    );
    assert_eq!(
        second
            .work(
                reviewer.clone(),
                Operation::Download {
                    id: id.clone(),
                    revision: 1,
                    kind: FileKind::Processed
                },
                None
            )
            .unwrap()
            .bytes
            .unwrap()
            .as_slice(),
        b"Fictional processed output"
    );
    let verify = |value: &[u8]| Operation::VerifyProcessedDownload {
        id: id.clone(), revision: 1, sha256: sha(value),
    };
    let receipt = second.work(reviewer.clone(), verify(b"Fictional processed output"), None).unwrap();
    assert!(matches!(receipt.output, Output::ProcessedDownloadVerified));
    assert!(receipt.bytes.is_none());
    assert!(second.work(reviewer.clone(), verify(b"stale revision"), None).is_err());
    assert!(second.work(reviewer, download(), None).is_err());
    assert_eq!(admin_work(download()).bytes.unwrap().as_slice(), bytes);
    assert!(
        matches!(admin_work(Operation::Preview{id:id.clone(),revision:1,kind:FileKind::Original}).output,
        Output::Preview {text,..} if text.as_bytes()==bytes)
    );
    let left = b"Fictional left edit";
    let right = b"Fictional right edit";
    let pair = thread::scope(|scope| {
        let a = scope.spawn(|| {
            first.work(
                admin.clone(),
                Operation::Upload {
                    file: upload_file(&project, Some((&id, 1)), "Fictional.txt", left),
                },
                Some(left),
            )
        });
        let b = scope.spawn(|| {
            second.work(
                member.clone(),
                Operation::Upload {
                    file: upload_file(&project, Some((&id, 1)), "Fictional.txt", right),
                },
                Some(right),
            )
        });
        (a.join().unwrap(), b.join().unwrap())
    });
    match pair {
        (
            Ok(Transfer {
                output: Output::Uploaded { revision: 2, .. },
                ..
            }),
            Err(error),
        )
        | (
            Err(error),
            Ok(Transfer {
                output: Output::Uploaded { revision: 2, .. },
                ..
            }),
        ) => assert!(error.contains("changed"), "{error}"),
        _ => panic!("exactly one concurrent revision must be accepted"),
    }
    assert!(
        matches!(admin_work(Operation::History {id:id.clone(),offset:0}).output,
        Output::History {revisions,..} if revisions.iter().map(|r|r.number).collect::<Vec<_>>()==[2,1])
    );
    let _ = admin_work(Operation::UpdateDocument {
        id: id.clone(),
        name: "Renamed.txt".into(),
        version: 2,
        archived: false,
    });
    let _ = admin_work(Operation::UpdateDocument {
        id: id.clone(),
        name: "Renamed.txt".into(),
        version: 3,
        archived: true,
    });
    assert!(first.work(admin.clone(), download(), None).is_err());
    assert!(
        matches!(admin_work(browse(Kind::Document,"renamed",true)).output,Output::Entries {items,..}
        if items.len()==1 && items[0].archived)
    );
    let _ = admin_work(Operation::UpdateDocument {
        id: id.clone(),
        name: "Renamed.txt".into(),
        version: 4,
        archived: false,
    });
    admin_work(Operation::CreateSharedProject {
        creator_access: false,
        name: "Another matter".into(),
    });
    let rename = |name: &str| Operation::RenameProject {
        id: project.clone(),
        expected: "Fictional matter".into(),
        name: name.into(),
    };
    assert!(
        second
            .work(member.clone(), rename("Member rename"), None)
            .is_err()
    );
    assert!(
        first
            .work(admin.clone(), rename("Another matter"), None)
            .is_err()
    );
    assert_eq!(saved(admin_work(rename("Updated matter"))), project);
    assert!(
        first
            .work(admin.clone(), rename("Stale rename"), None)
            .is_err()
    );
    let delete = |version| Operation::DeleteDocument { id: id.clone(), version };
    assert!(second.work(member.clone(), delete(5), None).is_err());
    assert!(first.work(admin.clone(), delete(1), None).is_err());
    drop(host);
    let host = Host::start(listener(), Store::open(&path, ADMIN).unwrap()).unwrap();
    let reopened = Pairing::from_code(&code, Some(&host.pairing.address.to_string())).unwrap();
    let session = connect(&reopened, login("admin", ADMIN));
    let renamed = reopened
        .work(
            session.clone(),
            Operation::Project {
                id: project.clone(),
            },
            None,
        )
        .unwrap();
    assert!(
        matches!(renamed.output, Output::Project { item } if item.id == project && item.name == "Updated matter")
    );
    assert_eq!(
        reopened
            .work(session.clone(), download(), None)
            .unwrap()
            .bytes
            .unwrap()
            .as_slice(),
        bytes
    );
    reopened.work(session.clone(), delete(5), None).unwrap();
    assert!(reopened.work(session.clone(), download(), None).is_err());
    let replacement = upload_file(&project, None, "Replacement.txt", bytes);
    reopened.work(session.clone(), Operation::Upload { file: replacement }, Some(bytes)).unwrap();
    let remove = |expected: &str| Operation::DeleteProject { id: project.clone(), expected: expected.into() };
    assert!(reopened.work(session.clone(), remove("Old name"), None).is_err());
    reopened.work(session.clone(), remove("Updated matter"), None).unwrap();
    assert!(reopened.work(session, Operation::Project { id: project }, None).is_err());
}

#[test]
#[ignore = "requires the local Python document parser and fictional VEIL_OFFICE_FORMAT_FIXTURES"]
fn office_pdf_and_docx_through_real_tls() {
    let temp = tempfile::tempdir().unwrap();
    let host = Host::start(listener(), setup(&temp.path().join("bootstrap.v1"))).unwrap();
    let peer = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    let session = connect(&peer, login("admin", ADMIN));
    let call = |op| peer.work(session.clone(), op, None).unwrap();
    let project = saved(call(Operation::CreateSharedProject {
        creator_access: false,
        name: "Format Test".into(),
    }));
    call(Operation::Assign {
        project: project.clone(),
        username: "admin".into(),
        expected: None,
        permissions: Some(vec![
            Permission::EditDocument,
            Permission::ViewOriginal,
            Permission::DownloadOriginal,
        ]),
    });
    let dir = std::path::PathBuf::from(std::env::var_os("VEIL_OFFICE_FORMAT_FIXTURES").unwrap());
    for name in ["fictional.pdf", "fictional.docx"] {
        let bytes = fs::read(dir.join(name)).unwrap();
        let file = upload_file(&project, None, name, &bytes);
        let response = peer
            .work(session.clone(), Operation::Upload { file }, Some(&bytes))
            .unwrap();
        let Output::Uploaded { id, revision } = response.output else {
            panic!("expected uploaded format")
        };
        assert!(
            matches!(call(Operation::Preview {id:id.clone(),revision,kind:FileKind::Original}).output,
            Output::Preview {text,..} if text.contains("Fictional format check"))
        );
        assert_eq!(
            call(Operation::Download {
                id,
                revision,
                kind: FileKind::Original
            })
            .bytes
            .unwrap()
            .as_slice(),
            bytes
        );
    }
}

#[test]
fn real_tls_clients_join_authenticate_and_reconnect_after_restart() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("office-host/bootstrap.v1");
    let mut store = setup(&path);
    let (_, expired) = store.invite("admin", super::store::Role::Member).unwrap();
    store.expire_invitations();
    let host = Host::start(listener(), store).unwrap();
    let address = host.pairing.address;
    let pairing_code = host.pairing.code().unwrap();
    let first = Pairing::from_code(&pairing_code, Some(&address.to_string())).unwrap();
    let second = Pairing::from_code(&pairing_code, None).unwrap();

    assert!(matches!(
        first.send(register(&expired, "employee")).unwrap(),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        first.send(login("admin", "wrong")).unwrap(),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        second
            .send(Request::Status {
                session: Zeroizing::new("guessed".into())
            })
            .unwrap(),
        Reply::SessionExpired
    ));
    let (revoked, secret) = host.invite().unwrap();
    host.revoke(&revoked.id).unwrap();
    assert!(matches!(
        second.send(register(&secret, "employee")).unwrap(),
        Reply::Rejected { .. }
    ));

    let (_, token) = host.invite().unwrap();
    let (a, b) = thread::scope(|scope| {
        let a = scope.spawn(|| first.send(register(&token, "employee-a")).unwrap());
        let b = scope.spawn(|| second.send(register(&token, "employee-b")).unwrap());
        (a.join().unwrap(), b.join().unwrap())
    });
    let (employee, winning_session) = match (a, b) {
        (Reply::SignedIn { identity, session }, Reply::Rejected { .. })
        | (Reply::Rejected { .. }, Reply::SignedIn { identity, session }) => {
            (identity.username, session)
        }
        _ => panic!("one invitation must yield exactly one account"),
    };
    let mut client = Client::connect(second.clone(), login(&employee, MEMBER)).unwrap();
    assert_eq!(client.identity.office, "Fictional Office");
    client.check();
    assert!(client.warning.is_none());
    assert!(matches!(
        first
            .send(Request::Status {
                session: winning_session.clone()
            })
            .unwrap(),
        Reply::Connected { .. }
    ));
    assert!(matches!(
        first
            .send(Request::Logout {
                session: winning_session.clone()
            })
            .unwrap(),
        Reply::SignedOut
    ));
    assert!(matches!(
        first
            .send(Request::Status {
                session: winning_session
            })
            .unwrap(),
        Reply::SessionExpired
    ));

    let stalled = TcpStream::connect(address).unwrap();
    drop(host);
    drop(stalled);
    assert!(TcpStream::connect(address).is_err());
    client.check();
    assert!(client.warning.is_some());
    let cipher = fs::read(path.parent().unwrap().join("storage.v1/office.db")).unwrap();
    assert!(
        !cipher
            .windows(MEMBER.len())
            .any(|bytes| bytes == MEMBER.as_bytes())
    );
    assert!(
        !cipher
            .windows(employee.len())
            .any(|bytes| bytes == employee.as_bytes())
    );
    assert!(Store::open(&path, "wrong").is_err());

    let reopened = Host::start(listener(), Store::open(&path, ADMIN).unwrap()).unwrap();
    let new_address = reopened.pairing.address.to_string();
    let same_pin = Pairing::from_code(&pairing_code, Some(&new_address)).unwrap();
    assert!(matches!(
        same_pin.send(login(&employee, MEMBER)).unwrap(),
        Reply::SignedIn { .. }
    ));
    assert!(matches!(
        same_pin.send(register(&token, "another")).unwrap(),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        same_pin
            .send(Request::Status {
                session: client.session.take().unwrap()
            })
            .unwrap(),
        Reply::SessionExpired
    ));

    let other = Host::start(listener(), setup(&temp.path().join("other/bootstrap.v1"))).unwrap();
    let wrong_host =
        Pairing::from_code(&pairing_code, Some(&other.pairing.address.to_string())).unwrap();
    let error = wrong_host.send(login("admin", ADMIN)).err().unwrap();
    assert!(error.contains("TLS verification failed"), "{error}");
    assert!(
        network::listener(reopened.pairing.address)
            .err()
            .unwrap()
            .contains("in use")
    );
}

#[test]
fn personal_startup_and_mode_switch_leave_personal_data_untouched() -> io::Result<()> {
    let temp = tempfile::tempdir()?;
    let personal = temp.path().join("personal-fixture");
    fs::write(&personal, b"Personal stays independent")?;
    let path = temp.path().join("office-host/bootstrap.v1");
    let mut office = Office::default();
    assert_eq!(
        office.perform(&path, Action::Status).unwrap().mode,
        "personal"
    );
    assert!(!path.parent().unwrap().exists());
    let host = Host::start(listener(), setup(&path)).unwrap();
    let address = host.pairing.address;
    office = Office::Host(host);
    assert_eq!(
        office.perform(&path, Action::Personal).unwrap().mode,
        "personal"
    );
    assert!(TcpStream::connect(address).is_err());
    assert_eq!(fs::read(&personal)?, b"Personal stays independent");
    assert!(Store::exists(&path).unwrap());
    Ok(())
}

#[test]
fn office_bindings_reject_wildcards_and_public_addresses() {
    for bad in [
        "0.0.0.0:7443",
        "8.8.8.8:7443",
        "127.0.0.1:0",
        "veil.example:7443",
    ] {
        assert!(network::local_address(bad, false).is_err(), "{bad}");
    }
    assert!(network::local_address("192.168.1.10:7443", false).is_ok());
}

#[test]
fn office_actions_create_join_and_stop_through_separate_desktop_states() {
    let temp = tempfile::tempdir().unwrap();
    let host_path = temp.path().join("office-host/bootstrap.v1");
    let client_path = temp.path().join("other-desktop/office-host/bootstrap.v1");
    let reservation = listener();
    let address = reservation.local_addr().unwrap().to_string();
    let create = || Action::Create {
        address: address.clone(),
        name: "Fictional Studio".into(),
        display_name: "Morgan Example".into(),
        username: "admin".into(),
        password: Zeroizing::new(ADMIN.into()),
    };
    let mut host = Office::default();
    assert!(host.perform(&host_path, create()).is_err());
    assert!(!Store::exists(&host_path).unwrap());
    drop(reservation);
    let status = host.perform(&host_path, create()).unwrap();
    assert_eq!(status.mode, "hosting");
    let invite = host
        .perform(&host_path, Action::Invite)
        .unwrap()
        .new_invitation
        .unwrap();
    let pairing = status.pairing.unwrap();
    let mut client = Office::default();
    let connected = client
        .perform(
            &client_path,
            Action::Join {
                pairing: pairing.clone(),
                address: None,
                invitation: invite,
                username: "employee".into(),
                display_name: "Avery Example".into(),
                password: Zeroizing::new(MEMBER.into()),
            },
        )
        .unwrap();
    assert_eq!(connected.mode, "connected");
    assert_eq!(connected.identity.unwrap().username, "employee");
    assert!(!client_path.parent().unwrap().exists());
    assert!(client.perform(&client_path, Action::Invite).is_err());
    assert_eq!(
        host.perform(&host_path, Action::Stop).unwrap().mode,
        "personal"
    );
    assert_eq!(
        client
            .perform(&client_path, Action::Reconnect)
            .unwrap()
            .mode,
        "disconnected"
    );
    assert_eq!(
        host.perform(
            &host_path,
            Action::Start {
                address,
                password: Zeroizing::new(ADMIN.into()),
            }
        )
        .unwrap()
        .mode,
        "hosting"
    );
    assert_eq!(
        client
            .perform(&client_path, Action::Reconnect)
            .unwrap()
            .mode,
        "signed_out"
    );
    assert_eq!(
        client
            .perform(
                &client_path,
                Action::Login {
                    pairing,
                    address: None,
                    username: "employee".into(),
                    password: Zeroizing::new(MEMBER.into()),
                }
            )
            .unwrap()
            .mode,
        "connected"
    );
    assert_eq!(
        client.perform(&client_path, Action::Logout).unwrap().mode,
        "personal"
    );
}

#[test]
fn tls_enforces_roles_permissions_and_session_revocation() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("bootstrap.v1");
    let host = Host::start(listener(), setup(&path)).unwrap();
    let client = Pairing::from_code(&host.pairing.code().unwrap(), None).unwrap();
    let admin = match client.send(login("admin", ADMIN)).unwrap() {
        Reply::SignedIn { session, .. } => session,
        _ => panic!("administrator sign-in"),
    };
    let invitation = match client
        .send(Request::IssueInvitation {
            session: admin.clone(),
            role: Role::Reviewer,
        })
        .unwrap()
    {
        Reply::Invitations {
            new_invitation: Some(token),
            ..
        } => token,
        _ => panic!("administrator can invite a reviewer"),
    };
    let employee = match client.send(register(&invitation, "reviewer")).unwrap() {
        Reply::SignedIn { identity, session } => {
            assert_eq!(identity.role, Role::Reviewer);
            session
        }
        _ => panic!("reviewer registration"),
    };
    let send = |request| client.send(request).unwrap();
    assert!(matches!(
        send(Request::Invitations {
            session: employee.clone()
        }),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        send(Request::Employees {
            session: employee.clone()
        }),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        send(Request::Employees {
            session: admin.clone()
        }),
        Reply::Employees { .. }
    ));
    host.with_store(|store| {
        store.test_assign("reviewer");
        Ok(())
    })
    .unwrap();
    let check = |permission| {
        send(Request::Authorize {
            session: employee.clone(),
            project: "p".into(),
            permission,
        })
    };
    assert!(matches!(
        check(Permission::ViewProcessed),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        send(Request::Grant {
            session: admin.clone(),
            project: "p".into(),
            username: "reviewer".into(),
            permission: Permission::ViewProcessed,
            enabled: true,
        }),
        Reply::Updated
    ));
    assert!(matches!(check(Permission::ViewProcessed), Reply::Updated));
    assert!(matches!(
        check(Permission::RestoreIdentity),
        Reply::Rejected { .. }
    ));
    let manage = |session, username: &str, change| {
        send(Request::Manage {
            session,
            username: username.into(),
            change,
        })
    };
    assert!(matches!(
        manage(employee.clone(), "admin", EmployeeAction::Suspend),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        manage(admin.clone(), "admin", EmployeeAction::Remove),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        manage(admin.clone(), "reviewer", EmployeeAction::Suspend),
        Reply::Updated
    ));
    assert!(matches!(
        check(Permission::ViewProcessed),
        Reply::SessionExpired
    ));
    assert!(matches!(
        send(login("reviewer", MEMBER)),
        Reply::Rejected { .. }
    ));
    assert!(matches!(
        manage(admin.clone(), "reviewer", EmployeeAction::Reactivate),
        Reply::Updated
    ));
    let session = match send(login("reviewer", MEMBER)) {
        Reply::SignedIn { session, .. } => session,
        _ => panic!("reactivated employee"),
    };
    let new_password = "ReviewDemo91";
    assert!(matches!(
        send(Request::ChangePassword {
            session: session.clone(),
            old: Zeroizing::new(MEMBER.into()),
            new: Zeroizing::new(new_password.into()),
        }),
        Reply::Updated
    ));
    assert!(matches!(
        send(Request::Status { session }),
        Reply::SessionExpired
    ));
    assert!(matches!(
        send(login("reviewer", MEMBER)),
        Reply::Rejected { .. }
    ));
    let session = match send(login("reviewer", new_password)) {
        Reply::SignedIn { session, .. } => session,
        _ => panic!("employee with changed password"),
    };
    assert!(matches!(
        manage(admin, "reviewer", EmployeeAction::Remove),
        Reply::Updated
    ));
    assert!(matches!(
        send(Request::Status { session }),
        Reply::SessionExpired
    ));
    assert!(
        matches!(send(login("reviewer", new_password)), Reply::Rejected { message } if message.contains("Too many attempts"))
    );
}
