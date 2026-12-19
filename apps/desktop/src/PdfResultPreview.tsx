import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type PdfPage = { png: string; pages: number; unreviewed_pages: number[] };

export function PdfResultPreview({ sourceId, recordId }: { sourceId: string; recordId: string }) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [total, setTotal] = useState<number>();
  const [result, setResult] = useState<{ page: number; image?: PdfPage; error?: string }>();

  useEffect(() => {
    if (!open) return;
    let active = true;
    invoke<PdfPage>("preview_processed_pdf_page", { sourceId, recordId, page }).then(image => {
      if (!active) return;
      setTotal(image.pages);
      setResult({ page, image });
    }, (error: unknown) => {
      if (active) setResult({ page, error: String(error) });
    });
    return () => { active = false; };
  }, [open, page, recordId, sourceId]);

  const current = result?.page === page ? result : undefined;
  const busy = open && !current;
  function goTo(next: number) {
    if (!Number.isInteger(next) || next < 1 || (total !== undefined && next > total) || next === page) return;
    setResult(undefined);
    setPage(next);
    setPageInput(String(next));
  }

  return <section className="pdf-result-preview" aria-label="PDF layout preview">
    <button type="button" className="secondary-button" aria-expanded={open} onClick={() => {
      if (open) setResult(undefined);
      setOpen(!open);
    }}>{open ? "Close PDF preview" : "Preview PDF layout"}</button>
    {open && <div aria-busy={busy}>
      <form className="pdf-preview-controls" onSubmit={event => {
        event.preventDefault();
        goTo(Number(pageInput));
      }}>
        <button type="button" className="secondary-button" disabled={busy || page <= 1}
          onClick={() => goTo(page - 1)}>Previous page</button>
        <label>Page <input type="number" min={1} max={total} value={pageInput} required
          disabled={!total} onChange={event => setPageInput(event.target.value)} /></label>
        {total && <span>of {total}</span>}
        <button type="submit" className="secondary-button" disabled={busy || !total}>Go</button>
        <button type="button" className="secondary-button" disabled={busy || !total || page >= total}
          onClick={() => goTo(page + 1)}>Next page</button>
      </form>
      {busy && <p role="status">Rendering page {page}…</p>}
      {current?.error && <p role="alert">{current.error}</p>}
      {current?.image && <>
        {current.image.unreviewed_pages.includes(page) &&
          <p>This page has no selectable text. Check the image for sensitive information.</p>}
        <img src={`data:image/png;base64,${current.image.png}`} alt={`Page ${page} of the processed PDF`} />
      </>}
    </div>}
  </section>;
}
