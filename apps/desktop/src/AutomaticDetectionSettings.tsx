import { EverydayDetectionSetup } from "./EverydayDetection";
import { t } from "./i18n";
import { useDetectionPreference } from "./useEverydayDetection";
import { engineStatus } from "./useEngineStatus";

export function AutomaticDetectionSettings() {
  const detection = useDetectionPreference();
  if (!detection) return null;
  return <div className="automatic-detection-settings">
    <h2>{t("Automatic detection")}</h2>
    <section aria-labelledby="standard-detection-heading">
      <h3 id="standard-detection-heading">{t("Standard detection")}</h3>
      <p>{t("Recommended for everyday use. Supports English, French, Spanish, and Arabic.")}</p>
      {!detection.busy && <p role="status" className="automatic-detection-status">
        {t(detection.ready ? "Installed and ready" : detection.job ? "Setup incomplete"
          : detection.unavailable ? "Could not check detection status."
          : detection.canSetUp ? "Setup required" : "Checking detection status…")}
      </p>}
      {detection.unavailable && <button type="button" className="secondary-button"
        onClick={() => void engineStatus.refresh()}>{t("Retry engine status")}</button>}
      <EverydayDetectionSetup inSettings />
    </section>
    <section aria-labelledby="advanced-detection-heading">
      <h3 id="advanced-detection-heading">{t("Advanced detection")}</h3>
      <p>{t("Additional detection capabilities for more demanding documents.")}</p>
      <p className="automatic-detection-status">{t("Unavailable")}</p>
      <p className="helper-note">{t("Download size and system requirements are pending verification.")}</p>
    </section>
  </div>;
}
