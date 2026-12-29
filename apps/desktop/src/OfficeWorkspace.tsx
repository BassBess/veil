import { Icon } from "./Icon";
import { OfficeDialog, OfficeMenu, OfficeUpload } from "./OfficeControls";
import { exportOutcomes, type SaveOutcome } from "./saveOutcome";
import { t } from "./i18n";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { OfficeReview, type OfficeSource } from "./OfficeReview";

type Kind = "project" | "document";
type FileKind = "original" | "processed";
type Entry = {
  id: string; parent: string | null; name: string; version: number; archived: boolean;
  revision: number | null; author: string | null; uploaded_at: number | null;
  original_view: boolean; original_download: boolean; processed_view: boolean;
  documents?: number; members?: number;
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
  | { action: "recover_project"; id: string }
  | { action: "delete_project"; id: string; expected: string }
  | { action: "delete_document"; id: string; version: number }
  | { action: "update_document"; id: string; name: string; version: number; archived: boolean }
  | { action: "create_shared_project"; creator_access: boolean; name: string }
  | { action: "rename_project"; id: string; expected: string; name: string }
  | { action: "project"; id: string }
  | { action: "history"; id: string; offset: number }
  | { action: "preview"; id: string; revision: number; kind: FileKind }
  | { action: "members"; project: string }
  | { action: "assign"; project: string; username: string; expected: Permission[] | null; permissions: Permission[] | null };
type WorkAction =
  | { action: "request"; operation: Operation }
  | { action: "pick_upload"; dropped_path?: string; project: string; document: string | null; version: number | null; transfer: string }
  | { action: "restore"; id: string; revision: number }
  | { action: "save_download"; pdf?: boolean; id: string; revision: number; kind: FileKind };

const pageSize = 25;
const request = (operation: Operation) => invoke<Result>("office_workspace", { action: { action: "request", operation } });

function date(timestamp: number) {
  return new Date(timestamp * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function useList(enabled: boolean, kind: Kind, parent: string | null,
  { query, offset, archived = false }: { query: string; offset: number; archived?: boolean }, refresh: number) {
  const [result, setResult] = useState<{ key: string; data?: Extract<Result, { result: "entries" }>; error?: string }>();
  const key = JSON.stringify([kind, parent, query, archived, offset, refresh, enabled]);
  useEffect(() => {
    if (!enabled) return;
    let current = true;
    const timer = window.setTimeout(() => {
      void request({ action: "browse", kind, parent, query, archived, offset }).then(
        data => { if (current && data.result === "entries") setResult({ key, data }); },
        failure => { if (current) setResult({ key, error: String(failure) }); },
      );
    }, query ? 180 : 0);
    return () => { current = false; window.clearTimeout(timer); };
  }, [enabled, key, kind, parent, query, archived, offset]);
  return result?.key === key ? result : { data: undefined, error: undefined };
}

function Pages({ offset, more, change }: { offset: number; more?: boolean; change: (offset: number) => void }) {
  if (!offset && !more) return null;
  return <div className="office-pages">
    <button type="button" disabled={!offset} onClick={() => change(offset - pageSize)}>{t("Previous")}</button>
    <button type="button" disabled={!more} onClick={() => change(offset + pageSize)}>{t("Next")}</button>
  </div>;
}

function Search({ label, value, change }: { label: string; value: string; change: (next: string) => void }) {
  return <div className="office-find"><Icon name="search" />
    <input type="search" aria-label={t(label)} placeholder={t(label)} maxLength={120} value={value}
      onChange={event => change(event.currentTarget.value)} />
  </div>;
}

function summary(item: Entry) {
  return [
    item.documents != null && t(item.documents === 1 ? "1 document" : "{0} documents", item.documents),
    item.members != null && t(item.members === 1 ? "1 member" : "{0} members", item.members),
  ].filter(Boolean).join(" · ");
}

export default function OfficeWorkspace({ username, onTeam, online, visible, admin, entities, onInferenceSetup, initialProjectId, rememberProject, uploadId, uploaded }: {
  username: string; onTeam: () => void;
  online: boolean; visible: boolean;
  admin: boolean; entities: string[]; onInferenceSetup: () => void;
  initialProjectId?: string; rememberProject: (id: string) => void;
  uploadId: (scope: string) => string; uploaded: (id: string) => void;
}) {
  const [project, setProject] = useState<Entry | null>(null);
  const [all, setAll] = useState(false);
  const [deletion, setDeletion] = useState<{ kind: Kind; item: Entry } | null>(null);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [finder, setFinder] = useState({ query: "", offset: 0 });
  const [files, setFiles] = useState({ query: "", offset: 0, archived: false });
  const [archiveOffset, setArchiveOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const [editor, setEditor] = useState<{ kind: Kind; item?: Entry } | null>(null);
  const [history, setHistory] = useState<{ doc: Entry; revisions: Revision[]; offset: number; more: boolean } | null>(null);
  const [preview, setPreview] = useState<Extract<Result, { result: "preview" }> | null>(null);
  const [restored, setRestored] = useState<string | null>(null);
  const [review, setReview] = useState<{ source: OfficeSource; name: string } | null>(null);
  const [assignments, setAssignments] = useState<Assignment[] | null>(null);
  const projectId = project?.id;
  const activeConnection = useRef(0);
  const [previousOnline, setPreviousOnline] = useState(online);
  if (online !== previousOnline) {
    setPreviousOnline(online);
    setRefresh(refresh + 1);
    setPreview(null);
    setRestored(null);
    setAssignments(null);
    setHistory(null);
    setEditor(null);
    setDeletion(null);
    setArchiveOpen(false);
  }
  const projects = useList(online, "project", null, finder, refresh);
  const documents = useList(online && (all || !!projectId), "document", projectId ?? null, files, refresh);
  const archived = useList(online && admin && archiveOpen, "project", null, { query: "", offset: archiveOffset, archived: true }, refresh);
  const list = documents.data;
  const resume = useRef(initialProjectId);
  const first = projectId ? undefined : projects.data?.items[0];

  useEffect(() => {
    if (!online || all) return;
    let current = true;
    const id = projectId ?? resume.current;
    if (!id && first) {
      void Promise.resolve(first).then(item => { if (current) setProject(item); });
    } else if (id) {
      void request({ action: "project", id }).then(result => {
        if (!current) return;
        resume.current = undefined;
        if (result.result === "project") setProject(result.item);
      }, failure => {
        if (!current) return;
        resume.current = undefined;
        setProject(null);
        if (projectId) {
          setError(String(failure));
          setAll(true);
        } else if (first) setProject(first);
      });
    }
    return () => { current = false; };
  }, [online, all, projectId, first, refresh]);

  useEffect(() => {
    if (projectId) rememberProject(projectId);
  }, [projectId, rememberProject]);

  useEffect(() => () => { ++activeConnection.current; }, [online]);

  function load() {
    setRefresh(value => value + 1);
  }

  function closeDetails() {
    setEditor(null);
    setHistory(null);
    setPreview(null);
    setRestored(null);
    setAssignments(null);
    setDeletion(null);
    setArchiveOpen(false);
    setError("");
    setNotice("");
  }

  function selectProject(item: Entry | null, showAll = false) {
    closeDetails();
    resume.current = undefined;
    setFiles({ query: "", archived: false, offset: 0 });
    setProject(item);
    setAll(showAll);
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
    const form = new FormData(event.currentTarget);
    const name = String(form.get("name") ?? "").trim();
    if (!name) { setError("Enter a name."); return; }
    const { kind, item } = editor;
    if (item) {
      save(kind === "project" ? { action: "rename_project", id: item.id, expected: item.name, name }
        : { action: "update_document", id: item.id,
          version: item.version, archived: item.archived, name });
    } else {
      ask({ action: "create_shared_project", name, creator_access: true }, result => {
        if (result.result !== "saved") return;
        selectProject(null);
        resume.current = result.id;
        setFinder({ query: "", offset: 0 });
        load();
      });
    }
  }

  function confirmDeletion() {
    if (!deletion || !admin) return;
    const { kind, item } = deletion;
    ask(kind === "project" ? { action: "delete_project", id: item.id, expected: item.name }
      : { action: "delete_document", id: item.id, version: item.version }, result => {
      if (result.result !== "saved") return;
      if (kind === "project") {
        selectProject(null);
        setFinder({ query: "", offset: 0 });
      } else {
        closeDetails();
        setFiles(previous => ({ ...previous, offset: 0 }));
      }
      setNotice(kind === "project" ? "Project deleted." : "Document deleted.");
      load();
    });
  }

  function archive(item: Entry) {
    save({ action: "update_document",
      id: item.id, version: item.version, name: item.name, archived: !item.archived });
  }
  function upload(item?: Entry, dropped_path?: string) {
    const projectId = item?.parent ?? project?.id;
    if (!projectId) return;
    const scope = `${projectId}:${item?.id ?? ""}:${item?.version ?? ""}`;
    const transfer = uploadId(scope);
    void run({ action: "pick_upload", dropped_path, project: projectId, document: item?.id ?? null,
      version: item?.version ?? null, transfer }, (result) => {
      if (result.result !== "upload_selected") return;
      uploaded(transfer);
      if (!item) setFiles({ query: "", archived: false, offset: 0 });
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

  const historyDoc = list?.items.find(item => item.id === history?.doc.id) ?? history?.doc;
  const modal = !!(deletion || editor || history || assignments || archiveOpen);
  const feedback = <>
    {error && <p className="error" role="alert">{t(error)}</p>}
    {notice && <p className="office-feedback" role="status">{t(notice)}</p>}
    {busy && <p className="office-feedback" role="status">{t("Working…")}</p>}
  </>;
  function manage() {
    if (!project) return;
    ask({ action: "members", project: project.id }, result => {
      if (result.result === "members") setAssignments(result.items);
    });
  }
  if (review) return <OfficeReview {...review} online={online} visible={visible} entities={entities} onInferenceSetup={onInferenceSetup}
    onClose={() => { setReview(null); load(); }} onPublished={() => {
      setReview(null);
      setHistory(null);
      setNotice("Processed copy published. Open document history to view it.");
      load();
    }} />;
  return <section className="office-workspace" aria-label={t("Shared Office documents")} aria-busy={busy}>
    {!modal && feedback}
    <div className="vault-layout office-grid">
      <aside className="projects-panel office-projects">
        <div className="office-heading">
          <h2><Icon name="folder" />{t("Projects")}</h2>
          <OfficeMenu label={t("Project options")}>
            <button type="button" disabled={busy} onClick={() => selectProject(null, true)}>{t("All documents")}</button>
            {admin && <button type="button" disabled={busy} onClick={() => {
              closeDetails(); setArchiveOffset(0); setArchiveOpen(true);
            }}>{t("Archived projects")}</button>}
          </OfficeMenu>
        </div>
        <Search label="Search projects" value={finder.query} change={query => setFinder({ query, offset: 0 })} />
        {projects.error && <p role="alert" className="error">{t(projects.error)}</p>}
        <div className="project-list">
          {projects.data?.items.map(item => <button type="button" key={item.id} className={item.id === projectId ? "project-item selected" : "project-item"} aria-current={item.id === projectId ? "true" : undefined}
            disabled={busy} onClick={() => selectProject(item)}>
            <Icon name="folder" /><span><strong>{item.name}</strong>
              <small>{summary(item)}</small></span>{item.id === projectId && <Icon name="check" />}
          </button>)}
          {projects.data?.items.length === 0 && <small>{t(finder.query ? "No results match this search." : "No shared projects yet.")}</small>}
        </div>
        <Pages {...finder} more={projects.data?.more} change={offset => setFinder({ ...finder, offset })} />
        {admin && <button type="button" className="office-text-action office-new" disabled={busy}
          onClick={() => { closeDetails(); setEditor({ kind: "project" }); }}><Icon name="plus" />{t("New shared project")}</button>}
      </aside>
      <section className="office-card office-files">
        <div className="office-heading">
          <div className="office-project-title">
            <div><h2>{project?.name ?? t(all ? "All documents" : "Documents")}</h2>
              {project && <small>{summary(project)}</small>}
            </div>
          </div>
          <div className="office-controls">
            {project?.manage && <button type="button" className={project.edit ? "secondary-button" : "primary"} disabled={busy}
              onClick={manage}>{t("Manage access")}</button>}
            <OfficeMenu label={t("Project actions")}>
              <button disabled={busy} onClick={() => { closeDetails(); load(); }}>{t("Refresh")}</button>
              {project && admin && <button disabled={busy} onClick={() => { closeDetails(); setEditor({ kind: "project", item: project }); }}>{t("Rename project")}</button>}
              {project && admin && <button className="office-delete" disabled={busy}
                onClick={() => { closeDetails(); setDeletion({ kind: "project", item: project }); }}>{t("Delete project")}</button>}
            </OfficeMenu>
          </div>
        </div>
        {!all && !project ? <div className="office-empty"><Icon name="folder" />
          {projects.data ? <><h3>{t(admin ? "Create a shared project" : "No projects selected")}</h3>
            <p>{t(admin ? "Choose New shared project to start uploading files." : "Your administrator can give you project access. Refresh after they add you.")}</p></>
            : <p>{t("Loading")}</p>}
        </div> : <>
          {project?.edit && <OfficeUpload visible={visible && !modal} busy={busy} error={setError} upload={path => upload(undefined, path)} />}
          {project && !project.edit && <p className="office-hint">{t(project.manage
            ? "Choose Manage access to give yourself or a teammate permission to upload."
            : "Your project permissions do not include uploading.")}</p>}
          {all && <p className="office-hint">{t("Choose a project to upload a document.")}</p>}
          <div className="office-file-tools">
            <div className="office-controls">
              <Search label="Search documents" value={files.query} change={query => setFiles({ ...files, query, offset: 0 })} />
              <label className="office-check"><input type="checkbox" checked={files.archived}
                onChange={event => setFiles({ ...files, archived: event.currentTarget.checked, offset: 0 })} />{t("Include archived")}</label>
            </div>
          </div>
          {documents.error ? <p className="error" role="alert">{t(documents.error)}</p> : !list ? <p>{t("Loading")}</p>
            : !list.items.length ? <div className="office-empty"><Icon name="document" /><h3>{t(files.query ? "No results match this search." : "No documents to show")}</h3>
              {!files.query && project?.edit && <p>{t("Upload a file above to start reviewing it.")}</p>}</div>
            : <table className="office-table">
              <thead><tr><th>{t("Name")}</th><th>{t("Uploaded by")}</th><th>{t("Last updated")}</th><th aria-label={t("Actions")} /></tr></thead>
              <tbody>{list.items.map(item => {
                const editable = !item.archived && item.edit;
                const canReview = editable && item.original_view && item.revision !== null;
                return <tr key={item.id}>
                  <td><button className="office-filename" data-format={item.name.split(".").pop()?.toLowerCase()} disabled={busy} onClick={() => revisions(item)}>
                    <span>{item.name}{item.archived && <small>{t("Archived")}</small>}</span>
                  </button></td>
                  <td>{item.author ?? "—"}</td>
                  <td>{item.uploaded_at != null ? date(item.uploaded_at) : "—"}</td>
                  <td><div className="office-row-tools">
                    {canReview && <button type="button" className="office-review-link" disabled={busy}
                      title={t("Review latest revision")} onClick={() => reviewRevision(item)}>{t("Review")}</button>}
                    <OfficeMenu label={t("More actions for {0}", item.name)}>
                      <button disabled={busy} onClick={() => revisions(item)}>{t("History")}</button>
                      {editable && <button disabled={busy} onClick={() => upload(item)}>{t("Upload revision")}</button>}
                      {editable && <button disabled={busy} onClick={() => { closeDetails(); setEditor({ kind: "document", item }); }}>{t("Rename")}</button>}
                      {item.archive && <button disabled={busy} onClick={() => archive(item)}>{t(item.archived ? "Recover" : "Archive")}</button>}
                      {admin && item.archive && <button className="office-delete" disabled={busy}
                        onClick={() => { closeDetails(); setDeletion({ kind: "document", item }); }}>{t("Delete document")}</button>}
                    </OfficeMenu>
                  </div></td>
                </tr>;
              })}</tbody>
            </table>}
          <Pages {...files} more={list?.more} change={offset => setFiles({ ...files, offset })} />
        </>}
      </section>
    </div>
    {visible && modal && <OfficeDialog busy={busy} close={closeDetails}
      title={deletion ? t(deletion.kind === "project" ? "Delete project" : "Delete document") : editor ? t(editor.item ? (editor.kind === "project" ? "Rename project" : "Rename")
        : "New shared project")
        : archiveOpen ? t("Archived projects") : history ? t("History of {0}", history.doc.name) : t("Manage access")}>
      {feedback}
      {deletion ? <div className="office-delete-confirm">
        <strong>{deletion.item.name}</strong>
        <p>{t(deletion.kind === "project"
          ? "This permanently deletes the project, all documents including archived files, revision history and project mappings for everyone. This cannot be undone."
          : "This permanently deletes the document, all revisions and processed copies for everyone. This cannot be undone.")}</p>
        <div className="office-controls">
          <button className="secondary-button" disabled={busy} onClick={closeDetails}>{t("Cancel")}</button>
          <button className="primary office-delete" disabled={busy} onClick={confirmDeletion}>
            {t(deletion.kind === "project" ? "Delete project" : "Delete document")}
          </button>
        </div>
      </div> : editor ? <form onSubmit={submitName}>
        <label>{t(editor.kind === "project" ? "Project name" : "Document name")}
          <input type="text" name="name" required maxLength={120} defaultValue={editor.item?.name ?? ""} /></label>
        <div className="office-controls">
          <button type="submit" className="primary" disabled={busy}>{t(editor.kind === "project" && !editor.item ? "Create project" : "Save")}</button>
          <button type="button" className="secondary-button" onClick={closeDetails} disabled={busy}>{t("Cancel")}</button>
        </div>
      </form> : archiveOpen && admin && <>
        {archived.error && <p role="alert">{t(archived.error)}</p>}
        {archived.data?.items.length === 0 && !archiveOffset && <p>{t("No archived projects.")}</p>}
        <ul className="office-invite-list">{archived.data?.items.map(item => <li key={item.id}>
          <span>{item.name}</span>
          <button className="secondary-button" disabled={busy} onClick={() => {
            if (!window.confirm(t("Recover {0} with its previous access permissions?", item.name))) return;
            ask({ action: "recover_project", id: item.id }, () => {
              selectProject(null);
              resume.current = item.id;
              setFinder({ query: "", offset: 0 });
              load();
            });
          }}>{t("Recover")}</button>
        </li>)}</ul>
        <Pages offset={archiveOffset} more={archived.data?.more} change={setArchiveOffset} />
      </>}
      {history && <div className="office-workspace-detail">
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
                {canSave && kind === "processed" && <button className="secondary-button" type="button" disabled={busy}
                  onClick={() => void run({ action: "save_download", id: history.doc.id, revision: revision.number, kind: "processed", pdf: true },
                    result => { if (result.result === "download_saved") setNotice(exportOutcomes[result.outcome]); })}>{t("PDF from reviewed text (.pdf)")}</button>}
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
      <p><b>{project.name}</b> · {t("To review a document, enable original viewing and editing.")}</p>
      {admin && <button className="office-text-action" onClick={() => { closeDetails(); onTeam(); }}>{t("Invite employees")}</button>}
      {assignments.length === 0 && <p>{t("No active employees to assign.")}</p>}
      {assignments.map((assignment) => <details key={assignment.employee.username} open={assignment.employee.username === username && !project.edit}>
        <summary>{assignment.employee.display_name} ({assignment.employee.username}) · {t(assignment.employee.role === "admin" ? "Administrator" : assignment.employee.role === "member" ? "Member" : "Reviewer")} · {assignment.permissions ? t("Assigned") : t("Unassigned")}</summary>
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
    </OfficeDialog>}
  </section>;
}
