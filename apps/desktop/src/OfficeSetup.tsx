import { t } from "./i18n";
import { useEffect, useId, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

const passwordRule = "Use exactly 12 characters, with at least one letter and one digit. Use only A–Z, a–z, and 0–9.";
const passwordPattern = "(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9]{12}";

export function OfficePasswordFields({ name = "password", label = "New password" }: { name?: string; label?: string }) {
  const description = useId();
  return <>
    <label>{t(label)}<input name={name} type="password" required minLength={12} maxLength={12}
      pattern={passwordPattern} title={t(passwordRule)} autoComplete="new-password" aria-describedby={description} /></label>
    <p className="office-field-note" id={description}>{t(passwordRule)}</p>
    <label>{t("Confirm password")}<input name="confirm" type="password" required minLength={12} maxLength={12}
      pattern={passwordPattern} title={t(passwordRule)} autoComplete="new-password" /></label>
  </>;
}

export function OfficeHostingNetwork() {
  const [scope, setScope] = useState("local");
  const [addresses, setAddresses] = useState<string[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const selection = selected ?? (addresses?.length === 1 ? addresses[0] : "");

  useEffect(() => {
    if (scope !== "lan" || addresses !== null) return;
    let current = true;
    invoke<string[]>("office_host_addresses").then((result) => {
      if (current) setAddresses(result);
    }, (error) => {
      if (current) { setNotice(String(error)); setAddresses([]); }
    });
    return () => { current = false; };
  }, [scope, addresses]);

  return <div className="office-host-network">
    <label>{t("Who can connect?")}<select name="host_scope" value={scope} onChange={(event) => setScope(event.currentTarget.value)}>
      <option value="local">{t("Only this computer")}</option>
      <option value="lan">{t("Devices on my local network")}</option>
    </select></label>
    {scope === "lan" && <>
      {addresses === null ? <p className="office-field-note" role="status">{t("Looking for network addresses…")}</p>
        : addresses.length > 0 && <label>{t("Host address")}<select name="host_adapter" required value={selection}
            onChange={(event) => setSelected(event.currentTarget.value)}>
          <option value="">{t("Choose this computer’s address")}</option>
          {addresses.map((address) => <option key={address} value={address}>{address}</option>)}
          <option value="manual">{t("Enter an address manually")}</option>
        </select></label>}
      {(selection === "manual" || addresses?.length === 0) && <label>{t("Private IPv4 address")}
        <input name="host_ip" required maxLength={15} autoComplete="off" placeholder="192.168.1.20" />
      </label>}
      {notice && <p className="office-field-note" role="status">{t(notice)}</p>}
      <p className="office-field-note">{t("Use the address on the same Wi‑Fi or wired network as the employees joining.")}</p>
    </>}
    <details>
      <summary>{t("Network options")}</summary>
      <label>{t("Port")}<input name="port" type="number" min={1} max={65535} step={1} defaultValue={7443} /></label>
      <p className="office-field-note">{t("Keep port 7443 unless another service already uses it.")}</p>
    </details>
  </div>;
}
