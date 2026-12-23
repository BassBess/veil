use std::{
    fs,
    io::Write,
    path::{Path, PathBuf},
};

use serde::{Deserialize, Serialize};
use zeroize::Zeroizing;

use super::{
    Action, Client, Host, Office, Pairing, Reply, Request, Status, Store, device_lock, network,
    office_host_addresses, store::secret,
};

pub(super) fn path(office: &Path) -> PathBuf {
    office.with_file_name("device-connection.v1")
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Create {
        name: String,
        display_name: String,
        address: Option<String>,
    },
    Start {
        address: Option<String>,
        #[serde(default)]
        recovered: bool,
    },
    EnableHost,
    SetEnrollment {
        open: bool,
    },
    Request {
        code: Zeroizing<String>,
        display_name: String,
        address: Option<String>,
    },
    Connect {
        address: Option<String>,
    },
    EnrollAccount,
    Approve {
        id: String,
        recovery_account: Option<String>,
    },
    Decline {
        id: String,
    },
    Revoke {
        id: String,
    },
    Forget,
}

impl Operation {
    pub(super) fn requires_verification(&self) -> bool {
        matches!(
            self,
            Self::Create { .. }
                | Self::Start { .. }
                | Self::EnableHost
                | Self::Request { .. }
                | Self::Connect { .. }
                | Self::EnrollAccount
        )
    }
}

#[derive(Deserialize, Serialize)]
struct Credential {
    pairing: Pairing,
    token: Zeroizing<String>,
}

impl Credential {
    fn new(pairing: Pairing) -> Result<Self, String> {
        Ok(Self {
            pairing,
            token: Zeroizing::new(secret()?),
        })
    }

    fn save(&self, office: &Path) -> Result<(), String> {
        let path = path(office);
        let error = "Could not save the Office connection on this device.";
        let plain = Zeroizing::new(serde_json::to_vec(self).map_err(|_| error)?);
        let protected = crate::account_key::protect(&plain).map_err(|_| error)?;
        let folder = path.parent().ok_or(error)?;
        fs::create_dir_all(folder).map_err(|_| error)?;
        let mut stage = tempfile::NamedTempFile::new_in(folder).map_err(|_| error)?;
        stage
            .write_all(&protected)
            .and_then(|_| stage.as_file().sync_all())
            .map_err(|_| error)?;
        stage.persist(&path).map_err(|_| error)?;
        Ok(())
    }

    fn load(office: &Path) -> Result<Self, String> {
        let error = "Could not open the saved Office connection on this device.";
        let path = path(office);
        if fs::metadata(&path).map_err(|_| error)?.len() > 16_384 {
            return Err(error.into());
        }
        let protected = fs::read(path).map_err(|_| error)?;
        let plain = Zeroizing::new(crate::account_key::unprotect(&protected).map_err(|_| error)?);
        serde_json::from_slice(&plain).map_err(|_| error.into())
    }
}

fn host_address(address: Option<String>) -> Result<std::net::SocketAddr, String> {
    if let Some(address) = address.filter(|value| !value.trim().is_empty()) {
        return network::local_address(&address, false);
    }
    let addresses = office_host_addresses()?;
    if let [address] = addresses.as_slice() {
        return network::local_address(&format!("{address}:7443"), false);
    }
    Err("Choose the network address to share under Connection details.".into())
}

fn device_name() -> String {
    std::env::var("COMPUTERNAME")
        .ok()
        .filter(|name| !name.trim().is_empty())
        .unwrap_or_else(|| "Windows device".into())
}

