use std::{
    collections::HashMap,
    io::{self, Read, Write},
    net::{IpAddr, Shutdown, SocketAddr, TcpListener, TcpStream},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};

use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use rustls::{
    ClientConfig, ClientConnection, RootCertStore, ServerConfig, ServerConnection, StreamOwned,
    pki_types::{CertificateDer, PrivatePkcs8KeyDer, ServerName},
};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use sha2::{Digest, Sha256};
use zeroize::Zeroizing;

use super::store::{DeviceLogin, Employee, EmployeeAction, Invitation, Permission, Role, Store};
use super::workspace::{self, FILE_LIMIT, Operation, Output, Transfer};

const NAME: &str = "veil-office.local";
// An older host could interpret a preview as a publication. Negotiate the new protocol before sending reviews.
const PROTOCOL: &[u8] = b"veil-office/2";
const MAX_REQUEST: usize = 8 * 1024;
const MAX_REPLY: usize = 64 * 1024;
const CONNECTIONS: usize = 12;
const DEADLINE: Duration = Duration::from_secs(6);
const TRANSFER_TIMEOUT: Duration = Duration::from_secs(45);
const VALIDATE_TIMEOUT: Duration = Duration::from_secs(105);
pub(super) const INTERRUPTED: &str = "The Office transfer was interrupted. Retry the same request.";
static TRANSFERS: AtomicUsize = AtomicUsize::new(0);
pub(super) const UNAVAILABLE: &str = "The Office host did not respond. Check its address and hosting status.";

#[derive(Deserialize, Serialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub(super) enum Request {
    Workspace {
        session: Zeroizing<String>,
        operation: Operation,
    },
    Register {
        invitation: Zeroizing<String>,
        username: String,
        display_name: String,
        password: Zeroizing<String>,
    },
    Login {
        username: String,
        password: Zeroizing<String>,
    },
    RequestDevice {
        code: Zeroizing<String>,
        token: Zeroizing<String>,
        name: String,
        device: String,
    },
    EnrollCurrentDevice {
        session: Zeroizing<String>,
        token: Zeroizing<String>,
        device: String,
    },
    LoginDevice {
        token: Zeroizing<String>,
    },
    Status {
        session: Zeroizing<String>,
    },
    Logout {
        session: Zeroizing<String>,
    },
    ChangePassword {
        session: Zeroizing<String>,
        old: Zeroizing<String>,
        new: Zeroizing<String>,
    },
    Employees {
        session: Zeroizing<String>,
    },
    Invitations {
        session: Zeroizing<String>,
    },
    IssueInvitation {
        session: Zeroizing<String>,
        role: Role,
    },
    RevokeInvitation {
        session: Zeroizing<String>,
        id: String,
    },
    Manage {
        session: Zeroizing<String>,
        username: String,
        change: EmployeeAction,
    },
    Authorize {
        session: Zeroizing<String>,
        project: String,
        permission: Permission,
    },
    Grant {
        session: Zeroizing<String>,
        project: String,
        username: String,
        permission: Permission,
        enabled: bool,
    },
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Identity {
    pub office: String,
    pub username: String,
    pub display_name: String,
    pub role: Role,
}

#[derive(Deserialize, Serialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub(super) enum Reply {
    Workspace {
        output: Output,
    },
    SignedIn {
        identity: Identity,
        session: Zeroizing<String>,
    },
    Connected {
        identity: Identity,
    },
    SignedOut,
    DevicePending,
    SessionExpired,
    Employees {
        employees: Vec<Employee>,
    },
    Invitations {
        invitations: Vec<Invitation>,
        new_invitation: Option<Zeroizing<String>>,
    },
    Updated,
    Rejected {
        message: String,
    },
}

#[derive(Clone, Deserialize, Serialize)]
pub(super) struct Pairing {
    pub address: SocketAddr,
    certificate: Vec<u8>,
}

