import { CategoryPicker, ReviewList, DetectionToolbar } from "./ReviewControls";
import { DocumentWorkspace, type DocumentWorkspaceHandle } from "./DocumentWorkspace";
import type { TextSelection, Replacement } from "./documentProjection";
import { language as interfaceLanguage, t } from "./i18n";
import { EverydayDetectionSetup } from "./EverydayDetection";
import { useDetectionPreference } from "./useEverydayDetection";
import { Icon } from "./Icon";
import { DetectionStatus } from "./DetectionStatus";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { applyReviewDecision, groupDetections, matchKey, manualScalarSelection, prepareProcessing, reconcileScan, type ReviewItem } from "./reviewActions";
import { privacyCategories } from "./taxonomy";
import { engineStatus, engineStatusText, useEngineStatus } from "./useEngineStatus";
import { inferenceReadiness } from "./inferenceReadiness";
import { prepareCompletionClick } from "./completionSound";

export type OfficeSource = { id: string; version: number; revision: number };
type Mode = "anonymize" | "pseudonymize";
type Choice = { choice: "auto" } | { choice: "new" } | { choice: "existing"; token: string } | { choice: "earlier"; start: number };
type ReviewRow = ReviewItem & { identity?: Choice };
type Exclusion = TextSelection & { entity_type: string; reason: string };
type ReviewReply = { suppressed?: Exclusion[]; detections: Omit<ReviewItem, "id" | "status">[] };
type PublicationRequest = {
  source: OfficeSource;
  request_id: string;
  review: { mode: Mode; replacements: { category: string; start: number; end: number; identity?: Choice | null }[] };
};
type PublicationPreview = {
  result: "publication_text"; confirmation: string;
  text: string;
  verification: { exact: number; ambiguous_numeric?: number; token_matches: number; variant_advisory: boolean; limited: boolean };
};
type PublicationFailure = {
  result: "publication_failed";
  reason: "interrupted" | "outcome_unknown" | "source_changed" | "access_denied" | "preview_expired_or_changed" | "rejected";
  message: string;
};
type PublicationOutcome = { result: "uploaded" | "saved" } | PublicationFailure;
const pageSize = 50;

// Host previews use bracketed tokens. Only annotate spans when the entire
// projection matches the authoritative text, including all unchanged segments.
function previewReplacements(text: string, preview: string, selected: ReviewRow[]): Replacement[] {
  const chars = Array.from(text);
  let source = 0, result = 0;
  const matches: Replacement[] = [];
  for (const { start, end, text: original } of selected) {
    const unchanged = chars.slice(source, start).join("");
    if (!preview.startsWith(unchanged, result)) return [];
    result += unchanged.length;
    const close = preview.indexOf("]", result);
    if (preview[result] !== "[" || close < 0) return [];
    matches.push({ start, end, text: original, replacement: preview.slice(result, close + 1) });
    result = close + 1;
    source = end;
  }
  return chars.slice(source).join("") === preview.slice(result) ? matches : [];
}

const span = ({ entity_type, start, end }: ReviewItem) => ({ category: entity_type, start, end });

