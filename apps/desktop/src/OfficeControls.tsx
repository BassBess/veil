import { useEffect, useEffectEvent, useId, useRef, useState, type ReactNode } from "react";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { Icon } from "./Icon";
import { t } from "./i18n";

export function OfficeDialog({ title, busy, close, children }: {
  title: string; busy: boolean; close: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog.querySelector<HTMLInputElement>("input[type=text]")?.focus();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className="office-dialog" aria-labelledby={heading}
    onCancel={event => { event.preventDefault(); if (!busy) close(); }}>
    <div className="office-heading"><h2 id={heading}>{title}</h2>
      <button type="button" className="office-icon" disabled={busy} aria-label={t("Close")} onClick={close}><Icon name="close" /></button>
    </div>
    {children}
  </dialog>;
}

export function OfficeMenu({ label, children }: { label: string; children: ReactNode }) {
  const ref = useRef<HTMLDetailsElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const closeOutside = (event: Event) => {
      if (ref.current && !ref.current.contains(event.target as Node)) ref.current.open = false;
    };
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("focusin", closeOutside);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("focusin", closeOutside);
    };
  }, [open]);
  return <details className="office-menu" ref={ref} onToggle={event => setOpen(event.currentTarget.open)}
    onKeyDown={event => {
      if (event.key === "Escape" && ref.current) {
        ref.current.open = false;
        ref.current.querySelector("summary")?.focus();
      }
    }}>
    <summary className="office-icon" aria-label={label} title={label}><Icon name="more" /></summary>
    <div onClick={event => {
      const details = ref.current;
      if (details && (event.target as Element).closest("button")) details.open = false;
    }}>{children}</div>
  </details>;
}

export function OfficeUpload({ visible, busy, upload, error }: {
  visible: boolean; busy: boolean; upload: (path?: string) => void; error: (message: string) => void;
}) {
  const zone = useRef<HTMLButtonElement>(null);
  const [over, setOver] = useState(false);
  const handle = useEffectEvent((payload: { type: string; paths?: string[]; position?: { x: number; y: number } }) => {
    const rect = zone.current?.getBoundingClientRect();
    const point = payload.position;
    const scale = window.devicePixelRatio || 1;
    const inside = visible && !busy && rect && point && point.x / scale >= rect.left && point.x / scale < rect.right
      && point.y / scale >= rect.top && point.y / scale < rect.bottom;
    setOver(!!inside && (payload.type === "enter" || payload.type === "over"));
    if (inside && payload.type === "drop") {
      if (payload.paths?.length !== 1) error("Drop one document at a time.");
      else upload(payload.paths[0]);
    }
  });
  useEffect(() => {
    if (!visible) return;
    let closed = false;
    let stop: (() => void) | undefined;
    void Promise.resolve().then(() => getCurrentWebview().onDragDropEvent(event => {
      if (!closed) handle(event.payload);
    })).then(unlisten => { if (closed) unlisten(); else stop = unlisten; }).catch(() => {
      // The native picker is also available by clicking the drop area.
    });
    return () => { closed = true; stop?.(); };
  }, [visible]);
  return <button className={`office-upload${over ? " is-over" : ""}`} ref={zone}
    disabled={busy} type="button" onClick={() => upload()}>
    <Icon name="cloud" />
    <span><strong>{t(over ? "Drop your document here" : "Upload document")}</strong>
      <small>{t("Drop a file here or click to browse")}</small></span>
    <span className="office-formats">PDF · DOCX · TXT &nbsp; ≤ 8 MiB</span>
  </button>;
}
