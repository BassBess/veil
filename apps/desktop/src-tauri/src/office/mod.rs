pub(crate) mod backup;
mod device_access;
pub(crate) mod device_lock;
mod network;
mod privacy;
mod store;
pub(crate) mod workspace;

#[cfg(all(test, any(windows, target_os = "macos")))]
mod tests;

use std::{
    path::Path,
    sync::{Arc, Mutex},
};

use serde::{Deserialize, Serialize};
use tauri_plugin_dialog::DialogExt;
use zeroize::Zeroizing;

use network::{Host, Identity, Pairing, Reply, Request};
use store::{Employee, EmployeeAction, Invitation, Role, Store};

#[derive(Default, Clone)]
pub struct OfficeState(Arc<Mutex<Office>>);

#[derive(Default)]
enum Office {
    #[default]
    Personal,
    Host(Host),
    Client(Client),
}

struct Client {
    pairing: Pairing,
    identity: Identity,
    session: Option<Zeroizing<String>>,
    warning: Option<String>,
    device_epoch: Option<usize>,
}

impl Client {
    fn active_session(&self) -> Option<Zeroizing<String>> {
        if self
            .device_epoch
            .is_some_and(|epoch| device_lock::epoch() != epoch)
        {
            return None;
        }
        self.session.clone()
    }

    fn request(
        &mut self,
        make: impl FnOnce(Zeroizing<String>) -> Request,
    ) -> Result<Reply, String> {
        let session = self
            .active_session()
            .ok_or("Sign in to the Office again.")?;
        match self.pairing.send(make(session))? {
            Reply::Rejected { message } => Err(message),
            Reply::SessionExpired => {
                self.session = None;
                self.warning = Some("The Office session ended. Sign in again.".into());
                Err("The Office session ended. Sign in again.".into())
            }
            reply => Ok(reply),
        }
    }

    fn connect(pairing: Pairing, request: Request) -> Result<Self, String> {
        match pairing.send(request)? {
            Reply::SignedIn { identity, session } => Ok(Self {
                pairing,
                identity,
                session: Some(session),
                warning: None,
                device_epoch: None,
            }),
            Reply::Rejected { message } => Err(message),
            _ => Err("The host returned an unexpected sign-in reply.".into()),
        }
    }

    fn check(&mut self) {
        let Some(session) = self.active_session() else {
            return;
        };
        match self.pairing.send(Request::Status { session }) {
            Ok(Reply::Connected { identity }) => {
                self.identity = identity;
                self.warning = None;
            }
            Ok(Reply::SessionExpired) => {
                self.session = None;
                self.warning = Some("The Office session ended. Sign in again.".into());
            }
            Err(error) => self.warning = Some(error),
            _ => self.warning = Some("The host returned an unexpected connection reply.".into()),
        }
    }

    fn sign_out(&mut self) -> Option<String> {
        let session = self.session.take()?;
        match self.pairing.send(Request::Logout { session }) {
            Ok(Reply::SignedOut) => None,
            _ => Some(
                "Signed out on this computer. The host could not confirm session revocation."
                    .into(),
            ),
        }
    }
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Action {
    Status,
    Device {
        operation: device_access::Operation,
    },
    Personal,
    Create {
        address: String,
        name: String,
        display_name: String,
        username: String,
        password: Zeroizing<String>,
    },
    Start {
        address: String,
        password: Zeroizing<String>,
    },
    StartRecovered {
        address: String,
        password: Zeroizing<String>,
    },
    Stop,
    Join {
        pairing: String,
        address: Option<String>,
        invitation: Zeroizing<String>,
        display_name: String,
        username: String,
        password: Zeroizing<String>,
    },
    Login {
        pairing: String,
        address: Option<String>,
        username: String,
        password: Zeroizing<String>,
    },
    Reconnect,
    Logout,
    Invite,
    Invitations,
    InviteRole {
        role: Role,
    },
    Revoke {
        id: String,
    },
    Employees,
    ManageEmployee {
        username: String,
        change: EmployeeAction,
    },
    ChangePassword {
        old: Zeroizing<String>,
        new: Zeroizing<String>,
    },
    IssueRecovery,
    Recover {
        code: Zeroizing<String>,
        password: Zeroizing<String>,
    },
}

#[derive(Serialize)]
pub struct Status {
    mode: &'static str,
    has_local_office: bool,
    can_host: bool,
    address: Option<String>,
    identity: Option<Identity>,
    pairing: Option<String>,
    fingerprint: Option<String>,
    invitations: Option<Vec<Invitation>>,
    new_invitation: Option<Zeroizing<String>>,
    warning: Option<String>,
    employees: Option<Vec<Employee>>,
    recovery_code: Option<Zeroizing<String>>,
    device_access: bool,
    saved_device: bool,
    device_session: bool,
    device_host: bool,
    devices: Vec<store::Device>,
    join_code: Option<Zeroizing<String>>,
    join_code_expires_at: Option<i64>,
}

impl Office {
    fn host(&self) -> Result<&Host, String> {
        match self {
            Self::Host(host) if host.healthy() => Ok(host),
            _ => Err("Start hosting this Office to manage invitations.".into()),
        }
    }

