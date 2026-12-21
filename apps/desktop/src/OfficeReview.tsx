import { language as interfaceLanguage, t } from "./i18n";
import { EverydayDetectionSetup } from "./EverydayDetection";
import { useDetectionPreference } from "./useEverydayDetection";
import { Icon } from "./Icon";
import { DetectionStatus } from "./DetectionStatus";
import { useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { applyReviewDecision, manualScalarSelection, prepareProcessing, type ReviewItem } from "./reviewActions";
import { categoryLabels, privacyCategories } from "./taxonomy";
import { engineStatus, engineStatusText, useEngineStatus } from "./useEngineStatus";
import { inferenceReadiness } from "./inferenceReadiness";
import { prepareCompletionClick } from "./completionSound";

export type OfficeSource = { id: string; version: number; revision: number };
type Mode = "anonymize" | "pseudonymize";
type Choice = { choice: "new" } | { choice: "existing"; token: string } | { choice: "earlier"; start: number };
type ReviewRow = ReviewItem & { identity?: Choice };
type Exclusion = Pick<ReviewItem, "start" | "end">;
type ReviewReply = { suppressed?: Exclusion[]; detections: Omit<ReviewItem, "id" | "status">[] };
type PublicationRequest = {
  source: OfficeSource;
  request_id: string;
  review: { mode: Mode; replacements: { category: string; start: number; end: number; identity?: Choice | null }[] };
};
type PublicationPreview = {
  result: "publication_text"; confirmation: string;
  text: string;
  verification: { exact: number; token_matches: number; variant_advisory: boolean; limited: boolean };
};
type PublicationFailure = {
  result: "publication_failed";
  reason: "interrupted" | "outcome_unknown" | "source_changed" | "access_denied" | "preview_expired_or_changed" | "rejected";
  message: string;
};
type PublicationOutcome = { result: "uploaded" | "saved" } | PublicationFailure;
const pageSize = 20;
const span = ({ entity_type, start, end }: ReviewItem) => ({ category: entity_type, start, end });

export function OfficeReview({ source, name, entities, online, onInferenceSetup, onClose, onPublished }: {
  source: OfficeSource; name: string; entities: string[]; online: boolean;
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
  const [task, setTask] = useState<"detect" | "publish" | "lookup" | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const editor = useRef<HTMLTextAreaElement>(null);
  const previewField = useRef<HTMLTextAreaElement>(null);
  const previewButton = useRef<HTMLButtonElement>(null);
  const restorePreviewFocus = useRef(false);
  const [publication, setPublication] = useState<(PublicationPreview & { request: PublicationRequest }) | null>(null);
  const engine = useEngineStatus();
  const readiness = inferenceReadiness(engine.snapshot, language);
  const detection = useDetectionPreference();
  const detectReady = detection?.developer ? readiness.available : detection?.ready;

  const [checkedOnline, setCheckedOnline] = useState(online);
  const [authorized, setAuthorized] = useState(false);
  const [retryPublication, setRetryPublication] = useState(false);
  if (online !== checkedOnline) {
    setCheckedOnline(online);
    setAuthorized(false);
  }

  useEffect(() => {
    if (!online) return;
    let current = true;
    void invoke<{ result: "text"; text: string; warnings?: string[] } | PublicationFailure>("office_workspace",
      { action: { action: "read_source", source } }).then(result => {
      if (!current) return;
      if (result.result === "publication_failed") {
        setError(result.message);
        if (result.reason === "source_changed" || result.reason === "access_denied") {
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
  }, [source, online]);

  useEffect(() => {
    if (!authorized || !online) return;
    if (publication) previewField.current?.focus();
    else if (restorePreviewFocus.current) {
      restorePreviewFocus.current = false;
      previewButton.current?.focus();
    }
  }, [publication, authorized, online]);

  const chars = useMemo(() => Array.from(text ?? ""), [text]);
  const ordered = useMemo(() => [...rows].sort((a, b) => a.start - b.start), [rows]);
  const accepted = ordered.filter((row) => row.status === "accepted");
  const pending = rows.filter((row) => row.status === "pending").length;
  const busy = task !== null;

  async function detect() {
    if (!authorized || !online || engine.phase !== "ready" || !detectReady) return;
    const playCompletion = prepareCompletionClick();
    cancelled.current = false;
    setTask("detect"); setError(""); setNotice("");
    engineStatus.invalidate("detection");
    try {
      const response = await invoke<ReviewReply>("office_detect", { source, entities, language });
      if (cancelled.current) {
        setNotice("Detection cancelled. Previous review kept.");
        return;
      }
      setExcluded((response.suppressed ?? []).map(({ start, end }) => ({ start, end })));
      playCompletion();
      setRows((old) => [
        ...old,
        ...response.detections.filter((item) => !old.some((row) => item.start === row.start &&
          item.end === row.end && item.entity_type === row.entity_type))
          .map((item): ReviewRow => ({ ...item, id: crypto.randomUUID(), status: "pending" })),
      ]);
      setPage(0);
      setNotice(response.detections.length ? "Review the suggested occurrences before publishing." : "No suggestions. You can mark text manually.");
    } catch (failure) {
      if (cancelled.current && String(failure).includes("cancelled")) setNotice("Detection cancelled. Previous review kept.");
      else setError(String(failure));
    } finally {
      setTask(null);
      void engineStatus.refresh();
    }
  }

  function markSelection() {
    const input = editor.current;
    const selection = input && manualScalarSelection(input.value, input.selectionStart, input.selectionEnd);
    setError(""); setNotice("");
    if (!selection || !selection.text.trim() || selection.end - selection.start > 500) {
      setError("Select 1 to 500 complete characters in the original text first.");
      return;
    }
    const row: ReviewRow = { ...selection, entity_type: manualCategory,
      id: crypto.randomUUID(), confidence: null, status: "pending" };
    const position = ordered.filter((item) => item.start <= row.start).length;
    setRows([...rows, row]);
    setPage(Math.floor(position / pageSize));
  }

  function decide(row: ReviewRow, status: "accepted" | "rejected", findRepeats = false) {
    const decision = applyReviewDecision(text ?? "", rows, [row.id], status, findRepeats, excluded);
    setRows(decision.items);
    setError(decision.skipped ? "Ignore the overlapping suggestion before approving this occurrence." : "");
    setNotice(decision.added ? t("{0} additional occurrence(s) added for review.", decision.added) + (decision.truncated ? " " + t("More matches are available. Run Find repeats again to continue.") : "") : "");
  }

  function choose(row: ReviewRow, identity: Choice | undefined) {
    setRows((old) => old.map((item) => item.id === row.id ? { ...item, identity } : item));
  }

  async function findMatches(row: ReviewRow) {
    setTask("lookup"); setError("");
    try {
      const result = await invoke<{ tokens: string[]; more: boolean }>("office_workspace", { action: {
        action: "request", operation: { action: "identity_candidates", source, span: span(row) },
      } });
      setSuggestions((old) => ({ ...old, [row.id]: result }));
    } catch (failure) {
      setError(String(failure));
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

  async function publish(confirm = false) {
    if (!online || busy || (!authorized && !(confirm && retryPublication))) return;
    if (confirm && !publication) return;
    setError(""); setNotice("");
    try {
      setTask("publish");
      if (!confirm) {
        if (pending) throw new Error("Approve or ignore every suggestion before publishing.");
        const selected = prepareProcessing(text ?? "", ordered, false);
        if (selected.length > 1000) throw new Error("Approve at most 1,000 replacements per review.");
        if (mode === "pseudonymize") {
          const approved = new Map(selected.map((row) => [row.start, row]));
          for (const row of selected) {
            const identity = row.identity;
            if (!identity || (identity.choice === "existing" && !identity.token.trim())) {
              throw new Error("Confirm a new or existing identity for every approved occurrence.");
            }
            if (identity.choice === "earlier" && (identity.start >= row.start ||
                approved.get(identity.start)?.entity_type !== row.entity_type)) {
              throw new Error("Choose an earlier approved occurrence of the same category.");
            }
          }
        }
        const review = { mode, replacements: selected.map((row) => ({
          ...span(row),
          identity: mode === "pseudonymize" ? row.identity : null,
        })) };
        const request = { source, request_id: crypto.randomUUID(), review };
        setPublication(null);
        setRetryPublication(false);
        const result = await invoke<PublicationPreview | PublicationFailure>("office_workspace", {
          action: { action: "publish_review", ...request, preview: true },
        });
        if (result.result === "publication_failed") { setError(result.message); return; }
        setPublication({ ...result, request });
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
          setRows([]);
          setText(null);
        }
        return;
      }
      setRetryPublication(false);
      playCompletion();
      onPublished();
    } catch (failure) {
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

  return <section className="view-details office-review" aria-label={t("Office document review")} aria-busy={busy}>
    <div className="office-heading"><div><h2>{t("Review document")}</h2><p dir="auto">{name} {t("· Revision")} {source.revision}</p></div>
      <button type="button" className="secondary-button" disabled={busy || retryPublication} onClick={() => { discardPreview(); onClose(); }}>{t("Back to history")}</button>
    </div>
    {error && <p className="error" role="alert">{t(error)}</p>}
    {notice && <p role="status">{t(notice)}</p>}
    {text === null && !error && <p role="status">{t("Opening the original text…")}</p>}
    {publication && authorized && <section aria-label={t("Office publication preview")}>
      <h3>{t("Office publication preview")}</h3>
      <textarea ref={previewField} readOnly rows={10} dir="auto" aria-label={t("Processed text")} value={publication.text} />
      <p>{t("This preview is the text the Office will share. Images and other source content are outside the text review.")}</p>
      {(publication.verification.exact > 0 || publication.verification.token_matches > 0 || publication.verification.variant_advisory || publication.verification.limited) &&
        <p role="alert">{t("Known-value findings remain or the check was limited. Continue only after reviewing the copy.")} {t("{0} known matches in unchanged text.", publication.verification.exact)}</p>}
      <p>{t("The host keeps this preview for five minutes.")}</p>
      <button type="button" disabled={busy || retryPublication} onClick={() => { restorePreviewFocus.current = true; discardPreview(); }}>{t("Return to review")}</button>
      <button type="button" className="primary" disabled={busy} onClick={() => void publish(true)}>{t(retryPublication ? "Check or retry publication" : "Confirm and publish this copy")}</button>
    </section>}
    {publication && !authorized && retryPublication && <button type="button" disabled={busy || !online}
      onClick={() => void publish(true)}>{t("Check or retry publication")}</button>}
    {text !== null && authorized && <fieldset className="office-review-fields" disabled={busy || !!publication} hidden={!!publication}>
      <div className="office-controls">
        <label>{t("Output")}<select value={mode} onChange={(event) => setMode(event.currentTarget.value as Mode)}>
          <option value="pseudonymize">{t("Pseudonymize")}</option><option value="anonymize">{t("Anonymize")}</option>
        </select></label>
        <label>{t("Document language")}<select value={language} onChange={(event) => setLanguage(event.currentTarget.value)}>
          <option value="en">{t("English")}</option><option value="fr">Français</option><option value="es">{t("Español")}</option><option value="ar">{t("العربية")}</option>
        </select></label>
        <button type="button" className="primary detect-button" disabled={!text.trim() || !entities.length || engine.phase !== "ready" || !detectReady} onClick={() => void detect()}><Icon name="scope" />{t("Detect")}</button>
      </div>
      {task !== "detect" && <EverydayDetectionSetup />}
      {!entities.length && <p>{t("Select built-in categories in Settings or mark text manually.")}</p>}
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
      <label>{t("Original text")}<textarea ref={editor} rows={8} readOnly value={text} dir="auto" /></label>
      <div className="office-controls">
        <label>{t("Manual category")}<select value={manualCategory} onChange={(event) => setManualCategory(event.currentTarget.value)}>
          {privacyCategories.map(({ value, label }) => <option key={value} value={value}>{t(label)}</option>)}
        </select></label>
        <button type="button" className="secondary-button" disabled={!text.trim()} onClick={markSelection}>{t("Mark selected text")}</button>
      </div>
      <h3>{t("Occurrences")}</h3>
      <p className="helper-note">{mode === "pseudonymize"
        ? t("Confirm links using the document context. The same spelling can refer to different people.")
        : t("Veil uses category placeholders and saves no restoration record for this output.")}</p>
      {rows.length === 0 ? <p>{t("Run detection or mark text to start review.")}</p> : <ul className="office-review-list">
        {ordered.slice(page * pageSize, (page + 1) * pageSize).map((row) => {
          const matches = suggestions[row.id];
          const earlier = accepted.filter((item) => item.start < row.start && item.entity_type === row.entity_type);
          return <li key={row.id}>
            <p><strong>{t(categoryLabels.get(row.entity_type) ?? row.entity_type)}</strong> · {row.status === "rejected" ? t("Ignored") : t(row.status)}</p>
            <p className="office-occurrence" dir="auto">{chars.slice(Math.max(0, row.start - 30), row.start).join("")}<mark>{row.text}</mark>{chars.slice(row.end, row.end + 30).join("")}</p>
            <div className="office-controls">
              {row.status !== "accepted" && <button type="button" className="secondary-button" onClick={() => decide(row, "accepted")}>{t("Approve")}</button>}
              {row.status !== "rejected" && <button type="button" className="secondary-button" onClick={() => decide(row, "rejected")}>{t("Ignore")}</button>}
              {row.status !== "rejected" && <button type="button" className="secondary-button" onClick={() => decide(row, "accepted", true)}>{t("Approve and find repeats")}</button>}
            </div>
            {row.status === "accepted" && mode === "pseudonymize" && <div className="office-review-identity">
              <label>{t("Identity")}<select value={row.identity?.choice ?? ""} onChange={(event) => {
                const choice = event.currentTarget.value;
                if (choice === "existing") choose(row, { choice, token: "" });
                else if (choice === "earlier") choose(row, { choice, start: -1 });
                else choose(row, choice === "new" ? { choice } : undefined);
              }}>
                <option value="">{t("Choose an identity")}</option><option value="new">{t("Create new identity")}</option>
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
            </div>}
          </li>;
        })}
      </ul>}
      {rows.length > pageSize && <div className="office-controls">
        <button type="button" className="secondary-button" disabled={!page} onClick={() => setPage(page - 1)}>{t("Previous occurrences")}</button>
        <span>{t("Page")} {page + 1} {t("of")} {Math.ceil(rows.length / pageSize)}</span>
        <button type="button" className="secondary-button" disabled={(page + 1) * pageSize >= rows.length} onClick={() => setPage(page + 1)}>{t("More occurrences")}</button>
      </div>}
      <p>{t("Review the full text before sharing. Identifying information may remain.")}</p>
      <button ref={previewButton} type="button" className="primary" disabled={!accepted.length || pending > 0} onClick={() => void publish()}>{t("Preview publication")}</button>
      {rows.length > 0 && <p>{accepted.length} {t("approved ·")} {pending} {t("pending")}</p>}
    </fieldset>}
    {task === "detect" && <button type="button" className="secondary-button" onClick={() => {
      cancelled.current = true;
      setNotice("Cancelling detection…");
      void invoke("cancel_detection").catch((failure) => setError(String(failure)));
    }}>{t("Cancel detection")}</button>}
    {task === "detect" ? <DetectionStatus profile={detection?.developer ? engine.snapshot?.profiles.find(
      profile => profile.id === engine.snapshot?.active_profile)?.name ?? "" : undefined} /> :
      busy && <p role="status">{task === "publish" ? t("Publishing to the Office…") : t("Checking project matches…")}</p>}
  </section>;
}
