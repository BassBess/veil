import { t } from "./i18n";
import { formatSize, useDetectionPreference } from "./useEverydayDetection";

export function EverydayDetectionSetup() {
  const detection = useDetectionPreference();
  if (!detection || detection.developer || detection.ready || (!detection.canSetUp && !detection.busy)) return null;
  return <div className="everyday-detection">
    {detection.busy ? <p role="status">{detection.progress === null
      ? t("Preparing detection…") : t("Downloading detection files… {0}%", detection.progress)}</p> : <>
      <p role="status">{t(detection.notice || "Detection needs setup. Manual review is available.")}</p>
      {detection.canSetUp && <button type="button" className="secondary-button" onClick={detection.setup}>
        {detection.size ? t("Set up detection · {0}", formatSize(detection.size)) : t("Set up detection")}
      </button>}
    </>}
    {detection.canCancel && <button type="button" className="secondary-button" onClick={detection.cancel}>{t("Cancel download")}</button>}
  </div>;
}
