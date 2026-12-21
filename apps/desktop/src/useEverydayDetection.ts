import { createContext, useContext, useEffect, useEffectEvent, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { EngineStatus } from "./EnginePanel";
import type { StatusSnapshot } from "./engineStatus";
import { engineStatus } from "./useEngineStatus";
import { language, t } from "./i18n";

type Download = {
  id: string;
  source?: string | null;
  model_id?: string | null;
  status: "running" | "paused" | "pausing" | "interrupted" | "cancelling" | "cancelled" | "finished" | "failed";
  progress?: { received: number; total: number | null };
};

const preference = "veil.developerMode";

export function initialDeveloperMode() {
  try { return localStorage.getItem(preference) === "on"; }
  catch { return false; }
}

export function saveDeveloperMode(enabled: boolean) {
  try { localStorage.setItem(preference, enabled ? "on" : "off"); }
  catch { /* The current session can still use the preference. */ }
}

export function formatSize(bytes: number) {
  return new Intl.NumberFormat(language, {
    maximumFractionDigits: 1,
  }).format(bytes / 1_000_000) + " MB";
}

export function useEverydayDetection(status: StatusSnapshot<EngineStatus>, developer: boolean) {
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [canCancel, setCanCancel] = useState(false);
  const [notice, setNotice] = useState("");
  const jobId = useRef<string | null>(null);
  const cancelled = useRef(false);
  const running = useRef(false);
  const autoAttempt = useRef("");
  const snapshot = status.snapshot;
  const recipe = snapshot?.recommended_profile;
  const required = recipe?.models ?? [];
  const ready = status.phase === "ready" && !!recipe?.saved_id && recipe.saved_id === snapshot?.active_profile
    && required.length > 0 && required.every(entry => snapshot.models.some(model =>
      model.id === entry.installed_id && model.loaded && model.execution_status === "compatible"));
  const missing = required.filter(entry => !entry.installed_id || snapshot?.models.some(model =>
    model.id === entry.installed_id && (model.execution_status === "missing_artifacts" || model.execution_status === "corrupt")));
  const size = missing.reduce((sum, entry) => sum + entry.size, 0);
  const request = recipe && status.phase === "ready" && !busy
    ? JSON.stringify([recipe.saved_id, snapshot?.active_profile, required.map(entry => entry.installed_id)])
    : "";

  async function perform(download: boolean) {
    if (running.current || !required.length || status.phase !== "ready") return;
    if (download && size && !window.confirm(t("Set up detection? Veil will download {0} to this device.", formatSize(size)))) return;
    running.current = true;
    cancelled.current = false;
    setBusy(true);
    setNotice("");
    setProgress(null);
    setCanCancel(download && missing.length > 0);
    engineStatus.invalidate("model_operation");
    try {
      let completed = 0;
      for (const entry of download ? missing : []) {
        if (cancelled.current) break;
        const ticket = await invoke<Download | null>("model_download_status");
        if (cancelled.current) break;
        const saved = ticket && ["paused", "interrupted"].includes(ticket.status);
        if (saved && !(entry.installed_id ? ticket.model_id === entry.installed_id : ticket.source === entry.source)) {
          setNotice("Finish or cancel the previous model download in Developer mode, then try again.");
          return;
        }
        let job = saved ? await invoke<Download>("resume_model_download", { id: ticket.id })
          : await invoke<Download>("start_model_download", entry.installed_id
            ? { modelId: entry.installed_id, authorized: true } : { source: entry.source, authorized: true });
        const id = job.id;
        jobId.current = id;
        if (cancelled.current) await invoke("cancel_model_download", { id });
        while (["running", "pausing", "cancelling"].includes(job.status)) {
          setProgress(Math.min(99, Math.floor((completed + (job.progress?.received ?? 0)) / size * 100)));
          await new Promise(resolve => window.setTimeout(resolve, 350));
          const next = await invoke<Download | null>("model_download_status");
          if (!next || next.id !== id) throw new Error("The download ended unexpectedly. Try setting up detection again.");
          job = next;
        }
        jobId.current = null;
        if (job.status === "cancelled") cancelled.current = true;
        if (cancelled.current) break;
        if (job.status === "interrupted" || job.status === "paused") {
          setNotice("The download paused. Check your connection and select Set up detection to continue.");
          return;
        }
        if (job.status !== "finished") throw new Error("The download could not be verified. Try setting up detection again.");
        completed += entry.size;
      }
      setCanCancel(false);
      if (cancelled.current) setNotice("Download cancelled. Manual review is available.");
      else {
        await invoke("engine_configuration", { action: "profile_activate_recommended" });
      }
    } catch {
      setNotice(download ? "Detection setup could not finish. Check your connection or try again."
        : "Detection could not start. Try setting it up again.");
    } finally {
      jobId.current = null;
      setCanCancel(false);
      setProgress(null);
      await engineStatus.refresh();
      running.current = false;
      setBusy(false);
    }
  }

  const attempt = useEffectEvent(() => {
    if (!request || ready || !required.length || missing.length || autoAttempt.current === request
      || (snapshot?.active_profile && snapshot.active_profile !== recipe?.saved_id)) return;
    autoAttempt.current = request;
    void perform(false);
  });
  useEffect(() => {
    if (developer) autoAttempt.current = "";
    else attempt();
  }, [developer, request, ready, missing.length]);

  async function cancel() {
    cancelled.current = true;
    setCanCancel(false);
    if (jobId.current) {
      try { await invoke("cancel_model_download", { id: jobId.current }); }
      catch { setNotice("The download is stopping. Wait before trying again."); }
    }
  }

  return { developer, ready, busy, progress, canCancel, notice, size, canSetUp: !!recipe && status.phase === "ready",
    setup: () => void perform(true), cancel: () => void cancel() };
}

export const EverydayDetectionContext = createContext<ReturnType<typeof useEverydayDetection> | null>(null);
export const useDetectionPreference = () => useContext(EverydayDetectionContext);
