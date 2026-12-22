import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const [port, processId, scratch, scenario] = process.argv.slice(2);
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const settings = join(scratch, "fixture-record.json");
const passphrase = "fictional Windows CI vault only";
const originalPath = join(scratch, "Dossier fictif été.docx");
const prefix = `http://127.0.0.1:${port}`;

let page;
for (let attempt = 0; attempt < 50; attempt++) {
  try {
    const response = await fetch(prefix + "/json/list", { signal: AbortSignal.timeout(1000) });
    const targets = await response.json();
    page = targets.find(target => target.type === "page" && target.url.includes("tauri.localhost"));
    if (page) break;
  } catch {
    // The target is created when WebView2 mounts the packaged frontend.
  }
  await delay(400);
}
if (!page) {
  console.log("WebView2 debugging target was unavailable on this runner.");
  process.exit(77);
}

const socket = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});
let sequence = 0;
const requests = new Map();
socket.addEventListener("message", ({ data }) => {
  const message = JSON.parse(data);
  if (requests.has(message.id)) {
    requests.get(message.id)(message);
    requests.delete(message.id);
  }
});
const cdp = async (method, params = {}) => {
  const id = ++sequence;
  const response = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      requests.delete(id);
      reject(new Error(`WebView2 request timed out for ${method}`));
    }, 185_000);
    requests.set(id, message => {
      clearTimeout(timer);
      resolve(message);
    });
    socket.send(JSON.stringify({ id, method, params }));
  });
  assert.ok(!response.error, `WebView2 protocol error for ${method}`);
  return response.result;
};
const evaluate = async (expression, wait = true) => {
  const result = await cdp("Runtime.evaluate", { expression, awaitPromise: wait, returnByValue: true });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
  }
  return result.result.value;
};
const invoke = (name, parameters = {}) =>
  evaluate(`window.__TAURI_INTERNALS__.invoke(${JSON.stringify(name)}, ${JSON.stringify(parameters)})`);
async function until(expression, explanation, attempts = 100) {
  for (let index = 0; index < attempts; index++) {
    const result = await evaluate(expression);
    if (result) return result;
    await delay(250);
  }
  throw new Error(explanation);
}

async function clickLabel(label, selector = "button") {
  const coordinates = await until(`(() => {
    const item = [...document.querySelectorAll(${JSON.stringify(selector)})].find(
      el => el.textContent.trim() === ${JSON.stringify(label)} && !el.disabled && el.getClientRects().length);
    if (!item) return null;
    item.scrollIntoView({block:"center", behavior:"instant"});
    const rect = item.getBoundingClientRect();
    const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    return item.contains(document.elementFromPoint(x, y)) ? {x, y} : null;
  })()`, `Could not reach the ${label} control`);
  for (const type of ["mousePressed", "mouseReleased"]) {
    await cdp("Input.dispatchMouseEvent", { ...coordinates, type, button: "left", clickCount: 1 });
  }
}

