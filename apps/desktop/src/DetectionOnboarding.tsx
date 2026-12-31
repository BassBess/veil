import { useEffect, useRef, useState } from "react";
import { EverydayDetectionSetup } from "./EverydayDetection";
import { t } from "./i18n";
import { formatSize, useDetectionPreference } from "./useEverydayDetection";

export function DetectionOnboarding() {
  const detection = useDetectionPreference();
  const dialog = useRef<HTMLDialogElement>(null);
  const [started, setStarted] = useState(false);
  const [advancedSetup, setAdvancedSetup] = useState(false);
  const cachedAdvanced = detection?.advanced?.available === true && !detection.job;
  const preview = !!detection?.previewRequested && !detection.advanced?.active
    && (cachedAdvanced || !!detection.advancedDownloadSize);
  const welcome = detection?.intent?.mode === "essential"
    && detection.intent.id !== detection.handled && !detection.ready && !detection.developer
    && detection.canSetUp && (detection.setupInfoReady || !!detection.job);
  const show = started || !!welcome || preview;
  useEffect(() => {
    const box = dialog.current;
    if (show && box && !box.open) box.showModal();
    else if (!show && box?.open) box.close();
  }, [show]);

  if (!detection) return null;
  const dismiss = () => {
    detection.acknowledge();
    setStarted(false);
    setAdvancedSetup(false);
  };
  const complete = advancedSetup ? detection.advanced?.active : detection.ready;
  return <dialog className="detection-onboarding" ref={dialog} aria-labelledby="detection-onboarding-title"
    onCancel={event => { event.preventDefault(); dismiss(); }}>
    <h2 id="detection-onboarding-title">{t(started
      ? complete ? "Veil is ready to use." : "Preparing Veil"
      : preview ? "Advanced detection" : "Welcome to Veil")}</h2>
    {started ? complete
      ? <p>{t("You can now process documents offline.")}</p>
      : <EverydayDetectionSetup preview={advancedSetup} />
      : preview ? <p>{t("Advanced detection is optional. Review its suggestions before applying replacements.")}</p> : <>
        <p>{t("Enable automatic detection of sensitive information in multiple languages.")}</p>
        <p>{t("Your documents stay on your device.")}</p>
        {detection.size > 0 && <p>{t("Detection download · {0}", formatSize(detection.size))}</p>}
      </>}
    <div className="detection-onboarding-actions">
      {!started && <button type="button" className="primary" onClick={() => {
        if (preview) {
          if (!detection.preview()) return;
        } else if (detection.job) detection.resume();
        else detection.enable();
        setStarted(true);
        setAdvancedSetup(preview);
      }}>{t(preview
        ? cachedAdvanced ? "Use Advanced detection" : "Download Advanced detection"
        : "Enable automatic detection")}</button>}
      <button type="button" className="secondary-button" onClick={dismiss}>
        {t(started ? "Continue to Veil" : "Set up later")}
      </button>
    </div>
  </dialog>;
}
