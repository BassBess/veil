import { Fragment, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode, type Ref } from "react";
import { documentProjection, type DocumentOccurrence, type Replacement, type TextSelection } from "./documentProjection";
import { manualScalarSelection } from "./reviewActions";
import { Icon } from "./Icon";
import "./DocumentWorkspace.css";

type Pane = "original" | "result";
type View = Pane | "both";
type Category = { value: string; label: string };
export type DocumentWorkspaceHandle = {
  reveal: (id?: string) => void;
  showResult: () => void;
};

const narrowQuery = "(max-width: 760px)";
function watchWidth(notify: () => void) {
  const query = window.matchMedia(narrowQuery);
  query.addEventListener("change", notify);
  return () => query.removeEventListener("change", notify);
}
const isNarrow = () => window.matchMedia(narrowQuery).matches;

export function DocumentWorkspace({ ref, text, items, output, sourceInput, editingSource,
  canReview, busy, onEditSource, onDecision, onCategory, onSavePseudonym, categories,
  selection, selectionError, onSelection, onAdd, children }: {
  ref: Ref<DocumentWorkspaceHandle>;
  text: string;
  items: DocumentOccurrence[];
  output?: { text: string; replacements: Replacement[] };
  sourceInput: ReactNode;
  editingSource: boolean;
  canReview: boolean;
  busy: boolean;
  onEditSource: (edit: boolean) => void;
  onDecision: (id: string, status: DocumentOccurrence["status"]) => void;
  onCategory: (id: string, category: string) => void;
  onSavePseudonym: (ids: string[], value: string) => Promise<string | undefined>;
  categories: Category[];
  selection: TextSelection | null;
  selectionError: string;
  onSelection: (selection: TextSelection | null, error?: string) => void;
  onAdd: (selection: TextSelection, category: string, value: string, conflicts: string[]) => void;
  children?: ReactNode;
}) {
  const narrow = useSyncExternalStore(watchWidth, isNarrow);
  const [view, setView] = useState<View>("both");
  const [mobilePane, setMobilePane] = useState<Pane>("original");
  const [opened, setOpened] = useState<{ id: string; pane: Pane } | null>(null);
  const [adding, setAdding] = useState<TextSelection | null>(null);
  const [reveal, setReveal] = useState<{ id?: string } | null>(null);
  const root = useRef<HTMLElement>(null);
  const original = useRef<HTMLDivElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const addAction = useRef<HTMLButtonElement>(null);

  const projection = useMemo(() => documentProjection(text, items, output), [text, items, output]);
  const byId = useMemo(() => new Map(items.map(item => [item.id, item])), [items]);
  const active = opened ? byId.get(opened.id) : undefined;
  const assigned = active ? projection.assigned.get(active.id) : undefined;
  const group = ((assigned && projection.groups.get(assigned)) || (active ? [active.id] : []))
    .flatMap(id => {
      const item = byId.get(id);
      return item ? [item] : [];
    });
  const showOriginal = !canReview || (narrow ? mobilePane === "original" : view !== "result");
  const showResult = canReview && (narrow ? mobilePane === "result" : view !== "original");
  const addingSelection = selection === adding ? adding : null;
  const conflicts = addingSelection ? items.filter(item => item.status !== "rejected" && !item.needsCorrection
    && item.start < addingSelection.end && addingSelection.start < item.end) : [];

  function highlight(id: string, pane: Pane) {
    return root.current?.querySelector<HTMLElement>(`[data-pane="${pane}"] [data-occurrence="${CSS.escape(id)}"]`);
  }

  function dismiss() {
    if (opened) {
      const target = highlight(opened.id, opened.pane);
      if (target && !target.closest("[hidden]")) target.focus({ preventScroll: true });
      else root.current?.querySelector<HTMLElement>(".document-view-controls button[aria-pressed=true]")?.focus();
    }
    if (addingSelection) {
      (addAction.current ?? original.current ?? root.current?.querySelector<HTMLTextAreaElement>("textarea"))
        ?.focus({ preventScroll: true });
    }
    setOpened(null);
    setAdding(null);
  }

  useImperativeHandle(ref, () => ({
    reveal(id) {
      setView(current => current === "result" ? "original" : current);
      setMobilePane("original");
      setReveal({ id });
    },
    showResult() {
      if (view === "both") setMobilePane("result");
      root.current?.scrollIntoView({ block: "start" });
    },
  }), [view]);

  useLayoutEffect(() => {
    if (!reveal) return;
    const pane = original.current?.closest("section");
    const target = reveal.id ? highlight(reveal.id, "original")
      : pane?.querySelector<HTMLElement>(editingSource ? "textarea" : ".document-reading");
    target?.focus();
    (target ?? pane)?.scrollIntoView({ block: "nearest" });
  }, [reveal, editingSource]);

  useLayoutEffect(() => {
    if (opened || addingSelection) close.current?.focus({ preventScroll: true });
  }, [opened, addingSelection, assigned, active?.entity_type]);

  function readSelection() {
    const node = original.current;
    const selected = window.getSelection();
    if (!canReview || busy || !node || !selected?.rangeCount) return;
    const range = selected.getRangeAt(0);
    if (!node.contains(range.startContainer) || !node.contains(range.endContainer) || range.collapsed) {
      onSelection(null);
      return;
    }
    const prefix = range.cloneRange();
    prefix.selectNodeContents(node);
    prefix.setEnd(range.startContainer, range.startOffset);
    const start = prefix.toString().length;
    const end = start + range.toString().length;
    if (!text.slice(start, end).trim()) {
      onSelection(null);
      return;
    }
    const next = manualScalarSelection(text, start, end);
    setOpened(null);
    onSelection(next, next ? undefined : "Select whole visible characters, including any combined marks.");
  }

  function openOccurrence(id: string, pane: Pane) {
    if (busy) return;
    setAdding(null);
    onSelection(null);
    setOpened({ id, pane });
    const matched = highlight(id, pane === "original" ? "result" : "original");
    const scroller = matched?.closest<HTMLElement>(".document-reading");
    if (matched && scroller?.clientHeight) {
      const bounds = matched.getBoundingClientRect();
      const viewport = scroller.getBoundingClientRect();
      if (bounds.top < viewport.top || bounds.bottom > viewport.bottom) {
        scroller.scrollTop += bounds.top - viewport.top - scroller.clientHeight / 3;
      }
    }
  }

  function reading(pane: Pane, contents: typeof projection.original) {
    return contents.map((part, index) => {
      const item = part.id ? byId.get(part.id) : undefined;
      if (!item) return <Fragment key={index}>{part.text}</Fragment>;
      return <span key={item.id} role="button" tabIndex={0} data-occurrence={item.id}
        className={`document-highlight ${item.status}`}
        aria-label={`${part.text}, ${categories.find(category => category.value === item.entity_type)?.label ?? item.entity_type}, ${item.status}`}
        data-current={opened?.id === item.id}
        aria-expanded={opened?.id === item.id && opened.pane === pane} aria-disabled={busy}
        onClick={event => {
          const selected = window.getSelection();
          if (selected && !selected.isCollapsed
              && event.currentTarget.closest(".document-reading")?.contains(selected.anchorNode)) return;
          openOccurrence(item.id, pane);
        }}
        onKeyDown={event => {
          if (event.key === " " || event.key === "Enter") {
            event.preventDefault();
            openOccurrence(item.id, pane);
          }
        }}>{part.text}</span>;
    });
  }

  function changeView(next: View) {
    setView(next);
    if (next !== "both") setMobilePane(next);
  }

  return <section className="document-workspace" ref={root} aria-label="Document workspace"
    onKeyDown={event => {
      if (event.key === "Escape" && (opened || addingSelection)) {
        event.stopPropagation();
        dismiss();
      }
    }}>
    <div className="document-workspace-tools">
      {canReview && <div className="document-view-controls" role="group" aria-label="Document view">
        {!narrow && <button type="button" aria-pressed={view === "both"} onClick={() => changeView("both")}>Both</button>}
        <button type="button" aria-pressed={(narrow ? mobilePane : view) === "original"} onClick={() => changeView("original")}>Original only</button>
        <button type="button" aria-pressed={(narrow ? mobilePane : view) === "result"} onClick={() => changeView("result")}>Pseudonymized only</button>
      </div>}
      {canReview && showOriginal && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => onEditSource(!editingSource)}>{editingSource ? "Read original" : "Edit source"}</button>}
      {showOriginal && selection && !busy && !addingSelection &&
        <button type="button" className="secondary-button" ref={addAction} onClick={() => {
          setOpened(null);
          setAdding(selection);
        }}><Icon name="plus" />Add to protection</button>}
    </div>
    {showOriginal && selectionError && <p role="status">{selectionError}</p>}
    {active && opened && <OccurrenceEditor key={`${active.id}:${active.entity_type}:${assigned ?? active.pseudonym ?? ""}`}
      item={active} selectedText={opened.pane === "result" ? assigned ?? active.text : active.text}
      assigned={assigned} group={group} categories={categories} busy={busy}
      closeRef={close} onClose={dismiss} onDecision={onDecision} onCategory={onCategory}
      onSavePseudonym={onSavePseudonym} />}
    {addingSelection && <ProtectionEditor selection={addingSelection} conflicts={conflicts}
      categories={categories} busy={busy} closeRef={close} onClose={dismiss} onAdd={(...args) => {
        setAdding(null);
        onAdd(...args);
      }} />}
    <div className="document-panes">
      <section className="document-pane" data-pane="original" aria-label="Original" hidden={!showOriginal}>
        <h2>Original</h2>
        <div hidden={!editingSource}>{sourceInput}</div>
        {canReview && !editingSource && <div className="document-reading" tabIndex={0}
          ref={original} dir="auto" onPointerUp={readSelection} onKeyUp={readSelection}>{reading("original", projection.original)}</div>}
      </section>
      <section className="document-pane" data-pane="result" aria-label="Pseudonymized" hidden={!showResult}>
        <h2>Pseudonymized</h2>
        {output ? <div className="document-reading" tabIndex={0} dir="auto">{reading("result", projection.result)}</div>
          : <div className="document-result-empty"><p>Process reviewed information to see the pseudonymized document here.</p></div>}
      </section>
    </div>
    {children}
  </section>;
}

