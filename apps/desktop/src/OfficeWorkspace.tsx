import { exportOutcomes, type SaveOutcome } from "./saveOutcome";
import { t } from "./i18n";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { OfficeReview, type OfficeSource } from "./OfficeReview";

type Kind = "client" | "project" | "document";
type FileKind = "original" | "processed";
type Entry = {
  id: string; parent: string | null; name: string; version: number; archived: boolean;
  revision: number | null; author: string | null; uploaded_at: number | null;
  original_view: boolean; original_download: boolean; processed_view: boolean;
  edit: boolean; archive: boolean; manage: boolean;
};
type Revision = {
  number: number; author: string | null; created_at: number | null;
  original: boolean; processed: boolean; restorable: boolean;
};
const permissions = [
  ["view_original", "View original text"],
  ["download_original", "Download original files"],
  ["view_processed", "View processed files"],
  ["edit_document", "Upload and edit documents"],
  ["restore_identity", "Restore identities"],
  ["delete_document", "Archive and recover documents"],
  ["manage_project_members", "Manage project assignments"],
] as const;
type Permission = typeof permissions[number][0];
type Assignment = {
  employee: { username: string; display_name: string; role: "admin" | "member" | "reviewer" };
  permissions: Permission[] | null;
};
type Result =
  | { result: "download_saved"; outcome: SaveOutcome }
  | { result: "entries"; items: Entry[]; more: boolean }
  | { result: "project"; item: Entry }
  | { result: "history"; revisions: Revision[]; more: boolean }
  | { result: "members"; items: Assignment[] }
  | { result: "preview"; text: string; truncated: boolean }
  | { result: "text"; text: string }
  | { result: "upload_selected"; source: OfficeSource; name: string }
  | { result: "saved"; id: string };
type Operation =
  | { action: "browse"; kind: Kind; parent: string | null; query: string; archived: boolean; offset: number }
  | { action: "create_client"; name: string }
  | { action: "update_client" | "update_document"; id: string; name: string; version: number; archived: boolean }
  | { action: "create_project"; client: string; name: string }
  | { action: "rename_project"; id: string; expected: string; name: string }
  | { action: "project"; id: string }
  | { action: "history"; id: string; offset: number }
  | { action: "preview"; id: string; revision: number; kind: FileKind }
  | { action: "members"; project: string }
  | { action: "assign"; project: string; username: string; expected: Permission[] | null; permissions: Permission[] | null };
type WorkAction =
  | { action: "request"; operation: Operation }
  | { action: "pick_upload"; project: string; document: string | null; version: number | null; transfer: string }
  | { action: "restore"; id: string; revision: number }
  | { action: "save_download"; id: string; revision: number; kind: FileKind };

const titles: Record<Kind, string> = { client: "Clients", project: "Projects", document: "Documents" };
const pageSize = 25;
const request = (operation: Operation) => invoke<Result>("office_workspace", { action: { action: "request", operation } });

function date(timestamp: number) {
  return new Date(timestamp * 1000).toLocaleString();
}

