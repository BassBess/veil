import { useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { Icon } from "./Icon";
import { language, t } from "./i18n";

export type DeviceOperation =
  | { action: "create"; name: string; display_name: string; address: string }
  | { action: "start"; address: string; recovered?: boolean }
  | { action: "connect"; address: string }
  | { action: "request"; display_name: string; code: string; address: string }
  | { action: "enable_host" | "enroll_account" | "forget" }
  | { action: "set_enrollment"; open: boolean }
  | { action: "approve"; id: string; recovery_account?: string }
  | { action: "decline" | "revoke"; id: string };

type Device = { id: string; username: string | null; display_name: string; device_name: string; state: "pending" | "approved" };
export type DeviceAccess = {
  device_access: boolean;
  device_session: boolean;
  device_host: boolean;
  saved_device: boolean;
  devices: Device[];
  join_code: string | null;
  join_code_expires_at: number | null;
};

type DeviceScreen = "device_create" | "device_start" | "device_start_recovered" | "device_join" | "device_connect";
const titles: Record<DeviceScreen, string> = {
  device_create: "Create an Office",
  device_start: "Start hosting",
  device_start_recovered: "Host recovered Office",
  device_join: "Join an Office",
  device_connect: "Reconnect",
};

export function OfficeDeviceForm({ screen, busy, run, back, legacy, joinAgain }: {
  screen: DeviceScreen; busy: boolean; run: (operation: DeviceOperation) => void;
  back: () => void; legacy: () => void; joinAgain: () => void;
}) {
  const [addresses, setAddresses] = useState<string[]>([]);
  const [manual, setManual] = useState(false);
  const starting = screen === "device_start" || screen === "device_start_recovered";
  const hosting = screen === "device_create" || starting;
  const joining = screen === "device_join";
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const read = (field: string) => String(fields.get(field) ?? "").trim();
    const address = manual ? read("address") : read("network_address");
    const display_name = read("display_name");
    if (screen === "device_create") run({ action: "create", name: read("name"), display_name, address });
    else if (starting) run({ action: "start", address, recovered: screen === "device_start_recovered" });
    else if (joining) run({ action: "request", display_name, code: read("code"), address });
    else run({ action: "connect", address });
  }
  return <section className="view-details">
    <h2>{t(titles[screen])}</h2>
    <p className="helper-note">{t(hosting ? "This computer acts as the server." : joining
      ? "Use the same network as your host. Veil shares your display name and device name with the host for approval."
      : "Verify your system sign-in to connect with this device.")}</p>
    <form className="office-form" onSubmit={submit}>
      <fieldset disabled={busy}>
        {screen === "device_create" && <label>{t("Office name")}<input name="name" maxLength={120} required /></label>}
        {(screen === "device_create" || joining) && <label>{t("Display name")}<input name="display_name" maxLength={120} autoComplete="name" required /></label>}
        {joining && <label>{t("Join code")}<textarea name="code" rows={2} maxLength={8500} autoComplete="off" spellCheck={false} dir="ltr" required /></label>}
        <div className="office-controls">
          <button type="submit" className="primary">{t(joining ? "Request access" : screen === "device_connect" ? "Verify and connect" : titles[screen])}</button>
          <button type="button" className="secondary-button" onClick={back}>{t("Back")}</button>
        </div>
        <details className="office-connection-options" onToggle={event => {
          if (hosting && event.currentTarget.open) void invoke<string[]>("office_host_addresses").then(setAddresses, () => setManual(true));
          if (!event.currentTarget.open) setManual(false);
        }}>
          <summary>{t("Connection details")}</summary>
          {!manual && hosting && addresses.length > 0 && <label>{t("Network on this computer")}
            <select name="network_address" defaultValue=""><option value="">{t("Choose automatically")}</option>
              {addresses.map(address => <option key={address} value={address + ":7443"}>{address}</option>)}
            </select>
          </label>}
          <label className="office-device-check"><input type="checkbox" checked={manual} onChange={event => setManual(event.currentTarget.checked)} />
            {t("Enter an address manually")}</label>
          {manual && <label>{t("Address and port")}<input name="address" required maxLength={64} placeholder="192.168.1.20:7443" dir="ltr" /></label>}
          {starting && <button type="button" className="office-text-action" onClick={legacy}>{t("Start using the existing administrator password")}</button>}
          {!hosting && <button type="button" className="office-text-action" onClick={legacy}>{t("Sign in to an existing account")}</button>}
          {screen === "device_connect" && <>
            <button type="button" className="office-text-action" onClick={joinAgain}>{t("Use a new join code")}</button>
            <button type="button" className="office-text-action" onClick={() => {
              if (window.confirm(t("Remove the saved Office connection from this device?"))) run({ action: "forget" });
            }}>{t("Forget saved connection")}</button>
          </>}
        </details>
      </fieldset>
    </form>
  </section>;
}

type Employee = { username: string; display_name: string; state: string; host_owner: boolean };