impl Pairing {
    pub fn from_code(code: &str, address: Option<&str>) -> Result<Self, String> {
        let invalid = "Enter the pairing code supplied by your Office administrator.";
        let encoded = code.trim().strip_prefix("veil-office-v1.").ok_or(invalid)?;
        if encoded.len() > MAX_REQUEST {
            return Err(invalid.into());
        }
        let bytes = URL_SAFE_NO_PAD.decode(encoded).map_err(|_| invalid)?;
        let mut pairing: Self = serde_json::from_slice(&bytes).map_err(|_| invalid)?;
        if let Some(value) = address.filter(|value| !value.trim().is_empty()) {
            pairing.address = local_address(value, false)?;
        }
        local_address(&pairing.address.to_string(), false)?;
        Ok(pairing)
    }

    pub fn code(&self) -> Result<String, String> {
        let bytes = serde_json::to_vec(self).map_err(|_| "Could not encode Office pairing.")?;
        Ok(format!("veil-office-v1.{}", URL_SAFE_NO_PAD.encode(bytes)))
    }

    pub fn fingerprint(&self) -> String {
        let hash = Sha256::digest(&self.certificate);
        hash.iter()
            .map(|byte| format!("{byte:02X}"))
            .collect::<Vec<_>>()
            .join(":")
    }

    pub fn send(&self, request: Request) -> Result<Reply, String> {
        let mut stream = self.connect()?;
        write_frame(&mut stream, &request, MAX_REQUEST).map_err(|_| UNAVAILABLE)?;
        read_frame(&mut stream, MAX_REPLY).map_err(|_| UNAVAILABLE.into())
    }

    fn connect(&self) -> Result<StreamOwned<ClientConnection, BoundedStream>, String> {
        let mut roots = RootCertStore::empty();
        roots
            .add(CertificateDer::from(self.certificate.clone()))
            .map_err(|_| "The pairing code contains an invalid Office certificate.")?;
        let mut config =
            ClientConfig::builder_with_provider(office_tls_provider())
                .with_protocol_versions(&[&rustls::version::TLS13])
                .map_err(|_| "Could not configure Office TLS.")?
                .with_root_certificates(roots)
                .with_no_client_auth();
        config.alpn_protocols = vec![PROTOCOL.to_vec()];
        let deadline = Instant::now() + DEADLINE;
        let tcp = TcpStream::connect_timeout(&self.address, DEADLINE).map_err(|_| UNAVAILABLE)?;
        let name = ServerName::try_from(NAME).expect("constant TLS name");
        let handshake_error =
            "Office TLS verification failed. Check the pairing code and host certificate.";
        let conn = ClientConnection::new(Arc::new(config), name).map_err(|_| handshake_error)?;
        let mut stream = StreamOwned::new(conn, BoundedStream(tcp, deadline));
        while stream.conn.is_handshaking() {
            stream.conn.complete_io(&mut stream.sock).map_err(|err| {
                if err.kind() == io::ErrorKind::InvalidData {
                    handshake_error
                } else {
                    UNAVAILABLE
                }
            })?;
        }
        if stream.conn.alpn_protocol() != Some(PROTOCOL)
            || stream
                .conn
                .peer_certificates()
                .and_then(|chain| chain.first())
                .map(AsRef::as_ref)
                != Some(self.certificate.as_slice())
        {
            return Err(handshake_error.into());
        }
        Ok(stream)
    }

    pub(super) fn work(
        &self,
        session: Zeroizing<String>,
        operation: Operation,
        source: Option<&[u8]>,
    ) -> Result<Transfer, String> {
        let mut stream = self.connect()?;
        write_frame(
            &mut stream,
            &Request::Workspace { session, operation },
            MAX_REQUEST,
        )
        .map_err(|_| UNAVAILABLE)?;
        let mut response = workspace_reply(&mut stream)?;
        if matches!(response, Output::UploadReady | Output::ReviewReady) {
            let source = source.ok_or("No Office transfer body was provided.")?;
            stream.sock.1 = Instant::now() + TRANSFER_TIMEOUT;
            stream
                .write_all(source)
                .and_then(|_| stream.flush())
                .map_err(|_| INTERRUPTED)?;
            stream.sock.1 = Instant::now() + VALIDATE_TIMEOUT;
            response = workspace_reply(&mut stream)?;
        }
        let bytes = if let Output::File { length, sha256, .. } | Output::PublicationPreview { length, sha256, .. } = &response {
            if *length > FILE_LIMIT {
                return Err("The Office download exceeds 8 MiB.".into());
            }
            let mut buffer = Zeroizing::new(vec![0; *length]);
            stream.sock.1 = Instant::now() + TRANSFER_TIMEOUT;
            stream
                .read_exact(&mut buffer)
                .map_err(|_| "Office download was interrupted.")?;
            if workspace::sha(&buffer) != *sha256 {
                return Err("Office download integrity check failed.".into());
            }
            Some(buffer)
        } else {
            None
        };
        Ok(Transfer {
            output: response,
            bytes,
        })
    }

