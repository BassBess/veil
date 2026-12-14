import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { categoryLabels } from "./taxonomy";

type Occurrence = {
  ordinal: number;
  original: string;
  token: string;
  category: string;
  historical_mapping_id: string | null;
  group_ordinal: number | null;
  live_mapping: boolean;
  document_token?: boolean;
};
type Page = { availability: "unavailable" } | {
  availability: "complete";
  count: number;
  items: Occurrence[];
  previous: number | null;
  next: number | null;
};

export function HistoryRestoration({ id, projectId, mode, close }: {
  id: string;
  projectId: string;
  mode: "occurrences" | "original";
  close: () => void;
}) {
  const [start, setStart] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [selected, setSelected] = useState(new Set<number>());
  const [output, setOutput] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    const request = mode === "occurrences"
      ? invoke<Page>("list_vault_occurrences", { id, projectId, start })
      : invoke<string>("restore_vault_record", { id, projectId });
    void request.then(result => {
      if (!alive) return;
      if (typeof result === "string") setOutput(result);
      else setPage(result);
    }).catch(error => { if (alive) setError(String(error)); });
    return () => { alive = false; };
  }, [id, mode, projectId, start]);

  function navigate(offset: number) {
    setError("");
    setPage(null);
    setStart(offset);
  }

  function toggle(ordinal: number) {
    const next = new Set(selected);
    if (next.has(ordinal)) next.delete(ordinal);
    else next.add(ordinal);
    setSelected(next);
    setOutput(null);
  }

  async function preview() {
    setPreviewing(true);
    setError("");
    setOutput(null);
    try {
      setOutput(await invoke<string>("preview_vault_restoration", { id, projectId, occurrences: [...selected] }));
    } catch (error) {
      setError(String(error));
    } finally {
      setPreviewing(false);
    }
  }

  const outputLabel = mode === "original" ? "Restored original" : "Selective restoration preview";
  return <section className="processed-output" aria-label={outputLabel}>
    <button className="secondary-button" onClick={close}>Hide restoration</button>
    {error && <p role="alert">{error}</p>}
    {!error && !page && output === null && <p role="status">Loading saved history…</p>}
    {page?.availability === "unavailable" && <p>Occurrence details are unavailable for this document. Use Restore original to view its saved text.</p>}
    {page?.availability === "complete" && <>
      <h3>Saved occurrences</h3>
      <p>Showing {start + 1}–{start + page.items.length} of {page.count}. Select individual occurrences to restore in a preview.</p>
      <ul>
        {page.items.map(item => <li key={item.ordinal}><label>
          <input type="checkbox" checked={selected.has(item.ordinal)} disabled={previewing} onChange={() => toggle(item.ordinal)} />
          {" "}{item.ordinal + 1}. <bdi>{item.original}</bdi> → <bdi>{item.token}</bdi> · {categoryLabels.get(item.category) ?? item.category}
        </label>
        {" · "}{item.group_ordinal !== null ? `Linked group at occurrence ${item.group_ordinal + 1} · ` : ""}
        {item.live_mapping ? "Saved mapping" : item.document_token ? "Document pseudonym" : item.historical_mapping_id ? "Historical mapping deleted" : "Separate token"}
        </li>)}
      </ul>
      <button className="secondary-button" disabled={page.previous === null || previewing}
        onClick={() => { if (page.previous !== null) navigate(page.previous); }}>Previous occurrences</button>
      <button className="secondary-button" disabled={page.next === null || previewing}
        onClick={() => { if (page.next !== null) navigate(page.next); }}>Next occurrences</button>
      <button className="secondary-button" disabled={!selected.size || previewing} onClick={() => void preview()}>
        {previewing ? "Preparing preview…" : `Preview restoration (${selected.size})`}
      </button>
    </>}
    {output !== null && <>
      <h3>{outputLabel}</h3>
      <p>This text contains original identifying information.</p>
      <textarea readOnly dir="auto" aria-label={outputLabel + " text"} value={output} />
    </>}
  </section>;
}
