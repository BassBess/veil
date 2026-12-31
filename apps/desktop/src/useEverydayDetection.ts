import { createContext, useContext, useEffect, useEffectEvent, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { EngineStatus } from "./EnginePanel";
import type { StatusSnapshot } from "./engineStatus";
import { engineStatus } from "./useEngineStatus";
import { language, t } from "./i18n";
import { pendingDownload, activeDownload, isStandardDownload, provisionDetection,
  type Download, type DetectionDownload } from "./provisionDetection";

const preference = "veil.developerMode";
const targetKey = "veil.advancedDownloadTarget";
const setupPreference = "veil.handledInstallerSetup";
type SetupChoice = { id: string; mode: "essential" | "ready" | "advanced"; language: "en" | "fr" | null };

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
  const [transfer, setTransfer] = useState<Download | null>(null);
  const [progress, setProgress] = useState<{ received: number; total: number } | null>(null);
  const [intent, setIntent] = useState<SetupChoice | null | undefined>(undefined);
  const [handled, setHandled] = useState(() => {
    try { return localStorage.getItem(setupPreference); }
    catch { return null; }
  });
  const [amount, setAmount] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [stopping, setStopping] = useState(false);
  const cancelled = useRef(false);
  const lastTarget = useRef<string | null>(null);
  const pollFailures = useRef(0);
  const [pollRetry, setPollRetry] = useState(0);
  function rememberTarget(value: string | null) {
    lastTarget.current = value;
    try {
      if (value) localStorage.setItem(targetKey, value);
      else localStorage.removeItem(targetKey);
    } catch { /* Session-only if preferences are unavailable. */ }
  }
  function target(ticket: Download) {
    return JSON.stringify([ticket.id, ticket.source, ticket.model_id, addon?.source, addon?.runtime_download?.source]);
  }
  function continuingAdvanced(ticket: Download) {
    let previous = lastTarget.current;
    try { previous ??= localStorage.getItem(targetKey); } catch { /* Session-only. */ }
    return previous === target(ticket);
  }
  const running = useRef(false);
  const autoAttempt = useRef("");
  const snapshot = status.snapshot;
  const recipe = snapshot?.recommended_profile;
  const required = recipe?.models ?? [];
  const localModelsReady = status.phase === "ready" && !!snapshot
    && required.length > 0 && required.every(entry => snapshot.models.some(model =>
      model.id === entry.installed_id && model.loaded && model.execution_status === "compatible"));
  const standardReady = localModelsReady && !!recipe?.saved_id && recipe.saved_id === snapshot?.active_profile;
  const advanced = snapshot?.advanced_profile;
  const addon = snapshot?.tracer_pack;
  const ready = standardReady || (localModelsReady && advanced?.available === true && advanced.active);
  const missing = required.filter(entry => !entry.installed_id || snapshot?.models.some(model =>
    model.id === entry.installed_id && (model.execution_status === "missing_artifacts" || model.execution_status === "corrupt")));
  const size = amount ?? missing.reduce((sum, entry) => sum + entry.size, 0);
  const previewJob = pendingDownload(transfer) && !!transfer.source && !!addon
    && (transfer.source === addon.source || transfer.source === addon.runtime_download?.source);
  const job = transfer && (previewJob || isStandardDownload(transfer, required)) && pendingDownload(transfer) ? transfer : null;
  const advancedDownloadSize = addon?.size && addon.runtime_download
    ? addon.size + addon.runtime_download.size : null;
  const previewRequested = intent?.mode === "advanced" && intent.id !== handled;
  const request = recipe && status.phase === "ready" && !busy && intent !== undefined
    ? JSON.stringify([recipe.saved_id, snapshot?.active_profile, required.map(entry => entry.installed_id)])
    : "";

  useEffect(() => {
    let mounted = true;
    void Promise.all([
      invoke<SetupChoice | null>("installer_setup_choice").catch(() => null),
      invoke<Download | null>("model_download_status").catch(() => null),
    ]).then(([choice, ticket]) => {
      if (mounted) {
        setTransfer(ticket);
        setIntent(choice);
      }
    });
    return () => { mounted = false; };
  }, []);

  useEffect(() => {
    if (!job || busy || !activeDownload(job)) return;
    let mounted = true;
    const timer = window.setTimeout(() => {
      void invoke<Download | null>("model_download_status").then(next => {
        if (mounted) {
          if (pollFailures.current >= 3) setNotice("");
          pollFailures.current = 0;
          setPollRetry(0);
          setTransfer(next);
          if (!next || !activeDownload(next)) {
            setStopping(false);
            void engineStatus.refresh();
          }
        }
      }).catch(() => {
        if (!mounted) return;
        setStopping(false);
        if (++pollFailures.current >= 3) setNotice("Detection setup could not finish. Check your connection or try again.");
        setPollRetry(value => value + 1);
      });
    }, Math.min(5000, 350 * (1 + pollRetry)));
    return () => { mounted = false; window.clearTimeout(timer); };
  }, [job, busy, pollRetry]);

  function acknowledge() {
    if (!intent) return;
    setHandled(intent.id);
    try { localStorage.setItem(setupPreference, intent.id); }
    catch { /* The preference still applies to this session. */ }
  }

  async function perform(mode: "local" | "installer" | "confirm" | "resume" | "preview" | "local-advanced") {
    if (running.current || !required.length || status.phase !== "ready") return;
    const runtime = addon?.runtime_download;
    const preview = mode === "preview" || (mode === "resume" && !!job && continuingAdvanced(job));
    if (preview && (!addon?.size || !runtime)) return;
    running.current = true;
    cancelled.current = false;
    setBusy(true);
    setNotice("");
    setProgress(null);
    engineStatus.invalidate("model_operation");
    try {
      if (mode === "local-advanced") {
        await invoke("engine_configuration", { action: "profile_activate_advanced" });
        acknowledge();
        return;
      }
      const plan = preview && previewJob ? [] : await invoke<DetectionDownload[]>("engine_configuration", { action: "recommended_downloads" });
      const bytes = plan.reduce((sum, entry) => sum + entry.size, 0);
      setAmount(bytes);
      if (mode === "local" && plan.length) {
        setNotice(plan.some(item => "modelId" in item) ? "Detection files need repair. Manual review is available."
          : "Detection needs setup. Manual review is available.");
        return;
      }
      if (mode === "confirm" && bytes && !window.confirm(t("Set up detection? Veil will download {0} to this device.", formatSize(bytes)))) return;
      if (mode !== "local" && !preview) acknowledge();
      let storageNeeded = false;
      const options: Parameters<typeof provisionDetection>[1] = {
        command: invoke,
        wait: () => new Promise(resolve => window.setTimeout(resolve, 350)),
        stopped: () => cancelled.current,
        update(next, total, completed) {
          if (pendingDownload(next)) rememberTarget(preview ? target(next) : null);
          storageNeeded = next.error === "Free local storage before resuming this model download.";
          setTransfer(next);
          setProgress({ received: Math.min(total, completed + (next.progress?.received ?? 0)), total });
        },
      };
      let result = preview && (previewJob || (standardReady && !job)) ? "ready"
        : await provisionDetection(plan, options);
      if (preview && addon?.size && runtime && result === "ready" && !cancelled.current) {
        const extras: DetectionDownload[] = [];
        if (!addon.runtime_ready) extras.push(runtime);
        if (!addon.ready) extras.push({ source: addon.source, size: addon.size });
        result = await provisionDetection(extras, { ...options, activation: "profile_activate_advanced" });
        if (result === "ready" || result === "cancelled") acknowledge();
      }
      if (result === "ready" || result === "cancelled" || result === "failed") rememberTarget(null);
      switch (result) {
        case "blocked": setNotice("Finish or cancel the other download, then try again."); break;
        case "interrupted": setNotice(storageNeeded ? "Free storage on this device, then select Resume download."
          : "Download interrupted. Check your connection and select Resume download."); break;
        case "paused": setNotice("Download paused. You can resume it later."); break;
        case "failed": setNotice("Detection setup could not finish. Try again."); break;
        case "cancelled": setNotice("Download cancelled. Manual review is available."); break;
      }
    } catch {
      setNotice("Detection setup could not finish. Check your connection or try again.");
    } finally {
      await engineStatus.refresh();
      running.current = false;
      setBusy(false);
      setStopping(false);
    }
  }

  const attempt = useEffectEvent(() => {
    if (!request || !required.length || job || notice) return;
    if (previewRequested && !advanced?.active) return;
    if (ready || (snapshot?.active_profile && snapshot.active_profile !== recipe?.saved_id)) {
      if (intent && intent.id !== handled && (ready || intent.mode === "ready")) acknowledge();
      return;
    }
    if (intent?.mode === "ready" && intent.id !== handled) {
      acknowledge();
      void perform("installer");
      return;
    }
    const firstEssential = intent?.mode === "essential" && intent.id !== handled;
    if ((missing.length && !firstEssential) || autoAttempt.current === request) return;
    autoAttempt.current = request;
    void perform("local");
  });
  useEffect(() => {
    if (developer) {
      autoAttempt.current = "";
      return;
    }
    const timer = window.setTimeout(() => attempt(), 0);
    return () => window.clearTimeout(timer);
  }, [developer, request, ready, missing.length, intent, handled, job?.id, previewRequested]);

  async function cancel() {
    if (!job || stopping) return;
    setStopping(true);
    try {
      if (running.current) {
        cancelled.current = true;
      } else {
        await invoke("cancel_model_download", { id: job.id });
        let current: Download | null;
        do {
          await new Promise(resolve => window.setTimeout(resolve, 350));
          current = await invoke<Download | null>("model_download_status");
        } while (current?.id === job.id && current.status === "cancelling");
        setTransfer(current);
        if (current?.status === "cancelled") rememberTarget(null);
        acknowledge();
        setNotice(current?.status === "cancelled" ? "Download cancelled. Manual review is available."
          : "Detection setup could not finish. Try again.");
      }
    } catch {
      setNotice("The download could not be cancelled. Try again.");
    } finally {
      if (!running.current) setStopping(false);
    }
  }

  async function pause() {
    if (job?.status !== "running" || stopping) return;
    setStopping(true);
    try { await invoke("pause_model_download", { id: job.id }); }
    catch { setNotice("The download could not be paused. Try again."); setStopping(false); }
  }

  const canSetUp = !!recipe && status.phase === "ready" && intent !== undefined;
  return { developer, ready, standardReady, advanced, busy, progress: progress ?? (job?.progress?.total
    ? { received: job.progress.received, total: job.progress.total } : null),
    job, stopping, notice, size, canSetUp, advancedDownloadSize, previewRequested,
    advancedRemovable: addon?.removable === true, advancedInUse: addon?.active === true,
    unavailable: status.phase === "error" || status.phase === "stale",
    intent, handled, acknowledge, setupInfoReady: amount !== null || !!notice,
    setup: () => void perform("confirm"), enable: () => void perform("installer"), resume: () => {
      if (job && (previewJob || previewRequested) && !continuingAdvanced(job)) {
        if (!advancedDownloadSize || !window.confirm(t("Download Advanced detection? It may require up to {0} plus any missing Standard files.",
          formatSize(advancedDownloadSize)))) return;
        void perform("preview");
      } else void perform("resume");
    },
    preview: () => {
      if (running.current || !canSetUp || !required.length) return false;
      if (advanced?.available && !job) {
        void perform("local-advanced");
        return true;
      }
      if (!advancedDownloadSize) return false;
      if (!(job && continuingAdvanced(job)) &&
          !window.confirm(t("Download Advanced detection? It may require up to {0} plus any missing Standard files.",
            formatSize(advancedDownloadSize)))) return false;
      void perform("preview");
      return true;
    },
    cancel: () => void cancel(), pause: () => void pause() };
}

export const EverydayDetectionContext = createContext<ReturnType<typeof useEverydayDetection> | null>(null);
export const useDetectionPreference = () => useContext(EverydayDetectionContext);