    #[cfg(all(test, any(windows, target_os = "macos")))]
    pub(super) fn interrupt_upload(
        &self,
        session: Zeroizing<String>,
        file: workspace::Upload,
        prefix: &[u8],
    ) {
        let mut stream = self.connect().unwrap();
        write_frame(
            &mut stream,
            &Request::Workspace {
                session,
                operation: Operation::Upload { file },
            },
            MAX_REQUEST,
        )
        .unwrap();
        assert!(matches!(
            workspace_reply(&mut stream).unwrap(),
            Output::UploadReady
        ));
        stream.write_all(prefix).unwrap();
        stream.flush().unwrap();
    }
}

fn workspace_reply(stream: &mut impl Read) -> Result<Output, String> {
    match read_frame(stream, MAX_REPLY).map_err(|_| UNAVAILABLE)? {
        Reply::Workspace { output } => Ok(output),
        Reply::Rejected { message } => Err(message),
        Reply::SessionExpired => Err("The Office session ended. Sign in again.".into()),
        _ => Err("The host returned an unsupported Office workspace response.".into()),
    }
}

pub(super) fn local_address(text: &str, allow_zero: bool) -> Result<SocketAddr, String> {
    let address: SocketAddr = text
        .trim()
        .parse()
        .map_err(|_| "Enter a private IPv4 address and port, such as 192.168.1.20:7443.")?;
    if (!allow_zero && address.port() == 0) || !local_ip(address.ip()) {
        return Err("Use a specific private IPv4 or loopback address and a valid port.".into());
    }
    Ok(address)
}

fn local_ip(address: IpAddr) -> bool {
    matches!(address, IpAddr::V4(ip) if ip.is_private() || ip.is_loopback())
}

pub(super) fn listener(address: SocketAddr) -> Result<TcpListener, String> {
    let listener = TcpListener::bind(address).map_err(|err| match err.kind() {
        io::ErrorKind::AddrInUse => "That Office port is already in use. Choose a different port.",
        io::ErrorKind::AddrNotAvailable => "That address is not assigned to this computer.",
        _ => "Could not bind the Office listener.",
    })?;
    listener
        .set_nonblocking(true)
        .map_err(|_| "Could not configure the Office listener.")?;
    Ok(listener)
}

pub(super) fn certificate() -> Result<(Vec<u8>, Zeroizing<Vec<u8>>), String> {
    let signed = rcgen::generate_simple_self_signed(vec![NAME.into()])
        .map_err(|_| "Could not create the Office TLS certificate.")?;
    Ok((
        signed.cert.der().to_vec(),
        Zeroizing::new(signed.signing_key.serialize_der()),
    ))
}

struct BoundedStream(TcpStream, Instant);

impl BoundedStream {
    fn remaining(&self) -> io::Result<Duration> {
        self.1
            .checked_duration_since(Instant::now())
            .filter(|time| !time.is_zero())
            .ok_or(io::ErrorKind::TimedOut.into())
    }
}

impl Read for BoundedStream {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.0.set_read_timeout(Some(self.remaining()?))?;
        self.0.read(buf)
    }
}

impl Write for BoundedStream {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.0.set_write_timeout(Some(self.remaining()?))?;
        self.0.write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.0.flush()
    }
}

