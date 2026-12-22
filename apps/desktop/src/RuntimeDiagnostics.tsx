import { invoke } from "@tauri-apps/api/core";
import { useState } from "react";
import { t } from "./i18n";

export function RuntimeDiagnostics({ language, categories, developerMode }: {
  language: string;
  categories: string[];
  developerMode: boolean;
}) {
  const [verify, setVerify] = useState(false);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState("");
  const [error, setError] = useState(false);

  async function generate() {
    setBusy(true);
    setError(false);
    setReport("");
    try {
      const result = await invoke("runtime_diagnostics", { language, categories, developerMode, verify });
      setReport(JSON.stringify(result, null, 2));
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  return <section className="settings-recovery">
    <h3>{t("Runtime diagnostics")}</h3>
    <p className="helper-note">{t("Compare the local runtime, models and inference settings. The report excludes document text, Vault data, user names and file paths.")}</p>
    <label><input type="checkbox" checked={verify} disabled={busy}
      onChange={event => setVerify(event.currentTarget.checked)} /> {t("Verify installed catalog models and Tracer")}</label>
    <div><button type="button" className="secondary-button" disabled={busy}
      onClick={() => void generate()}>{t("Generate runtime report")}</button></div>
    {busy && <p role="status">{t("Checking the local runtime…")}</p>}
    {error && <p role="alert">{t("The runtime report could not be generated. Check the engine status and try again.")}</p>}
    {report && <label>{t("Runtime report")}<textarea rows={10} value={report} readOnly dir="ltr"
      onFocus={event => event.currentTarget.select()} /></label>}
  </section>;
}
