import { useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";

type Job = "create" | "verify" | "stage";
type Reply = { result: "saved" } | {
  result: "verified"; verification: { office: string; database_bytes: number; staged_directory: string | null };
};

export function OfficeBackups({ hosting, busy, heading = true }: { hosting: boolean; busy: boolean; heading?: boolean }) {
  const [job, setJob] = useState<Job | null>(null);
  const [working, setWorking] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [reply, setReply] = useState<Reply | null>(null);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!job || working) return;
    const form = new FormData(event.currentTarget);
    const passphrase = String(form.get("passphrase") ?? "");
    if (job === "create" && passphrase !== form.get("confirm")) {
      setError("The backup passphrases do not match.");
      return;
    }
    event.currentTarget.reset();
    setWorking(true); setError(""); setReply(null);
    try {
      setReply(await invoke<Reply | null>("office_backup", { action: { action: job, passphrase } }));
    } catch (failure) {
      setError(String(failure));
    } finally {
      setWorking(false); setCancelling(false);
    }
  }

  async function cancel() {
    setCancelling(true);
    try {
      await invoke("office_backup", { action: { action: "cancel" } });
    } catch (failure) {
      setError(String(failure));
      setCancelling(false);
    }
  }

  return <section className="view-details office-settings" aria-label="Office backups" aria-busy={working}>
    {heading && <h2>Backups and recovery</h2>}
    <div className="office-controls">
      {hosting && <button type="button" className="secondary-button" disabled={busy || working}
        onClick={() => { setJob("create"); setReply(null); setError(""); }}>Create encrypted backup</button>}
      <button type="button" className="secondary-button" disabled={busy || working}
        onClick={() => { setJob("verify"); setReply(null); setError(""); }}>Verify backup</button>
      <button type="button" className="secondary-button" disabled={busy || working}
        onClick={() => { setJob("stage"); setReply(null); setError(""); }}>Prepare recovery</button>
    </div>
    {job && <form key={job} className="office-form" onSubmit={(event) => void submit(event)}>
      <fieldset disabled={working || busy}>
        <legend>{job === "create" ? "Create backup" : job === "stage" ? "Prepare recovery" : "Verify backup"}</legend>
        {job === "create" && <p className="helper-note">Use a separate backup passphrase. You will need it to verify or recover this file.</p>}
        {job === "stage" && <p className="helper-note">Veil creates a new recovery folder inside the folder you choose. Your active Office stays separate.</p>}
        <label>Backup passphrase<input name="passphrase" type="password" required minLength={job === "create" ? 12 : undefined}
          maxLength={256} autoComplete={job === "create" ? "new-password" : "off"} /></label>
        {job === "create" && <label>Confirm backup passphrase<input name="confirm" type="password" required
          minLength={12} maxLength={256} autoComplete="new-password" /></label>}
        <div className="office-controls">
          <button type="submit" className="primary">{job === "create" ? "Choose destination" : "Choose backup file"}</button>
          <button type="button" className="secondary-button" onClick={() => setJob(null)}>Close</button>
        </div>
      </fieldset>
    </form>}
    {working && <div className="office-controls"><p role="status">{cancelling ? "Cancelling backup operation…" : "Working on backup…"}</p>
      <button type="button" className="secondary-button" disabled={cancelling} onClick={() => void cancel()}>Cancel operation</button>
    </div>}
    {error && <p className="error" role="alert">{error}</p>}
    {reply?.result === "saved" && <p role="status">Encrypted Office backup saved.</p>}
    {reply?.result === "verified" && <div role="status">
      <p>Backup verified for {reply.verification.office}.</p>
      {reply.verification.staged_directory && <label>Recovery folder<input readOnly value={reply.verification.staged_directory} /></label>}
    </div>}
  </section>;
}
