export function OfficeHelp({ expanded = false }: { expanded?: boolean }) {
  return <details className="help-topics" open={expanded || undefined}>
    <summary>Using Veil Office</summary>
    <ol>
      <li><strong>Host.</strong> Choose <strong>Create an Office</strong> or <strong>Start hosting</strong>. Choose <strong>Devices on my local network</strong> if teammates will connect from another computer.</li>
      <li><strong>Invite.</strong> Open <strong>Team</strong>, create an invitation, and share both codes through a trusted channel. The employee chooses <strong>Join with an invitation</strong> and enters the codes.</li>
      <li><strong>Share.</strong> In <strong>Documents</strong>, add a client and a project. Open the project, choose <strong>Manage access</strong>, and grant the permissions each employee needs. The host needs the appropriate project permissions to upload or read originals too.</li>
      <li><strong>Review.</strong> Open a document revision, review the detections, and publish a processed copy. Use <strong>History</strong> to view published copies.</li>
    </ol>
    <p className="helper-note">Office Settings includes activity history and encrypted backups for the host.</p>
  </details>;
}

export function HelpPanel({ officeMode }: { officeMode: boolean }) {
  return <>
    <h1>Help</h1>
    {officeMode && <OfficeHelp expanded />}
    <details className="help-topics">
      <summary>Anonymizing, pseudonymizing, and restoring</summary>
      <p><strong>Anonymize</strong> replaces selected details with placeholders. <strong>Pseudonymize</strong> can reuse identities within a Vault project and save mappings for restoration.</p>
      <p>Choose <strong>Detect</strong> for suggestions or <strong>Review manually</strong> to mark text yourself. Check the whole copy before sharing.</p>
    </details>
    <details className="help-topics">
      <summary>Setting up detection models</summary>
      <p>Open <strong>Inference</strong>, download the two recommended models, then activate <strong>Veil Default</strong>. After setup, detection runs locally.</p>
    </details>
    {!officeMode && <OfficeHelp />}
  </>;
}
