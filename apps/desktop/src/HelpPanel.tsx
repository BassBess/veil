import { t } from "./i18n";
import { Icon, type IconName } from "./Icon";

function HelpControl({ icon, label, point = false }: { icon?: IconName; label: string; point?: boolean }) {
  return <span className="help-command">{icon && <Icon name={icon} />}{t(label)}{point && <Icon name="pointer" />}</span>;
}

function OfficeHelp({ expanded = false }: { expanded?: boolean }) {
  return <details className="help-topics" open={expanded || undefined}>
    <summary>{t("Using Veil Office")}</summary>
    <div className="office-help-guide">
      <section>
        <h3>{t("If you host")}</h3>
        <ol>
          <li>{t("Open")} <HelpControl icon="users" label="Office" point />{t(". Choose")} <strong>{t("Create an Office")}</strong> {t("or")} <strong>{t("Start hosting")}</strong>{t(", then select")} <strong>{t("Devices on my local network")}</strong> {t("to share with teammates.")}</li>
          <li>{t("Open")} <strong>{t("Team")}</strong>{t(", create an invitation, and select")} <strong>{t("Copy invitation")}</strong> {t("and send the message directly to the employee. Each invitation is for one person and expires after 24 hours.")}</li>
          <li>{t("In")} <strong>Documents</strong>{t(", add a client and project. Open the project and choose")} <HelpControl label={t("Manage access")} point /> {t("to assign employees. Give your own account upload or original-document access if you need it.")}</li>
        </ol>
        <p className="helper-note">{t("Leave Veil hosting while people are working. In Office Settings you can check activity and make encrypted backups.")}</p>
      </section>
      <section>
        <h3>{t("If you’re joining")}</h3>
        <ol>
          <li>{t("Use the same local network as your host. Open")} <HelpControl icon="users" label="Office" /> {t("and click")} <HelpControl label={t("Connect to an Office")} point />{t(". Paste the message from your host into")} <strong>{t("Office invitation")}</strong>.</li>
          <li>{t("On your first visit, choose your username and password. If you already have an account, choose")} <strong>{t("I already have an account")}</strong> {t("and sign in.")}</li>
          <li>{t("Under")} <strong>Documents</strong>{t(", open your client and project. Use")} <strong>{t("History")}</strong> {t("to find published copies. If you see")} <strong>{t("Review latest revision")}</strong>{t(", look under")} <strong>{t("More")}</strong> {t("for History.")}</li>
        </ol>
        <p className="helper-note">{t("Ask your host about missing files. If you lose the connection, check that they are still hosting, then choose")} <strong>{t("Reconnect")}</strong>.</p>
      </section>
    </div>
  </details>;
}

export function HelpPanel({ officeMode }: { officeMode: boolean }) {
  return <>
    <header className="help-heading">
      <span className="help-heading-icon" aria-hidden="true">
        <span className="help-heading-document"><Icon name="document" /></span>
        <span className="help-heading-question"><Icon name="help" /></span>
      </span>
      <h1>{t("Help")}</h1>
    </header>
    {officeMode && <OfficeHelp expanded />}
    <details className="help-topics">
      <summary>{t("Anonymizing, pseudonymizing, and restoring")}</summary>
      <p><HelpControl icon="home" label={t("Anonymize")} /> {t("replaces selected details with placeholders.")} <HelpControl icon="database" label={t("Pseudonymize")} /> {t("can reuse identities within a")} <HelpControl icon="vault" label={t("Vault")} /> {t("project and save mappings for restoration.")}</p>
      <p>{t("Choose")} <strong>{t("Detect")}</strong> {t("for suggestions or")} <strong>{t("Review manually")}</strong> {t("to mark text yourself. Check the whole copy before sharing.")}</p>
    </details>
    <details className="help-topics">
      <summary>{t("Setting up detection models")}</summary>
      <p>{t("Open")} <HelpControl icon="settings" label={t("Settings")} /> {t("and choose")} <strong>{t("Inference")}</strong>{t(". Download the two recommended models, then activate")} <strong>Veil Default</strong>{t(". After setup, detection runs locally.")}</p>
    </details>
    {!officeMode && <OfficeHelp />}
  </>;
}
