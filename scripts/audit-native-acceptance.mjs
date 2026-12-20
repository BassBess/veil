import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { join } from "node:path";

// Run against a disposable X11 display, profile, and fictional TXT fixture.
const [application] = process.argv.slice(2);
for (const name of ["XDG_DATA_HOME", "VEIL_SMOKE_FIXTURES", "VEIL_XDOTOOL"]) {
  assert.ok(process.env[name], `Set ${name} to run the isolated native probe`);
}
assert.ok(application, "Supply the absolute path of the test application");
const endpoint = process.env.VEIL_WEBDRIVER ?? "http://127.0.0.1:4444";
const delay = (ms) => new Promise(resolve => setTimeout(resolve, ms));
const scriptBudget = 90_000;
async function request(method, path, body) {
  const response = await fetch(endpoint + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(scriptBudget + 10_000),
  });
  const payload = await response.json();
  if (!response.ok || (payload.value?.error && !Object.hasOwn(payload.value, "ok"))) throw new Error(payload.value?.message ?? `WebDriver request failed with HTTP ${response.status} on ${path.split("/").pop()}`);
  return payload.value;
}
const { sessionId } = await request("POST", "/session", {
  capabilities: { alwaysMatch: { "tauri:options": { application } } },
});
const route = `/session/${sessionId}`;
const script = (source, ...args) => request("POST", route + "/execute/sync", { script: source, args });
const action = (source, ...args) => request("POST", route + "/execute/async", {
  args,
  script: `const done = arguments[arguments.length - 1];
  const args = [...arguments].slice(0, -1);
  const invoke = (name, params = {}) => window.__TAURI_INTERNALS__.invoke(name, params);
  const check = (condition, reason) => { if (!condition) throw Error(reason); };
  (async () => { ${source} })().then(value => done({ ok: true, value }),
    error => done({ok: false, error: typeof error === "object" ? error.message : String(error)}));`,
});
async function checked(source, ...args) {
  const result = await action(source, ...args);
  assert.ok(result.ok, result.error);
  return result.value;
}
function xdo(...args) {
  const result = spawnSync(process.env.VEIL_XDOTOOL, args, { encoding: "utf8", timeout: 5_000 });
  assert.equal(result.status, 0, "X11 dialog input failed");
  return result.stdout.trim();
}

async function enterFilename(windowTitle, path) {
  for (let attempt = 0; attempt < 60; attempt++) {
    const found = spawnSync(process.env.VEIL_XDOTOOL,
      ["search", "--onlyvisible", "--name", windowTitle], { encoding: "utf8", timeout: 5_000 });
    const id = found.stdout.trim().split("\n").at(-1);
    if (found.status === 0 && id) {
      xdo("windowfocus", id);
      xdo("key", "--clearmodifiers", "ctrl+l");
      await delay(150);
      xdo("key", "--clearmodifiers", "ctrl+a");
      xdo("type", "--clearmodifiers", "--delay", "1", "--", path);
      for (let confirm = 0; confirm < 10; confirm++) {
        const visible = spawnSync(process.env.VEIL_XDOTOOL, ["search", "--onlyvisible", "--name", windowTitle],
          {encoding: "utf8", timeout: 5_000});
        if (!visible.stdout.trim().split("\n").includes(id)) return;
        try {
          xdo("windowfocus", id);
          xdo("key", "--clearmodifiers", "Return");
        } catch {
          const remaining = spawnSync(process.env.VEIL_XDOTOOL, ["search", "--onlyvisible", "--name", windowTitle],
            {encoding: "utf8", timeout: 5_000});
          if (!remaining.stdout.trim().split("\n").includes(id)) return;
        }
        await delay(500);
      }
      xdo("key", "--clearmodifiers", "Escape");
      throw Error("The native file dialog did not confirm the fixture path.");
    }
    await delay(150);
  }
  throw Error("Expected native file dialog did not open");
}
async function warning() {
  for (let attempt = 0; attempt < 80; attempt++) {
    const found = spawnSync(process.env.VEIL_XDOTOOL, ["search", "--onlyvisible", "--name", "^Review this copy$"], {encoding:"utf8"});
    if (found.status === 0) return found.stdout.trim().split("\n").at(-1);
    await delay(100);
  }
  throw Error("Expected a new trusted native warning before the save dialog");
}
try {
  await request("POST", route + "/timeouts", {script: 90000});
  for (let attempt = 0; attempt < 60; attempt++) {
    if (await script("return !!(window.__TAURI_INTERNALS__ && document.querySelector('nav'));")) break;
    if (attempt === 59) throw Error("No native workspace");
    await delay(200);
  }
  assert.equal((await checked('return invoke("vault_status");')).exists, false, "Use a new disposable profile");
  const result = await checked(`
    await invoke("unlock_vault", {password: "fictional disposable test passphrase", create: true, useAccount: false});
    const revision = await invoke("invalidate_review_export");
    return invoke("process_reviewed_text", {
      projectId: "default", text: "🧪 Mira Vale met Mira Vale.", mode: "pseudonymize",
      reviewRevision: revision, operationId: crypto.randomUUID(),
      detections: [{id:"first", start:2, end:11, text:"Mira Vale", entity_type:"PERSON"}]
    });
  `);
  assert.equal(result.verification.exact, 1);
  for (const project of [null, "default", "default"]) {
    const pending = checked(`return invoke("export_processed_text", {
      recordId:args[0], historyProject:args[1], format:"txt",
      acknowledgeResidual:true,
    });`, result.id, project);
    const handle = await warning();
    xdo("windowfocus", handle);
    xdo("key", "Escape");
    assert.equal(await pending, "cancelled");
  }
  console.log("Native live export and both history attempts required confirmation and cancelled");
  const input = checked('return invoke("parse_document");');
  await enterFilename("Open|Select|File", join(process.env.VEIL_SMOKE_FIXTURES, "processed.txt"));
  const imported = await input;
  const association = await checked(`return invoke("inspect_imported_restoration", {
    projectId:"default", sourceId:args[0], mode:"exact",
  });`, imported.source_id);
  assert.deepEqual(association.matches, [result.id]);
  const restored = await checked(`
    const params = {projectId:"default", sourceId:args[0], mode:"exact", historyId:args[1]};
    const plan = await invoke("inspect_imported_restoration", params);
    const reviewRevision = await invoke("invalidate_review_export");
    return invoke("restore_imported_project_text", {...params, selected:[0], fingerprint:plan.fingerprint, reviewRevision});
  `, imported.source_id, result.id);
  assert.equal(restored.text, "🧪 Mira Vale met Mira Vale.");
  await checked('return invoke("lock_vault");');
  const locked = await action(`return invoke("export_processed_text", {
    recordId:args[0], historyProject:"default", format:"txt", acknowledgeResidual:true
  });`, result.id);
  assert.equal(locked.ok, false);
  console.log("Native verified association, selected restoration and locked history rejection passed");
} finally {
  await request("DELETE", route);
}