fn read_frame<T: DeserializeOwned>(stream: &mut impl Read, limit: usize) -> io::Result<T> {
    let mut length = [0; 4];
    stream.read_exact(&mut length)?;
    let length = u32::from_be_bytes(length) as usize;
    if length == 0 || length > limit {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let mut bytes = Zeroizing::new(vec![0; length]);
    stream.read_exact(&mut bytes)?;
    serde_json::from_slice(&bytes).map_err(|_| io::ErrorKind::InvalidData.into())
}

fn write_frame<T: Serialize>(stream: &mut impl Write, value: &T, limit: usize) -> io::Result<()> {
    let bytes = Zeroizing::new(serde_json::to_vec(value).map_err(|_| io::ErrorKind::InvalidData)?);
    if bytes.len() > limit {
        return Err(io::ErrorKind::InvalidData.into());
    }
    stream.write_all(&(bytes.len() as u32).to_be_bytes())?;
    stream.write_all(&bytes)?;
    stream.flush()
}

struct Service {
    store: Store,
    auth_window: Instant,
    auth_count: usize,
    auth_by_user: HashMap<String, usize>,
}

impl Service {
    fn identity(&self, user: &str) -> Result<Identity, String> {
        let employee = self.store.employee(user)?;
        Ok(Identity {
            office: self.store.data.name.clone(),
            username: user.into(),
            display_name: employee.display_name,
            role: employee.role,
        })
    }

    fn auth_slot(&mut self, user: &str) -> Result<(), String> {
        if self.auth_window.elapsed() >= Duration::from_secs(30) {
            self.auth_window = Instant::now();
            self.auth_count = 0;
            self.auth_by_user.clear();
        }
        if self.auth_count >= 24 {
            return Err("Too many Office sign-in attempts. Try again in 30 seconds.".into());
        }
        self.auth_count += 1;
        let label = super::store::username(user).unwrap_or_default();
        let count = self.auth_by_user.entry(label).or_default();
        if *count >= 6 {
            return Err(
                "Too many attempts for this Office account. Try again in 30 seconds.".into(),
            );
        }
        *count += 1;
        Ok(())
    }

    fn dispatch(&mut self, request: Request) -> Result<Reply, String> {
        let user = match request {
            Request::Workspace { .. } => return Err("Use the Office workspace protocol.".into()),
            Request::Login { username, password } => {
                self.auth_slot(&username)?;
                self.store.verify(&username, &password)?
            }
            Request::RequestDevice {
                code,
                token,
                name,
                device,
            } => {
                self.auth_slot("device-enrollment")?;
                self.store
                    .request_device(&code, &token, &name, &device, None)?;
                return Ok(Reply::DevicePending);
            }
            Request::EnrollCurrentDevice {
                session,
                token,
                device,
            } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                self.auth_slot(&user)?;
                let employee = self.store.employee(&user)?;
                self.store.request_device(
                    "",
                    &token,
                    &employee.display_name,
                    &device,
                    Some(&user),
                )?;
                return Ok(Reply::DevicePending);
            }
            Request::LoginDevice { token } => {
                self.auth_slot(token.get(..32).unwrap_or("invalid-device"))?;
                return Ok(match self.store.device_login(&token)? {
                    DeviceLogin::Pending => Reply::DevicePending,
                    DeviceLogin::Approved { username, session } => Reply::SignedIn {
                        identity: self.identity(&username)?,
                        session,
                    },
                });
            }
            Request::Register {
                invitation,
                username,
                display_name,
                password,
            } => {
                self.auth_slot(&username)?;
                self.store
                    .register(&invitation, &username, &display_name, &password)?
            }
            Request::Status { session } => {
                return Ok(match self.store.session(&session)? {
                    Some(user) => Reply::Connected {
                        identity: self.identity(&user)?,
                    },
                    _ => Reply::SessionExpired,
                });
            }
            Request::Logout { session } => {
                self.store.logout(&session)?;
                return Ok(Reply::SignedOut);
            }
            Request::ChangePassword { session, old, new } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                if user == self.store.data.admin {
                    return Err(
                        "Change the host administrator password on the hosting computer.".into(),
                    );
                }
                self.auth_slot(&user)?;
                self.store.change_password(&user, &old, &new)?;
                return Ok(Reply::Updated);
            }
            Request::Employees { session } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                return Ok(Reply::Employees {
                    employees: self.store.employees(&user)?,
                });
            }
            Request::Invitations { session } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                self.store.require_admin(&user)?;
                return Ok(Reply::Invitations {
                    invitations: self.store.invitations()?,
                    new_invitation: None,
                });
            }
            Request::IssueInvitation { session, role } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                let (_, token) = self.store.invite(&user, role)?;
                return Ok(Reply::Invitations {
                    invitations: self.store.invitations()?,
                    new_invitation: Some(Zeroizing::new(token)),
                });
            }
            Request::RevokeInvitation { session, id } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                self.store.revoke(&user, &id)?;
                return Ok(Reply::Invitations {
                    invitations: self.store.invitations()?,
                    new_invitation: None,
                });
            }
            Request::Manage {
                session,
                username,
                change,
            } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                self.store.manage(&user, &username, change)?;
                return Ok(Reply::Updated);
            }
            Request::Authorize {
                session,
                project,
                permission,
            } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                self.store.authorize(&user, &project, permission)?;
                return Ok(Reply::Updated);
            }
            Request::Grant {
                session,
                project,
                username,
                permission,
                enabled,
            } => {
                let Some(user) = self.store.session(&session)? else {
                    return Ok(Reply::SessionExpired);
                };
                self.store
                    .grant(&user, &project, &username, permission, enabled)?;
                return Ok(Reply::Updated);
            }
        };
        let identity = self.identity(&user)?;
        let session = self.store.start_session(&user)?;
        Ok(Reply::SignedIn {
            identity,
            session: Zeroizing::new(session),
        })
    }
}

