import { useEffect, useRef, useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import "./OfficePanel.css";
import OfficeWorkspace from "./OfficeWorkspace";
import { OfficeSettings } from "./OfficeSettings";
import { OfficeBackups } from "./OfficeBackups";
import { Icon } from "./Icon";
import { OfficeHostingNetwork, OfficePasswordFields } from "./OfficeSetup";

type Mode = "personal" | "hosting" | "host_stopped" | "connected" | "disconnected" | "signed_out";
type Role = "admin" | "member" | "reviewer";
type Employee = { username: string; display_name: string; role: Role; state: "active" | "suspended"; host_owner: boolean };
type EmployeeChange = "suspend" | "reactivate" | "remove" | { set_role: { role: Role } };
type Status = {
  mode: Mode;
  has_local_office: boolean;
  identity: { office: string; display_name: string; username: string; role: Role } | null;
  address: string | null;
  pairing: string | null;
  fingerprint: string | null;
  invitations: { id: string; expires_at: number }[] | null;
  new_invitation: string | null;
  warning: string | null;
  employees: Employee[] | null;
  recovery_code: string | null;
};
type Screen = "choose" | "create" | "start" | "start_recovered" | "join" | "login" | "recover";
type OfficeSection = "documents" | "team" | "settings";
type Credentials = { username: string; password: string };
type Endpoint = { pairing: string; address: string };
type Action =
  | { action: "personal" | "status" | "stop" | "reconnect" | "logout" | "invite" }
  | { action: "revoke"; id: string }
  | { action: "invite_role"; role: "member" | "reviewer" }
  | { action: "employees" | "issue_recovery" | "invitations" }
  | { action: "manage_employee"; username: string; change: EmployeeChange }
  | { action: "change_password"; old: string; new: string }
  | { action: "recover"; code: string; password: string }
  | { action: "start" | "start_recovered"; address: string; password: string }
  | ({ action: "create"; address: string; name: string; display_name: string } & Credentials)
  | ({ action: "join"; display_name: string; invitation: string } & Credentials & Endpoint)
  | ({ action: "login" } & Credentials & Endpoint);

const labels: Record<Mode, string> = {
  personal: "Personal",
  hosting: "Hosting",
  host_stopped: "Hosting interrupted",
  connected: "Connected",
  disconnected: "Disconnected",
  signed_out: "Session ended",
};
const reconnectDelays = [2_000, 4_000, 8_000, 16_000, 30_000];
const sectionLabels: Record<OfficeSection, string> = { documents: "Documents", team: "Team", settings: "Settings" };
const roleLabels: Record<Role, string> = { admin: "Administrator", member: "Member", reviewer: "Reviewer" };

function readOfficeInvitation(message: string) {
  const pairing = /^Pairing code:[ \t]*(veil-office-v1\.[A-Za-z0-9_-]+)[ \t]*\r?$/mi.exec(message)?.[1];
  const invitation = /^Invitation code:[ \t]*([A-Za-z0-9_-]{1,100})[ \t]*\r?$/mi.exec(message)?.[1];
  return pairing && invitation ? { pairing, invitation } : null;
}

export default function OfficePanel({ onPersonal, entities, onInferenceSetup }: {
  onPersonal: (notice?: string) => void; entities: string[]; onInferenceSetup: () => void;
}) {
  const [screen, setScreen] = useState<Screen>("choose");
  const [section, setSection] = useState<OfficeSection>("documents");
  const [status, setStatus] = useState<Status | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copyNotice, setCopyNotice] = useState("");
  const [copyFallback, setCopyFallback] = useState("");
  const [showOtherAddress, setShowOtherAddress] = useState(false);
  const [removeUser, setRemoveUser] = useState<string | null>(null);
  const running = useRef(false);
  const revision = useRef(0);
  const pendingUpload = useRef<{ scope: string; id: string } | null>(null);
  const host = status?.mode === "hosting" || status?.mode === "host_stopped";
  const client = status?.mode === "connected" || status?.mode === "disconnected" || status?.mode === "signed_out";

  useEffect(() => {
    let current = true;
    void invoke<Status>("office_action", { action: { action: "status" } }).then(
      (result) => { if (current) setStatus(result); },
      (failure) => { if (current) setError(String(failure)); },
    );
    return () => { current = false; };
  }, []);

  useEffect(() => {
    const mode = status?.mode;
    if (mode !== "connected" && mode !== "disconnected") return;
    let current = true;
    let attempt = 0;
    let timer: number;
    function schedule() {
      const delay = mode === "connected" ? 20_000 : reconnectDelays[attempt];
      if (current && delay !== undefined) timer = window.setTimeout(() => void check(), delay);
    }
    async function check() {
      if (!current) return;
      if (running.current || document.visibilityState !== "visible") { schedule(); return; }
      if (mode === "disconnected") attempt += 1;
      const checkRevision = revision.current;
      try {
        const next = await invoke<Status>("office_action", { action: { action: "reconnect" } });
        if (current && revision.current === checkRevision) setStatus((prev) => ({
            ...next,
            employees: next.mode === "connected" ? prev?.employees ?? null : null,
            invitations: next.mode === "connected" ? prev?.invitations ?? null : null,
        }));
      } catch {
        if (current && revision.current === checkRevision) setStatus((prev) => prev && {
            ...prev, mode: "disconnected", warning: "Could not check the Office connection. Try reconnecting.",
        });
      } finally {
        schedule();
      }
    }
    schedule();
    return () => { current = false; window.clearTimeout(timer); };
  }, [status?.mode]);

  function open(next: Screen) {
    setError("");
    setShowOtherAddress(false);
    setScreen(next);
  }

  async function run(action: Action, leave = false) {
    if (running.current) return;
    running.current = true;
    revision.current += 1;
    setBusy(true);
    setError("");
    setCopyNotice("");
    setCopyFallback("");
    try {
      const next = await invoke<Status>("office_action", { action });
      setStatus(next);
      setRemoveUser(null);
      if (next.mode === "personal") {
        setScreen("choose");
        setSection("documents");
      }
      if (leave) onPersonal(next.warning ?? undefined);
    } catch (failure) {
      setError(String(failure));
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const read = (field: string) => String(form.get(field) ?? "");
    const password = read("password");
    if ((screen === "create" || screen === "join") && password !== read("confirm")) {
      setError("The passwords do not match.");
      return;
    }
    const isHosting = screen === "create" || screen === "start" || screen === "start_recovered";
    const lanAddress = form.has("host_ip") ? read("host_ip").trim() : read("host_adapter");
    const hostAddress = read("host_scope") === "lan" ? lanAddress : "127.0.0.1";
    if (isHosting && !hostAddress) {
      setError("Choose this computer’s network address before hosting.");
      return;
    }
    const officeMessage = read("pairing").trim();
    const bundled = screen === "join" || screen === "login" ? readOfficeInvitation(officeMessage) : null;
    const invitation = bundled?.invitation ?? read("invitation").trim();
    if (bundled && bundled.pairing.length > 8192) {
      setError("The Office invitation is too long. Ask your host for a new invitation.");
      return;
    }
    if (screen === "join" && !invitation) {
      setError("Paste the full invitation from your host, or enter both codes under Separate codes.");
      return;
    }
    for (const name of ["password", "confirm", "invitation"]) {
      const field = event.currentTarget.elements.namedItem(name);
      if (field instanceof HTMLInputElement) field.value = "";
    }
    const address = isHosting ? `${hostAddress}:${read("port") || "7443"}` : read("address");
    const username = read("username");
    const display_name = read("display_name");
    const pairing = bundled?.pairing ?? officeMessage;
    if (screen === "create") void run({ action: screen, address, username, display_name, password, name: read("name") });
    if (screen === "start" || screen === "start_recovered") void run({ action: screen, address, password });
    if (screen === "join") void run({ action: screen, address, username, password, display_name, pairing, invitation });
    if (screen === "login") void run({ action: screen, address, username, password, pairing });
  }

  async function copy(value: string, label: string) {
    setCopyFallback("");
    try {
      await navigator.clipboard.writeText(value);
      setCopyNotice(`${label} copied.`);
    } catch {
      setCopyFallback(label);
      setCopyNotice("Select the text and copy it manually.");
    }
  }

  const invitationMessage = status?.new_invitation && status.pairing
    ? `In Veil, open Office, select Connect to an Office, and paste this message into Office invitation.\n\nPairing code: ${status.pairing}\nInvitation code: ${status.new_invitation}`
    : "";
  const creating = screen === "create";
  const startingRecovered = screen === "start_recovered";
  const starting = screen === "start" || startingRecovered;
  const joining = screen === "join";
  const login = screen === "login";
  const recovering = screen === "recover";
  const showForm = (!host && !client && screen !== "choose") || (status?.mode === "signed_out" && login);
  const choosing = status?.mode === "personal" && screen === "choose";
  const online = status?.mode === "hosting" || status?.mode === "connected";
  const administrator = status?.identity?.role === "admin";
  const currentSection = section === "team" && !administrator ? "documents" : section;
  return (
    <div className="office-panel" aria-busy={busy}>
      {!choosing && <div className="office-controls office-mode-controls">
        <button type="button" className="secondary-button" disabled={busy}
          onClick={() => status ? void run({ action: "personal" }, true) : onPersonal()}>
          <Icon name="home" />{host ? "Stop hosting and return to Personal" : "Return to Personal"}
        </button>
        {busy && <span role="status">Working…</span>}
      </div>}
      {error && <div className="error" role="alert">{error}</div>}
      {status?.warning && <p className="office-message" role="status">{status.warning}</p>}
      {!status && !error && <p role="status">Checking Office availability…</p>}

      {choosing && <div className="office-choices">
        <section className="view-details">
          <h2>Personal</h2>
          <p>Use this computer’s documents and Vault offline.</p>
          <div className="office-controls">
            <button type="button" className="secondary-button" disabled={busy} onClick={() => onPersonal()}><Icon name="home" />Return to Personal</button>
          </div>
        </section>
        <section className="view-details">
          <h2>Host an Office</h2>
          <p>{status?.has_local_office ? "Start your saved Office and invite teammates." : "Create a shared space for your team on this computer."}</p>
          <div className="office-controls">
            <button type="button" className="primary" disabled={busy} onClick={() => open(status?.has_local_office ? "start" : "create")}>
              {status?.has_local_office ? "Start hosting" : "Create an Office"}
            </button>
          </div>
        </section>
        <section className="view-details">
          <h2>Join your team</h2>
          <p>Use an invitation from your host or sign in with your existing account.</p>
          <div className="office-controls">
            <button type="button" className="primary" disabled={busy} onClick={() => open("join")}>Connect to an Office</button>
          </div>
        </section>
      </div>}
      {choosing && <details className="office-start-recovery">
        <summary>Backups and recovery</summary>
        <OfficeBackups hosting={false} busy={busy} heading={false} />
        <div className="office-controls">
          {status?.has_local_office && <button type="button" className="secondary-button" disabled={busy}
            onClick={() => open("recover")}>Recover administrator password</button>}
          <button type="button" className="secondary-button" disabled={busy}
            onClick={() => open("start_recovered")}>Host recovered Office</button>
        </div>
      </details>}

      {recovering && <section className="view-details">
        <h2>Recover administrator password</h2>
        <p>Paste the recovery code you saved for this Office. Use the original computer account.</p>
        <form className="office-form" onSubmit={(event) => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          const password = String(fields.get("password") ?? "");
          if (password !== fields.get("confirm")) { setError("The passwords do not match."); return; }
          event.currentTarget.reset();
          void run({ action: "recover", code: String(fields.get("code") ?? ""), password });
        }}>
          <fieldset disabled={busy}>
            <label>Recovery code<input type="password" name="code" required maxLength={120} autoComplete="off" /></label>
            <OfficePasswordFields />
            <div className="office-controls">
              <button type="submit" className="primary">Recover password</button>
              <button type="button" className="secondary-button" onClick={() => open("choose")}>Back</button>
            </div>
          </fieldset>
        </form>
      </section>}

      {showForm && !recovering && <section className="view-details">
        <h2>{creating ? "Create an Office" : startingRecovered ? "Host recovered Office" : starting ? "Host your Office" : joining ? "Join an Office" : "Sign in to an Office"}</h2>
        {startingRecovered && <p>Stop the original host before using the recovered copy on your network.</p>}
        <form key={screen} className="office-form" onSubmit={submit} onInvalidCapture={(event) => {
          const details = (event.target as HTMLElement).closest("details");
          if (details) details.open = true;
        }}>
          <fieldset disabled={busy}>
            {(joining || login) && <>
              {status?.mode !== "signed_out" && <button type="button" className="office-text-action" onClick={() => open(joining ? "login" : "join")}>
                {joining ? "I already have an account" : "I have a new invitation"}
              </button>}
              <p id="office-trust" className="office-field-note">{joining
                ? "Paste the full message from your host."
                : status?.mode === "signed_out" && status.pairing
                  ? "Your connection is saved. Enter your account password."
                  : "Use the pairing code sent by your host and your existing account details."}</p>
              {login && status?.mode === "signed_out" && status.pairing
                ? <details className="office-connection-options">
                  <summary>Connection details</summary>
                  <label>Office pairing code<textarea name="pairing" rows={3} maxLength={8500} required
                    defaultValue={status.pairing} autoComplete="off" spellCheck={false} /></label>
                </details>
                : <label>{joining ? "Office invitation" : "Office pairing code"}<textarea name="pairing" rows={3} maxLength={8500}
                  required aria-describedby="office-trust" autoComplete="off" spellCheck={false} /></label>}
              {joining && <details className="office-connection-options">
                <summary>Separate codes</summary>
                <p className="office-field-note">Enter the pairing code above and the invitation code here.</p>
                <label>Invitation code<input name="invitation" type="password" maxLength={100} autoComplete="off" /></label>
              </details>}
            </>}
            {creating && <label>Office name<input name="name" required maxLength={120} /></label>}
            {(creating || joining) && <label>{creating ? "Administrator display name" : "Display name"}<input name="display_name" required maxLength={120} autoComplete="name" /></label>}
            {!starting && <label>Username<input name="username" required minLength={3} maxLength={48} autoComplete="username"
              defaultValue={status?.mode === "signed_out" ? status.identity?.username : ""} /></label>}
            {creating || joining ? <OfficePasswordFields label={creating ? "Administrator password" : "New password"} />
              : <label>{starting ? "Administrator password" : "Password"}
                <input name="password" type="password" required maxLength={256} autoComplete="current-password" /></label>}
            {(creating || starting) && <OfficeHostingNetwork />}
            {(joining || login) && <div className="office-alternate-address">
              <button type="button" className="office-text-action" aria-expanded={showOtherAddress} aria-controls="office-alternate-address"
                onClick={() => setShowOtherAddress(!showOtherAddress)}>Use a different network address</button>
              <div id="office-alternate-address" hidden={!showOtherAddress}>
                <label>Address and port<input name="address" disabled={!showOtherAddress} autoComplete="off" maxLength={64} placeholder="192.168.1.20:7443" /></label>
                <p className="office-field-note">Enter the updated address from your host.</p>
              </div>
            </div>}
            <div className="office-controls">
              <button type="submit" className="primary">{creating ? "Create and host" : startingRecovered ? "Choose folder and host" : starting ? "Start hosting" : joining ? "Join Office" : "Sign in"}</button>
              <button type="button" className="secondary-button" onClick={() => open("choose")}>Back</button>
            </div>
          </fieldset>
        </form>
      </section>}

      {status?.identity && !showForm && <section className="view-details office-identity" aria-label="Office connection">
        <div className="office-heading">
          <div><h2>{status.identity.office}</h2>
            <p>{status.identity.display_name} <span>· {roleLabels[status.identity.role]}</span></p></div>
          <span className={`office-status ${online ? "office-online" : ""}`} role="status">
            <span aria-hidden="true" />{labels[status.mode]}
          </span>
        </div>
        <details className="office-connection-details">
          <summary>Connection details</summary>
          <dl className="office-details">
            <dt>Username</dt><dd>{status.identity.username}</dd>
            <dt>Host address</dt><dd>{status.address}</dd>
            <dt>Certificate fingerprint</dt><dd className="office-fingerprint">{status.fingerprint}</dd>
          </dl>
          {status.mode === "connected" && <button type="button" className="secondary-button" disabled={busy}
            onClick={() => void run({ action: "reconnect" })}>Check connection</button>}
        </details>
        {host && <div className="office-controls">
          {status.mode === "hosting" && currentSection !== "team" && <button type="button" className="primary" disabled={busy}
            onClick={() => setSection("team")}>Invite employees</button>}
          <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({ action: "stop" })}>Stop hosting</button>
        </div>}
        {client && <div className="office-controls">
          {status.mode === "signed_out" && <button type="button" className="primary" disabled={busy} onClick={() => open("login")}>Sign in again</button>}
          {status.mode === "disconnected" && <button type="button" className="primary" disabled={busy}
            onClick={() => void run({ action: "reconnect" })}>Reconnect</button>}
          <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({ action: "logout" })}>Leave Office</button>
        </div>}
      </section>}

      {online && <nav className="office-sections" aria-label="Office sections">
        {(["documents", ...(administrator ? ["team" as const] : []), "settings"] as const).map((item) =>
          <button key={item} type="button" aria-current={currentSection === item ? "page" : undefined}
            onClick={() => setSection(item)}>{sectionLabels[item]}</button>)}
      </nav>}
      {online && status.identity && <div hidden={currentSection !== "documents"}>
        <OfficeWorkspace key={`${status.fingerprint}:${status.identity.username}`} admin={status.identity.role === "admin"} entities={entities} onInferenceSetup={onInferenceSetup}
          uploadId={(scope) => {
            const key = `${status.fingerprint}:${status.identity?.username}:${scope}`;
            if (pendingUpload.current?.scope !== key) pendingUpload.current = { scope: key, id: crypto.randomUUID() };
            return pendingUpload.current.id;
          }}
          uploaded={(id) => { if (pendingUpload.current?.id === id) pendingUpload.current = null; }} />
      </div>}

      {online && administrator && <div hidden={currentSection !== "settings"}>
        <OfficeSettings busy={busy} host={host} address={status.address}
          onRename={() => void run({ action: host ? "status" : "reconnect" })} />
        {host && <OfficeBackups hosting busy={busy} />}
      </div>}

      {online && administrator && <section className="view-details office-invitations" hidden={currentSection !== "team"}>
        <h2>Employee invitations</h2>
        <p>Create an invitation for each employee. It works once and expires after 24 hours.</p>
        <div className="office-controls">
          <button type="button" className="primary" disabled={busy} onClick={() => void run({ action: "invite_role", role: "member" })}>Invite member</button>
          <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({ action: "invite_role", role: "reviewer" })}>Invite reviewer</button>
          <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({ action: "invitations" })}>{status.invitations ? "Refresh invitations" : "Load invitations"}</button>
        </div>
        {status.new_invitation && <div className="office-new-invitation">
          <button type="button" className="primary" onClick={() => void copy(
            invitationMessage || status.new_invitation || "", "Invitation"
          )}>{invitationMessage ? "Copy invitation" : "Copy invitation code"}</button>
          {!invitationMessage && <p className="office-field-note">Share this code with the Office pairing code.</p>}
          {copyFallback === "Invitation" && <label>Invitation<textarea rows={3} readOnly
            value={invitationMessage || status.new_invitation} spellCheck={false} /></label>}
        </div>}
        <details className="office-connection-options">
          <summary>Pairing for existing accounts</summary>
          <button type="button" className="secondary-button" disabled={busy || !status.pairing}
            onClick={() => void copy(status.pairing ?? "", "Pairing code")}>Copy pairing code</button>
          {copyFallback === "Pairing code" && <label>Pairing code<textarea rows={3} readOnly
            value={status.pairing ?? ""} spellCheck={false} /></label>}
        </details>
        {copyNotice && <p role="status">{copyNotice}</p>}
        {status.invitations && (status.invitations.length === 0 ? <p>No outstanding invitations.</p> : <ul className="office-invite-list">
          {status.invitations.map((invite) => <li key={invite.id}>
            <span><strong>{invite.id.slice(0, 8)}</strong> · expires {new Date(invite.expires_at * 1000).toLocaleString()}</span>
            <button type="button" className="secondary-button" disabled={busy} aria-label={`Revoke invitation ${invite.id.slice(0, 8)}`}
              onClick={() => void run({ action: "revoke", id: invite.id })}>Revoke</button>
          </li>)}
        </ul>)}
      </section>}
      {online && <section className="view-details" hidden={currentSection !== "settings"}>
        <h2>Office account</h2>
        <details>
          <summary>Change password</summary>
          <form className="office-form" onSubmit={(event) => {
            event.preventDefault();
            const fields = new FormData(event.currentTarget);
            const password = String(fields.get("new") ?? "");
            if (password !== fields.get("confirm")) { setError("The passwords do not match."); return; }
            event.currentTarget.reset();
            void run({ action: "change_password", old: String(fields.get("old") ?? ""), new: password });
          }}>
            <fieldset disabled={busy}>
              <label>Current password<input type="password" name="old" required maxLength={256} autoComplete="current-password" /></label>
              <OfficePasswordFields name="new" />
              {host && <p className="helper-note">Changing the host administrator password stops hosting. Start it again with the new password.</p>}
              <button className="primary" type="submit">Change password</button>
            </fieldset>
          </form>
        </details>
        {status.mode === "hosting" && <details>
          <summary>Administrator recovery</summary>
          <p>Keep one recovery code somewhere safe. A new code replaces the old one.</p>
          <button type="button" className="secondary-button" disabled={busy}
            onClick={() => void run({ action: "issue_recovery" })}>{status.recovery_code ? "Replace recovery code" : "Create recovery code"}</button>
          {status.recovery_code && <div className="office-new-invitation">
            {copyFallback === "Recovery code" && <label>Recovery code<input readOnly value={status.recovery_code} spellCheck={false} /></label>}
            <button className="secondary-button" type="button" onClick={() => void copy(status.recovery_code ?? "", "Recovery code")}>Copy recovery code</button>
            {copyNotice && <p role="status">{copyNotice}</p>}
          </div>}
        </details>}
      </section>}
      {online && administrator && <section className="view-details" hidden={currentSection !== "team"}>
        <h2>Employees</h2>
        <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({ action: "employees" })}>
          {status.employees ? "Refresh employees" : "Load employees"}
        </button>
        {status.employees && <ul className="office-invite-list">
          {status.employees.map((employee) => <li key={employee.username}>
            <span>{employee.display_name} ({employee.username}) · {roleLabels[employee.role]} · {employee.state}</span>
            {!employee.host_owner && employee.username !== status.identity?.username && <div className="office-controls">
              <label>Role<select disabled={busy} value={employee.role} onChange={(event) => void run({
                action: "manage_employee", username: employee.username,
                change: { set_role: { role: event.currentTarget.value as Role } },
              })}>
                <option value="admin">Administrator</option><option value="member">Member</option><option value="reviewer">Reviewer</option>
              </select></label>
              <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({
                action: "manage_employee", username: employee.username,
                change: employee.state === "active" ? "suspend" : "reactivate",
              })}>{employee.state === "active" ? "Suspend" : "Reactivate"}</button>
              {removeUser === employee.username ? <>
                <button type="button" className="danger-button" disabled={busy} onClick={() => void run({
                  action: "manage_employee", username: employee.username, change: "remove",
                })}>Confirm removal</button>
                <button type="button" className="secondary-button" onClick={() => setRemoveUser(null)}>Cancel</button>
              </> : <button type="button" className="secondary-button" disabled={busy}
                onClick={() => setRemoveUser(employee.username)}>Remove</button>}
            </div>}
          </li>)}
        </ul>}
      </section>}
    </div>
  );
}