impl Office {
    pub(super) fn perform_device(
        &mut self,
        path: &Path,
        operation: Operation,
        epoch: usize,
    ) -> Result<Status, String> {
        let mut notice = None;
        match operation {
            Operation::Create {
                name,
                display_name,
                address,
            } => {
                self.require_personal()?;
                let listener = network::listener(host_address(address)?)?;
                let (certificate, key) = network::certificate()?;
                let mut store =
                    Store::create_device_host(path, &name, &display_name, certificate, key)?;
                store.change_enrollment(true)?;
                *self = Self::Host(Host::start(listener, store)?);
            }
            Operation::Start { address, .. } => {
                self.require_personal()?;
                let listener = network::listener(host_address(address)?)?;
                let mut store = Store::open_device_host(path)?;
                store.change_enrollment(true)?;
                *self = Self::Host(Host::start(listener, store)?);
            }
            Operation::EnableHost => self.host()?.with_store(|store| {
                store.enable_device_host()?;
                store.change_enrollment(true)
            })?,
            Operation::SetEnrollment { open } => self.host()?.with_store(|store| {
                if !store.device_host_enabled()? {
                    return Err("Enable device sign-in on the host first.".into());
                }
                store.change_enrollment(open)
            })?,
            Operation::Request {
                code,
                display_name,
                address,
            } => {
                self.require_personal()?;
                let (pairing, proof) = code
                    .trim()
                    .rsplit_once('.')
                    .ok_or("Paste the complete join code from your host.")?;
                let credential = Credential::new(Pairing::from_code(pairing, address.as_deref())?)?;
                match credential.pairing.send(Request::RequestDevice {
                    code: Zeroizing::new(proof.into()),
                    token: credential.token.clone(),
                    name: display_name,
                    device: device_name(),
                })? {
                    Reply::DevicePending => credential.save(path)?,
                    Reply::Rejected { message } => return Err(message),
                    _ => return Err("The host did not accept the device request.".into()),
                }
                notice = Some("Request sent. Ask your host to approve this device.");
            }
            Operation::Connect { address } => {
                if !matches!(self, Self::Client(client) if client.active_session().is_none() || (client.device_epoch.is_some() && client.warning.is_some())) {
                    self.require_personal()?;
                }
                let mut credential = Credential::load(path)?;
                if let Some(address) = address.filter(|value| !value.trim().is_empty()) {
                    credential.pairing.address = network::local_address(&address, false)?;
                }
                match credential.pairing.send(Request::LoginDevice {
                    token: credential.token.clone(),
                })? {
                    Reply::SignedIn { identity, session } => {
                        let mut client = Client {
                            pairing: credential.pairing.clone(),
                            identity,
                            session: Some(session),
                            warning: None,
                            device_epoch: Some(epoch),
                        };
                        if device_lock::epoch() != epoch {
                            let _ = client.sign_out();
                            return Err("The device was locked during sign-in. Try again.".into());
                        }
                        if let Self::Client(previous) = self {
                            // The pinned host issued a new session. Retire the old one when reachable.
                            let _ = previous.sign_out();
                        }
                        *self = Self::Client(client);
                        if let Err(error) = credential.save(path) {
                            // A reachable Office stays connected if the optional address update could not be saved.
                            let mut status = self.perform(path, Action::Status)?;
                            status.warning = Some(error);
                            return Ok(status);
                        }
                    }
                    Reply::DevicePending => {
                        notice = Some("The host has not approved this device yet.")
                    }
                    Reply::Rejected { message } => return Err(message),
                    _ => return Err("The host returned an unexpected sign-in reply.".into()),
                }
            }
            Operation::EnrollAccount => {
                let Self::Client(client) = self else {
                    return Err("Sign in to your existing Office account first.".into());
                };
                if client.device_epoch.is_some() {
                    return Err("This device is already enrolled.".into());
                }
                let credential = Credential::new(client.pairing.clone())?;
                if !matches!(
                    client.request(|session| Request::EnrollCurrentDevice {
                        session,
                        token: credential.token.clone(),
                        device: device_name(),
                    })?,
                    Reply::DevicePending
                ) {
                    return Err("The host did not accept the device request.".into());
                }
                credential.save(path)?;
                let _ = client.sign_out();
                *self = Self::Personal;
                notice = Some("Request sent. Ask your host to approve this device.");
            }
            Operation::Approve {
                id,
                recovery_account,
            } => self
                .host()?
                .with_store(|store| store.approve_device(&id, recovery_account.as_deref()))?,
            Operation::Decline { id } => self
                .host()?
                .with_store(|store| store.block_device(&id, false))?,
            Operation::Revoke { id } => self
                .host()?
                .with_store(|store| store.block_device(&id, true))?,
            Operation::Forget => {
                if matches!(self, Self::Host(_)) {
                    return Err("Stop hosting or sign out of the current Office first.".into());
                }
                if let Self::Client(client) = self {
                    let _ = client.sign_out();
                }
                *self = Self::Personal;
                match fs::remove_file(device_access_path(path)) {
                    Ok(()) => {}
                    Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
                    Err(_) => return Err("Could not remove the saved Office connection.".into()),
                }
            }
        }
        let mut status = self.perform(path, Action::Status)?;
        if let Some(notice) = notice {
            status.warning = Some(notice.into());
        }
        Ok(status)
    }
}

use self::path as device_access_path;