pub(super) struct Host {
    pub pairing: Pairing,
    service: Arc<Mutex<Service>>,
    stop: Arc<AtomicBool>,
    worker: Option<JoinHandle<()>>,
}

impl Host {
    pub fn start(listener: TcpListener, store: Store) -> Result<Self, String> {
        let address = listener
            .local_addr()
            .map_err(|_| "Could not read the listener address.")?;
        let pairing = Pairing {
            address,
            certificate: store.data.certificate.clone(),
        };
        let key = PrivatePkcs8KeyDer::from(store.data.private_key.to_vec());
        let mut tls =
            ServerConfig::builder_with_provider(office_tls_provider())
                .with_protocol_versions(&[&rustls::version::TLS13])
                .map_err(|_| "Could not configure Office TLS.")?
                .with_no_client_auth()
                .with_single_cert(
                    vec![CertificateDer::from(pairing.certificate.clone())],
                    key.into(),
                )
                .map_err(|_| "Could not configure the Office TLS identity.")?;
        tls.alpn_protocols = vec![PROTOCOL.to_vec()];
        let tls = Arc::new(tls);
        let service = Arc::new(Mutex::new(Service {
            store,
            auth_window: Instant::now(),
            auth_count: 0,
            auth_by_user: HashMap::new(),
        }));
        let stop = Arc::new(AtomicBool::new(false));
        let stopping = Arc::clone(&stop);
        let shared = Arc::clone(&service);
        let worker = thread::Builder::new()
            .name("veil-office".into())
            .spawn(move || serve(listener, tls, shared, stopping))
            .map_err(|_| "Could not start the Office listener.")?;
        Ok(Self {
            pairing,
            service,
            stop,
            worker: Some(worker),
        })
    }

    pub fn healthy(&self) -> bool {
        self.worker
            .as_ref()
            .is_some_and(|worker| !worker.is_finished())
    }

    pub fn identity(&self) -> Result<Identity, String> {
        let service = self
            .service
            .lock()
            .map_err(|_| "Office storage is unavailable.")?;
        service.identity(&service.store.data.admin)
    }

    pub fn invitations(&self) -> Result<Vec<Invitation>, String> {
        self.with_store(|store| store.invitations())
    }

    pub fn invite(&self) -> Result<(Invitation, String), String> {
        self.invite_as(Role::Member)
    }

    pub fn invite_as(&self, role: Role) -> Result<(Invitation, String), String> {
        self.with_store(|store| store.invite(&store.data.admin.clone(), role))
    }

    pub fn revoke(&self, id: &str) -> Result<(), String> {
        self.with_store(|store| store.revoke(&store.data.admin.clone(), id))
    }

    pub(super) fn with_store<T>(
        &self,
        operation: impl FnOnce(&mut Store) -> Result<T, String>,
    ) -> Result<T, String> {
        let mut service = self
            .service
            .lock()
            .map_err(|_| "Office storage is unavailable.")?;
        operation(&mut service.store)
    }
}

