import { EverydayDetectionSetup } from "./EverydayDetection";
import { t } from "./i18n";
import { formatSize, useDetectionPreference } from "./useEverydayDetection";
import { engineStatus } from "./useEngineStatus";
import { invoke } from "@tauri-apps/api/core";
import { useState } from "react";

export function AutomaticDetectionSettings() {
  const detection = useDetectionPreference();
  const [working, setWorking] = useState(false);
  const [actionError, setActionError] = useState("");
  if (!detection) return null;
  const advancedActive = detection.advanced?.active === true;
  const advancedAvailable = detection.advanced?.available === true;

  async function changeDetection(action: "profile_activate_recommended" | "profile_activate_advanced" | "tracer_remove") {
    setWorking(true);
    setActionError("");
    engineStatus.invalidate("model_operation");
    try {
      await invoke("engine_configuration", { action });
    } catch {
      setActionError(action === "tracer_remove" ? "Could not remove the optional Advanced detection files."
        : "Could not switch detection. Your current configuration is still selected.");
    } finally {
      await engineStatus.refresh();
      setWorking(false);
    }
  }

  return <div className="automatic-detection-settings">
    <h2>{t("Automatic detection")}</h2>
    {actionError && <p role="alert">{t(actionError)}</p>}
    <section aria-labelledby="standard-detection-heading">
      <h3 id="standard-detection-heading">{t("Standard detection")}</h3>
      <p>{t("Recommended for everyday use. Supports English, French, Spanish, and Arabic.")}</p>
      {!detection.busy && <p role="status" className="automatic-detection-status">
        {t(detection.standardReady ? "Installed and ready" : advancedActive ? "Installed" : detection.job ? "Setup incomplete"
          : detection.unavailable ? "Could not check detection status."
          : detection.canSetUp ? "Setup required" : "Checking detection status…")}
      </p>}
      {detection.unavailable && <button type="button" className="secondary-button"
        onClick={() => void engineStatus.refresh()}>{t("Retry engine status")}</button>}
      {advancedActive ? <button type="button" className="secondary-button" disabled={working || detection.busy}
        onClick={() => void changeDetection("profile_activate_recommended")}>{t("Use Standard detection")}</button>
        : <EverydayDetectionSetup inSettings />}
    </section>
    <section aria-labelledby="advanced-detection-heading">
      <h3 id="advanced-detection-heading">{t("Advanced detection")}</h3>
      <p className="helper-note">{t("The Advanced preview is optional and unverified. Review its suggestions before using them.")}</p>
      <p>{t("Additional AI detection for English, French, and Spanish. Use Standard for Arabic.")}</p>
      <p className="automatic-detection-status" role="status">{t(advancedAvailable
        ? advancedActive ? "Installed and ready" : "Installed" : detection.advancedDownloadSize ? "Advanced detection preview" : "Unavailable")}</p>
      {!advancedAvailable && !!detection.advancedDownloadSize && !detection.busy && !detection.job && <button type="button"
        className="secondary-button" disabled={working || !detection.canSetUp}
        onClick={detection.preview}>{t("Download Advanced preview")}</button>}
      {advancedAvailable && !advancedActive && <button type="button" className="secondary-button"
        disabled={working || detection.busy || !!detection.job}
        onClick={() => void changeDetection("profile_activate_advanced")}>{t("Use Advanced detection")}</button>}
      {detection.advancedRemovable && <button type="button" className="secondary-button"
        disabled={working || detection.busy || !!detection.job || detection.advancedInUse} onClick={() => {
          if (window.confirm(t("Remove the optional Advanced detection files?"))) void changeDetection("tracer_remove");
        }}>{t(detection.advancedInUse ? "Switch to Standard before removing" : "Remove optional Advanced files")}</button>}
      {!advancedAvailable && <p className="helper-note">{detection.advancedDownloadSize
        ? t("Full download · {0}. Installed storage is still being verified.", formatSize(detection.advancedDownloadSize))
        : t("Download size and system requirements are pending verification.")}</p>}
    </section>
  </div>;
}
