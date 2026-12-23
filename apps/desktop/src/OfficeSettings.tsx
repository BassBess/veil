import { language, t } from "./i18n";
import { Icon } from "./Icon";
import { SettingsPanel, SettingsTabs } from "./SettingsTabs";
import { useEffect, useState, type ReactNode, type FormEvent } from "react";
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

type Controls = { busy: boolean; onRename: () => void };

export function OfficeSettings({ active, administrator, connection, account, backups, ...controls }: Controls & {
  active: boolean; administrator: boolean; connection: ReactNode; account: ReactNode; backups: ReactNode;
}) {
  const tabs = [
    ...(administrator ? [{ id: "office-overview", label: "Overview" }] : []),
    { id: "office-network", label: "Network and security" },
    ...(account ? [{ id: "office-account", label: "Office account" }] : []),
    ...(backups ? [{ id: "office-backups", label: "Backups and recovery" }] : []),
    ...(administrator ? [{ id: "office-activity", label: "Activity history" }] : []),
  ];
  const [selected, setSelected] = useState(tabs[0].id);
  const current = tabs.some(tab => tab.id === selected) ? selected : tabs[0].id;
  if (tabs.length === 1) return <div className="view-details">{connection}</div>;
  return <div className="view-details settings-view office-settings-page">
    <SettingsTabs name="Office settings" tabs={tabs} active={current} onChange={setSelected} />
    <div className="settings-content">
      {tabs.map(({ id, label }) => <SettingsPanel key={id} id={id} visible={current === id}>
        {id === "office-network" ? connection : id === "office-account" ? account :
          id === "office-backups" ? backups : active && current === id &&
          <OfficeReport {...controls} label={label} history={id === "office-activity"} />}
      </SettingsPanel>)}
    </div>
  </div>;
}

function OfficeReport({ busy, onRename, label, history }: Controls & { label: string; history: boolean }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [activity, setActivity] = useState<Activity | null>(null);
  const [working, setWorking] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const disabled = working || busy;

  const refresh = history ? "Refresh activity" : "Refresh overview";
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let cancelled = false;
    async function load() {
      setWorking(true);
      setError("");
      setMessage("");
      try {
        if (history) {
          const result = await request<Activity>({ action: "activity", before: null });
          if (!cancelled) setActivity(result);
        } else {
          const result = await request<{ overview: Overview }>({ action: "settings" });
          if (!cancelled) setOverview(result.overview);
        }
      } catch (failure) {
        if (!cancelled) setError(String(failure));
      } finally {
        if (!cancelled) setWorking(false);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [history, revision]);

  async function update(operation: Exclude<Operation, { action: "settings" }>) {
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

  return <section className="office-report" aria-busy={working}>
    <div className="office-heading"><h2>{t(label)}</h2>
      <button type="button" className="office-icon" disabled={disabled} title={t(refresh)} aria-label={t(refresh)}
        onClick={() => setRevision(value => value + 1)}><Icon name="refresh" /></button>
    </div>
    {error && <p className="error" role="alert">{t(error)}</p>}
    {message && <p role="status">{t(message)}</p>}
    {working && <p role="status">{t("Loading Office settings…")}</p>}
    {overview && <>
      <form className="office-controls office-edit" onSubmit={rename} key={overview.name}>
        <label>{t("Office name")}<input name="name" defaultValue={overview.name} maxLength={120} required disabled={disabled} /></label>
        <button type="submit" className="secondary-button" disabled={disabled}>{t("Save name")}</button>
      </form>
      <dl className="office-metrics">
        <div><dt>{t("Encrypted database")}</dt><dd>{size(overview.database_bytes)}</dd></div>
        <div><dt>{t("Document content")}</dt><dd>{size(overview.document_bytes)}</dd></div>
        <div><dt>{t("Recently active employees")}</dt><dd>{overview.active_employees.length}</dd></div>
      </dl>
      <h3>{t("Recently active employees")}</h3>
      <p className="helper-note">{t("Includes the host and employees who contacted it in the last 90 seconds.")}</p>
      <ul className="office-invite-list">{overview.active_employees.map((employee) => <li key={employee.username}>
        <span>{employee.display_name} ({employee.username})</span>
        <span>{employee.hosting ? t("Hosting") : when(employee.last_seen)}</span>
      </li>)}</ul>
    </>}
      {activity && (activity.events.length ? <ul className="office-invite-list">
        {activity.events.map((entry) => <li key={entry.id}><span>{t(entry.event.replaceAll("_", " "))}{entry.actor && ` · ${entry.actor}`}</span>
          <time dateTime={new Date(entry.occurred_at * 1000).toISOString()}>{when(entry.occurred_at)}</time></li>)}
      </ul> : <p>{t("No Office activity recorded yet.")}</p>)}
      {activity?.next != null && <button type="button" className="secondary-button" disabled={disabled}
        onClick={() => void update({ action: "activity", before: activity.next })}>{t("Older activity")}</button>}
  </section>;
}