impl Drop for Host {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Release);
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

fn serve(
    listener: TcpListener,
    config: Arc<ServerConfig>,
    service: Arc<Mutex<Service>>,
    stop: Arc<AtomicBool>,
) {
    let mut children: Vec<(JoinHandle<()>, TcpStream)> = Vec::new();
    while !stop.load(Ordering::Acquire) {
        let mut index = 0;
        while index < children.len() {
            if children[index].0.is_finished() {
                let (child, _) = children.swap_remove(index);
                let _ = child.join();
            } else {
                index += 1;
            }
        }
        match listener.accept() {
            Ok((tcp, peer)) if local_ip(peer.ip()) && children.len() < CONNECTIONS => {
                let Ok(control) = tcp.try_clone() else {
                    continue;
                };
                let (config, service, stop) = (config.clone(), service.clone(), stop.clone());
                if let Ok(worker) = thread::Builder::new()
                    .name("veil-office-peer".into())
                    .spawn(move || serve_peer(tcp, config, service, &stop))
                {
                    children.push((worker, control));
                }
            }
            Ok(_) => thread::sleep(Duration::from_millis(20)),
            Err(err) if err.kind() == io::ErrorKind::WouldBlock => {
                thread::sleep(Duration::from_millis(20))
            }
            Err(err) if err.kind() == io::ErrorKind::Interrupted => {}
            Err(_) => break,
        }
    }
    stop.store(true, Ordering::Release);
    drop(listener);
    for (_, socket) in &children {
        let _ = socket.shutdown(Shutdown::Both);
    }
    for (child, _) in children {
        let _ = child.join();
    }
}

fn serve_peer(
    tcp: TcpStream,
    config: Arc<ServerConfig>,
    service: Arc<Mutex<Service>>,
    stop: &AtomicBool,
) {
    if tcp.set_nonblocking(false).is_err() {
        return;
    }
    let Ok(connection) = ServerConnection::new(config) else {
        return;
    };
    let mut stream = StreamOwned::new(connection, BoundedStream(tcp, Instant::now() + DEADLINE));
    let Ok(request) = read_frame(&mut stream, MAX_REQUEST) else {
        return;
    };
    if stream.conn.alpn_protocol() != Some(PROTOCOL) {
        return;
    }
    if let Request::Workspace { session, operation } = request {
        serve_workspace(&mut stream, &service, stop, &session, operation);
        return;
    }
    let response = {
        let Ok(mut service) = service.lock() else {
            return;
        };
        if stop.load(Ordering::Acquire) || stream.sock.remaining().is_err() {
            return;
        }
        service
            .dispatch(request)
            .unwrap_or_else(|message| Reply::Rejected { message })
    };
    let _ = write_frame(&mut stream, &response, MAX_REPLY);
}

// Keep the configured Office TLS provider shared by the client and host.
#[allow(deprecated, reason = "Provider migration requires Windows and Linux Office interoperability tests")]
fn office_tls_provider() -> Arc<rustls::crypto::CryptoProvider> {
    Arc::new(rustls::crypto::ring::default_provider())
}

// The host bounds simultaneous large transfers and parser workers independently of
// ordinary sign-in, browsing and status connections.
pub(super) struct TransferSlot;
impl TransferSlot {
    pub fn acquire() -> Result<Self, String> {
        let mut count = TRANSFERS.load(Ordering::Relaxed);
        while count < 2 {
            match TRANSFERS.compare_exchange_weak(count, count + 1, Ordering::AcqRel, Ordering::Relaxed) {
                Ok(_) => return Ok(Self),
                Err(current) => count = current,
            }
        }
        Err("The Office host is busy transferring files. Try again shortly.".into())
    }
}
impl Drop for TransferSlot {
    fn drop(&mut self) {
        TRANSFERS.fetch_sub(1, Ordering::Release);
    }
}

