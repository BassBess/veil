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
          <li>{t("Open Office and choose Create an Office or Start hosting. Verify your system sign-in when asked.")}</li>
          <li>{t("Choose Shared projects → New shared project. Enter a name and choose Create project. You can upload and review immediately.")}</li>
          <li>{t("In Team, invite a member or reviewer. Send them the invitation privately. On Windows you can also share a join code and approve device requests here.")}</li>
          <li>{t("After they join, select the project and choose Manage access to assign permissions.")}</li>
        </ol>
      </section>
      <section>
        <h3>{t("If you’re joining")}</h3>
        <ol>
          <li>{t("On your host’s network, choose Join an Office and paste the invitation. On Windows, choose Use a password invitation or Join with device code.")}</li>
          <li>{t("After your host approves the device, choose Reconnect and verify your system sign-in. Use the same steps after device lock.")}</li>
          <li>{t("Open Shared projects and select a project. Choose a filename for history and published copies.")}</li>
        </ol>
      </section>
      <section>
        <h3>{t("Upload and review")}</h3>
        <ol>
          <li>{t("Drop a file on Upload document or click to browse. Uploading requires editing permission.")}</li>
          <li>{t("With original viewing and editing access, review opens after upload. Choose Review to reopen it later.")}</li>
          <li>{t("Choose Pseudonymize or Anonymize. Use Detect or mark text manually, review the matches and preview the copy before publishing.")}</li>
        </ol>
      </section>
    </div>
  </details>;
}

export function DeveloperHelp() {
  return <details className="help-topics">
    <summary>{t("Models and inference profiles")}</summary>
    <ul>
      <li>{t("Install or import a model to make its files available on this device.")}</li>
      <li>{t("Edit a profile to choose the components and models to use. Activate it to apply it the next time you select Detect.")}</li>
      <li>{t("Use the last detection details to see which components ran, how long they took, and the resources they used.")}</li>
      <li>{t("Turn off Developer mode in Settings to return to everyday detection. Veil keeps your custom profiles.")}</li>
    </ul>
  </details>;
}

export function HelpPanel({ officeMode, developerMode }: { officeMode: boolean; developerMode: boolean }) {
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
      {developerMode && <p className="helper-note">{t("Before backing up, close Veil and keep the bootstrap file, its matching encrypted generation, and any legacy recovery copy together.")}</p>}
    </details>
    <details className="help-topics">
      <summary>{t("Changing the interface language")}</summary>
      <p>{t("Open Settings, choose Language, and select English or French. Your choice is saved on this device.")}</p>
    </details>
    <details className="help-topics">
      <summary>{t("Setting up detection")}</summary>
      <p>{t("If you see Set up detection, select it to check the download size and confirm. When setup finishes, Detect works offline. You can review manually while setup is unavailable.")}</p>
    </details>
    {developerMode && <DeveloperHelp />}
    {!officeMode && <OfficeHelp />}
  </>;
}