    fn require_personal(&self) -> Result<(), String> {
        if matches!(self, Self::Personal) {
            Ok(())
        } else {
            Err("Stop hosting or sign out of the current Office first.".into())
        }
    }

    fn perform(&mut self, path: &Path, action: Action) -> Result<Status, String> {
        let mut notice = None;
        let mut new_invitation = None;
        let mut invitations = None;
        let mut employees = None;
        let mut recovery_code = None;
        match action {
            Action::Status => {}
            Action::Device { .. } => return Err("Use the Office device access command.".into()),
            Action::Personal | Action::Logout => {
                if let Self::Client(client) = self {
                    notice = client.sign_out();
                }
                *self = Self::Personal;
            }
            Action::Stop => {
                if !matches!(self, Self::Host(_)) {
                    return Err("This desktop is not hosting an Office.".into());
                }
                *self = Self::Personal;
            }
            Action::Create {
                address,
                name,
                display_name,
                username,
                password,
            } => {
                self.require_personal()?;
                let listener = network::listener(network::local_address(&address, false)?)?;
                let (certificate, private_key) = network::certificate()?;
                let store = Store::create(
                    path,
                    &name,
                    &display_name,
                    &username,
                    &password,
                    certificate,
                    private_key,
                )?;
                *self = Self::Host(Host::start(listener, store)?);
            }
            Action::Start { address, password } => {
                self.require_personal()?;
                let listener = network::listener(network::local_address(&address, false)?)?;
                *self = Self::Host(Host::start(listener, Store::open(path, &password)?)?);
            }
            Action::StartRecovered { .. } => {
                return Err("Choose a staged Office recovery folder.".into());
            }
            Action::Join {
                pairing,
                address,
                invitation,
                display_name,
                username,
                password,
            } => {
                self.require_personal()?;
                let pairing = Pairing::from_code(&pairing, address.as_deref())?;
                *self = Self::Client(Client::connect(
                    pairing,
                    Request::Register {
                        invitation,
                        display_name,
                        username,
                        password,
                    },
                )?);
            }
            Action::Login {
                pairing,
                address,
                username,
                password,
            } => {
                let pairing = match self {
                    Self::Client(client)
                        if client.device_epoch.is_none()
                            && (client.session.is_none() || client.warning.is_some()) =>
                    {
                        // Reauthentication can update the address while retaining the trusted host.
                        Pairing::from_code(&client.pairing.code()?, address.as_deref())?
                    }
                    _ => {
                        self.require_personal()?;
                        Pairing::from_code(&pairing, address.as_deref())?
                    }
                };
                let next = Client::connect(pairing, Request::Login { username, password })?;
                if let Self::Client(previous) = self {
                    let _ = previous.sign_out();
                }
                *self = Self::Client(next);
            }
            Action::Reconnect => {
                let Self::Client(client) = self else {
                    return Err("Sign in to an Office first.".into());
                };
                client.check();
            }
            Action::Invite
            | Action::InviteRole { .. }
            | Action::Revoke { .. }
            | Action::Invitations => match self {
                Self::Host(host) => match action {
                    Action::Invite => new_invitation = Some(Zeroizing::new(host.invite()?.1)),
                    Action::InviteRole { role } => {
                        new_invitation = Some(Zeroizing::new(host.invite_as(role)?.1))
                    }
                    Action::Revoke { id } => host.revoke(&id)?,
                    _ => {}
                },
                Self::Client(client) => {
                    let request = |session| match action {
                        Action::Invite => Request::IssueInvitation {
                            session,
                            role: Role::Member,
                        },
                        Action::InviteRole { role } => Request::IssueInvitation { session, role },
                        Action::Revoke { id } => Request::RevokeInvitation { session, id },
                        _ => Request::Invitations { session },
                    };
                    let Reply::Invitations {
                        invitations: current,
                        new_invitation: token,
                    } = client.request(request)?
                    else {
                        return Err("Could not manage Office invitations.".into());
                    };
                    invitations = Some(current);
                    new_invitation = token;
                }
                _ => return Err("Sign in as an Office administrator.".into()),
            },
            Action::Employees => match self {
                Self::Host(host) => {
                    employees = Some(host.with_store(|store| store.employees(&store.data.admin))?)
                }
                Self::Client(client) => {
                    match client.request(|session| Request::Employees { session })? {
                        Reply::Employees { employees: users } => employees = Some(users),
                        _ => return Err("Could not load Office employees.".into()),
                    }
                }
                _ => return Err("Sign in as an Office administrator.".into()),
            },
            Action::ManageEmployee { username, change } => match self {
                Self::Host(host) => {
                    employees = Some(host.with_store(|store| {
                        let actor = store.data.admin.clone();
                        store.manage(&actor, &username, change)?;
                        store.employees(&actor)
                    })?);
                }
                Self::Client(client) => {
                    if !matches!(
                        client.request(|session| Request::Manage {
                            session,
                            username,
                            change
                        })?,
                        Reply::Updated
                    ) {
                        return Err("Could not update the Office employee.".into());
                    }
                    if let Ok(Reply::Employees { employees: users }) =
                        client.request(|session| Request::Employees { session })
                    {
                        employees = Some(users);
                    }
                }
                _ => return Err("Sign in as an Office administrator.".into()),
            },
            Action::ChangePassword { old, new } => match self {
                Self::Host(host) => {
                    host.with_store(|store| {
                        store.change_password(&store.data.admin.clone(), &old, &new)
                    })?;
                    *self = Self::Personal;
                    notice = Some(
                        "Administrator password changed. Start the Office with the new password."
                            .into(),
                    );
                }
                Self::Client(client) => {
                    if !matches!(
                        client.request(|session| Request::ChangePassword { session, old, new })?,
                        Reply::Updated
                    ) {
                        return Err("Could not change the Office password.".into());
                    }
                    client.session = None;
                    client.warning = Some("Password changed. Sign in again.".into());
                }
                Self::Personal => return Err("Sign in to change an Office password.".into()),
            },
            Action::IssueRecovery => {
                recovery_code = Some(Zeroizing::new(
                    self.host()?.with_store(Store::issue_recovery)?,
                ));
            }
            Action::Recover { code, password } => {
                self.require_personal()?;
                Store::recover(path, &code, &password)?;
                notice = Some(
                    "Administrator password recovered. Start hosting with the new password.".into(),
                );
            }
        }
        let mut status = Status {
            mode: "personal",
            has_local_office: Store::exists(path)?,
            can_host: cfg!(any(windows, target_os = "macos")),
            address: None,
            identity: None,
            pairing: None,
            fingerprint: None,
            invitations,
            new_invitation,
            warning: notice,
            employees,
            recovery_code,
            device_access: device_lock::available(),
            saved_device: device_access::path(path).is_file(),
            device_session: false,
            device_host: false,
            devices: vec![],
            join_code: None,
            join_code_expires_at: None,
        };
        match self {
            Self::Personal => {}
            Self::Host(host) => {
                status.mode = if host.healthy() {
                    "hosting"
                } else {
                    "host_stopped"
                };
                status.identity = Some(host.identity()?);
                status.address = Some(host.pairing.address.to_string());
                status.pairing = Some(host.pairing.code()?);
                status.fingerprint = Some(host.pairing.fingerprint());
                status.invitations = Some(host.invitations()?);
                if status.device_access && host.healthy() {
                    host.with_store(|store| {
                        status.device_host = store.device_host_enabled()?;
                        status.devices = store.devices()?;
                        if let Some((token, expires_at)) = store.enrollment() {
                            status.join_code =
                                Some(Zeroizing::new(format!("{}.{token}", host.pairing.code()?)));
                            status.join_code_expires_at = Some(expires_at);
                        }
                        Ok(())
                    })?;
                }
            }
            Self::Client(client) => {
                status.device_session = client.device_epoch.is_some();
                status.mode = if client.active_session().is_none() {
                    "signed_out"
                } else if client.warning.is_some() {
                    "disconnected"
                } else {
                    "connected"
                };
                status.identity = Some(client.identity.clone());
                status.address = Some(client.pairing.address.to_string());
                status.pairing = Some(client.pairing.code()?);
                status.fingerprint = Some(client.pairing.fingerprint());
                status.warning = client.warning.clone();
            }
        }
        Ok(status)
    }
}

#[tauri::command]
pub fn office_host_addresses() -> Result<Vec<String>, String> {
    let interfaces = if_addrs::get_if_addrs().map_err(
        |_| "Could not list network addresses. Enter your private IPv4 address manually.",
    )?;
    let mut addresses = interfaces
        .into_iter()
        .filter_map(|interface| match interface.ip() {
            std::net::IpAddr::V4(ip) if ip.is_private() => Some(ip),
            _ => None,
        })
        .collect::<Vec<_>>();
    addresses.sort_unstable();
    addresses.dedup();
    Ok(addresses
        .into_iter()
        .map(|address| address.to_string())
        .collect())
}

#[tauri::command]
pub async fn office_action(
    app: tauri::AppHandle,
    window: tauri::Window,
    state: tauri::State<'_, OfficeState>,
    action: Action,
) -> Result<Status, String> {
    let default_path = crate::veil_data_directory(&app)?
        .join("office-host")
        .join("bootstrap.v1");
    let state = Arc::clone(&state.0);
    let epoch = device_lock::epoch();
    if let Action::Device { operation } = &action {
        if !device_lock::available() {
            return Err("Device sign-in for Veil Office is unavailable on this computer.".into());
        }
        if operation.requires_verification() {
            crate::os_auth::verify_office(window).await?;
        }
    }
    tauri::async_runtime::spawn_blocking(move || {
        let mut state = state
            .lock()
            .map_err(|_| "The Office service is unavailable.")?;
        if let Action::Device { operation } = action {
            if device_lock::epoch() != epoch {
                return Err("The device was locked during sign-in. Try again.".into());
            }
            if matches!(operation, device_access::Operation::Start { recovered: true, .. }) {
                state.require_personal()?;
                let Some(path) = recovered_office(&app)? else {
                    return state.perform(&default_path, Action::Status);
                };
                if device_lock::epoch() != epoch {
                    return Err("The device was locked during sign-in. Try again.".into());
                }
                let mut status = state.perform_device(&path, operation, epoch)?;
                status.has_local_office = Store::exists(&default_path)?;
                return Ok(status);
            }
            state.perform_device(&default_path, operation, epoch)
        } else if let Action::StartRecovered { address, password } = action {
            state.require_personal()?;
            let Some(path) = recovered_office(&app)? else {
                return state.perform(&default_path, Action::Status);
            };
            let mut status = state.perform(
                &path,
                Action::Start { address, password },
            )?;
            status.has_local_office = Store::exists(&default_path)?;
            Ok(status)
        } else {
            state.perform(&default_path, action)
        }
    })
    .await
    .map_err(|_| "The Office operation could not complete.")?
}

fn recovered_office(app: &tauri::AppHandle) -> Result<Option<std::path::PathBuf>, String> {
    let Some(folder) = app.dialog().file().blocking_pick_folder() else { return Ok(None); };
    let folder = folder.into_path().map_err(|_| "Choose a local Office recovery folder.")?;
    let storage = folder.join("storage.v1");
    if !storage.join("protected-key").is_file() || !storage.join("office.db").is_file() {
        return Err("Choose the recovered folder created by Veil.".into());
    }
    Ok(Some(folder.join("bootstrap.v1")))
}

#[cfg(windows)]
pub(super) fn check_installed_runtime(path: &Path) -> Result<(), String> {
    let address = network::local_address("127.0.0.1:0", true)?;
    let listener = network::listener(address)?;
    let (certificate, private_key) = network::certificate()?;
    let mut random = [0u8; 8];
    random[3..].copy_from_slice(&store::random::<5>()?);
    let password = Zeroizing::new(format!("V1{:010X}", u64::from_be_bytes(random)));
    let office = Store::create(
        path,
        "Veil Runtime Probe",
        "Runtime Probe",
        "probe",
        &password,
        certificate,
        private_key,
    )?;
    let host = Host::start(listener, office)?;
    let pairing = Pairing::from_code(&host.pairing.code()?, None)?;
    let Reply::SignedIn { session, .. } = pairing.send(Request::Login {
        username: "probe".into(),
        password,
    })?
    else {
        return Err(
            "The installed Office host could not authenticate its temporary client.".into(),
        );
    };
    if !matches!(pairing.send(Request::Logout { session })?, Reply::SignedOut) {
        return Err("The installed Office host could not close its temporary session.".into());
    }
    Ok(())
}