export function OfficeReview({ source, name, entities, online, visible, onInferenceSetup, onClose, onPublished }: {
  source: OfficeSource; name: string; entities: string[]; online: boolean; visible: boolean;
  onClose: () => void; onPublished: () => void; onInferenceSetup: () => void;
}) {
  const [text, setText] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("pseudonymize");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [language, setLanguage] = useState("en");
  const [manualCategory, setManualCategory] = useState("PERSON");
  const cancelled = useRef(false);
  const [excluded, setExcluded] = useState<Exclusion[]>([]);
  const [rows, setRows] = useState<ReviewRow[]>([]);
  const [suggestions, setSuggestions] = useState<Record<string, { tokens: string[]; more: boolean }>>({});
  const [page, setPage] = useState(0);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [category, setCategory] = useState("all");
  const [enabled, setEnabled] = useState<string[] | null>(null);
  const selectedCategories = enabled ?? entities;
  const [analyzed, setAnalyzed] = useState(false);
  const [selection, setSelection] = useState<TextSelection | null>(null);
  const [hint, setHint] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [customCategory, setCustomCategory] = useState("CUSTOM_");
  const [active, setActive] = useState<Record<string, string>>({});
  const [resolvePending, setResolvePending] = useState(false);
  const [inspect, setInspect] = useState(false);
  const workspace = useRef<DocumentWorkspaceHandle>(null);
  const [reviewNotice, setReviewNotice] = useState<{
    status: ReviewItem["status"]; changed: number; added: number; skipped: number; truncated: boolean;
  } | null>(null);
  const [task, setTask] = useState<"detect" | "publish" | "lookup" | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const errorMessage = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (error) errorMessage.current?.scrollIntoView({ block: "nearest" });
  }, [error]);
  const editor = useRef<HTMLTextAreaElement>(null);
  const previewField = useRef<HTMLElement>(null);
  const previewButton = useRef<HTMLButtonElement>(null);
  const restorePreviewFocus = useRef(false);
  const [publication, setPublication] = useState<(PublicationPreview & { request: PublicationRequest; selected: ReviewRow[]; replacements: Replacement[] }) | null>(null);
  const engine = useEngineStatus();
  const readiness = inferenceReadiness(engine.snapshot, language);
  const detection = useDetectionPreference();
  const detectReady = detection?.developer ? readiness.available : detection?.ready;

  const activeReview = online && visible;
  const reviewEpoch = useRef(0);
  useLayoutEffect(() => {
    // Invalidate outstanding read operations before a hidden or replacement
    // review paints. Confirmation receipts remain replayable after reconnect.
    const token = reviewEpoch;
    return () => { token.current++; };
  }, [source, activeReview]);
  const [checkedOnline, setCheckedOnline] = useState(activeReview);
  const [authorized, setAuthorized] = useState(false);
  const [retryPublication, setRetryPublication] = useState(false);
  if (activeReview !== checkedOnline) {
    setCheckedOnline(activeReview);
    setAuthorized(false);
  }

  useEffect(() => {
    if (!activeReview) return;
    let current = true;
    void invoke<{ result: "text"; text: string; warnings?: string[] } | PublicationFailure>("office_workspace",
      { action: { action: "read_source", source } }).then(result => {
      if (!current) return;
      if (result.result === "publication_failed") {
        setError(result.message);
        if (result.reason === "source_changed" || result.reason === "access_denied") {
          reviewEpoch.current++;
          setRows([]);
          setText(null);
          setExcluded([]);
          setSuggestions({});
          setWarnings([]);
          if (result.reason === "access_denied") {
            setPublication(null);
            setRetryPublication(false);
          }
        }
        return;
      }
      setText(result.text);
      setWarnings(result.warnings ?? []);
      setAuthorized(true);
      setError("");
    }, failure => { if (current) setError(String(failure)); });
    return () => { current = false; };
  }, [source, activeReview]);

  useEffect(() => {
    if (!authorized || !online || !visible) return;
    if (publication) previewField.current?.focus();
    else if (restorePreviewFocus.current) {
      restorePreviewFocus.current = false;
      previewButton.current?.focus();
    }
  }, [publication, authorized, online, visible]);

  const chars = useMemo(() => Array.from(text ?? ""), [text]);
  const ordered = useMemo(() => [...rows].sort((a, b) => a.start - b.start), [rows]);
  const accepted = ordered.filter((row) => row.status === "accepted");
  const identityCandidates = resolvePending ? ordered.filter(row => row.status === "accepted" ||
    (row.status === "pending" && !row.requires_review && !row.needsCorrection)) : accepted;
  const pending = rows.filter((row) => row.status === "pending").length;
  const filtered = ordered.filter(item => (filter === "all" || item.status === filter)
    && (category === "all" || item.entity_type === category)
    && item.text.toLowerCase().includes(query.trim().toLowerCase()));
  const groups = groupDetections(filtered);
  const pageCount = Math.max(1, Math.ceil(groups.length / pageSize));
  const editing = rows.find(row => row.id === editingId);
  const includesPending = rows.some(row => row.status === "pending" && !row.requires_review && !row.needsCorrection);
  const categories = [...privacyCategories, ...Array.from(new Set(rows.map(row => row.entity_type)))
    .filter(code => !privacyCategories.some(item => item.value === code)).map(value => ({ value, label: value }))];
  const textBytes = useMemo(() => new TextEncoder().encode(text ?? "").length, [text]);
  const disabled = !text?.trim() || textBytes > 500_000;
  const needsIdentity = (items: ReviewRow[]) => groupDetections(items.map(row => ({ ...row, requires_review: false }))).some(group =>
    group.length > 1 && !["EMAIL_ADDRESS", "IBAN_CODE", "IBAN"].includes(group[0].entity_type)
    && group.slice(1).some(row => !row.identity || row.identity.choice === "auto"));
  const busy = task !== null;

  async function detect() {
    if (!authorized || !online || engine.phase !== "ready" || !detectReady) return;
    const epoch = reviewEpoch.current;
    const playCompletion = prepareCompletionClick();
    cancelled.current = false;
    setTask("detect"); setError(""); setNotice("");
    engineStatus.invalidate("detection");
    try {
      const response = await invoke<ReviewReply>("office_detect", { source, entities: selectedCategories, language });
      if (epoch !== reviewEpoch.current) return;
      if (cancelled.current) {
        setNotice("Detection cancelled. Previous review kept.");
        return;
      }
      const { items, removesWork } = reconcileScan(rows, response.detections,
        previous => ({ identity: previous?.identity }));
      if (removesWork && !window.confirm(t("Apply the new scan? Some reviewed or manually added occurrences are missing. Cancel to keep reviewing."))) return;
      setExcluded(response.suppressed ?? []);
      setAnalyzed(true); setReviewNotice(null); setQuery(""); setCategory("all"); setFilter("all");
      setSelection(null); setHint(false); setInspect(false); setResolvePending(false); setSuggestions({}); setActive({});
      playCompletion();
      setRows(items);
      setPage(0);

    } catch (failure) {
      if (epoch !== reviewEpoch.current) return;
      if (cancelled.current && String(failure).includes("cancelled")) setNotice("Detection cancelled. Previous review kept.");
      else setError(String(failure));
    } finally {
      setTask(null);
      void engineStatus.refresh();
    }
  }

  function toggle(codes: string[]) {
    const remove = codes.every(code => selectedCategories.includes(code));
    setEnabled(remove ? selectedCategories.filter(code => !codes.includes(code)) : [...new Set([...selectedCategories, ...codes])]);
  }

  function reveal(row: ReviewRow, edit = false) {
    if (mode === "pseudonymize" && !edit && !editingId) {
      setInspect(true);
      requestAnimationFrame(() => workspace.current?.reveal(row.id));
      return;
    }
    const input = editor.current;
    if (!input) return;
    input.focus();
    input.setSelectionRange(chars.slice(0, row.start).join("").length, chars.slice(0, row.end).join("").length);
    input.scrollIntoView({ block: "center" });
  }

  function next(row: ReviewRow) {
    const group = groups.find(items => items.includes(row));
    if (!group) return;
    const item = group[(group.indexOf(row) + 1) % group.length];
    setActive({ ...active, [matchKey(row)]: item.id });
    reveal(item);
  }

  function changeCategory(id: string, entity_type: string, individual = false) {
    setRows(rows.map(item => item.id === id ? { ...item, entity_type, status: "pending",
      requires_review: item.requires_review || individual, identity: undefined } : item));
    setSuggestions({}); setReviewNotice(null); setError("");
  }

  function mark(range = selection, code = editing?.entity_type ?? (manualCategory === "custom" ? customCategory : manualCategory), conflicts: string[] = []) {
    setError(""); setNotice("");
    if (!range || !range.text.trim() || range.end - range.start > 500) {
      setError("Select 1 to 500 complete characters in the original text first.");
      return;
    }
    if (!privacyCategories.some(item => item.value === code) &&
        (!/^CUSTOM_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$/.test(code) || code.length > 39)) {
      setError("Enter a custom code such as CUSTOM_TEAM_CODE, with up to 32 characters after CUSTOM_.");
      return;
    }
    if (rows.some(item => item.id !== editingId && !conflicts.includes(item.id) && item.status !== "rejected" &&
        item.start < range.end && range.start < item.end)) {
      setError("Some suggestions overlap or need correction. Review those occurrences individually.");
      return;
    }
    const row: ReviewRow = { ...range, entity_type: code, id: editingId ?? crypto.randomUUID(), confidence: null, status: "pending" };
    const updated = [...rows.filter(item => item.id !== editingId).map(item => conflicts.includes(item.id)
      ? { ...item, status: "rejected" as const } : item), row].sort((a,b) => a.start - b.start);
    setRows(updated); setEditingId(null); setSelection(null); setSuggestions({}); setHint(false);
    setQuery(""); setFilter("all"); setCategory("all"); setReviewNotice(null);
    setActive({ ...active, [matchKey(row)]: row.id });
    setPage(Math.floor(groupDetections(updated).findIndex(group => group.includes(row)) / pageSize));
  }

  function decide(ids: string[], status: ReviewItem["status"], repeats = false) {
    const { items, ...counts } = applyReviewDecision(text ?? "", rows, ids, status, repeats, excluded);
    setRows(items);
    setError(""); setNotice(""); setReviewNotice({ status, ...counts });
    const group = groups.find(group => group.some(row => row.id === ids[0]));
    const next = group?.find(item => item.status === "pending" && !ids.includes(item.id));
    if (next && status !== "pending") setActive({ ...active, [matchKey(next)]: next.id });
  }

  function choose(row: ReviewRow, identity: Choice | undefined) {
    setError("");
    setRows((old) => old.map((item) => item.id === row.id ? { ...item, identity } : item));
  }

  function linkGroup(group: ReviewRow[]) {
    const [first, ...rest] = group;
    setError("");
    if (!first || !rest.length) return;
    const targets = new Set(rest.map(row => row.id));
    setRows(old => old.map(row => targets.has(row.id) && !row.identity
      ? { ...row, identity: { choice: "earlier", start: first.start } } : row));
  }

  async function findMatches(row: ReviewRow) {
    const epoch = reviewEpoch.current;
    setTask("lookup"); setError("");
    try {
      const result = await invoke<{ tokens: string[]; more: boolean }>("office_workspace", { action: {
        action: "request", operation: { action: "identity_candidates", source, span: span(row) },
      } });
      if (epoch !== reviewEpoch.current) return;
      setSuggestions((old) => ({ ...old, [row.id]: result }));
    } catch (failure) {
      if (epoch === reviewEpoch.current) setError(String(failure));
    } finally {
      setTask(null);
    }
  }

  function discardPreview() {
    if (retryPublication || !publication) return;
    void invoke("office_workspace", { action: { action: "request", operation: {
      action: "discard_publication", confirmation: publication.confirmation,
    } } }).catch(() => { /* The host expires abandoned previews if offline. */ });
    setPublication(null);
    setNotice("");
  }

  async function publish(confirm = false, includePending = true) {
    if (!online || busy || (!authorized && !(confirm && retryPublication))) return;
    if (confirm && !publication) return;
    const epoch = reviewEpoch.current;
    setError(""); setNotice("");
    try {
      setTask("publish");
      if (!confirm) {
        const selected = prepareProcessing(text ?? "", ordered, includePending);
        if (selected.length > 1000) throw new Error("Approve at most 1,000 replacements per review.");
        // A preview must not silently mark eligible pending suggestions as reviewed.
        setResolvePending(includePending);
        if (mode === "pseudonymize") {
          if (needsIdentity(selected)) throw new Error("Confirm whether repeated values refer to the same identity.");
          const approved = new Map(selected.map((row) => [row.start, row]));
          for (const row of selected) {
            const identity = row.identity;
            if (identity?.choice === "existing" && !identity.token.trim()) {
              throw new Error("Confirm a new or existing identity for every approved occurrence.");
            }
            if (identity?.choice === "earlier" && (identity.start >= row.start ||
                approved.get(identity.start)?.entity_type !== row.entity_type)) {
              throw new Error("Choose an earlier approved occurrence of the same category.");
            }
          }
        }
        const review = { mode, replacements: selected.map((row) => ({
          ...span(row),
          identity: mode === "pseudonymize" ? row.identity ?? { choice: "auto" as const } : null,
        })) };
        const request = { source, request_id: crypto.randomUUID(), review };
        setPublication(null);
        setRetryPublication(false);
        const result = await invoke<PublicationPreview | PublicationFailure>("office_workspace", {
          action: { action: "publish_review", ...request, preview: true },
        });
        if (epoch !== reviewEpoch.current) return;
        if (result.result === "publication_failed") { setError(result.message); return; }
        setInspect(false); setSelection(null);
        setPublication({ ...result, request, selected, replacements: previewReplacements(text ?? "", result.text, selected) });
        return;
      }
      if (!publication) return;
      const playCompletion = prepareCompletionClick();
      const outcome = await invoke<PublicationOutcome | null>("office_workspace", { action: {
        action: "publish_review", ...publication.request,
        confirmation: publication.confirmation, interface_language: interfaceLanguage,
      } });
      if (!outcome) { setNotice("Publication cancelled."); return; }
      if (outcome.result === "publication_failed") {
        const unknown = outcome.reason === "outcome_unknown";
        setRetryPublication(unknown);
        setError(outcome.message);
        if (unknown) {
          setNotice("Publication could not be confirmed. Retry the same preview to check or finish publication.");
          return;
        }
        setPublication(null);
        if (outcome.reason === "source_changed" || outcome.reason === "access_denied") {
          setAuthorized(false);
          reviewEpoch.current++;
          setRows([]);
          setText(null);
        }
        return;
      }
      setRetryPublication(false);
      playCompletion();
      onPublished();
    } catch (failure) {
      if (!confirm && epoch !== reviewEpoch.current) return;
      const message = failure instanceof Error ? failure.message : String(failure);
      setError(message);
      if (confirm) {
        // If IPC itself lost the response, only the original receipt is safe to retry.
        setRetryPublication(true);
        setNotice("Publication could not be confirmed. Retry the same preview to check or finish publication.");
      }
    } finally {
      setTask(null);
    }
  }

  function identity(row: ReviewRow) {
    if (mode !== "pseudonymize" || !identityCandidates.includes(row)) return null;
    const matches = suggestions[row.id];
    const earlier = identityCandidates.filter(item => item.start < row.start && item.entity_type === row.entity_type);
    const group = identityCandidates.filter(item => matchKey({ ...item, requires_review: false }) === matchKey({ ...row, requires_review: false }));
    return <details className="office-review-identity" open={resolvePending && needsIdentity(group) || undefined}>
                  <summary>{t(row.identity?.choice === "earlier" ? "Linked identity" : row.identity?.choice === "existing" ? "Existing identity" : row.identity?.choice === "new" ? "New identity" : "Automatic identity")}</summary>
                  <label>{t("Identity")}<select value={row.identity?.choice ?? ""} onChange={(event) => {
                    const choice = event.currentTarget.value;
                    if (choice === "existing") choose(row, { choice, token: "" });
                    else if (choice === "earlier") choose(row, { choice, start: -1 });
                    else choose(row, choice === "new" ? { choice } : undefined);
                  }}>
                    <option value="">{t("Automatic identity")}</option><option value="new">{t("Create new identity")}</option>
                    <option value="existing">{t("Use an existing project token")}</option>
                    {(earlier.length > 0 || row.identity?.choice === "earlier") && <option value="earlier">{t("Link to an earlier occurrence")}</option>}
                  </select></label>
                  {row.identity?.choice === "existing" && <div className="office-controls">
                    <label>{t("Confirmed token")}<input spellCheck={false} autoComplete="off" maxLength={80} value={row.identity.token}
                      onChange={(event) => choose(row, { choice: "existing", token: event.currentTarget.value.trim() })} /></label>
                    <button type="button" className="secondary-button" onClick={() => void findMatches(row)}>{t("Find matches in this project")}</button>
                    {matches && (matches.tokens.length ? <div className="office-controls" aria-label={t("Suggested project tokens")}>
                      {matches.tokens.map((token) => <button type="button" className="secondary-button" key={token}
                        onClick={() => choose(row, { choice: "existing", token })}>{t("Use")} {token}</button>)}
                      {matches.more && <p>{t("More matches exist. Enter the confirmed token if you know it.")}</p>}
                    </div> : <p>{t("No matching tokens. Enter a confirmed token to link a spelling variation.")}</p>)}
                  </div>}
                  {row.identity?.choice === "earlier" && <label>{t("Earlier occurrence")}<select value={row.identity.start}
                    onChange={(event) => choose(row, { choice: "earlier", start: Number(event.currentTarget.value) })}>
                    <option value={-1}>{t("Select an occurrence")}</option>
                    {earlier.map((item) => <option key={item.id} value={item.start}>{item.text} · {t("Position {0}", item.start + 1)}</option>)}
                  </select></label>}
      {group.length > 1 && <button className="secondary-button" type="button" onClick={() => linkGroup(group)}>
        {t("Link these matches to the first identity")}
      </button>}
    </details>;
  }

  const unchanged = publication ? pending - publication.selected.filter(selected =>
    rows.some(row => row.id === selected.id && row.status === "pending")).length : 0;
  const comparison = (preview: typeof publication) => <DocumentWorkspace sharedRevision ref={workspace}
    key={preview ? "preview" : "inspect"} pseudonymizing={mode === "pseudonymize"} text={text ?? ""}
    items={preview?.selected ?? ordered} output={preview ? { mode, text: preview.text,
      replacements: preview.replacements, bracketed_pseudonyms: true } : undefined}
    busy={busy || !!preview} stale={false} correcting={!!editing} pending={pending}
    categories={categories} selection={preview ? null : selection} selectionError=""
    onSelection={range => { if (!preview) setSelection(range); }}
    onText={() => {}} onSavePseudonym={async () => undefined}
    onDecision={(id, status) => decide([id], status)} onCategory={changeCategory}
    onAdd={(range, code, _, conflicts) => mark(range, code, conflicts)}
    onHideSource={() => setSelection(null)} occurrenceActions={id => {
      const row = rows.find(item => item.id === id);
      return row && identity(row);
    }} toolbar={null} correction={null} actionStatus={null} sourceStatus={null} resultStatus={null} resultOnlyStatus={null}
  />;

  return <section className="office-review personal-document" aria-label={t("Office document review")} aria-busy={busy}>
    <div className="file-summary">
      <div><strong dir="auto">{name}</strong><span>{t("· Revision")} {source.revision}</span></div>
      <button type="button" className="document-file-remove" disabled={busy || retryPublication}
        onClick={() => { discardPreview(); onClose(); }}>{t("Back to documents")}</button>
    </div>
    {error && <p ref={errorMessage} className="error" role="alert">{t(error)}</p>}
    {notice && <p role="status">{t(notice)}</p>}
    {text === null && !error && <p role="status">{t("Opening the original text…")}</p>}
    {publication && authorized && <section ref={previewField} tabIndex={-1} className="office-publication input-section" aria-label={t("Office publication preview")}>
      {comparison(publication)}
      {unchanged > 0 && <p role="alert" className="document-warning">{t("{0} unreviewed matches are unchanged in this copy.", unchanged)}</p>}
      <p>{t("Review the full text before sharing. Identifying information may remain.")}</p>
      <p>{t("This preview is the text the Office will share. Images and other source content are outside the text review.")}</p>
      {(publication.verification.exact > 0 || publication.verification.token_matches > 0 || publication.verification.variant_advisory || publication.verification.limited) &&
        <p role="alert">
          {t("{0} exact matches to approved values in unchanged text. Check their context before sharing.", publication.verification.exact)}
          {!!publication.verification.ambiguous_numeric && " " + t("{0} matches are short numbers with potentially unrelated uses.", publication.verification.ambiguous_numeric)}
          {publication.verification.token_matches > 0 && " " + t("A generated token matches a reviewed value.")}
          {publication.verification.variant_advisory && " " + t("Possible normalized variants remain.")}
          {publication.verification.limited && " " + t("The known-value check reached its search limit.")}
        </p>}
      <p>{t("The host keeps this preview for five minutes.")}</p>
      <div className="office-controls">
      <button type="button" className="secondary-button" disabled={busy || retryPublication} onClick={() => { restorePreviewFocus.current = true; discardPreview(); }}>{t("Return to review")}</button>
      <button type="button" className="primary" disabled={busy} onClick={() => void publish(true)}>{t(retryPublication ? "Check or retry publication" : "Confirm and publish this copy")}</button>
      </div>
    </section>}
    {publication && !authorized && retryPublication && <button type="button" className="primary" disabled={busy || !online}
      onClick={() => void publish(true)}>{t("Check or retry publication")}</button>}
    {text !== null && authorized && <fieldset className="office-review-fields" disabled={busy || !!publication} hidden={!!publication}>
      <section className="input-section" aria-label={t("Document and detection settings")}>
        <div className="input-methods" role="group" aria-label={t("Output")}>
          {(["anonymize", "pseudonymize"] as const).map(value => <button key={value}
            className={mode === value ? "input-method selected" : "input-method"} aria-pressed={mode === value}
            onClick={() => { setMode(value); setInspect(false); setResolvePending(false); setError(""); }}>
            <Icon name={value === "anonymize" ? "shield" : "database"} />{t(value === "anonymize" ? "Anonymize" : "Pseudonymize")}
          </button>)}
        </div>
        <div className="document-input">
          <span className="input-size">{textBytes.toLocaleString()} {t("/ 500,000 text bytes")}</span>
          <textarea ref={editor} aria-label={t("Document input")} readOnly value={text} dir="auto"
            onSelect={event => {
              const input = event.currentTarget;
              setSelection(manualScalarSelection(text, input.selectionStart, input.selectionEnd));
              setHint(false);
            }} />
        </div>
        {editing && <div className="edit-panel" aria-label={t("Correct detection")}>
          <div role="status"><strong>{t("Editing “")}{editing.text}”</strong>
            <p>{t("Select the corrected text in")} {t("the document above")}{t(", then save your correction.")}</p>
            <p>{t("Replacement:")} <strong>{selection?.text ?? t("Select text above")}</strong></p></div>
          <div className="edit-actions">
            <button className="secondary-button" onClick={() => { setEditingId(null); setSelection(null); }}>{t("Cancel")}</button>
            <button className="primary" disabled={!selection} onClick={() => mark()}>{t("Save correction")}</button>
          </div>
        </div>}
      {task !== "detect" && <EverydayDetectionSetup />}
      {!selectedCategories.length && <p>{t("Select built-in categories in Settings or mark text manually.")}</p>}
      {engine.phase !== "ready" && task !== "detect" && <p role="status">
        {t(detection?.developer ? engine.error || engineStatusText[engine.phase] : "Detection is temporarily unavailable.")} {t("Manual review is available.")}
        {["error", "stale"].includes(engine.phase) && <> <button type="button" className="secondary-button" onClick={() => void engineStatus.refresh()}>{t("Check engine")}</button></>}
      </p>}
      {detection?.developer && engine.phase === "ready" && readiness.detail && <div role="status">
        <p>{t(readiness.detail)}</p>
        {readiness.offerSetup && <button type="button" className="secondary-button" onClick={onInferenceSetup}>{t("Open inference setup")}</button>}
      </div>}
      <p className="helper-note">{t("Office detection uses the extracted text. Table structure is unavailable.")}</p>
      {warnings.map((warning, index) => <p key={index} className="document-warning" role="status">{t(warning)}</p>)}
    {task === "detect" && <button type="button" className="secondary-button" onClick={() => {
      cancelled.current = true;
      setNotice("Cancelling detection…");
      void invoke("cancel_detection").catch((failure) => setError(String(failure)));
    }}>{t("Cancel detection")}</button>}
    {task === "detect" ? <DetectionStatus profile={detection?.developer ? engine.snapshot?.profiles.find(
      profile => profile.id === engine.snapshot?.active_profile)?.name ?? "" : undefined} /> :
      busy && <p role="status">{task === "publish" ? t("Publishing to the Office…") : t("Checking project matches…")}</p>}
        <DetectionToolbar documentLanguage={language} setDocumentLanguage={setLanguage} loading={busy || !!editing}
          analyzed={analyzed} manualDisabled={disabled} reviewManually={() => { setAnalyzed(true); editor.current?.focus(); }}
          detectDisabled={disabled || busy || !!editing || !selectedCategories.length || engine.phase !== "ready" || !detectReady}
          detecting={task === "detect"} detect={() => void detect()}
          categories={<CategoryPicker selected={selectedCategories} disabled={busy} toggle={code => toggle([code])}
            toggleGroup={toggle} setAll={all => setEnabled(all ? privacyCategories.map(item => item.value) : [])} />} />
        {textBytes > 500_000 && <p className="error" role="alert">{t("Text exceeds 500,000 UTF-8 bytes. Split the document before detection.")}</p>}
      </section>
      <section className="results-panel" aria-labelledby="office-results-heading">
        <ReviewList headingId="office-results-heading" detections={ordered} unresolvedCount={pending} editingId={editingId}
          loading={busy} reviewQuery={query} setReviewQuery={setQuery} setReviewPage={setPage} reviewFilter={filter}
          setReviewFilter={setFilter} reviewCategory={category} setReviewCategory={setCategory} documentCategories={categories}
          filteredDetections={filtered} suppressed={excluded} reviewNotice={reviewNotice ?? ""} analyzed={analyzed}
          reviewGroups={groups} visibleReviewPage={Math.min(page, pageCount - 1)} reviewPageCount={pageCount}
          activeOccurrences={active} revealDetection={row => reveal(row)} updateReviewStatus={(id, status) => decide([id], status)}
          updateDetectionCategory={changeCategory} startEdit={row => {
            setEditingId(row.id); setSelection(null); setInspect(false); reveal(row, true);
          }} nextOccurrence={next} applyDecision={decide} extra={identity} />
        <button className="add-button" disabled={!analyzed || !!editing} onClick={() => { setHint(true); editor.current?.focus(); }}>
          <Icon name="plus" />{t("Add missed information")}</button>
        {hint && <p className="selection-hint" role="status">{t("Select the missed information in the document above, choose a category, then select Add information.")}</p>}
        {analyzed && selection && !editing && <div className="manual-detection">
          <p>{t("Selected text:")} <strong>{selection.text}</strong></p>
          <label>{t("Category")} <select value={manualCategory} onChange={event => setManualCategory(event.target.value)}>
            {categories.map(item => <option key={item.value} value={item.value}>{t(item.label)}</option>)}
            <option value="custom">{t("Custom category code")}</option>
          </select></label>
          {manualCategory === "custom" && <label>{t("Custom code")} <input value={customCategory} maxLength={39} onChange={event => setCustomCategory(event.target.value)} /></label>}
          <button className="primary" onClick={() => mark()}>{t("Add information")}<Icon name="plus" /></button>
        </div>}
        {analyzed && <div className="continue-actions">
          <div className="processing-options">
            <button ref={previewButton} className="primary continue-button" disabled={!!editing || (!accepted.length && !includesPending)}
              onClick={() => void publish()}>{t(mode === "pseudonymize" ? "Pseudonymize" : "Anonymize")}</button>
            {includesPending && accepted.length > 0 && <button className="secondary-button" disabled={!!editing}
              onClick={() => void publish(false, false)}>{t("Process accepted only")}</button>}
          </div>
          {includesPending && <p className="helper-note">{t("The primary action includes eligible suggestions that are still pending.")}</p>}
          {mode === "pseudonymize" && needsIdentity(identityCandidates) && !error && <p role="status">{t("Confirm whether repeated values refer to the same identity.")}</p>}

        </div>}
      </section>
      {inspect && !publication && <div className="embedded-document">{comparison(null)}</div>}
    </fieldset>}
  </section>;
}
