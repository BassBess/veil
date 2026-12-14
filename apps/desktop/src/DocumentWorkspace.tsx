import { Fragment, useEffect, useEffectEvent, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type Ref } from "react";
import { documentProjection, type DocumentOccurrence, type Replacement, type TextSelection } from "./documentProjection";
import { manualScalarSelection } from "./reviewActions";
import type { SourceEdit } from "./rebaseDetections";
import { Icon } from "./Icon";
import "./DocumentWorkspace.css";

type Pane = "original" | "result";
type View = Pane | "both";
type Category = { value: string; label: string };
type Reveal = { id?: string; pane: Pane; focus?: boolean; select?: boolean };
export type DocumentWorkspaceHandle = {
  reveal: (id?: string, select?: boolean) => void;
  resetContext: () => void;
  showResult: () => void;
};


export function DocumentWorkspace({ pseudonymizing, ref, text, items, output, stale, busy, correcting, pending,
  categories, selection, selectionError, onSelection, onText, onDecision, onCategory, onSavePseudonym,
  onAdd, onHideSource, toolbar, actionStatus, sourceStatus, resultOnlyStatus, resultStatus, occurrenceActions, correction }: {
  pseudonymizing: boolean;
  ref: Ref<DocumentWorkspaceHandle>;
  text: string;
  items: DocumentOccurrence[];
  output?: { text: string; replacements: Replacement[] };
  stale: boolean;
  busy: boolean;
  correcting: boolean;
  pending: number;
  categories: Category[];
  selection: TextSelection | null;
  selectionError: string;
  onSelection: (selection: TextSelection | null, error?: string) => void;
  onText: (text: string, edit?: SourceEdit) => void;
  onDecision: (id: string, status: DocumentOccurrence["status"]) => void;
  onCategory: (id: string, category: string) => void;
  onSavePseudonym: (ids: string[], value: string) => Promise<string | undefined>;
  onAdd: (selection: TextSelection, category: string, value: string, conflicts: string[]) => void;
  onHideSource: () => void;
  toolbar: ReactNode;
  actionStatus: ReactNode;
  sourceStatus: ReactNode;
  resultOnlyStatus: ReactNode;
  resultStatus: ReactNode;
  occurrenceActions: (id: string) => ReactNode;
  correction: ReactNode;
}) {
  const [view, setView] = useState<View>("original");
  const [expanded, setExpanded] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const [reviewLimit, setReviewLimit] = useState(50);
  const [opened, setOpened] = useState<{ id: string; pane: Pane } | null>(null);
  const [adding, setAdding] = useState<TextSelection | null>(null);
  const [reveal, setReveal] = useState<Reveal | null>(null);
  const root = useRef<HTMLElement>(null);
  const source = useRef<HTMLTextAreaElement>(null);
  const resultPane = useRef<HTMLDivElement>(null);
  const linkedScroll = useRef<{ element: HTMLElement; top: number } | null>(null);
  const mirror = useRef<HTMLDivElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const reviewToggle = useRef<HTMLButtonElement>(null);
  const reviewClose = useRef<HTMLButtonElement>(null);
  const reviewBody = useRef<HTMLDivElement>(null);
  const focusReview = useRef(false);
  const inputEdit = useRef<SourceEdit | undefined>(undefined);
  const pointerStart = useRef<{ x: number; y: number } | null>(null);
  const composing = useRef(false);

  const projection = useMemo(() => documentProjection(text, items, output), [text, items, output]);
  const byId = useMemo(() => new Map(items.map(item => [item.id, item])), [items]);
  const categoryLabel = useMemo(() => new Map(categories.map(category => [category.value, category.label])), [categories]);
  const effectiveView = output ? expanded ? view : "both" : "original";
  const resultName = pseudonymizing ? "Pseudonymized" : "Anonymized";
  const resultOnly = effectiveView === "result";
  const reviewEntries = useMemo(() => resultOnly
    ? [...projection.groups].flatMap(([token, ids]) => {
      const item = byId.get(ids[0]);
      return item ? [{ item, text: token, replacement: undefined }] : [];
    })
    : items.map(item => ({ item, text: item.text, replacement: projection.assigned.get(item.id) })),
  [resultOnly, projection, byId, items]);
  const active = opened ? byId.get(opened.id) : undefined;
  const assigned = active ? projection.assigned.get(active.id) : undefined;
  const visibleActive = active && (!resultOnly || (opened?.pane === "result" && assigned !== undefined)) ? active : undefined;
  const groupIds = (assigned && projection.groups.get(assigned)) || (active ? [active.id] : []);
  const addingSelection = !resultOnly && adding && selection?.start === adding.start
    && selection?.end === adding.end && selection?.text === adding.text ? adding : null;
  const conflicts = addingSelection ? items.filter(item => item.status !== "rejected" && !item.needsCorrection
    && item.start < addingSelection.end && addingSelection.start < item.end) : [];

  function highlight(id: string, pane: Pane) {
    return root.current?.querySelector<HTMLElement>(`[data-pane="${pane}"] [data-occurrence="${CSS.escape(id)}"]`);
  }

  function syncHighlightScroll() {
    if (source.current && mirror.current) {
      mirror.current.scrollTop = source.current.scrollTop;
      mirror.current.scrollLeft = source.current.scrollLeft;
    }
  }

  function syncComparison(from: HTMLElement, to: HTMLElement | null) {
    if (linkedScroll.current?.element === from) {
      const expected = linkedScroll.current.top;
      linkedScroll.current = null;
      if (Math.abs(from.scrollTop - expected) < 1) return;
    }
    if (effectiveView !== "both" || !to) return;
    const range = from.scrollHeight - from.clientHeight;
    if (!range) return;
    const top = from.scrollTop / range * (to.scrollHeight - to.clientHeight);
    if (Math.abs(to.scrollTop - top) < 1) return;
    to.scrollTop = top;
    linkedScroll.current = { element: to, top: to.scrollTop };
  }

  function dismissOccurrence() {
    if (opened?.pane === "original" && !resultOnly) source.current?.focus({ preventScroll: true });
    else if (opened) highlight(opened.id, "result")?.focus({ preventScroll: true });
    if (addingSelection) source.current?.focus({ preventScroll: true });
    setOpened(null);
    setAdding(null);
  }

  function resetContext() {
    setOpened(null);
    setAdding(null);
    setReveal(null);
  }

  function closeReview() {
    if (correcting) onHideSource();
    setReviewOpen(false);
    resetContext();
    requestAnimationFrame(() => (reviewToggle.current ?? source.current)?.focus({ preventScroll: true }));
  }

  function changeView(next: View) {
    if (next === "result") {
      resetContext();
      source.current?.setSelectionRange(0, 0);
      onHideSource();
    }
    setView(next);
    setReviewLimit(50);
  }

  useImperativeHandle(ref, () => ({
    reveal(id, select = false) {
      setView(current => current === "result" ? "original" : current);
      if (id) {
        setOpened({ id, pane: "original" });
        setReviewOpen(true);
      }
      setReveal({ id, pane: "original", focus: true, select });
    },
    resetContext,
    showResult() {
      changeView("both");
      setReviewOpen(false);
      resetContext();
    },
  }));

  useLayoutEffect(() => {
    if (reviewOpen && focusReview.current) {
      focusReview.current = false;
      reviewClose.current?.focus();
    }
  }, [reviewOpen]);

  useEffect(() => {
    const input = source.current;
    function beforeInput(event: InputEvent) {
      if (!input) return;
      inputEdit.current = { start: input.selectionStart, end: input.selectionEnd, type: event.inputType };
    }
    input?.addEventListener("beforeinput", beforeInput);
    return () => input?.removeEventListener("beforeinput", beforeInput);
  }, []);

  function scrollToOccurrence(id: string, pane: Pane) {
    const target = highlight(id, pane);
    const scroller = pane === "original" ? source.current : target?.closest<HTMLElement>(".document-reading");
    if (!target || !scroller?.clientHeight) return;
    const bounds = target.getClientRects()[0];
    if (!bounds) return;
    const viewport = scroller.getBoundingClientRect();
    const bottom = viewport.bottom;
    if (bounds.top < viewport.top + 5 || bounds.bottom > bottom - 5) {
      // Browsers can clamp the mirror and textarea to different offsets at the end.
      const measuredScroll = pane === "original" ? mirror.current?.scrollTop ?? scroller.scrollTop : scroller.scrollTop;
      scroller.scrollTo({
        top: measuredScroll + bounds.top - viewport.top - Math.max(12, (bottom - viewport.top) / 3),
        behavior: "instant",
      });
      if (pane === "original") syncHighlightScroll();
    }
  }

  const applyReveal = useEffectEvent((reveal: Reveal) => {
    syncHighlightScroll();
    if (reveal.id) {
      reviewBody.current?.scrollTo({ top: 0, behavior: "instant" });
      if (reveal.select && reveal.pane === "original") {
        const range = projection.original.find(part => part.id === reveal.id);
        if (range?.start !== undefined) source.current?.setSelectionRange(range.start, range.start + range.text.length);
      }
      scrollToOccurrence(reveal.id, reveal.pane);
      scrollToOccurrence(reveal.id, reveal.pane === "original" ? "result" : "original");
    }
    if (reveal.focus && reveal.pane === "original" && (!reveal.id || reveal.select)) {
      source.current?.focus({ preventScroll: true });
    } else if (reveal.focus) {
      close.current?.focus();
    }
  });

  useLayoutEffect(() => {
    if (reveal) applyReveal(reveal);
  }, [reveal]);

  useLayoutEffect(syncHighlightScroll, [effectiveView, text, reviewOpen]);

  function readSelection(input: HTMLTextAreaElement) {
    if (busy || composing.current) return null;
    const { selectionStart: start, selectionEnd: end } = input;
    if (!input.value.slice(start, end).trim()) {
      onSelection(null);
      return null;
    }
    const next = manualScalarSelection(input.value, start, end);
    onSelection(next, next ? undefined : "Select whole visible characters, including any combined marks.");
    return next;
  }

  function openOccurrence(id: string, pane: Pane, focus = true) {
    if (busy || correcting) return;
    setAdding(null);
    onSelection(null);
    setOpened({ id, pane });
    setReviewOpen(true);
    setReveal({ id, pane, focus });
  }

  function addProtection(selected: TextSelection) {
    setOpened(null);
    setAdding(selected);
    setReviewOpen(true);
  }

  useLayoutEffect(() => {
    if (addingSelection) {
      reviewBody.current?.scrollTo({ top: 0, behavior: "instant" });
      close.current?.focus();
    }
  }, [addingSelection]);

  return <section className="document-workspace" ref={root} aria-label="Document workspace" data-expanded={expanded} data-result-only={resultOnly}
    onKeyDown={event => {
      if (event.key !== "Escape" || event.nativeEvent.isComposing || composing.current) return;
      if (visibleActive || addingSelection) dismissOccurrence();
      else if (reviewOpen) closeReview();
      else if (expanded) { setExpanded(false); changeView("both"); }
      else return;
      event.stopPropagation();
    }}>
    <div className="document-chrome">
      <div className="document-action-bar" role="group" aria-label="Document actions">
        <h2>{output ? "Document comparison" : "Inspect document"}</h2>
        {toolbar}
        <button type="button" className="secondary-button comparison-expand"
          aria-label={expanded ? "Reduce document view" : "Expand document view"}
          title={expanded ? "Reduce document view" : "Expand document view"}
          aria-pressed={expanded} onClick={() => {
            setExpanded(!expanded);
            if (expanded) changeView("both");
          }}><Icon name="search" /></button>
      </div>
      {expanded && <div className="document-view-bar">
        <div className="document-view-controls" role="group" aria-label="Document view">
          <button type="button" aria-pressed={effectiveView === "original"} onClick={() => changeView("original")}>Original</button>
          {output && <>
            <button type="button" aria-pressed={effectiveView === "both"} onClick={() => changeView("both")}>Side by side</button>
            <button type="button" aria-pressed={resultOnly} onClick={() => changeView("result")}>{resultName}</button>
          </>}
        </div>

      </div>}
      {stale && <p className="document-stale" role="status">Process the current review again to refresh the result.</p>}
      {output && resultStatus}
      {actionStatus}
      {resultOnly ? resultOnlyStatus : sourceStatus}
    </div>
    <div className="document-stage">
      <div className="document-panes">
        <section className="document-pane" data-pane="original" aria-labelledby="original-title" hidden={resultOnly}>
          <header>
            <h2 id="original-title">Original</h2>
            {selection && <button type="button" className="secondary-button" disabled={busy || correcting}
              onClick={() => { if (selection) addProtection(selection); }}><Icon name="plus" />Add to protection</button>}
          </header>
          <p id="original-shortcuts" className="sr-only">Press Control or Command plus Enter on a highlight to review it, or with text selected to add it for protection.</p>
          {selectionError && <p className="document-selection-error" role="status">{selectionError}</p>}
          <div className="document-source">
            <div className="document-mirror document-text" ref={mirror} aria-hidden="true" dir="auto">
              {!resultOnly && projection.original.map((part, index) => {
                const item = part.id ? byId.get(part.id) : undefined;
                return item ? <span key={item.id} data-occurrence={item.id}
                  className={`document-highlight ${projection.assigned.has(item.id) ? "accepted" : item.status}`} data-current={visibleActive?.id === item.id}>{part.text}</span>
                  : <Fragment key={index}>{part.text}</Fragment>;
              })}
              {"\u200b"}
            </div>
            <textarea ref={source} className="document-text" aria-label="Original document"
              aria-describedby="original-shortcuts" aria-keyshortcuts="Control+Enter Meta+Enter"
              dir="auto" spellCheck={false} value={text} readOnly={busy} maxLength={500000}
              placeholder="Paste or type your document here…" onScroll={event => {
                syncHighlightScroll();
                syncComparison(event.currentTarget, resultPane.current);
              }}
              onCompositionStart={() => { composing.current = true; }}
              onCompositionEnd={() => { composing.current = false; }}
              onChange={event => {
                setAdding(null);
                onText(event.target.value, inputEdit.current);
                inputEdit.current = undefined;
              }}
              onSelect={event => { readSelection(event.currentTarget); }}
              onPointerDown={event => { pointerStart.current = { x: event.clientX, y: event.clientY }; }}
              onClick={event => {
                const start = pointerStart.current;
                pointerStart.current = null;
                if (busy || correcting || composing.current || event.detail !== 1 || !start
                    || Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4) return;
                const input = event.currentTarget;
                if (input.selectionStart !== input.selectionEnd) return;
                const caret = input.selectionStart;
                const candidate = projection.original.find(part => part.id && part.start !== undefined
                  && caret >= part.start && caret <= part.start + part.text.length
                  && Array.from(highlight(part.id, "original")?.getClientRects() ?? []).some(rect =>
                    event.clientX >= rect.left && event.clientX <= rect.right && event.clientY >= rect.top && event.clientY <= rect.bottom));
                if (candidate?.id) openOccurrence(candidate.id, "original", false);
              }}
              onKeyDown={event => {
                if (!(event.ctrlKey || event.metaKey) || event.key !== "Enter"
                    || busy || correcting || composing.current || event.nativeEvent.isComposing) return;
                event.preventDefault();
                const input = event.currentTarget;
                if (input.selectionEnd > input.selectionStart) {
                  const selected = readSelection(input);
                  if (selected) addProtection(selected);
                } else {
                  const caret = input.selectionStart;
                  const part = projection.original.find(part => part.id && part.start !== undefined
                    && caret >= part.start && caret < part.start + part.text.length);
                  if (part?.id) openOccurrence(part.id, "original");
                }
              }} />
          </div>
        </section>
        <section className="document-pane" data-pane="result" aria-labelledby="result-title" hidden={effectiveView === "original"}>
          <header><h2 id="result-title">{resultName}</h2></header>
          {output ? <div className="document-reading document-text" ref={resultPane} aria-label={resultName + " document"} tabIndex={0} dir="auto" onScroll={event => syncComparison(event.currentTarget, source.current)}>
            {projection.result.map((part, index) => part.id ? <span key={part.id} role="button" tabIndex={0}
              className="document-highlight accepted" data-occurrence={part.id} data-current={visibleActive?.id === part.id}
              aria-expanded={visibleActive?.id === part.id} aria-disabled={busy}
              onClick={() => { if (window.getSelection()?.isCollapsed && part.id) openOccurrence(part.id, "result"); }}
              onKeyDown={event => {
                if ((event.key === " " || event.key === "Enter") && part.id) {
                  event.preventDefault();
                  openOccurrence(part.id, "result");
                }
              }}>{part.text}</span> : <Fragment key={index}>{part.text}</Fragment>)}
          </div> : <div className="document-result-empty"><p>{stale
            ? "Pseudonymize the current review to refresh this preview."
            : "Pseudonymize reviewed information to preview the document."}</p></div>}
        </section>
      </div>
    </div>
    {!reviewOpen && (output || expanded) && <div className="document-review-actions">
        <button ref={reviewToggle} type="button" className="secondary-button document-review-toggle"
          aria-expanded={reviewOpen} aria-controls="document-review"
          onClick={() => {
            focusReview.current = true;
            setReviewOpen(true);
          }}>Review{pending ? ` (${pending} pending)` : ""}</button>
    </div>}
      {reviewOpen && <aside className="document-review" id="document-review" aria-labelledby="document-review-title">
        <header className="document-review-header">
          <h2 id="document-review-title">Review</h2>
          <button ref={reviewClose} type="button" className="secondary-button" onClick={closeReview}>Close review</button>
        </header>
        <div className="document-review-body" ref={reviewBody}>
          {!resultOnly && correcting && correction}
          {visibleActive && opened && (!correcting || resultOnly) && <OccurrenceEditor
            key={JSON.stringify([visibleActive.id, visibleActive.entity_type, assigned ?? visibleActive.pseudonym, resultOnly ? "" : visibleActive.text])}
            item={visibleActive} selectedText={opened.pane === "result" ? assigned ?? "" : visibleActive.text}
            pseudonymizing={pseudonymizing} assigned={assigned} groupIds={groupIds} categories={categories} busy={busy} resultOnly={resultOnly}
            extraActions={!resultOnly && occurrenceActions(visibleActive.id)} closeRef={close} onClose={dismissOccurrence}
            onDecision={onDecision} onCategory={onCategory} onSavePseudonym={onSavePseudonym} />}
          {addingSelection && <ProtectionEditor pseudonymizing={pseudonymizing} selection={addingSelection} conflicts={conflicts}
            categories={categories} busy={busy} closeRef={close} onClose={dismissOccurrence} onAdd={(...args) => {
              setAdding(null);
              onAdd(...args);
            }} />}
          {!visibleActive && !addingSelection && (reviewEntries.length ? <>
            <ul className="document-result-review">
              {reviewEntries.slice(0, reviewLimit).map(({ item, text, replacement }) => <li key={item.id}>
                <button type="button" className="document-review-entry" disabled={busy || correcting}
                  onClick={() => openOccurrence(item.id, resultOnly ? "result" : "original")}>
                  <span className="document-review-entry-text"><bdi>{text}</bdi>
                    {replacement && <span className="document-review-token"><bdi>{replacement}</bdi></span>}
                  </span>
                  <small>{categoryLabel.get(item.entity_type) ?? item.entity_type}
                    {!replacement && !resultOnly && (item.needsCorrection ? " ? Needs correction"
                      : item.status === "pending" ? " ? Pending" : item.status === "rejected" ? " ? Rejected" : "")}
                  </small>
                </button>
              </li>)}
            </ul>
            {reviewLimit < reviewEntries.length && <button type="button" className="secondary-button document-review-more"
              onClick={() => setReviewLimit(limit => limit + 50)}>Show more</button>}
          </> : <p className="document-review-empty">{resultOnly ? "No replacements to review." : "No detections to review."}</p>)}
        </div>
      </aside>}
  </section>;
}

