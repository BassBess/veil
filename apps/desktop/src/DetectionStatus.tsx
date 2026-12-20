import { t } from "./i18n";
import { useEffect, useState } from "react";

export function DetectionStatus({ profile }: { profile?: string }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const start = performance.now();
    const timer = window.setInterval(() => {
      setSeconds(Math.floor((performance.now() - start) / 1000));
    }, 250);
    return () => window.clearInterval(timer);
  }, []);

  if (profile === undefined) return <p className="detection-help" role="status">{t("Detecting\u2026")}</p>;
  const minutes = String(Math.floor(seconds / 60)).padStart(2, "0");
  const remainder = String(seconds % 60).padStart(2, "0");
  return <p className="detection-help">
    <span role="status">{t("Detecting locally ·")} {profile || t("Built-in detection")}</span>
    {" · "}<span role="timer" aria-label={t("Elapsed time")}>{minutes}:{remainder}</span>
  </p>;
}
