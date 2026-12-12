mod network;
mod store;

#[cfg(test)]
mod tests;

use std::{
    path::Path,
    sync::{Arc, Mutex},
};

use serde::{Deserialize, Serialize};
use tauri::Manager;
use zeroize::Zeroizing;

use network::{Host, Identity, Pairing, Reply, Request};
use store::{Invitation, Store};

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
}

impl Client {
    fn connect(pairing: Pairing, request: Request) -> Result<Self, String> {
        match pairing.send(request)? {
            Reply::SignedIn { identity, session } => Ok(Self {
                pairing,
                identity,
                session: Some(session),
                warning: None,
            }),
            Reply::Rejected { message } => Err(message),
            _ => Err("The host returned an unexpected sign-in reply.".into()),
        }
    }

    fn check(&mut self) {
        let Some(session) = self.session.clone() else {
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
    Revoke {
        id: String,
    },
}

#[derive(Serialize)]
pub struct Status {
    mode: &'static str,
    has_local_office: bool,
    address: Option<String>,
    identity: Option<Identity>,
    pairing: Option<String>,
    fingerprint: Option<String>,
    invitations: Vec<Invitation>,
    new_invitation: Option<Zeroizing<String>>,
    warning: Option<String>,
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
        match action {
            Action::Status => {}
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
                if !matches!(self, Self::Client(client) if client.session.is_none()) {
                    self.require_personal()?;
                }
                let pairing = Pairing::from_code(&pairing, address.as_deref())?;
                *self = Self::Client(Client::connect(
                    pairing,
                    Request::Login { username, password },
                )?);
            }
            Action::Reconnect => {
                let Self::Client(client) = self else {
                    return Err("Sign in to an Office first.".into());
                };
                client.check();
            }
            Action::Invite => {
                let (_, token) = self.host()?.invite()?;
                new_invitation = Some(Zeroizing::new(token));
            }
            Action::Revoke { id } => self.host()?.revoke(&id)?,
        }
        let mut status = Status {
            mode: "personal",
            has_local_office: path
                .try_exists()
                .map_err(|_| "Could not check Office storage.")?,
            address: None,
            identity: None,
            pairing: None,
            fingerprint: None,
            invitations: Vec::new(),
            new_invitation,
            warning: notice,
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
                status.invitations = host.invitations()?;
            }
            Self::Client(client) => {
                status.mode = if client.session.is_none() {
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
pub async fn office_action(
    app: tauri::AppHandle,
    state: tauri::State<'_, OfficeState>,
    action: Action,
) -> Result<Status, String> {
    let path = app
        .path()
        .app_data_dir()
        .map_err(|_| "Could not find the application data directory.")?
        .join("office-host")
        .join("bootstrap.v1");
    let state = Arc::clone(&state.0);
    tauri::async_runtime::spawn_blocking(move || {
        state
            .lock()
            .map_err(|_| "The Office service is unavailable.")?
            .perform(&path, action)
    })
    .await
    .map_err(|_| "The Office operation could not complete.")?
}
