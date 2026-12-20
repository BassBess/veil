import { t } from "./i18n";
import type { ReactNode } from "react";

type Tab<Id> = { id: Id; label: string };

export function SettingsTabs<Id extends string>({ name, tabs, active, onChange, nested = false }: {
  name: string;
  tabs: readonly Tab<Id>[];
  active: Id;
  onChange: (id: Id) => void;
  nested?: boolean;
}) {
  const group = nested ? "inference" : "settings";
  return <div role="tablist" aria-label={t(name)} aria-orientation={nested ? "horizontal" : "vertical"}
    className={nested ? "inference-tabs" : "settings-tabs"}>
    {tabs.map((tab, index) => <button key={tab.id} type="button" role="tab"
      id={`${group}-tab-${tab.id}`} aria-controls={`${group}-panel-${tab.id}`}
      aria-selected={tab.id === active} tabIndex={tab.id === active ? 0 : -1}
      onClick={() => onChange(tab.id)} onKeyDown={event => {
        let next: number;
        switch (event.key) {
          case nested ? "ArrowRight" : "ArrowDown": next = (index + 1) % tabs.length; break;
          case nested ? "ArrowLeft" : "ArrowUp": next = (index - 1 + tabs.length) % tabs.length; break;
          case "Home": next = 0; break;
          case "End": next = tabs.length - 1; break;
          default: return;
        }
        event.preventDefault();
        onChange(tabs[next].id);
        document.getElementById(`${group}-tab-${tabs[next].id}`)?.focus();
      }}>
      {t(tab.label)}
    </button>)}
  </div>;
}

export function SettingsPanel({ id, visible, children }: { id: string; visible: boolean; children: ReactNode }) {
  return <div className="settings-panel" role="tabpanel" id={`settings-panel-${id}`}
    aria-labelledby={`settings-tab-${id}`} hidden={!visible} tabIndex={0}>{children}</div>;
}
