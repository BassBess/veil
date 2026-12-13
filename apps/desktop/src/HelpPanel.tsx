export function OfficeHelp() {
  return <details className="help-topics">
    <summary>Using Veil Office</summary>
    <ol>
      <li><strong>Host an Office.</strong> Choose <strong>Host an Office</strong> and select <strong>Devices on my local network</strong> if teammates will connect from other computers.</li>
      <li><strong>Invite a teammate.</strong> Open <strong>Team</strong>, create an invitation, and share the pairing and invitation codes with them through a trusted channel.</li>
      <li><strong>Join and share.</strong> The employee selects <strong>Join with an invitation</strong>. Create a client and project in <strong>Documents</strong>, then assign employees before sharing files.</li>
      <li><strong>Review and publish.</strong> Open a document revision, review each detection, and publish the processed copy. Reuse a project token only after confirming it identifies the same person.</li>
    </ol>
    <p>Use <strong>Office Settings</strong> to check recent activity. The host can create an encrypted backup from <strong>Settings → Backups and recovery</strong>.</p>
  </details>;
}

export function HelpPanel() {
  return <>
    <h2>Help</h2>
    <details className="help-topics">
      <summary>Anonymizing, pseudonymizing, and restoring</summary>
      <p><strong>Anonymize</strong> replaces selected details with placeholders. <strong>Pseudonymize</strong> can reuse identities within a Vault project and save mappings for restoration.</p>
      <p>Choose <strong>Detect</strong> for suggestions or <strong>Review manually</strong> to mark text yourself. Check the whole copy before sharing.</p>
    </details>
    <details className="help-topics">
      <summary>Setting up detection models</summary>
      <p>Open <strong>Inference</strong>, download the two recommended models, then activate <strong>Veil Default</strong>. After setup, detection runs locally.</p>
    </details>
    <OfficeHelp />
  </>;
}
