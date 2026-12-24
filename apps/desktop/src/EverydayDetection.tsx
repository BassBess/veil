import { t } from "./i18n";
import { formatSize, useDetectionPreference } from "./useEverydayDetection";
import { resumableDownload } from "./provisionDetection";

export function EverydayDetectionSetup() {
  const detection = useDetectionPreference();
  if (!detection || detection.developer || detection.ready || (!detection.canSetUp && !detection.busy)) return null;
  const { progress, job, stopping } = detection;
  const canResume = !!job && resumableDownload(job) && !detection.busy;
  return <div className="everyday-detection">
    {detection.busy ? <p role="status">{t(progress && job ? "Downloading detection files…" : "Preparing detection…")}</p> : <>
      <p role="status">{t(detection.notice || "Detection needs setup. Manual review is available.")}</p>
      {detection.canSetUp && !job && <button type="button" className="secondary-button" onClick={detection.setup}>
        {detection.size ? t("Set up detection · {0}", formatSize(detection.size)) : t("Set up detection")}
      </button>}
    </>}
    {progress && progress.total > 0 && (job || detection.busy) && <div className="detection-download-progress">
      <progress aria-label={t("Detection download progress")} value={progress.received} max={progress.total} />
      <span>{t("{0} of {1} downloaded", formatSize(progress.received), formatSize(progress.total))}</span>
    </div>}
    {canResume && <button type="button" className="secondary-button" disabled={stopping || !detection.canSetUp}
      onClick={detection.resume}>{t("Resume download")}</button>}
    {job?.status === "running" && <button type="button" className="secondary-button" disabled={stopping}
      onClick={detection.pause}>{t("Pause download")}</button>}
    {(canResume || job?.status === "running") && <button type="button" className="secondary-button" disabled={stopping}
      onClick={detection.cancel}>{t("Cancel download")}</button>}
  </div>;
}
