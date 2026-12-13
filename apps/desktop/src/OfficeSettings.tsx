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
  return new Date(seconds * 1000).toLocaleString();
}

function size(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MiB`;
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
    <div className="office-heading"><h2>Office Settings</h2>
      <button type="button" className="secondary-button" disabled={disabled}
        onClick={() => void update({ action: "settings" })}>{overview ? "Refresh overview" : "Load overview"}</button>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {working && <p role="status">Loading Office settings…</p>}
    {overview && <>
      <form className="office-controls office-edit" onSubmit={rename} key={overview.name}>
        <label>Office name<input name="name" defaultValue={overview.name} maxLength={120} required disabled={disabled} /></label>
        <button type="submit" className="secondary-button" disabled={disabled}>Save name</button>
      </form>
      <h3>Storage usage</h3>
      <dl className="office-details">
        <dt>Encrypted database</dt><dd>{size(overview.database_bytes)}</dd>
        <dt>Document content</dt><dd>{size(overview.document_bytes)}</dd>
      </dl>
      <h3>Recently active employees</h3>
      <p className="helper-note">Includes the host and employees who contacted it in the last 90 seconds.</p>
      <ul className="office-invite-list">{overview.active_employees.map((employee) => <li key={employee.username}>
        <span>{employee.display_name} ({employee.username})</span>
        <span>{employee.hosting ? "Hosting" : when(employee.last_seen)}</span>
      </li>)}</ul>
    </>}
    <details>
      <summary>Network and security</summary>
      <dl className="office-details"><dt>Host address and port</dt><dd>{address}</dd>
        <dt>Connection verification</dt><dd>Pinned host certificate (TLS)</dd></dl>
      {host && <p className="helper-note">To change the address or port, stop hosting and enter the new address when starting again.</p>}
      <p className="helper-note">Employee roles and passwords are managed in Employees and Office account. Project assignments control access to document content.</p>
    </details>
    <details>
      <summary>Activity history</summary>
      <button type="button" className="secondary-button" disabled={disabled}
        onClick={() => void update({ action: "activity", before: null })}>{activity ? "Refresh activity" : "Load activity"}</button>
      {activity && (activity.events.length ? <ul className="office-invite-list">
        {activity.events.map((entry) => <li key={entry.id}><span>{entry.event.replaceAll("_", " ")}{entry.actor && ` · ${entry.actor}`}</span>
          <time dateTime={new Date(entry.occurred_at * 1000).toISOString()}>{when(entry.occurred_at)}</time></li>)}
      </ul> : <p>No Office activity recorded yet.</p>)}
      {activity?.next != null && <button type="button" className="secondary-button" disabled={disabled}
        onClick={() => void update({ action: "activity", before: activity.next })}>Older activity</button>}
    </details>
  </section>;
}