function OccurrenceEditor({ item, selectedText, assigned, group, categories, busy, closeRef,
  onClose, onDecision, onCategory, onSavePseudonym }: {
  item: DocumentOccurrence;
  selectedText: string;
  assigned?: string;
  group: DocumentOccurrence[];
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
    <label>Category <select value={item.entity_type} disabled={busy} onChange={event => onCategory(item.id, event.target.value)}>
      {!categories.some(category => category.value === item.entity_type) && <option>{item.entity_type}</option>}
      {categories.map(category => <option key={category.value} value={category.value}>{category.label}</option>)}
    </select></label>
    <div className="document-context-actions">
      {item.status !== "accepted" && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => onDecision(item.id, "accepted")}>Accept</button>}
      {item.status !== "rejected" && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => onDecision(item.id, "rejected")}>Reject</button>}
      {item.status !== "pending" && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => onDecision(item.id, "pending")}>Reset review</button>}
    </div>
    {item.status !== "rejected" && <form onSubmit={async event => {
      event.preventDefault();
      const message = await onSavePseudonym(group.map(occurrence => occurrence.id), value.trim());
      if (message) setError(message);
      else onClose();
    }}>
      <label>Pseudonym<input value={value} disabled={busy} dir="auto" aria-describedby="pseudonym-scope"
        placeholder={assigned === undefined ? "Generate automatically" : undefined} onChange={event => {
          setValue(event.target.value);
          setError("");
        }} /></label>
      <p id="pseudonym-scope">{assigned === undefined
        ? "Applied during processing to this occurrence and any occurrences that share its Vault identity."
        : group.length === 1 ? "Changes this occurrence in this document."
          : `Changes all ${group.length} linked occurrences in this document.`}</p>
      {assigned !== undefined && group.length > 1 && <details><summary>Linked occurrences</summary>
        <ul>{group.map(occurrence => <li key={occurrence.id}>
          <bdi>{occurrence.text}</bdi>{occurrence.id === item.id ? " (selected)" : ""}
        </li>)}</ul>
      </details>}
      <button type="submit" className="primary" disabled={busy || current === value.trim() || (assigned !== undefined && !value.trim())}>Save pseudonym</button>
      {error && <p className="error" role="alert">{error}</p>}
    </form>}
  </section>;
}

function ProtectionEditor({ selection, conflicts, categories, busy, closeRef, onClose, onAdd }: {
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
    <label>Pseudonym (optional)<input value={pseudonym} onChange={event => setPseudonym(event.target.value)} dir="auto"
      placeholder="Generate automatically" /></label>
    {conflicts.length > 0 && <>
      <p role="status">This selection overlaps {conflicts.map(item => `“${item.text}”`).join(", ")}. Adjust the selection or replace the overlapping occurrences.</p>
      <label className="document-replace"><input type="checkbox" checked={replace} onChange={event => setReplace(event.target.checked)} /> Reject overlapping occurrences</label>
    </>}
    {error && <p className="error" role="alert">{error}</p>}
    <button type="submit" className="primary" disabled={busy || (conflicts.length > 0 && !replace)}>Add for review</button>
  </form>;
}
