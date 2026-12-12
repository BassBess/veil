use std::{
    fs, io,
    net::{TcpListener, TcpStream},
    thread,
};

use super::store::{EmployeeAction, Permission, Role};
use zeroize::Zeroizing;

use super::{
    Action, Client, Office,
    network::{self, Host, Pairing, Reply, Request},
    store::Store,
};

const ADMIN: &str = "Fictional admin passphrase";
const MEMBER: &str = "Fictional employee passphrase";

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
    let new_password = "Fictional changed employee password";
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