function dialog(action, filePath = "") {
  return new Promise((resolve, reject) => {
    const script = fileURLToPath(new URL("./windows-dialog.ps1", import.meta.url));
    const args = ["-NoProfile", "-File", script, "-ProcessId", processId, "-Action", action];
    if (filePath) args.push("-FilePath", filePath);
    const powershell = join(process.env.SystemRoot, "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
    const child = spawn(powershell, args, { stdio: "inherit", windowsHide: true });
    child.once("error", reject);
    child.once("exit", code => code === 0 ? resolve() : reject(new Error("Native dialog automation failed")));
  });
}

try {
  await until("!!(window.__TAURI_INTERNALS__ && document.querySelector('nav'))", "Veil did not mount");
  const status = await until(`window.__TAURI_INTERNALS__.invoke("engine_status")
    .then(response => response.state === "ready" && response.snapshot)`, "Native engine status did not become ready");
  assert.ok(status.active_profile && status.active_profile === status.recommended_profile.saved_id);
  assert.equal(status.models.filter(model => model.active && model.artifact_status === "present").length, 2);
  console.log("PASS native WebView2 mounted and Tauri reported the active recommended profile with both artifacts");

  if (scenario === "restart") {
    const record = JSON.parse(readFileSync(settings));
    assert.equal(status.active_profile, record.profile);
    await invoke("unlock_vault", { password: passphrase, create: false, useAccount: false });
    assert.equal(await invoke("restore_vault_record", { id: record.id }), record.source);
    console.log("PASS restarted desktop retained the selected model profile and exactly restored the persisted Vault record");
  } else {
    await clickLabel("Settings", "nav button");
    await clickLabel("Language", "#settings-tab-language");
    await clickLabel("Anonymize", "nav button");
    const replacing = await evaluate('!![...document.querySelectorAll("button")].find(button => button.textContent.trim() === "Replace document" && button.getClientRects().length)');
    await clickLabel(replacing ? "Replace document" : "Upload document");
    await dialog("file", originalPath);
    const source = await until(`document.querySelector('[aria-label="Document input"]')?.value.includes('jean@example.com')
        && document.querySelector('[aria-label="Document input"]').value`, "The French DOCX did not load");
    console.log("PASS native WebView navigation and Windows file picker imported a fictional French DOCX");
    await evaluate(`(() => {
      const language = document.querySelector('[aria-label="Document language"]');
      language.value = "fr";
      language.dispatchEvent(new Event("change", { bubbles: true }));
    })()`);
    await clickLabel("Detect", ".detect-button");
    await until(`(() => {
      const error = [...document.querySelectorAll('[role="alert"]')].find(item => item.textContent.startsWith("Detection failed"));
      if (error) throw Error(error.textContent);
      return !!document.querySelector('[aria-label="Accept jean@example.com"]');
    })()`, "French native detection did not furnish the expected review action", 400);
    await clickLabel("Accept", '[aria-label="Accept jean@example.com"]');
    if (await evaluate('!![...document.querySelectorAll(".processing-options button")].find(button => button.textContent.trim() === "Process accepted only")')) {
      await clickLabel("Process accepted only", ".processing-options button");
    } else {
      await clickLabel("Anonymize", ".processing-options button");
    }
    const protectedText = await until(`document.querySelector('[data-pane="result"] .document-reading')?.textContent`, "Review did not yield output");
    assert.match(protectedText, /EMAIL_001/);
    assert.ok(!protectedText.includes("jean@example.com"));
    console.log("PASS native Detect, review and anonymization controls replaced the accepted occurrence");

    for (const [format, filename] of [["pdf", "Protégé.pdf"], ["docx", "Protégé.docx"]]) {
      await clickLabel("Export", ".document-workspace button");
      await evaluate(`(() => {
        const format = document.querySelector('dialog[open] select[name="format"]');
        format.value = ${JSON.stringify(format)};
        format.dispatchEvent(new Event("change", { bubbles: true }));
      })()`);
      await clickLabel("Save", "dialog[open] button");
      await dialog("file", join(scratch, filename));
      await until(`document.querySelector('.document-action-status')?.textContent === "File saved."`,
        "Native export did not report success", 80);
    }
    console.log("PASS native PDF and DOCX export completed through Windows save dialogs");

    await invoke("unlock_vault", { password: passphrase, create: true, useAccount: false });
    const email = "jean@example.com";
    const start = Array.from(source.slice(0, source.indexOf(email))).length;
    const revision = await invoke("invalidate_review_export");
    const record = await invoke("process_reviewed_text", {
      text: source, detections: [{ id: "synthetic-email", entity_type: "EMAIL_ADDRESS", text: email, start, end: start + email.length }],
      mode: "pseudonymize", reviewRevision: revision,
    });
    assert.match(record.text, /EMAIL_001/);
    assert.equal(await invoke("restore_vault_record", { id: record.id }), source);
    await invoke("verify_vault_integrity");
    await invoke("lock_vault");
    writeFileSync(settings, JSON.stringify({ id: record.id, source, profile: status.active_profile }));
    console.log("PASS native Vault command path pseudonymized, restored and verified the synthetic record");
  }
} finally {
  socket.close();
}