function OccurrenceEditor({ pseudonymizing, item, selectedText, assigned, groupIds, categories, busy, resultOnly, extraActions, closeRef,
  onClose, onDecision, onCategory, onSavePseudonym }: {
  pseudonymizing: boolean;
  item: DocumentOccurrence;
  selectedText: string;
  assigned?: string;
  groupIds: string[];
  resultOnly: boolean;
  extraActions: ReactNode;
  categories: Category[];
  busy: boolean;
  closeRef: Ref<HTMLButtonElement>;
  onClose: () => void;
  onDecision: (id: string, status: DocumentOccurrence["status"]) => void;
  onCategory: (id: string, category: string) => void;
  onSavePseudonym: (ids: string[], value: string) => Promise<string | undefined>;
}) {
  const current = assigned ?? item.pseudonym ?? "";
  const [value, setValue] = useState(current);
  const [error, setError] = useState("");
  return <section className="document-context" aria-labelledby="occurrence-title">
    <header>
      <h3 id="occurrence-title">Review occurrence</h3>
      <button type="button" className="secondary-button" ref={closeRef} onClick={onClose}>Close</button>
    </header>
    <p><strong dir="auto">{selectedText}</strong> · {item.status}</p>
    {resultOnly ? <p>{categories.find(category => category.value === item.entity_type)?.label ?? item.entity_type}</p>
      : <><label>Category <select value={item.entity_type} disabled={busy} onChange={event => onCategory(item.id, event.target.value)}>
      {!categories.some(category => category.value === item.entity_type) && <option>{item.entity_type}</option>}
      {categories.map(category => <option key={category.value} value={category.value}>{category.label}</option>)}
    </select></label>
    <div className="document-context-actions">
      {item.status !== "accepted" && <button type="button" className="secondary-button" disabled={busy || item.needsCorrection}
        onClick={() => onDecision(item.id, "accepted")}>Accept</button>}
      {item.status !== "rejected" && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => onDecision(item.id, "rejected")}>Reject</button>}
      {item.status !== "pending" && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => onDecision(item.id, "pending")}>Reset review</button>}
    </div>{extraActions}</>}
    {pseudonymizing && item.status !== "rejected" && !item.needsCorrection && <form onSubmit={async event => {
      event.preventDefault();
      const message = await onSavePseudonym(groupIds, value.trim());
      if (message) setError(resultOnly ? "Could not save this pseudonym. Choose a different value or try again." : message);
      else onClose();
    }}>
      <label>Pseudonym<input value={value} disabled={busy} dir="auto" aria-describedby="pseudonym-scope"
        placeholder={assigned === undefined ? "Generate automatically" : undefined} onChange={event => {
          setValue(event.target.value);
          setError("");
        }} /></label>
      <p id="pseudonym-scope">{assigned === undefined
        ? "Applied during processing to this occurrence and any occurrences that share its Vault identity."
        : groupIds.length === 1 ? "Changes this occurrence in this document."
          : `Changes all ${groupIds.length} linked occurrences in this document.`}</p>
      <button type="submit" className="primary" disabled={busy || current === value.trim() || (assigned !== undefined && !value.trim())}>Save pseudonym</button>
      {error && <p className="error" role="alert">{error}</p>}
    </form>}
  </section>;
}