export default function OfficeWorkspace({ online, visible, admin, entities, onInferenceSetup, initialProjectId, rememberProject, uploadId, uploaded }: {
  online: boolean; visible: boolean;
  admin: boolean; entities: string[]; onInferenceSetup: () => void;
  initialProjectId?: string; rememberProject: (id: string) => void;
  uploadId: (scope: string) => string; uploaded: (id: string) => void;
}) {
  const [view, setView] = useState<Kind>("project");
  const initialProject = useRef(true);
  const [resumeId, setResumeId] = useState(initialProjectId);
  const [client, setClient] = useState<Pick<Entry, "id" | "name" | "archived"> | null>(null);
  const [project, setProject] = useState<Entry | null>(null);
  const [query, setQuery] = useState("");
  const [archived, setArchived] = useState(false);
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [list, setList] = useState<Extract<Result, { result: "entries" }> | null>(null);
  const [listError, setListError] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const [editor, setEditor] = useState<Entry | "new" | null>(null);
  const [history, setHistory] = useState<{ doc: Entry; revisions: Revision[]; offset: number; more: boolean } | null>(null);
  const [preview, setPreview] = useState<Extract<Result, { result: "preview" }> | null>(null);
  const [restored, setRestored] = useState<string | null>(null);
  const [review, setReview] = useState<{ source: OfficeSource; name: string } | null>(null);
  const [assignments, setAssignments] = useState<Assignment[] | null>(null);
  const parent = view === "project" ? client?.id ?? null : view === "document" ? project?.id ?? null : null;
  const projectId = project?.id;
  const [previousOnline, setPreviousOnline] = useState(online);
  if (online !== previousOnline) {
    setPreviousOnline(online);
    setPreview(null);
    setRestored(null);
    setAssignments(null);
    setHistory(null);
    setList(null);
  }
  const activeConnection = useRef(0);

  useEffect(() => {
    if (!online || !resumeId) return;
    let current = true;
    void request({ action: "project", id: resumeId }).then(result => {
      if (!current) return;
      if (result.result === "project") {
        initialProject.current = false;
        setProject(result.item);
        setView("document");
      }
      setResumeId(undefined);
    }, () => { if (current) setResumeId(undefined); });
    return () => { current = false; };
  }, [resumeId, online]);

  useEffect(() => {
    if (projectId) rememberProject(projectId);
  }, [projectId, rememberProject]);

  useEffect(() => {
    if (!online || resumeId) return;
    let current = true;
    void request({ action: "browse", kind: view, parent, query, archived, offset }).then(
      (result) => {
        if (!current) return;
        if (result.result === "entries") {
          if (initialProject.current && view === "project") {
            initialProject.current = false;
            if (result.items.length === 1 && !result.more) {
              setProject(result.items[0]);
              setView("document");
              return;
            }
            if (admin && !result.items.length) {
              setView("client");
              return;
            }
          }
          setList(result);
        }
        setListError("");
      },
      (failure) => { if (current) { setList(null); setListError(String(failure)); } },
    );
    return () => { current = false; };
  }, [view, parent, query, archived, offset, refresh, online, admin, resumeId]);

  useEffect(() => {
    if (!online || !projectId) return;
    let current = true;
    void request({ action: "project", id: projectId }).then(
      (result) => { if (current && result.result === "project") setProject(result.item); },
      () => {
        if (current) setProject((prev) => prev && { ...prev, manage: false, edit: false });
      },
    );
    return () => { current = false; };
  }, [projectId, refresh, online]);

  useEffect(() => () => { ++activeConnection.current; }, [online]);

  function load() {
    setList(null);
    setListError("");
    setRefresh((value) => value + 1);
  }

  function go(next: Kind, entry?: Entry) {
    initialProject.current = false;
    setResumeId(undefined);
    setEditor(null);
    setAssignments(null);
    setHistory(null);
    setPreview(null);
    setRestored(null);
    setError("");
    setNotice("");
    setArchived(false);
    setOffset(0);
    setQuery("");
    setView(next);
    if (next === "client") { setClient(null); setProject(null); }
    if (next === "project") { setClient(entry ?? null); setProject(null); }
    if (next === "document") setProject(entry ?? null);
    load();
  }

  async function run(action: WorkAction, done: (result: Result) => void) {
    if (!online || running.current) return;
    const connection = activeConnection.current;
    running.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    setRestored(null);
    try {
      const response = await invoke<Result | null>("office_workspace", { action });
      if (connection !== activeConnection.current) return;
      if (response) done(response);
      else if (action.action === "pick_upload") setNotice("Upload cancelled.");
    } catch (failure) {
      if (connection === activeConnection.current) setError(String(failure));
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  function ask(operation: Operation, done: (result: Result) => void) {
    void run({ action: "request", operation }, done);
  }

  function save(operation: Operation) {
    ask(operation, () => {
      setEditor(null);
      setHistory(null);
      setPreview(null);
      setNotice("Changes saved.");
      load();
    });
  }

  function submitName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editor) return;
    const name = String(new FormData(event.currentTarget).get("name") ?? "");
    if (editor === "new") {
      if (view === "client") ask({ action: "create_client", name }, result => {
        if (result.result === "saved") {
          go("project");
          setClient({ id: result.id, name: name.trim(), archived: false });
        }
      });
      if (view === "project" && client) ask({ action: "create_project", client: client.id, name }, result => {
        if (result.result === "saved") {
          setEditor(null);
          void request({ action: "project", id: result.id }).then(
            project => { if (project.result === "project") go("document", project.item); },
            failure => { setError(String(failure)); load(); },
          );
        }
      });
    } else if (view === "project") {
      save({ action: "rename_project", id: editor.id, expected: editor.name, name });
    } else {
      save({ action: view === "client" ? "update_client" : "update_document", id: editor.id,
        version: editor.version, archived: editor.archived, name });
    }
  }

  function archive(item: Entry) {
    save({ action: view === "client" ? "update_client" : "update_document",
      id: item.id, version: item.version, name: item.name, archived: !item.archived });
  }

  function upload(item?: Entry) {
    const projectId = item?.parent ?? project?.id;
    if (!projectId) return;
    const scope = `${projectId}:${item?.id ?? ""}:${item?.version ?? ""}`;
    const transfer = uploadId(scope);
    void run({ action: "pick_upload", project: projectId, document: item?.id ?? null,
      version: item?.version ?? null, transfer }, (result) => {
      if (result.result !== "upload_selected") return;
      uploaded(transfer);
      setHistory(null);
      setPreview(null);
      setNotice(t("Revision {0} uploaded.", result.source.revision));
      if (item?.original_view ?? project?.original_view) {
        setReview({ source: result.source, name: item?.name ?? result.name });
      }
      load();
    });
  }

  function revisions(doc: Entry, page = 0) {
    setPreview(null);
    ask({ action: "history", id: doc.id, offset: page }, (result) => {
      if (result.result === "history") setHistory({ doc, revisions: result.revisions, more: result.more, offset: page });
    });
  }

  function reviewRevision(doc: Entry, revision = doc.revision) {
    if (revision === null) return;
    setPreview(null);
    setRestored(null);
    setReview({ source: { id: doc.id, version: doc.version, revision }, name: doc.name });
  }

  function memberChanges(assignment: Assignment, grants: Permission[] | null) {
    if (!project) return;
    ask({ action: "assign", project: project.id, username: assignment.employee.username,
      expected: assignment.permissions, permissions: grants }, (result) => {
      if (result.result === "members") {
        setAssignments(result.items);
        setNotice(grants === null ? "Assignment removed." : "Assignment saved.");
        load();
      }
    });
  }

  const canCreate = admin && (view === "client" || (view === "project" && client && !client.archived));
  const currentTitle = view === "project" && client ? t("Projects for {0}", client.name) : project?.name ?? t(titles[view]);
  const historyDoc = list?.items.find((item) => item.id === history?.doc.id) ?? history?.doc;
  if (review) return <OfficeReview {...review} online={online} visible={visible} entities={entities} onInferenceSetup={onInferenceSetup} onClose={() => { setReview(null); load(); }} onPublished={() => {
    setReview(null);
    setHistory(null);
    setNotice("Processed copy published. Open document history to view it.");
    load();
  }} />;
  return <section className="view-details office-workspace" aria-label={t("Shared Office documents")} aria-busy={busy}>
    {parent && <nav className="office-document-path" aria-label={t("Office document location")}>
      <button type="button" disabled={busy} onClick={() => go(view === "document" ? "project" : "client")}>
        {t(view === "document" ? "Projects" : "Clients")}
      </button>
      {view === "document" && client && <>
        <span aria-hidden="true">/</span>
        <button type="button" disabled={busy} onClick={() => { go("project"); setClient(client); }}>{client.name}</button>
      </>}
    </nav>}
    <div className="office-heading">
      <h2>{currentTitle}</h2>
      <div className="office-controls">
        {canCreate && <button type="button" className="primary" disabled={busy} onClick={() => setEditor("new")}>
          {view === "client" ? t("Add client") : t("Add project")}</button>}
        {view === "document" && project?.edit && <button type="button" className="primary" disabled={busy} onClick={() => upload()}>{t("Upload document")}</button>}
        {view === "document" && project?.manage && <button type="button" className={project.edit ? "secondary-button" : "primary"} disabled={busy}
          onClick={() => ask({ action: "members", project: project.id }, (result) => {
            if (result.result === "members") setAssignments(result.items);
          })}>{t("Manage access")}</button>}
      </div>
    </div>
    {view === "client" && <p className="helper-note">{t("Open a client, then a project, to see its shared documents.")}</p>}
    {view === "project" && admin && !client && <button type="button" className="secondary-button" disabled={busy}
      onClick={() => go("client")}>{t("Manage clients and add projects")}</button>}
    {view === "document" && project && !project.edit && project.manage && <p>{t("Use Manage access to grant yourself or an employee permission to upload.")}</p>}
    <form key={`${view}:${parent ?? ""}`} className="office-controls office-search" onSubmit={(event) => {
      event.preventDefault();
      setQuery(String(new FormData(event.currentTarget).get("query") ?? ""));
      setOffset(0);
      setHistory(null);
      setPreview(null);
      setRestored(null);
      load();
    }}>
      <label>{t("Search")} {t(titles[view]).toLowerCase()}<input name="query" maxLength={120} type="search" /></label>
      <button type="submit" className="secondary-button" disabled={busy}>{t("Search")}</button>
      <details className="office-list-options">
        <summary>{t("View options")}</summary>
        <div className="office-controls">
          <label>{t("Browse all")}<select value={parent ? "" : view} disabled={busy} onChange={event => go(event.currentTarget.value as Kind)}>
            {parent && <option value="" disabled>{t("Choose a list")}</option>}
            {(["client", "project", "document"] as const).map(kind => <option key={kind} value={kind}>{t(titles[kind])}</option>)}
          </select></label>
          <button type="button" className="secondary-button" disabled={busy} onClick={() => {
            load();
            if (history) revisions(historyDoc ?? history.doc, history.offset);
            setAssignments(null);
            setEditor(null);
          }}>{t("Refresh")}</button>
          {view !== "project" && <label className="office-check"><input type="checkbox" checked={archived} disabled={busy}
            onChange={(event) => { setArchived(event.currentTarget.checked); setOffset(0); load(); }} /> {t("Include archived")}</label>}
        </div>
      </details>
    </form>
    {error && <p className="error" role="alert">{t(error)}</p>}
    {listError && <p className="error" role="alert">{t(listError)}</p>}
    {notice && <p role="status">{t(notice)}</p>}
    {busy && <p role="status">{t("Working…")}</p>}
    {editor && <form key={editor === "new" ? "new" : `${editor.id}:${editor.version}`} className="office-controls office-edit" onSubmit={submitName}>
      <label>{view === "client" ? t("Client name") : view === "project" ? t("Project name") : t("Document name")}
        <input name="name" maxLength={120} required defaultValue={editor === "new" ? "" : editor.name} /></label>
      <button type="submit" className="primary" disabled={busy}>{t("Save")}</button>
      <button type="button" className="secondary-button" onClick={() => setEditor(null)} disabled={busy}>{t("Cancel")}</button>
    </form>}
    {!list && !listError && <p role="status">{t("Loading")} {t(titles[view]).toLowerCase()}…</p>}
    {list && (list.items.length ? <ul className="office-invite-list">
      {list.items.map((item) => {
        const canUploadRevision = view === "document" && !item.archived && item.edit;
        const canReview = canUploadRevision && item.original_view && item.revision !== null;
        const canRename = view === "document" ? canUploadRevision : admin;
        const canArchive = view === "client" ? admin : view === "document" && item.archive;
        return <li key={item.id}>
        <div><strong>{item.name}</strong>{item.archived && ` · ${t("Archived")}`}
          {item.revision !== null && <div>{t("Revision")} {item.revision}{item.author && ` · ${item.author}`}{item.uploaded_at !== null && ` · ${date(item.uploaded_at)}`}</div>}
        </div>
        <div className="office-controls">
          {!item.archived && view !== "document" && <button type="button" className="secondary-button" disabled={busy}
            onClick={() => go(view === "client" ? "project" : "document", item)}>{view === "client" ? t("Open client") : t("Open project")}</button>}
          {view === "document" && !item.archived && !canReview && <button type="button" className="secondary-button" disabled={busy} onClick={() => revisions(item)}>{t("History")}</button>}
          {canReview &&
            <button type="button" className="secondary-button" disabled={busy}
              onClick={() => reviewRevision(item)}>{t("Review latest revision")}</button>}
          {(canUploadRevision || canRename || canArchive) && <details className="office-row-actions">
            <summary aria-label={t("More actions for {0}", item.name)}>{t("More")}</summary>
            <div className="office-controls">
              {canReview && <button type="button" className="secondary-button" disabled={busy} onClick={() => revisions(item)}>{t("History")}</button>}
              {canUploadRevision && <button type="button" className="secondary-button" disabled={busy} onClick={() => upload(item)}>{t("Upload revision")}</button>}
              {canRename && <button type="button" className="secondary-button" disabled={busy} onClick={() => setEditor(item)}>
                {view === "project" ? t("Rename project") : t("Rename")}</button>}
              {canArchive && <button type="button" className="secondary-button" disabled={busy} onClick={() => archive(item)}>{item.archived ? t("Recover") : t("Archive")}</button>}
            </div>
          </details>}
        </div>
        </li>;
      })}
    </ul> : <p>{query ? t("No results match this search.")
      : view === "client" ? (admin ? t("Add a client to organize projects.") : t("Projects assigned to you appear under their clients."))
        : view === "project" ? t("There are no projects available here.")
          : project?.edit ? t("Upload a PDF, DOCX, or TXT to start this project.")
            : t("There are no documents available to you here.")}</p>)}
    {(offset > 0 || list?.more) && <div className="office-controls">
      <button type="button" className="secondary-button" disabled={busy || offset === 0} onClick={() => { setOffset(offset - pageSize); load(); }}>{t("Previous")}</button>
      <button type="button" className="secondary-button" disabled={busy || !list?.more} onClick={() => { setOffset(offset + pageSize); load(); }}>{t("Next")}</button>
    </div>}
    {history && <div className="office-workspace-detail">
      <div className="office-heading"><h3>{t("History of")} {history.doc.name}</h3>
        <button type="button" className="secondary-button" disabled={busy}
          onClick={() => { setHistory(null); setPreview(null); setRestored(null); }}>{t("Close history")}</button></div>
      {history.revisions.length === 0 ? <p>{t("No accessible revisions.")}</p> : <ul className="office-invite-list">
        {history.revisions.map((revision) => <li key={revision.number}>
          <span>{t("Revision")} {revision.number}{revision.author && ` · ${revision.author}`}{revision.created_at !== null && ` · ${date(revision.created_at)}`}</span>
          <div className="office-controls">
            {revision.original && historyDoc?.original_view && historyDoc.edit && <button type="button" className="secondary-button" disabled={busy || !list}
              onClick={() => reviewRevision(historyDoc, revision.number)}>{t("Review and process")}</button>}
            {[[ "original", revision.original && history.doc.original_view, revision.original && history.doc.original_download ],
              [ "processed", revision.processed, revision.processed ]].map(([kind, canView, canSave]) => <span key={String(kind)} className="office-controls">
                {canView && <button className="secondary-button" type="button" disabled={busy}
                  onClick={() => ask({ action: "preview", id: history.doc.id, revision: revision.number, kind: kind as FileKind }, (result) => {
                    if (result.result === "preview") setPreview(result);
                  })}>{t("View")} {t(String(kind))}</button>}
                {canSave && <button className="secondary-button" type="button" disabled={busy}
                  onClick={() => void run({ action: "save_download", id: history.doc.id, revision: revision.number, kind: kind as FileKind }, result => { if (result.result === "download_saved") setNotice(exportOutcomes[result.outcome]); })}>{t("Download")} {t(String(kind))}</button>}
              </span>)}
            {revision.restorable && <button type="button" className="secondary-button" disabled={busy}
              onClick={() => {
                if (!window.confirm(t("Reveal the original identities in this processed text? Veil records this action in the Office audit history."))) return;
                setPreview(null);
                void run({ action: "restore", id: history.doc.id, revision: revision.number }, (result) => {
                  if (result.result === "text") setRestored(result.text);
                });
              }}>{t("Restore identities")}</button>}
          </div>
        </li>)}
      </ul>}
      {(history.offset > 0 || history.more) && <div className="office-controls">
        <button type="button" className="secondary-button" disabled={busy || history.offset === 0}
          onClick={() => revisions(history.doc, history.offset - pageSize)}>{t("Earlier page")}</button>
        <button type="button" className="secondary-button" disabled={busy || !history.more}
          onClick={() => revisions(history.doc, history.offset + pageSize)}>{t("More revisions")}</button>
      </div>}
      {preview && <div><h4>{t("Text preview")}</h4><pre tabIndex={0} dir="auto">{preview.text || t("No extractable text.")}</pre>
        {preview.truncated && <p>{t("The preview shows the first 8,000 characters.")}</p>}
        <button type="button" className="secondary-button" onClick={() => setPreview(null)}>{t("Close preview")}</button></div>}
      {restored !== null && <div><h4>{t("Restored text")}</h4>
        <p>{t("This text contains original identifying information.")}</p>
        <pre tabIndex={0} dir="auto">{restored}</pre>
        <button type="button" className="secondary-button" onClick={() => setRestored(null)}>{t("Hide restored text")}</button>
      </div>}
    </div>}
    {assignments && project && <div className="office-workspace-detail">
      <div className="office-heading"><h3>{t("Assignments for")} {project.name}</h3>
        <button type="button" className="secondary-button" onClick={() => setAssignments(null)}>{t("Close assignments")}</button></div>
      {assignments.length === 0 && <p>{t("No active employees to assign.")}</p>}
      {assignments.map((assignment) => <details key={assignment.employee.username}>
        <summary>{assignment.employee.display_name} ({assignment.employee.username}) · {t(assignment.employee.role)} · {assignment.permissions ? t("Assigned") : t("Unassigned")}</summary>
        <form key={assignment.permissions?.join(",") ?? "unassigned"} onSubmit={(event) => {
          event.preventDefault();
          memberChanges(assignment, new FormData(event.currentTarget).getAll("permission").map(String) as Permission[]);
        }}>
          <fieldset disabled={busy} className="office-permissions">
            <legend>{t("Project permissions")}</legend>
            {permissions.filter(([permission]) => assignment.employee.role !== "reviewer" || permission === "view_processed").map(([permission, label]) =>
              <label className="office-check" key={permission}><input type="checkbox" name="permission" value={permission}
                defaultChecked={assignment.permissions?.includes(permission)} /> {t(label)}</label>)}
            <div className="office-controls"><button type="submit" className="primary">{t("Save assignment")}</button>
              {assignment.permissions && <button type="button" className="secondary-button" onClick={() => memberChanges(assignment, null)}>{t("Remove assignment")}</button>}</div>
          </fieldset>
        </form>
      </details>)}
    </div>}
  </section>;
}