function DeviceRecovery({ device, run, busy }: { device: Device; run: (operation: DeviceOperation) => void; busy: boolean }) {
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [error, setError] = useState("");
  return <details className="office-connection-options" onToggle={event => {
    if (event.currentTarget.open) void invoke<{ employees: Employee[] }>("office_action", { action: { action: "employees" } })
      .then(result => { setEmployees(result.employees.filter(employee => employee.state === "active" && !employee.host_owner)); setError(""); },
        () => setError("Could not load Office employees."));
  }}>
    <summary>{t("Replace a device for an existing employee")}</summary>
    <p>{t("Verify the employee’s identity directly and revoke the lost device before assigning a replacement.")}</p>
    {error && <p role="alert">{t(error)}</p>}
    <form onSubmit={event => {
      event.preventDefault();
      const account = String(new FormData(event.currentTarget).get("account") ?? "");
      if (account && window.confirm(t("Give this device the selected employee’s Office access?"))) {
        run({ action: "approve", id: device.id, recovery_account: account });
      }
    }}>
      <label>{t("Existing employee")}<select name="account" required defaultValue="">
        <option value="">{t("Select an employee")}</option>
        {employees.map(employee => <option key={employee.username} value={employee.username}>
          {employee.display_name} · {employee.username}
        </option>)}
      </select></label>
      <button className="secondary-button" type="submit" disabled={busy || !employees.length}>{t("Approve replacement device")}</button>
    </form>
  </details>;
}

export function OfficeDeviceManagement({ status, busy, run, copy, copyNotice, showCopiedCode }: {
  status: DeviceAccess; busy: boolean; run: (operation: DeviceOperation) => void; copy: (value: string) => void;
  copyNotice: string; showCopiedCode: boolean;
}) {
  if (!status.device_host) return <section className="view-details office-enrollment">
    <h3>{t("Device sign-in")}</h3>
    <p>{t("Enable device sign-in to share a join code and approve requests. Existing accounts keep their access.")}</p>
    <button type="button" className="primary" disabled={busy} onClick={() => run({ action: "enable_host" })}>{t("Enable device sign-in")}</button>
  </section>;
  const pending = (status.devices ?? []).filter(device => device.state === "pending");
  const approved = (status.devices ?? []).filter(device => device.state === "approved");
  const code = status.join_code;
  return <section className="view-details office-enrollment">
    <div className="office-heading">
      <div><h3>{t("Join code")}</h3><p>{t(code ? "Share this code with employees on your network." : "Enrollment is closed. Open it when someone needs to join.")}</p></div>
      {code && <button type="button" className="primary" disabled={busy} onClick={() => copy(code)}><Icon name="document" />{t("Copy join code")}</button>}
    </div>
    {code && <input className="office-join-code" aria-label={t("Join code")} readOnly value={code} dir="ltr"
      autoComplete="off" onFocus={event => event.currentTarget.select()} />}
    {showCopiedCode && <p className="helper-note">{t("Select the code and copy it manually.")}</p>}
    {copyNotice && <p role="status">{t(copyNotice)}</p>}
    {code && status.join_code_expires_at && <p className="helper-note">{t("This code expires at {0}.", new Intl.DateTimeFormat(language, {
      hour: "numeric", minute: "2-digit",
    }).format(status.join_code_expires_at * 1000))}</p>}
    <div className="office-controls">
      <button type="button" className="secondary-button" disabled={busy} onClick={() => run({ action: "set_enrollment", open: true })}>
        {t(code ? "Refresh code" : "Open enrollment")}</button>
      {code && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => run({ action: "set_enrollment", open: false })}>{t("Close enrollment")}</button>}
    </div>
    {!!pending.length && <div className="office-device-list"><h3>{t("Device requests")}</h3>
      {pending.map(device => <div key={device.id}>
        <div className="office-heading">
          <div><strong dir="auto">{device.display_name}</strong><p dir="auto">{device.device_name}</p></div>
          <div className="office-controls">
            <button type="button" className="primary" disabled={busy} onClick={() => run({ action: "approve", id: device.id })}>{t("Approve")}</button>
            <button type="button" className="secondary-button" disabled={busy} onClick={() => run({ action: "decline", id: device.id })}>{t("Decline")}</button>
          </div>
        </div>
        {!device.username && <DeviceRecovery device={device} run={run} busy={busy} />}
      </div>)}
    </div>}
    {!!approved.length && <details className="office-device-list">
      <summary>{t("Approved devices · {0}", approved.length)}</summary>
      {approved.map(device => <div className="office-heading" key={device.id}>
        <div><strong dir="auto">{device.display_name}</strong><p dir="auto">{device.device_name}</p></div>
        <button className="secondary-button" type="button" disabled={busy} onClick={() => {
          if (window.confirm(t("Revoke this device’s Office access?"))) run({ action: "revoke", id: device.id });
        }}>{t("Revoke access")}</button>
      </div>)}
    </details>}
  </section>;
}