function ProtectionEditor({ pseudonymizing, selection, conflicts, categories, busy, closeRef, onClose, onAdd }: {
  pseudonymizing: boolean;
  selection: TextSelection;
  conflicts: DocumentOccurrence[];
  categories: Category[];
  busy: boolean;
  closeRef: Ref<HTMLButtonElement>;
  onClose: () => void;
  onAdd: (selection: TextSelection, category: string, value: string, conflicts: string[]) => void;
}) {
  const [category, setCategory] = useState("PERSON");
  const [custom, setCustom] = useState("");
  const [pseudonym, setPseudonym] = useState("");
  const [error, setError] = useState("");
  const [replace, setReplace] = useState(false);
  return <form className="document-context" aria-labelledby="protection-title" onSubmit={event => {
    event.preventDefault();
    if (category === "custom" && !/^CUSTOM_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$/.test(custom)) {
      setError("Enter a custom category code such as CUSTOM_TEAM_CODE.");
      return;
    }
    if (Array.from(pseudonym.trim()).length > 64) {
      setError("Enter a pseudonym of up to 64 characters.");
      return;
    }
    onAdd(selection, category === "custom" ? custom : category, pseudonym.trim(), replace ? conflicts.map(item => item.id) : []);
  }}>
    <header>
      <h3 id="protection-title">Add to protection</h3>
      <button type="button" className="secondary-button" ref={closeRef} onClick={onClose}>Close</button>
    </header>
    <p><strong dir="auto">{selection.text}</strong></p>
    <label>Category<select value={category} onChange={event => setCategory(event.target.value)}>
      {categories.map(entry => <option key={entry.value} value={entry.value}>{entry.label}</option>)}
      <option value="custom">Custom category code</option>
    </select></label>
    {category === "custom" && <label>Custom code<input maxLength={39} value={custom} onChange={event => setCustom(event.target.value)} /></label>}
    {pseudonymizing && <label>Pseudonym (optional)<input value={pseudonym} onChange={event => setPseudonym(event.target.value)} dir="auto"
      placeholder="Generate automatically" /></label>}
    {conflicts.length > 0 && <>
      <p role="status">This selection overlaps {conflicts.map(item => `“${item.text}”`).join(", ")}. Adjust the selection or replace the overlapping occurrences.</p>
      <label className="document-replace"><input type="checkbox" checked={replace} onChange={event => setReplace(event.target.checked)} /> Reject overlapping occurrences</label>
    </>}
    {error && <p className="error" role="alert">{error}</p>}
    <button type="submit" className="primary" disabled={busy || (conflicts.length > 0 && !replace)}>Add for review</button>
  </form>;
}