fn serve_workspace(
    stream: &mut StreamOwned<ServerConnection, BoundedStream>,
    service: &Mutex<Service>,
    stop: &AtomicBool,
    session: &str,
    operation: Operation,
) {
    fn respond(stream: &mut impl Write, result: Result<Transfer, String>) {
        let (reply, bytes) = match result {
            Ok(transfer) => (
                Reply::Workspace {
                    output: transfer.output,
                },
                transfer.bytes,
            ),
            Err(message) => (Reply::Rejected { message }, None),
        };
        if write_frame(stream, &reply, MAX_REPLY).is_ok() {
            if let Some(bytes) = bytes {
                let _ = stream.write_all(&bytes).and_then(|_| stream.flush());
            }
        }
    }

    fn receive(
        stream: &mut StreamOwned<ServerConnection, BoundedStream>,
        length: usize,
        ready: Output,
    ) -> io::Result<Zeroizing<Vec<u8>>> {
        stream.sock.1 = Instant::now() + TRANSFER_TIMEOUT;
        write_frame(stream, &Reply::Workspace { output: ready }, MAX_REPLY)?;
        let mut received = Zeroizing::new(vec![0; length]);
        stream.read_exact(&mut received)?;
        stream.sock.1 = Instant::now() + VALIDATE_TIMEOUT;
        Ok(received)
    }

    let access = |op| {
        let mut service = service
            .lock()
            .map_err(|_| "Office storage is unavailable.")?;
        if stop.load(Ordering::Acquire) {
            return Err("The Office host stopped.".into());
        }
        let actor = service
            .store
            .session(session)?
            .ok_or("The Office session ended. Sign in again.")?;
        if let Operation::DiscardPublication { confirmation } = op {
            service.store.discard_publication(&actor, &super::store::digest(session), confirmation);
            return Ok(Output::PreviewDiscarded.into());
        }
        service.store.work(&actor, op)
    };
    match operation {
        Operation::Upload { file } => {
            let ready = access(Operation::Upload { file: file.clone() });
            if !matches!(
                ready,
                Ok(Transfer {
                    output: Output::UploadReady,
                    ..
                })
            ) {
                respond(stream, ready);
                return;
            }
            let _slot = match TransferSlot::acquire() {
                Ok(slot) => slot,
                Err(error) => {
                    respond(stream, Err(error));
                    return;
                }
            };
            let Ok(received) = receive(stream, file.length, Output::UploadReady) else {
                return;
            };
            let result = (|| {
                let (extracted, warnings) = workspace::validate(&file, &received)?;
                let mut service = service
                    .lock()
                    .map_err(|_| "Office storage is unavailable.")?;
                if stop.load(Ordering::Acquire) {
                    return Err("The Office host stopped.".into());
                }
                let actor = service
                    .store
                    .session(session)?
                    .ok_or("The Office session ended. Sign in again.")?;
                service
                    .store
                    .finish_upload(&actor, &file, &received, &extracted, &warnings)
                    .map(Into::into)
            })();
            respond(stream, result);
        }
        Operation::Publish { review } => {
            let ready = access(Operation::Publish {
                review: review.clone(),
            });
            if !matches!(
                ready,
                Ok(Transfer {
                    output: Output::ReviewReady,
                    ..
                })
            ) {
                respond(stream, ready);
                return;
            }
            let _slot = match TransferSlot::acquire() {
                Ok(slot) => slot,
                Err(error) => {
                    respond(stream, Err(error));
                    return;
                }
            };
            let Ok(received) = receive(stream, review.length, Output::ReviewReady) else {
                return;
            };
            let result = (|| {
                let mut service = service
                    .lock()
                    .map_err(|_| "Office storage is unavailable.")?;
                if stop.load(Ordering::Acquire) {
                    return Err("The Office host stopped.".into());
                }
                let actor = service
                    .store
                    .session(session)?
                    .ok_or("The Office session ended. Sign in again.")?;
                service
                    .store
                    .finish_publication(&actor, &review, &received, &super::store::digest(session))
            })();
            respond(stream, result);
        }
        download @ (Operation::Download { .. }
        | Operation::VerifyProcessedDownload { .. }
        | Operation::AnalysisSource { .. }
        | Operation::Restore { .. }) => {
            let _slot = match TransferSlot::acquire() {
                Ok(slot) => slot,
                Err(error) => {
                    respond(stream, Err(error));
                    return;
                }
            };
            stream.sock.1 = Instant::now() + TRANSFER_TIMEOUT;
            respond(stream, access(download));
        }
        other => respond(stream, access(other)),
    }
}
