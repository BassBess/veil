import { useEffect, useRef, useState } from "react";
import { EverydayDetectionSetup } from "./EverydayDetection";
import { t } from "./i18n";
import { formatSize, useDetectionPreference } from "./useEverydayDetection";

export function DetectionOnboarding() {
  const detection = useDetectionPreference();
  const dialog = useRef<HTMLDialogElement>(null);
  const [started, setStarted] = useState(false);
  const welcome = detection?.intent?.mode === "essential"
    && detection.intent.id !== detection.handled && !detection.ready && !detection.developer
    && detection.canSetUp && (detection.size > 0 || !!detection.notice || !!detection.job);
  const show = started || !!welcome;
  useEffect(() => {
    const box = dialog.current;
    if (show && box && !box.open) box.showModal();
    else if (!show && box?.open) box.close();
  }, [show]);

  if (!detection) return null;
  const dismiss = () => {
    detection.acknowledge();
    setStarted(false);
  };
  return <dialog className="detection-onboarding" ref={dialog} aria-labelledby="detection-onboarding-title"
    onCancel={event => { event.preventDefault(); dismiss(); }}>
    <h2 id="detection-onboarding-title">{t(started
      ? detection.ready ? "Veil is ready to use." : "Preparing Veil"
      : "Welcome to Veil")}</h2>
    {started ? detection.ready
      ? <p>{t("You can now process documents offline.")}</p>
      : <EverydayDetectionSetup />
      : <>
        <p>{t("Enable automatic detection of sensitive information in multiple languages.")}</p>
        <p>{t("Your documents stay on your device.")}</p>
        {detection.size > 0 && <p>{t("Detection download · {0}", formatSize(detection.size))}</p>}
      </>}
    <div className="detection-onboarding-actions">
      {!started && <button type="button" className="primary" onClick={() => {
        setStarted(true);
        if (detection.job) detection.resume();
        else detection.enable();
      }}>{t("Enable automatic detection")}</button>}
      <button type="button" className="secondary-button" onClick={dismiss}>
        {t(started ? "Continue to Veil" : "Set up later")}
      </button>
    </div>
  </dialog>;
}
