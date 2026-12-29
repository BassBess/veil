import { OfficeDialog } from "./OfficeControls";
import { t } from "./i18n";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { listen } from "@tauri-apps/api/event";
import { OfficeDeviceForm, OfficeDeviceManagement, type DeviceAccess, type DeviceOperation } from "./OfficeDeviceAccess";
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
type Status = DeviceAccess & {
  mode: Mode;
  has_local_office: boolean;
  can_host: boolean;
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
type Screen = "choose" | "create" | "start" | "start_recovered" | "join" | "login" | "recover" | "backups" | "device_create" | "device_start" | "device_start_recovered" | "device_join" | "device_connect";
type OfficeSection = "documents" | "team" | "settings";
type Credentials = { username: string; password: string };
type Endpoint = { pairing: string; address: string };
type Action =
  | { action: "device"; operation: DeviceOperation }
  | { action: "status" | "stop" | "reconnect" | "logout" | "invite" }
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
const sectionLabels: Record<OfficeSection, string> = { documents: "Shared projects", team: "Team", settings: "Office settings" };
const roleLabels: Record<Role, string> = { admin: "Administrator", member: "Member", reviewer: "Reviewer" };

function readOfficeInvitation(message: string) {
  const pairing = /^Pairing code:[ \t]*(veil-office-v1\.[A-Za-z0-9_-]+)[ \t]*\r?$/mi.exec(message)?.[1];
  const invitation = /^Invitation code:[ \t]*([A-Za-z0-9_-]{1,100})[ \t]*\r?$/mi.exec(message)?.[1];
  return pairing && invitation ? { pairing, invitation } : null;
}

export default function OfficePanel({ onPersonal, entities, onInferenceSetup, returnHost, visible, onActivity }: {
  onPersonal: () => void; visible: boolean; onActivity: (mode: "hosting" | "connected" | null) => void; entities: string[]; onInferenceSetup: () => void; returnHost: HTMLElement | null;
}) {
  const [screen, setScreen] = useState<Screen>("choose");
  const [section, setSection] = useState<OfficeSection>("documents");
  const [status, setStatus] = useState<Status | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [inviting, setInviting] = useState(false);
  const [inviteRole, setInviteRole] = useState<"member" | "reviewer">("member");
  const [copyNotice, setCopyNotice] = useState("");
  const [copyFallback, setCopyFallback] = useState("");
  const [showOtherAddress, setShowOtherAddress] = useState(false);
  const [removeUser, setRemoveUser] = useState<string | null>(null);
  const running = useRef(false);
  const revision = useRef(0);
  const [lastProject, setLastProject] = useState<{ scope: string; id: string } | null>(null);
  const pendingUpload = useRef<{ scope: string; id: string } | null>(null);
  const host = status?.mode === "hosting" || status?.mode === "host_stopped";
  const client = status?.mode === "connected" || status?.mode === "disconnected" || status?.mode === "signed_out";

  useEffect(() => {
    const mode = status?.mode;
    onActivity(mode === "hosting" || mode === "connected" ? mode : null);
    if (mode === "signed_out") pendingUpload.current = null;
  }, [status?.mode, onActivity]);

  useEffect(() => {
    let current = true;
    void invoke<Status>("office_action", { action: { action: "status" } }).then(
      (result) => { if (current) setStatus(result); },
      (failure) => { if (current) setError(String(failure)); },
    );
    return () => { current = false; };
  }, []);

  useEffect(() => {
    let active = true;
    const refresh = () => {
      if (running.current) return;
      const current = revision.current;
      void invoke<Status>("office_action", { action: { action: "status" } }).then(next => {
        if (active && revision.current === current) setStatus(previous => ({
          ...next, employees: previous?.employees ?? null, invitations: previous?.invitations ?? null, new_invitation: previous?.new_invitation ?? null,
          recovery_code: previous?.recovery_code ?? null,
        }));
      }, () => { /* Foreground actions show connection errors inline. */ });
    };
    const listener = listen("office-device-locked", () => {
      revision.current += 1;
      pendingUpload.current = null;
      setStatus(previous => previous?.device_session ? { ...previous, mode: "signed_out", warning: null } : previous);
      refresh();
    }).catch(() => undefined);
    const timer = status?.mode === "hosting" && status?.device_access
      ? window.setInterval(refresh, 2_500) : undefined;
    return () => { active = false; window.clearInterval(timer); void listener.then(unlisten => unlisten?.()); };
  }, [status?.mode, status?.device_access]);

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
      if (mode === "disconnected") attempt = Math.min(attempt + 1, reconnectDelays.length - 1);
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

  async function run(action: Action) {
    if (running.current) return;
    running.current = true;
    revision.current += 1;
    setBusy(true);
    setError("");
    setCopyNotice("");
    setCopyFallback("");
    try {
      const next = await invoke<Status>("office_action", { action });
      if (action.action === "employees" || action.action === "manage_employee") {
        setStatus(previous => ({ ...next, invitations: previous?.invitations ?? null }));
      } else if (action.action === "invite_role" || action.action === "invitations" || action.action === "revoke") {
        setStatus(previous => ({ ...next, employees: previous?.employees ?? null }));
      } else {
        setStatus(next);
        setInviting(false);
      }
      setRemoveUser(null);
      if (next.mode === "personal" || next.mode === "signed_out") pendingUpload.current = null;
      if (next.mode === "personal") setLastProject(null);
      if (next.mode === "personal" && (action.action !== "device" || action.operation.action !== "connect")) {
        setScreen("choose");
        setSection("documents");
      }
      if (action.action === "device" && action.operation.action === "connect" && next.mode !== "connected") {
        setScreen("device_connect");
      }
      if (next.mode === "hosting" || next.mode === "connected") setScreen("choose");
    } catch (failure) {
      setError(String(failure));
      if (action.action === "device" && action.operation.action === "start") setScreen(action.operation.recovered ? "device_start_recovered" : "device_start");
      if (action.action === "device" && action.operation.action === "connect") setScreen("device_connect");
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
      setCopyNotice(t("{0} copied.", t(label)));
    } catch {
      setCopyFallback(label);
      setCopyNotice("Select the text and copy it manually.");
    }
  }

  const invitationMessage = status?.new_invitation && status.pairing
    ? t("In Veil, open Office, select Join an Office, and paste this message into Office invitation.\n\nPairing code: {0}\nInvitation code: {1}", status.pairing, status.new_invitation)
    : "";
  const deviceScreen = screen === "device_create" || screen === "device_start" || screen === "device_start_recovered" || screen === "device_join" || screen === "device_connect" ? screen : null;
  const runDevice = (operation: DeviceOperation) => void run({ action: "device", operation });
  const creating = screen === "create";
  const startingRecovered = screen === "start_recovered";
  const starting = screen === "start" || startingRecovered;
  const joining = screen === "join";
  const login = screen === "login";
  const recovering = screen === "recover";
  const backups = screen === "backups";
  const reauth = status?.mode === "signed_out" || status?.mode === "disconnected";
  const showForm = !deviceScreen && !backups && ((!host && !client && screen !== "choose") || (reauth && login));
  const choosing = status?.mode === "personal" && screen === "choose";
  const online = status?.mode === "hosting" || status?.mode === "connected";
  const retainWorkspace = online || status?.mode === "disconnected";
  const workspaceScope = `${status?.fingerprint}:${status?.identity?.username}:${status?.identity?.role}`;
  const rememberProject = useCallback((id: string) => {
    setLastProject({ scope: workspaceScope, id });
  }, [workspaceScope]);
  function navigate(section: OfficeSection) {
    setSection(section);
    if (section === "team") void run({ action: "employees" });
  }
  function toggleInvite(open: boolean) {
    setInviting(open);
    setError("");
    setCopyFallback("");
    setCopyNotice("");
    setInviteRole("member");
    setStatus(previous => previous && { ...previous, new_invitation: null });
  }
  const administrator = status?.identity?.role === "admin";
  const currentSection = section === "team" && !administrator ? "documents" : section;
  const connection = status?.identity && !showForm && !deviceScreen && <section className={online ? "office-network" : "view-details office-identity"} aria-label={t("Office connection")}>
      {(!status.device_access || currentSection === "settings") && <div className="office-connection-details">
        <h2>{t(online ? "Network and security" : "Connection details")}</h2>
        <dl className="office-details">
          <dt>{t("Username")}</dt><dd>{status.identity.username}</dd>
          <dt>{t("Host address")}</dt><dd>{status.address}</dd>
          {online && <><dt>{t("Connection verification")}</dt><dd>{t("Pinned host certificate (TLS)")}</dd></>}
          <dt>{t("Certificate fingerprint")}</dt><dd className="office-fingerprint">{status.fingerprint}</dd>
        </dl>
        {status.mode === "connected" && <button type="button" className="secondary-button" disabled={busy}
          onClick={() => void run({ action: "reconnect" })}>{t("Check connection")}</button>}
      </div>}
      {host && <p className="helper-note">{t("To change the address or port, stop hosting and enter the new address when starting again.")}</p>}
      {host && <div className="office-controls">
        <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({ action: "stop" })}>{t("Stop hosting")}</button>
      </div>}
      {client && <div className="office-controls">
        {status.device_access && !status.device_session && status.mode === "connected" && currentSection === "settings" &&
          <button type="button" className="secondary-button" disabled={busy}
            onClick={() => runDevice({ action: "enroll_account" })}>{t("Enroll this device")}</button>}
        {status.mode === "signed_out" && <button type="button" className="primary" disabled={busy} onClick={() => {
          if (status.device_session) runDevice({ action: "connect", address: "" });
          else open("login");
        }}>{t(status.device_session ? "Reconnect" : "Sign in again")}</button>}
        {status.mode === "disconnected" && <button type="button" className="secondary-button" disabled={busy}
          onClick={() => {
            open(status.device_session ? "device_connect" : "login");
            setShowOtherAddress(true);
          }}>{t("Use a different network address")}</button>}
        {status.mode === "disconnected" && <button type="button" className="primary" disabled={busy}
          onClick={() => void run({ action: "reconnect" })}>{t("Reconnect")}</button>}
        <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({ action: "logout" })}>{t("Leave Office")}</button>
      </div>}
    </section>;

  const account = online && (host || (!status.device_session && !status.device_host)) && <section className="office-account">
      <h2>{t("Office account")}</h2>
      {(!status.device_session && !status.device_host) && <details>
        <summary>{t("Change password")}</summary>
        <form className="office-form" onSubmit={(event) => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          const password = String(fields.get("new") ?? "");
          if (password !== fields.get("confirm")) { setError("The passwords do not match."); return; }
          event.currentTarget.reset();
          void run({ action: "change_password", old: String(fields.get("old") ?? ""), new: password });
        }}>
          <fieldset disabled={busy}>
            <label>{t("Current password")}<input type="password" name="old" required maxLength={256} autoComplete="current-password" /></label>
            <OfficePasswordFields name="new" />
            {host && <p className="helper-note">{t("Changing the host administrator password stops hosting. Start it again with the new password.")}</p>}
            <button className="primary" type="submit">{t("Change password")}</button>
          </fieldset>
        </form>
      </details>}
      {status.mode === "hosting" && <details>
        <summary>{t("Administrator recovery")}</summary>
        <p>{t("Keep one recovery code somewhere safe. A new code replaces the old one.")}</p>
        <button type="button" className="secondary-button" disabled={busy}
          onClick={() => void run({ action: "issue_recovery" })}>{status.recovery_code ? t("Replace recovery code") : t("Create recovery code")}</button>
        {status.recovery_code && <div className="office-new-invitation">
          {copyFallback === "Recovery code" && <label>{t("Recovery code")}<input readOnly value={status.recovery_code} spellCheck={false} /></label>}
          <button className="secondary-button" type="button" onClick={() => void copy(status.recovery_code ?? "", "Recovery code")}>{t("Copy recovery code")}</button>
          {copyNotice && <p role="status">{t(copyNotice)}</p>}
        </div>}
      </details>}
    </section>;

  return (
    <div className="office-panel" aria-busy={busy}>
      {returnHost && createPortal(<button type="button" className="nav-item nav-return-button"
        aria-label={t("Return to Personal")} onClick={onPersonal}>
        <Icon name="home" />{t("Personal")}
      </button>, returnHost)}
      <header className="intro office-intro">
        <span className="help-heading-icon" aria-hidden="true">
          <span className="help-heading-document office-heading-building"><Icon name="office" /></span>
          <span className="help-heading-question office-heading-team"><Icon name="users" /></span>
        </span>
        <div className="office-title">
          <h1>{status?.identity?.office || "Veil Office"}</h1>
          {status?.identity && <p>{status.identity.display_name} · {t(roleLabels[status.identity.role])}</p>}
          {choosing && <p>{t("Share projects and review documents on your local network.")}</p>}
        </div>
        {status?.identity && <span className={`office-status ${online ? "office-online" : ""}`}>
          <span aria-hidden="true" />{t(labels[status.mode])}
        </span>}
      </header>
      {error && <div className="error" role="alert">{t(error)}</div>}
      {status?.warning && <p className="office-message" role="status">{t(status.warning)}</p>}
      {!status && !error && <p role="status">{t("Checking Office availability…")}</p>}

      {choosing && <><div className="office-choices">
        <section className="view-details">
          <h2>{t(status?.has_local_office ? "Your Office" : "Set up your team")}</h2>
          {status.can_host ? <div className="office-controls">
            <button type="button" className="primary" disabled={busy} onClick={() => {
              if (status?.device_access && status.has_local_office) runDevice({ action: "start", address: "" });
              else open(status?.device_access ? "device_create" : status?.has_local_office ? "start" : "create");
            }}>
              {status?.has_local_office ? t("Start hosting") : t("Create an Office")}
            </button>
          </div> : <p>{t("Hosting and preparing recovery require Windows or macOS. You can join a password-based Office or verify a backup on this computer.")}</p>}
        </section>
        <section className="view-details">
          <h2>{t("Join your team")}</h2>
          <p>{t("Use an invitation from your host or sign in to an existing account.")}</p>
          <div className="office-controls">
            <button type="button" className="primary" disabled={busy}
              onClick={() => {
                if (status?.device_access && status.saved_device) runDevice({ action: "connect", address: "" });
                else open(status?.device_access ? "device_join" : "join");
              }}>
              {t(status.saved_device && status.device_access ? "Reconnect" : status.device_access ? "Join with device code" : "Join an Office")}
            </button>
            {status.device_access && <button type="button" className="secondary-button" disabled={busy}
              onClick={() => open("join")}>{t("Use a password invitation")}</button>}
          </div>
        </section>
      </div>
      <button type="button" className="office-text-action" disabled={busy}
        onClick={() => open("backups")}>{t("Backups and recovery")}</button>
      </>}
      {backups && <section className="view-details office-start-recovery">
        <div className="office-heading"><h2>{t("Backups and recovery")}</h2>
          <button type="button" className="secondary-button" disabled={busy} onClick={() => open("choose")}>{t("Back")}</button>
        </div>
        <OfficeBackups hosting={false} busy={busy} heading={false} canRecover={!!status?.can_host} />
        {!!status?.can_host && <p className="helper-note">{t("Recovery restores saved accounts and project grants. Review them before sharing the recovered Office. Devices need to enroll again.")}</p>}
        <div className="office-controls">
          {status?.can_host && status.has_local_office && <button type="button" className="secondary-button" disabled={busy}
            onClick={() => open("recover")}>{t("Recover administrator password")}</button>}
          {status?.can_host && <button type="button" className="secondary-button" disabled={busy}
            onClick={() => open(status?.device_access ? "device_start_recovered" : "start_recovered")}>{t("Host recovered Office")}</button>}
        </div>
      </section>}
      {deviceScreen && status?.device_access && <OfficeDeviceForm screen={deviceScreen} busy={busy}
        run={runDevice} back={() => open("choose")} legacy={() => open(deviceScreen === "device_start" ? "start" : deviceScreen === "device_start_recovered" ? "start_recovered" : "login")}
        joinAgain={() => open("device_join")} />}
      {recovering && <section className="view-details">
        <h2>{t("Recover administrator password")}</h2>
        <p>{t("Paste the recovery code you saved for this Office. Use the original computer account.")}</p>
        <form className="office-form" onSubmit={(event) => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          const password = String(fields.get("password") ?? "");
          if (password !== fields.get("confirm")) { setError("The passwords do not match."); return; }
          event.currentTarget.reset();
          void run({ action: "recover", code: String(fields.get("code") ?? ""), password });
        }}>
          <fieldset disabled={busy}>
            <label>{t("Recovery code")}<input type="password" name="code" required maxLength={120} autoComplete="off" /></label>
            <OfficePasswordFields />
            <div className="office-controls">
              <button type="submit" className="primary">{t("Recover password")}</button>
              <button type="button" className="secondary-button" onClick={() => open("choose")}>{t("Back")}</button>
            </div>
          </fieldset>
        </form>
      </section>}

      {showForm && !recovering && <section className="view-details">
        <h2>{creating ? t("Create an Office") : startingRecovered ? t("Host recovered Office") : starting ? t("Host your Office") : joining ? t("Join an Office") : t("Sign in to an Office")}</h2>
        {startingRecovered && <p>{t("Stop the original host before using the recovered copy on your network.")}</p>}
        <form key={screen} className="office-form" onSubmit={submit} onInvalidCapture={(event) => {
          const details = (event.target as HTMLElement).closest("details");
          if (details) details.open = true;
        }}>
          <fieldset disabled={busy}>
            {(joining || login) && <>
              {!reauth && <button type="button" className="office-text-action" onClick={() => open(joining ? "login" : "join")}>
                {joining ? t("I already have an account") : t("I have a new invitation")}
              </button>}
              <p id="office-trust" className="office-field-note">{joining
                ? t("Paste the full message from your host.")
                : reauth && status?.pairing
                  ? t("Your connection is saved. Enter your account password.")
                  : t("Use the pairing code sent by your host and your existing account details.")}</p>
              {!(login && reauth) && <label>{joining ? t("Office invitation") : t("Office pairing code")}<textarea name="pairing" rows={3} maxLength={8500}
                  required aria-describedby="office-trust" autoComplete="off" spellCheck={false} /></label>}
              {joining && <details className="office-connection-options">
                <summary>{t("Separate codes")}</summary>
                <p className="office-field-note">{t("Enter the pairing code above and the invitation code here.")}</p>
                <label>{t("Invitation code")}<input name="invitation" type="password" maxLength={100} autoComplete="off" /></label>
              </details>}
            </>}
            {creating && <label>{t("Office name")}<input name="name" required maxLength={120} /></label>}
            {(creating || joining) && <label>{creating ? t("Administrator display name") : t("Display name")}<input name="display_name" required maxLength={120} autoComplete="name" /></label>}
            {!starting && <label>{t("Username")}<input name="username" required minLength={3} maxLength={48} autoComplete="username"
              defaultValue={reauth ? status?.identity?.username : ""} /></label>}
            {creating || joining ? <OfficePasswordFields label={creating ? t("Administrator password") : t("New password")} />
              : <label>{starting ? t("Administrator password") : t("Password")}
                <input name="password" type="password" required maxLength={256} autoComplete="current-password" /></label>}
            {(creating || starting) && <OfficeHostingNetwork />}
            {(joining || login) && <div className="office-alternate-address">
              <button type="button" className="office-text-action" aria-expanded={showOtherAddress} aria-controls="office-alternate-address"
                onClick={() => setShowOtherAddress(!showOtherAddress)}>{t("Use a different network address")}</button>
              <div id="office-alternate-address" hidden={!showOtherAddress}>
                <label>{t("Address and port")}<input name="address" disabled={!showOtherAddress} autoComplete="off" maxLength={64} placeholder="192.168.1.20:7443" /></label>
                <p className="office-field-note">{t("Enter the updated address from your host.")}</p>
              </div>
            </div>}
            <div className="office-controls">
              <button type="submit" className="primary">{creating ? t("Create and host") : startingRecovered ? t("Choose folder and host") : starting ? t("Start hosting") : joining ? t("Join Office") : t("Sign in")}</button>
              <button type="button" className="secondary-button" onClick={() => open("choose")}>{t("Back")}</button>
            </div>
          </fieldset>
        </form>
      </section>}

      {online && <nav className="office-sections" aria-label={t("Office sections")}>
        {(["documents", ...(administrator ? ["team" as const] : []), "settings"] as const).map((item) =>
          <button key={item} type="button" aria-current={currentSection === item ? "page" : undefined}
            onClick={() => navigate(item)}>
            <Icon name={item === "documents" ? "folder" : item === "team" ? "users" : "settings"} />{t(sectionLabels[item])}</button>)}
      </nav>}
      {!online && connection}
      {status?.mode === "hosting" && status.device_access && currentSection === "team" && <OfficeDeviceManagement status={status} busy={busy}
        run={runDevice} copy={value => void copy(value, "Join code")} copyNotice={copyNotice}
        showCopiedCode={copyFallback === "Join code"} />}
      {status?.mode === "disconnected" && <p role="status">{t("Your review is kept while Veil reconnects.")}</p>}
      {retainWorkspace && status?.identity && <div hidden={!online || currentSection !== "documents"}>
        <OfficeWorkspace online={online} visible={visible && currentSection === "documents"} key={workspaceScope}
          username={status.identity.username} onTeam={() => navigate("team")} initialProjectId={lastProject?.scope === workspaceScope ? lastProject.id : undefined}
          rememberProject={rememberProject} admin={status.identity.role === "admin"} entities={entities} onInferenceSetup={onInferenceSetup}
          uploadId={(scope) => {
            const key = `${status.fingerprint}:${status.identity?.username}:${status.identity?.role}:${scope}`;
            if (pendingUpload.current?.scope !== key) pendingUpload.current = { scope: key, id: crypto.randomUUID() };
            return pendingUpload.current.id;
          }}
          uploaded={(id) => { if (pendingUpload.current?.id === id) pendingUpload.current = null; }} />
      </div>}

      {online && <div hidden={currentSection !== "settings"}>
        <OfficeSettings key={workspaceScope} active={visible && currentSection === "settings"}
          administrator={administrator} busy={busy} connection={connection} account={account}
          backups={administrator && host && <OfficeBackups hosting busy={busy} />}
          onRename={() => void run({ action: host ? "status" : "reconnect" })} />
      </div>}
      {online && administrator && <section className="view-details office-team" hidden={currentSection !== "team"}>
        <div className="office-heading">
          <h2>{t("Employees")}</h2>
          <div className="office-controls">
            <button type="button" className="office-icon" disabled={busy} title={t("Refresh employees")} aria-label={t("Refresh employees")}
              onClick={() => void run({ action: "employees" })}><Icon name="refresh" /></button>
            <button type="button" className="primary" disabled={busy} onClick={() => toggleInvite(true)}>{t("Invite employee")}</button>
          </div>
        </div>
        {status.employees && <ul className="office-invite-list">
          {status.employees.map((employee) => <li key={employee.username}>
            <span><strong>{employee.display_name}</strong><small>{employee.username} · {t(roleLabels[employee.role])} · {t(employee.state)}</small></span>
            {!employee.host_owner && employee.username !== status.identity?.username && <details className="office-employee-edit">
              <summary>{t("Edit")}</summary>
              <div className="office-controls">
              <label>{t("Role")}<select disabled={busy} value={employee.role} onChange={(event) => void run({
                action: "manage_employee", username: employee.username,
                change: { set_role: { role: event.currentTarget.value as Role } },
              })}>
                <option value="admin">{t("Administrator")}</option><option value="member">{t("Member")}</option><option value="reviewer">{t("Reviewer")}</option>
              </select></label>
              <button type="button" className="secondary-button" disabled={busy} onClick={() => void run({
                action: "manage_employee", username: employee.username,
                change: employee.state === "active" ? "suspend" : "reactivate",
              })}>{employee.state === "active" ? t("Suspend") : t("Reactivate")}</button>
              {removeUser === employee.username ? <>
                <button type="button" className="danger-button" disabled={busy} onClick={() => void run({
                  action: "manage_employee", username: employee.username, change: "remove",
                })}>{t("Confirm removal")}</button>
                <button type="button" className="secondary-button" onClick={() => setRemoveUser(null)}>{t("Cancel")}</button>
              </> : <button type="button" className="secondary-button" disabled={busy}
                onClick={() => setRemoveUser(employee.username)}>{t("Remove")}</button>}
              </div></details>}
          </li>)}
        </ul>}
        <details onToggle={event => { if (event.currentTarget.open) void run({ action: "invitations" }); }}>
          <summary>{t("Pending invitations")}</summary>
        {status.invitations && (status.invitations.length === 0 ? <p>{t("No outstanding invitations.")}</p> : <ul className="office-invite-list">
          {status.invitations.map((invite) => <li key={invite.id}>
            <span><strong>{invite.id.slice(0, 8)}</strong> {t("· expires")} {new Date(invite.expires_at * 1000).toLocaleString()}</span>
            <button type="button" className="secondary-button" disabled={busy} aria-label={t("Revoke invitation {0}", invite.id.slice(0, 8))}
              onClick={() => void run({ action: "revoke", id: invite.id })}>{t("Revoke")}</button>
          </li>)}
        </ul>)}
        </details>
        <details className="office-connection-options">
          <summary>{t("Pairing for existing accounts")}</summary>
          <button type="button" className="secondary-button" disabled={busy || !status.pairing}
            onClick={() => void copy(status.pairing ?? "", "Pairing code")}>{t("Copy pairing code")}</button>
          {copyFallback === "Pairing code" && <label>{t("Pairing code")}<textarea rows={3} readOnly
            value={status.pairing ?? ""} spellCheck={false} /></label>}
        </details>
        {!inviting && copyNotice && <p role="status">{t(copyNotice)}</p>}
        {inviting && visible && currentSection === "team" && <OfficeDialog title={t("Invite employee")} busy={busy} close={() => toggleInvite(false)}>
          {error && <p className="error" role="alert">{t(error)}</p>}
          {!status.new_invitation ? <>
            <label className="office-role">{t("Role")}
              <select disabled={busy} value={inviteRole} onChange={event => setInviteRole(event.currentTarget.value === "reviewer" ? "reviewer" : "member")}>
                <option value="member">{t("Member")}</option>
                <option value="reviewer">{t("Reviewer")}</option>
              </select>
            </label>
            <p>{t(inviteRole === "member" ? "Members can work on documents you assign to them." : "Reviewers can only view and download shared processed copies.")}</p>
            <button type="button" className="primary" disabled={busy} onClick={() => void run({ action: "invite_role", role: inviteRole })}>{t("Create invitation")}</button>
          </> : <>
            <p>{t("Send this invitation privately. It expires in 24 hours.")}</p>
            <p>{t("After they join, open the project and choose Manage access.")}</p>
          <button type="button" className="primary" onClick={() => void copy(
            invitationMessage || status.new_invitation || "", "Invitation"
          )}>{invitationMessage ? t("Copy invitation") : t("Copy invitation code")}</button>
          {!invitationMessage && <p className="office-field-note">{t("Share this code with the Office pairing code.")}</p>}
          {copyFallback === "Invitation" && <label>{t("Invitation")}<textarea rows={3} readOnly
            value={invitationMessage || status.new_invitation} spellCheck={false} /></label>}
            {copyNotice && <p role="status">{t(copyNotice)}</p>}
          </>}
        </OfficeDialog>}
      </section>}
    </div>
  );
}
