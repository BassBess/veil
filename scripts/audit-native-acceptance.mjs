import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFile, writeFile } from "node:fs/promises";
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
async function warning(title = "^Review this copy$") {
  for (let attempt = 0; attempt < 80; attempt++) {
    const found = spawnSync(process.env.VEIL_XDOTOOL, ["search", "--onlyvisible", "--name", title], {encoding:"utf8"});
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
  const history = await checked('return invoke("read_vault_record", {projectId:"default", id:args[0]});', result.id);
  assert.equal(history.text, result.text);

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
  const office = await checked('return invoke("office_action", {action:{action:"status"}});');
  assert.equal(office.can_host, false);
  assert.equal(office.device_access, false);
  await checked(`
    await invoke("unlock_vault", {password: "fictional disposable test passphrase", create:false, useAccount:false});
    const text = "🧪 Mira Vale and mira vale";
    const scoped = await invoke("find_vault_matches", {projectId:"default", text, categories:["PERSON"]});
    check(scoped.matches.length === 1 && scoped.matches[0].start === 2, "Unexpected literal Vault matches");
    const other = await invoke("create_project", {name:"Fictional other project"});
    const isolated = await invoke("find_vault_matches", {projectId:other, text, categories:["PERSON"]});
    check(isolated.matches.length === 0, "Vault matching crossed projects");
    let rejected = false;
    try { await invoke("reset_vault", {confirmation:""}); } catch { rejected = true; }
    check(rejected, "Reset requires the exact confirmation");
    check((await invoke("list_vault_records", {projectId:"default"})).length === 1, "Cancelled reset removed history");
    check(await invoke("reset_vault", {confirmation:"RESET VAULT"}), "Unexpected durability warning");
    check((await invoke("list_vault_records", {projectId:"default"})).length === 0, "Reset left active history");
  `);
  await script("document.querySelector('.nav-office-tab').click();");
  for (let attempt = 0; attempt < 60 && !await script("return !!document.querySelector('.office-choices');"); attempt++) await delay(100);
  assert.ok(await script(`
    const choices = document.querySelector('.office-choices');
    return choices && choices.textContent.includes('Hosting and preparing recovery require Windows or macOS')
      && [...choices.querySelectorAll('button')].map(button => button.textContent.trim()).join('') === 'Join an Office';
  `));
  await script(`
    [...document.querySelectorAll('main button')].find(button => button.textContent.trim() === 'Backups and recovery').click();
  `);
  assert.deepEqual(await script(`
    return [...document.querySelectorAll('.office-start-recovery button')].map(button => button.textContent.trim());
  `), ["Back", "Verify backup"]);
  await script("document.querySelector('.nav-office-return button').click();");
  for (let attempt = 0; attempt < 60 && !await script("return !!document.querySelector('nav button[value=Settings]');"); attempt++) await delay(100);
  console.log("Native Linux Office entry, disposable reset and project-scoped Vault matching passed");
  if (process.env.VEIL_AUDIT_FAILING_OPENER) {
    const processed = await checked(`
      const revision = await invoke("invalidate_review_export");
      return invoke("process_reviewed_text", {text: "Fictional Casey", mode:"anonymize", reviewRevision:revision,
        detections:[{id:"casey", entity_type:"PERSON", text:"Casey", start:10, end:15}]});
    `);
    const savedPath = join(process.env.VEIL_SMOKE_FIXTURES, "saved-opener-failed.txt");
    const save = checked('return invoke("export_processed_text", {recordId:args[0], format:"txt", openAfterSave:true});', processed.id);
    await enterFilename("Save|File", savedPath);
    assert.equal(await save, "saved_open_failed");
    assert.equal(await readFile(savedPath, "utf8"), processed.text);
    console.log("Native save persisted the reviewed text and reported an opener failure");
  }
  await request("POST", route + "/window/rect", { width: 850, height: 600 });
  await script("document.querySelector('nav button[value=Settings]').click();");
  await delay(150);
  await script(`
    document.querySelector('#settings-tab-language').click();
    const field = document.querySelector('#settings-panel-language select');
    field.value = 'fr';
    field.dispatchEvent(new Event('change', { bubbles: true }));
  `);
  await delay(200);
  const layout = await script(`
    const nav = document.querySelector('nav');
    return { lang: document.documentElement.lang, settings: nav.querySelector('button[value=Settings]').textContent.trim(),
      viewport: [innerWidth, innerHeight], nav: [nav.clientWidth, nav.scrollWidth],
      visible: [...nav.querySelectorAll('button')].every(button => {const r=button.getBoundingClientRect();
        return r.width > 0 && r.left >= 0 && r.right <= innerWidth;}) };
  `);
  assert.equal(layout.lang, "fr");
  assert.equal(layout.settings, "Paramètres");
  assert.ok(layout.visible);
  assert.ok(layout.nav[1] <= layout.nav[0] + 1);
  await script("document.querySelector('#settings-tab-language').focus();");
  xdo("key", "--clearmodifiers", "Down");
  await delay(180);
  assert.equal(await script("return document.activeElement.id;"), "settings-tab-documents");
  console.log("French native layout and keyboard", JSON.stringify(layout));

  if (process.env.VEIL_AUDIT_LAYOUT_PDF) {
    const inputPdf = checked('return invoke("parse_document", {interfaceLanguage:"fr"});');
    await enterFilename("^Ouvrir un document$", process.env.VEIL_AUDIT_LAYOUT_PDF);
    const importedPdf = await inputPdf;
    assert.equal(importedPdf.pdf_layout_export, true);
    const processed = await checked(`
      const text = args[0];
      const revision = await invoke("invalidate_review_export");
      const start = text.indexOf("Morgan Example");
      return invoke("process_reviewed_text", {text, mode:"anonymize", reviewRevision:revision,
        detections:[{id:"layout", entity_type:"PERSON", text:"Morgan Example", start, end:start+14}]});
    `, importedPdf.text);
    const params = {sourceId:importedPdf.source_id, recordId:processed.id};
    for (const page of [1, 2, 1]) {
      const raster = await checked('return invoke("preview_processed_pdf_page", {...args[0], page: args[1]});', params, page);
      assert.equal(raster.pages, 2);
      const png = Buffer.from(raster.png, "base64");
      assert.equal(png.subarray(1, 4).toString(), "PNG");
      if (process.env.VEIL_AUDIT_LAYOUT_OUTPUT) await writeFile(join(process.env.VEIL_SMOKE_FIXTURES, `preview-${page}.png`), png);
    }
    const layoutPath = process.env.VEIL_AUDIT_LAYOUT_OUTPUT;
    if (layoutPath) {
      const save = checked('return invoke("export_processed_pdf_layout", {...args[0], interfaceLanguage:"en"});', params);
      xdo("windowfocus", await warning("^PDF with original layout$"));
      xdo("key", "--clearmodifiers", "alt+y");
      await enterFilename("Save|File", layoutPath);
      assert.equal(await save, "saved");
      assert.equal((await readFile(layoutPath)).subarray(0, 5).toString(), "%PDF-");
    }
    await checked('return invoke("invalidate_review_export");');
    assert.equal((await action('return invoke("preview_processed_pdf_page", {...args[0], page: 1});', params)).ok, false);
    console.log("Two native original-layout PDF pages, repeat navigation, and stale preview rejection passed");
  }
  if (process.env.VEIL_AUDIT_ENABLE_TABLE_FORMATS === "1") {
    for (const format of ["csv", "docx", "xlsx", "pptx"]) {
      const inputPath = join(process.env.VEIL_SMOKE_FIXTURES, `scope-input.${format}`);
      const outputPath = join(process.env.VEIL_SMOKE_FIXTURES, `scope-saved.${format}`);
      const originalBytes = await readFile(inputPath);
      const picking = checked('return invoke("parse_document", {interfaceLanguage:"en"});');
      await enterFilename("^Open document$", inputPath);
      const imported = await picking;
      const reviewed = await checked(`
        const text = args[0];
        const value = "Morgan Example";
        const start = Array.from(text.slice(0, text.indexOf(value))).length;
        const reviewRevision = await invoke("invalidate_review_export");
        return invoke("process_reviewed_text", {projectId:"default", text, mode:"pseudonymize",
          operationId:crypto.randomUUID(), reviewRevision,
          detections:[{id:"format", entity_type:"PERSON", text:value, start, end:start+value.length}]});
      `, imported.text);
      const saving = checked(`return invoke(args[0], {
        format:args[1], sourceId:args[2], recordId:args[3], interfaceLanguage:"en",
      });`, format === "docx" ? "export_processed_docx" : "export_processed_native",
        format, imported.source_id, reviewed.id);
      if (format !== "csv") {
        xdo("windowfocus", await warning("^Formatting-preserving copy$"));
        xdo("key", "--clearmodifiers", "alt+y");
      }
      await enterFilename("Save|File", outputPath);
      assert.equal(await saving, "saved");
      assert.deepEqual(await readFile(inputPath), originalBytes);
      const reopening = checked('return invoke("parse_document", {interfaceLanguage:"en"});');
      await enterFilename("^Open document$", outputPath);
      const saved = await reopening;
      assert.equal(saved.text, reviewed.text);
      const restored = await checked(`
        const plan = { projectId:"default", sourceId:args[0], mode:"exact", historyId:args[1] };
        const info = await invoke("inspect_imported_restoration",plan);
        check(info.occurrences.length === 1,"Cannot verify the saved copy against history");
        return invoke("restore_imported_project_text", {...plan, selected:[0], fingerprint:info.fingerprint,
          reviewRevision:await invoke("invalidate_review_export")});
      `, saved.source_id, reviewed.id);
      assert.equal(restored.text, imported.text);
      console.log(`Native ${format.toUpperCase()} import, preserved-format save, and exact history restoration passed`);
    }
  }
} finally {
  await request("DELETE", route);
}
