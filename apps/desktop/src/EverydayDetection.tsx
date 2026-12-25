import { t } from "./i18n";
import { formatSize, useDetectionPreference } from "./useEverydayDetection";
import { resumableDownload } from "./provisionDetection";

export function EverydayDetectionSetup({ inSettings = false, preview = false }: { inSettings?: boolean; preview?: boolean } = {}) {
  const detection = useDetectionPreference();
  if (!detection || (detection.developer && !inSettings && !preview)
    || (detection.ready && !preview && !detection.busy && !detection.job && !detection.notice)
    || (!detection.canSetUp && !detection.busy && !detection.job)) return null;
  const { progress, job, stopping } = detection;
  const canResume = !!job && resumableDownload(job) && !detection.busy;
  const notice = detection.notice || (canResume ? "Download paused. You can resume it later."
    : inSettings ? "" : "Detection needs setup. Manual review is available.");
  return <div className="everyday-detection">
    {detection.busy ? <p role="status">{t(progress && job ? "Downloading detection files…" : "Preparing detection…")}</p> : <>
      {notice && <p role="status">{t(notice)}</p>}
      {detection.canSetUp && !job && <button type="button" className="secondary-button" onClick={preview ? detection.preview : detection.setup}>
        {preview ? t("Download Advanced detection") : detection.notice.startsWith("Detection setup could not finish") ? t("Retry detection setup")
          : detection.size ? t("Set up detection · {0}", formatSize(detection.size))
          : t(inSettings ? "Enable standard detection" : "Set up detection")}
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
