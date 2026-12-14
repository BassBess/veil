import { Icon, type IconName } from "./Icon";

function HelpControl({ icon, label, point = false }: { icon?: IconName; label: string; point?: boolean }) {
  return <span className="help-command">{icon && <Icon name={icon} />}{label}{point && <Icon name="pointer" />}</span>;
}

function OfficeHelp({ expanded = false }: { expanded?: boolean }) {
  return <details className="help-topics" open={expanded || undefined}>
    <summary>Using Veil Office</summary>
    <div className="office-help-guide">
      <section>
        <h3>If you host</h3>
        <ol>
          <li>Open <HelpControl icon="users" label="Office" point />. Choose <strong>Create an Office</strong> or <strong>Start hosting</strong>, then select <strong>Devices on my local network</strong> to share with teammates.</li>
          <li>Open <strong>Team</strong>, create an invitation, and select <strong>Copy invitation</strong> and send the message directly to the employee. Each invitation is for one person and expires after 24 hours.</li>
          <li>In <strong>Documents</strong>, add a client and project. Open the project and choose <HelpControl label="Manage access" point /> to assign employees. Give your own account upload or original-document access if you need it.</li>
        </ol>
        <p className="helper-note">Leave Veil hosting while people are working. In Office Settings you can check activity and make encrypted backups.</p>
      </section>
      <section>
        <h3>If you’re joining</h3>
        <ol>
          <li>Use the same local network as your host. Open <HelpControl icon="users" label="Office" /> and click <HelpControl label="Connect to an Office" point />. Paste the message from your host into <strong>Office invitation</strong>.</li>
          <li>On your first visit, choose your username and password. If you already have an account, choose <strong>I already have an account</strong> and sign in.</li>
          <li>Under <strong>Documents</strong>, open your client and project. Use <strong>History</strong> to find published copies. If you see <strong>Review latest revision</strong>, look under <strong>More</strong> for History.</li>
        </ol>
        <p className="helper-note">Ask your host about missing files. If you lose the connection, check that they are still hosting, then choose <strong>Reconnect</strong>.</p>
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
      <h1>Help</h1>
    </header>
    {officeMode && <OfficeHelp expanded />}
    <details className="help-topics">
      <summary>Anonymizing, pseudonymizing, and restoring</summary>
      <p><HelpControl icon="home" label="Anonymize" /> replaces selected details with placeholders. <HelpControl icon="database" label="Pseudonymize" /> can reuse identities within a <HelpControl icon="vault" label="Vault" /> project and save mappings for restoration.</p>
      <p>Choose <strong>Detect</strong> for suggestions or <strong>Review manually</strong> to mark text yourself. Check the whole copy before sharing.</p>
    </details>
    <details className="help-topics">
      <summary>Setting up detection models</summary>
      <p>Open <HelpControl icon="settings" label="Settings" /> and choose <strong>Inference</strong>. Download the two recommended models, then activate <strong>Veil Default</strong>. After setup, detection runs locally.</p>
    </details>
    {!officeMode && <OfficeHelp />}
  </>;
}
