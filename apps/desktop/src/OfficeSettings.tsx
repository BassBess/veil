import { language, t } from "./i18n";
import { useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";

type Overview = {
  name: string;
  database_bytes: number;
  document_bytes: number;
  active_employees: { username: string; display_name: string; last_seen: number; hosting: boolean }[];
};
type Activity = {
  events: { id: number; occurred_at: number; actor: string | null; event: string }[];
  next: number | null;
};
type Operation =
  | { action: "settings" }
  | { action: "rename_office"; expected: string; name: string }
  | { action: "activity"; before: number | null };

function request<T>(operation: Operation) {
  return invoke<T>("office_workspace", { action: { action: "request", operation } });
}

function when(seconds: number) {
  return new Date(seconds * 1000).toLocaleString(language);
}

function size(bytes: number) {
  if (bytes < 1024) return t("{0} B", bytes);
  if (bytes < 1024 ** 2) return t("{0} KiB", (bytes / 1024).toFixed(1));
  return t("{0} MB", new Intl.NumberFormat(language, { maximumFractionDigits: 1 }).format(bytes / 1_000_000));
}

export function OfficeSettings({ busy, host, address, onRename }: {
  busy: boolean; host: boolean; address: string | null; onRename: () => void;
}) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [activity, setActivity] = useState<Activity | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const disabled = working || busy;

  async function update(operation: Operation) {
    setWorking(true); setError(""); setMessage("");
    try {
      if (operation.action === "activity") {
        const result = await request<Activity>(operation);
        setActivity((previous) => ({ next: result.next,
          events: operation.before && previous ? [...previous.events, ...result.events] : result.events }));
      } else {
        const result = await request<{ overview: Overview }>(operation);
        setOverview(result.overview);
        if (operation.action === "rename_office") {
          setMessage("Office name saved.");
          onRename();
        }
      }
    } catch (failure) {
      setError(String(failure));
    } finally {
      setWorking(false);
    }
  }

  function rename(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!overview) return;
    const name = String(new FormData(event.currentTarget).get("name") ?? "");
    void update({ action: "rename_office", expected: overview.name, name });
  }

  return <section className="view-details office-settings" aria-busy={working}>
    <div className="office-heading"><h2>{t("Office Settings")}</h2>
      <button type="button" className="secondary-button" disabled={disabled}
        onClick={() => void update({ action: "settings" })}>{overview ? t("Refresh overview") : t("Load overview")}</button>
    </div>
    {error && <p className="error" role="alert">{t(error)}</p>}
    {message && <p role="status">{t(message)}</p>}
    {working && <p role="status">{t("Loading Office settings…")}</p>}
    {overview && <>
      <form className="office-controls office-edit" onSubmit={rename} key={overview.name}>
        <label>{t("Office name")}<input name="name" defaultValue={overview.name} maxLength={120} required disabled={disabled} /></label>
        <button type="submit" className="secondary-button" disabled={disabled}>{t("Save name")}</button>
      </form>
      <h3>{t("Storage usage")}</h3>
      <dl className="office-details">
        <dt>{t("Encrypted database")}</dt><dd>{size(overview.database_bytes)}</dd>
        <dt>{t("Document content")}</dt><dd>{size(overview.document_bytes)}</dd>
      </dl>
      <h3>{t("Recently active employees")}</h3>
      <p className="helper-note">{t("Includes the host and employees who contacted it in the last 90 seconds.")}</p>
      <ul className="office-invite-list">{overview.active_employees.map((employee) => <li key={employee.username}>
        <span>{employee.display_name} ({employee.username})</span>
        <span>{employee.hosting ? t("Hosting") : when(employee.last_seen)}</span>
      </li>)}</ul>
    </>}
    <details>
      <summary>{t("Network and security")}</summary>
      <dl className="office-details"><dt>{t("Host address and port")}</dt><dd>{address}</dd>
        <dt>{t("Connection verification")}</dt><dd>{t("Pinned host certificate (TLS)")}</dd></dl>
      {host && <p className="helper-note">{t("To change the address or port, stop hosting and enter the new address when starting again.")}</p>}
      <p className="helper-note">{t("Employee roles and passwords are managed in Employees and Office account. Project assignments control access to document content.")}</p>
    </details>
    <details>
      <summary>{t("Activity history")}</summary>
      <button type="button" className="secondary-button" disabled={disabled}
        onClick={() => void update({ action: "activity", before: null })}>{activity ? t("Refresh activity") : t("Load activity")}</button>
      {activity && (activity.events.length ? <ul className="office-invite-list">
        {activity.events.map((entry) => <li key={entry.id}><span>{t(entry.event.replaceAll("_", " "))}{entry.actor && ` · ${entry.actor}`}</span>
          <time dateTime={new Date(entry.occurred_at * 1000).toISOString()}>{when(entry.occurred_at)}</time></li>)}
      </ul> : <p>{t("No Office activity recorded yet.")}</p>)}
      {activity?.next != null && <button type="button" className="secondary-button" disabled={disabled}
        onClick={() => void update({ action: "activity", before: activity.next })}>{t("Older activity")}</button>}
    </details>
  </section>;
}
