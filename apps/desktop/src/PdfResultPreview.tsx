import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { t } from "./i18n";
import { invoke } from "@tauri-apps/api/core";
import "./PdfResultPreview.css";

type PdfPage = { image_pages?: number[]; spacing_only?: boolean; png: string; pages: number; unreviewed_pages: number[]; changed_pages: number[]; displaced_pages: number[]; exact_text_match?: boolean };

const zoomLevels = [50, 75, 100, 125, 150, 200, 250, 300] as const;
const fitWidth = 2;

export function PdfResultPreview({ sourceId, recordId }: { sourceId: string | null; recordId: string }) {
  const [fresh, setFresh] = useState(false);
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [pageInput, setPageInput] = useState("1");
  const [total, setTotal] = useState<number>();
  const [result, setResult] = useState<{ page: number; image?: PdfPage; error?: string }>();
  const [view, setView] = useState<number | "fit-page">("fit-page");
  const [dragging, setDragging] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const zoomAnchor = useRef<{ x: number; y: number } | null>(null);
  const drag = useRef<{ id: number; x: number; y: number; left: number; top: number } | null>(null);
  const zoomIndex = view === "fit-page" ? fitWidth : view;

  useEffect(() => {
    if (!open) return;
    let active = true;
    invoke<PdfPage>("preview_processed_pdf_page", { sourceId: fresh ? null : sourceId, recordId, page }).then(image => {
      if (!active) return;
      setTotal(image.pages);
      setResult({ page, image });
    }, (error: unknown) => {
      if (active) setResult({ page, error: String(error) });
    });
    return () => { active = false; };
  }, [open, page, recordId, sourceId, fresh]);

  useLayoutEffect(() => {
    const element = viewport.current;
    const anchor = zoomAnchor.current;
    zoomAnchor.current = null;
    if (element && anchor) {
      element.scrollTo(
        anchor.x * element.scrollWidth - element.clientWidth / 2,
        anchor.y * element.scrollHeight - element.clientHeight / 2,
      );
    }
  }, [view]);

  const current = result?.page === page ? result : undefined;
  const busy = open && !current;
  const canNavigate = total !== undefined;
  const changedPages = current?.image?.changed_pages ?? [];
  const nextChangedPage = changedPages.find(number => number > page) ?? changedPages[0];

  function goTo(next: number) {
    if (!Number.isInteger(next) || next < 1 || (total !== undefined && next > total) || next === page) return;
    drag.current = null;
    setDragging(false);
    viewport.current?.scrollTo(0, 0);
    setResult(undefined);
    setPage(next);
    setPageInput(String(next));
  }

  function changeView(next: typeof view) {
    const element = viewport.current;
    if (next === view || !element) return;
    zoomAnchor.current = {
      x: (element.scrollLeft + element.clientWidth / 2) / element.scrollWidth,
      y: (element.scrollTop + element.clientHeight / 2) / element.scrollHeight,
    };
    setView(next);
  }

  function startDrag(event: PointerEvent<HTMLDivElement>) {
    const element = event.currentTarget;
    if (event.pointerType !== "mouse" || event.button !== 0 ||
        (element.scrollWidth <= element.clientWidth && element.scrollHeight <= element.clientHeight)) return;
    element.setPointerCapture(event.pointerId);
    drag.current = {
      id: event.pointerId, x: event.clientX, y: event.clientY,
      left: element.scrollLeft, top: element.scrollTop,
    };
    setDragging(true);
  }

  function moveDrag(event: PointerEvent<HTMLDivElement>) {
    const start = drag.current;
    if (!start || start.id !== event.pointerId) return;
    event.currentTarget.scrollTo(start.left + start.x - event.clientX, start.top + start.y - event.clientY);
  }

  function stopDrag() {
    drag.current = null;
    setDragging(false);
  }

  function handleKeys(event: KeyboardEvent<HTMLDivElement>) {
    const offsets: Record<string, [number, number]> = {
      ArrowLeft: [-64, 0], ArrowRight: [64, 0], ArrowUp: [0, -64], ArrowDown: [0, 64],
    };
    if (event.key === "PageUp" || event.key === "PageDown") {
      event.preventDefault();
      goTo(page + (event.key === "PageUp" ? -1 : 1));
    } else if (offsets[event.key]) {
      event.preventDefault();
      event.currentTarget.scrollBy(...offsets[event.key]);
    }
  }

  return <section className="pdf-result-preview" aria-label={t("PDF layout preview")}>
    <button type="button" className="secondary-button" aria-expanded={open} onClick={() => {
      if (open) {
        setResult(undefined);
        stopDrag();
      }
      setOpen(!open);
    }}>{t(open ? "Close PDF preview" : sourceId && !fresh ? "Preview PDF layout" : "Preview PDF from reviewed text")}</button>
    {open && <div aria-busy={busy}>
      <div className="pdf-preview-toolbar">
        <form className="pdf-preview-controls" onSubmit={event => {
          event.preventDefault();
          goTo(Number(pageInput));
        }}>
          <button type="button" className="secondary-button" aria-label={t("Previous page")} title={t("Previous page")}
            disabled={!canNavigate || page <= 1} onClick={() => goTo(page - 1)}>←</button>
          <label>{t("Page")} <input type="number" min={1} max={total} value={pageInput} required
            disabled={!canNavigate} onChange={event => setPageInput(event.target.value)} /></label>
          {total !== undefined && <span>{t("of {0}", total)}</span>}
          <button type="submit" className="secondary-button" disabled={!canNavigate}>{t("Go")}</button>
          <button type="button" className="secondary-button" aria-label={t("Next page")} title={t("Next page")}
            disabled={total === undefined || page >= total} onClick={() => goTo(page + 1)}>→</button>
        </form>
        <div className="pdf-preview-controls" role="group" aria-label={t("Zoom")}>
          <button type="button" className="secondary-button" aria-label={t("Zoom out")} title={t("Zoom out")}
            disabled={!current?.image || zoomIndex === 0} onClick={() => changeView(zoomIndex - 1)}>−</button>
          <button type="button" className="secondary-button" aria-label={t("Zoom in")} title={t("Zoom in")}
            disabled={!current?.image || zoomIndex === zoomLevels.length - 1}
            onClick={() => changeView(zoomIndex + 1)}>+</button>
          <button type="button" className="secondary-button" aria-pressed={view === "fit-page"}
            disabled={!current?.image} onClick={() => changeView("fit-page")}>{t("Fit page")}</button>
          <button type="button" className="secondary-button" aria-pressed={view === fitWidth}
            disabled={!current?.image} onClick={() => changeView(fitWidth)}>{t("Fit width")}</button>
          {view !== "fit-page" && <output aria-label={t("Zoom relative to fit width")}>{zoomLevels[view]}%</output>}
        </div>
      </div>
      {busy && <p role="status">{t("Rendering page {0}…", page)}</p>}
      {current?.error && <p role="alert">{t(current.error)}</p>}
      {sourceId && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => {
          stopDrag(); setFresh(!fresh); setPage(1); setPageInput("1"); setTotal(undefined); setResult(undefined);
        }}>{t(fresh ? "Preview PDF layout" : "Preview PDF from reviewed text")}</button>}
      {(fresh || !sourceId) && <p>{t("PDF from reviewed text (.pdf)")}</p>}
      {nextChangedPage !== undefined && nextChangedPage !== page &&
        <button type="button" className="secondary-button" onClick={() => goTo(nextChangedPage)}>{t("Next changed page")}</button>}
      {current?.image?.image_pages?.includes(page) && !current.image.unreviewed_pages.includes(page) &&
        <p role="alert">{t("Images on this page may still show sensitive information. Export from reviewed text to omit images.")}</p>}
      {current?.image?.spacing_only ? <p>{t("Spacing or line breaks differ. Use Vault history for exact restoration.")}</p>
        : current?.image?.exact_text_match === false &&
        <p>{t("Text extracted from this PDF differs from the reviewed text. Use Vault history for exact restoration.")}</p>}
      {!!current?.image?.displaced_pages?.length &&
        <p>{t("Some replacements are in a separate margin on pages {0}. Choose a fresh PDF to keep them in context.", current.image.displaced_pages.join(", "))}</p>}
      {current?.image?.unreviewed_pages.includes(page) &&
        <p>{t("This page has no selectable text. Check the image for sensitive information.")}</p>}
      {(canNavigate || current?.image) &&
        <div ref={viewport} className={`pdf-viewer-viewport${dragging ? " is-dragging" : ""}`}
          role="region" aria-label={t("PDF page. Arrow keys pan. Page Up and Page Down change pages.")}
          tabIndex={0} onKeyDown={handleKeys} onPointerDown={startDrag} onPointerMove={moveDrag}
          onPointerUp={stopDrag} onPointerCancel={stopDrag} onLostPointerCapture={stopDrag}>
          {current?.image && <div className="pdf-viewer-stage">
            <img className={`pdf-viewer-page${view === "fit-page" ? " is-fit-page" : ""}`} draggable={false}
              style={{ width: `calc((100cqw - 32px) * ${zoomLevels[zoomIndex] / 100})` }}
              src={`data:image/png;base64,${current.image.png}`} alt={t("Page {0} of the processed PDF", page)} />
          </div>}
        </div>
      }
    </div>}
  </section>;
}
