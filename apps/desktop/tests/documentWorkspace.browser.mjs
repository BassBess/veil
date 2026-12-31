import assert from "node:assert/strict";

const appUrl = process.env.VEIL_BROWSER_TEST_URL ?? "http://127.0.0.1:5178";
const socket = new WebSocket(process.env.VEIL_BROWSER_TEST_BIDI ?? "ws://127.0.0.1:9423/session");
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});
let id = 0;
const requests = new Map();
const errors = [];
socket.addEventListener("message", event => {
  const { id, type, result, message, method, params } = JSON.parse(event.data);
  if (method === "log.entryAdded" && params.level === "error") errors.push(params.text);
  const request = requests.get(id);
  if (!request) return;
  requests.delete(id);
  if (type === "error") request.reject(new Error(message));
  else request.resolve(result);
});
function command(method, params = {}) {
  return new Promise((resolve, reject) => {
    requests.set(++id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params }));
  });
}

function mock() {
  const records = new Map();
  const exports = [];
  const source = "𝄞 Mira Vale met Jules Vale.\nMira Vale returned the blue ledger.\n"
    + Array.from({ length: 65 }, (_, index) => "Fictional note " + index + ".").join("\n");
  let previewId;
  let revision = 0;
  window.fixture = { source, exports, records };
  window.confirm = () => true;
  const metadata = { currentWindow: { label: "main" }, currentWebview: { label: "main" } };
  window.__TAURI_INTERNALS__ = { metadata, transformCallback: () => 1, invoke: async (cmd, args) => {
    if (cmd === "office_action") return { mode: "personal" };
    if (cmd === "vault_status") return { unlocked: true, exists: true };
    if (cmd === "list_projects") return [{ id: "default", name: "General", documents: records.size, identities: 2 }];
    if (cmd === "list_vault_records") return [...records.values()].map(({ id, mode, count }, position) => ({ id, mode, count, position })).reverse();
    if (cmd === "read_vault_record") return records.get(args.id);
    if (cmd.startsWith("list_")) return [];
    if (cmd === "engine_status") return { state: "ready", snapshot: {
      active_profile: "fiction", custom_categories: [],
      models: [{ id: "fiction-model", loaded: true, execution_status: "compatible" }], catalog: [], algorithms: [],
      recommended_profile: { saved_id: "fiction", models: [{ installed_id: "fiction-model" }] },
      profiles: [{ id: "fiction", name: "Fictional profile", languages: ["en"], steps: [] }],
    } };
    if (cmd === "detect_with_rules") {
      return { detections: [...args.text.matchAll(/Mira Vale|Jules Vale/g)].map(hit => {
        const start = Array.from(args.text.slice(0, hit.index)).length;
        return { start, end: start + hit[0].length, text: hit[0], entity_type: "PERSON", confidence: .9 };
      }) };
    }
    if (cmd === "parse_document" && window.fixture.failImport) throw Error("Cannot open this file.");
    if (cmd === "parse_document") return {
      text: "[PERSON_001]", name: "fictional.txt", file_type: "txt",
      source_id: "fictional-restoration", warnings: [],
    };
    if (cmd === "inspect_imported_restoration") return new Promise(resolve => {
      window.fixture.finishRestoration = () => resolve({ matches: ["late-record"], occurrences: [], unmatched: 0 });
    });
    if (cmd === "invalidate_review_export") {
      if (!args?.recordId || args.recordId === previewId) {
        previewId = undefined;
        revision++;
      }
      return revision;
    }
    if (cmd === "process_reviewed_text") {
      if (args.reviewRevision !== revision) throw Error("The review changed.");
      const originals = Array.from(args.text);
      const items = [...args.detections].sort((a, b) => a.start - b.start);
      const tokenKey = item => item.text;
      const defaults = { "Mira Vale": "PERSON_001", "Jules Vale": "PERSON_002", "blue ledger": "DETAIL_001", Mira: "GIVEN_001" };
      const edits = new Map(items.filter(item => args.pseudonyms?.[item.id]).map(item =>
        [tokenKey(item), args.pseudonyms[item.id]]));
      if (edits.get("Mira Vale") === "PERSON_002") throw Error("Choose a different pseudonym.");
      const replacements = items.map(item => ({ ...item, replacement: edits.get(tokenKey(item)) ?? defaults[item.text] }));
      let cursor = 0;
      let text = "";
      for (const item of replacements) {
        text += originals.slice(cursor, item.start).join("") + item.replacement;
        cursor = item.end;
      }
      text += originals.slice(cursor).join("");
      const record = { id: args.operationId, mode: args.mode, count: items.length, text, replacements,
        source: args.text, verification: { exact: 0, token_matches: 0, offsets_utf8: [] } };
      previewId = record.id;
      if (args.mode === "pseudonymize") records.set(record.id, record);
      return record;
    }
    if (cmd === "export_processed_text") {
      if (!args.historyProject && previewId !== args.recordId) throw Error("The review changed.");
      const outcome = window.fixture.exportOutcome ?? "saved";
      if (outcome !== "cancelled") exports.push({ format: args.format, id: args.recordId, text: records.get(args.recordId).text });
      return outcome;
    }
    if (cmd === "restore_vault_record") return records.get(args.id)?.source;
    if (cmd === "plugin:window|scale_factor") return 1;
    return null;
  } };
  window.__TAURI_EVENT_PLUGIN_INTERNALS__ = { unregisterListener: () => {} };
}

let userContext;
try {
  await command("session.new", { capabilities: {} });
  await command("script.addPreloadScript", { functionDeclaration: mock.toString() });
  ({ userContext } = await command("browser.createUserContext"));
  const { context } = await command("browsingContext.create", { type: "tab", userContext });
  await command("session.subscribe", { events: ["log.entryAdded"], contexts: [context] });
  const target = { context };
  async function evaluate(expression) {
    const result = await command("script.evaluate", { expression, target, awaitPromise: true });
    if (result.type === "exception") throw new Error(`${expression}: ${result.exceptionDetails.text}`);
    return result.result.value;
  }
  async function until(expression) {
    for (let attempt = 0; attempt < 100; attempt++) {
      if (await evaluate(expression)) return;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error("Timed out waiting for " + expression + "\n" + errors.join("\n"));
  }
  async function click(text, scope = "body") {
    assert.ok(await evaluate(`clickText(${JSON.stringify(scope)}, ${JSON.stringify(text)})`), text);
  }

  async function keys(...values) {
    const actions = values.map(value => typeof value === "string"
      ? [{ type: "keyDown", value }, { type: "keyUp", value }]
      : value).flat();
    await command("input.performActions", { context, actions: [{ type: "key", id: "keyboard", actions }] });
  }
  async function shortcut(value) {
    const mac = process.platform === "darwin";
    const modifier = mac ? "\uE03D" : "\uE009";
    // Native textarea redo is Command-Shift-Z on macOS and Ctrl-Y on Windows.
    const action = mac && value === "y"
      ? [{ type: "keyDown", value: "\uE008" }, "z", { type: "keyUp", value: "\uE008" }]
      : [value];
    await keys({ type: "keyDown", value: modifier }, ...action, { type: "keyUp", value: modifier });
  }
  async function pointer(actions) {
    await command("input.performActions", { context, actions: [{
      type: "pointer", id: "mouse", parameters: { pointerType: "mouse" }, actions,
    }] });
  }
  async function firstSourceHighlight() {
    const position = JSON.parse(await evaluate(`(() => {
      const { x, y, width, height } = q('.document-mirror [data-occurrence]').getClientRects()[0];
      return JSON.stringify({ x: Math.round(x + width / 2), y: Math.round(y + height / 2) });
    })()`));
    await pointer([{ type: "pointerMove", ...position }, { type: "pointerDown", button: 0 }, { type: "pointerUp", button: 0 }]);
  }
  async function exportAs(format) {
    await click("Export", ".document-view-bar");
    await evaluate(`{
      const select = q('#export-document-title').closest('dialog').querySelector('select');
      if (select.value !== 'txt') throw Error('Fresh TXT must be the default');
      select.value = ${JSON.stringify(format)};
      select.dispatchEvent(new Event('change', { bubbles: true }));
    }`);
    await click("Save", 'dialog[aria-labelledby="export-document-title"]');
    await until(`fixture.exports.some(entry => entry.format === "${format}") && !q('#export-document-title').closest('dialog').open`);
  }

  await command("browsingContext.navigate", { context, url: appUrl, wait: "complete" });
  await command("browsingContext.setViewport", { context, viewport: { width: 1280, height: 850 } });
  await until("document.querySelector('nav button') !== null");
  await evaluate(`window.q = selector => document.querySelector(selector);
    window.clickText = (scope, value) => {
      const button = [...document.querySelectorAll(scope + " button")].find(el =>
        el.getClientRects().length && !el.disabled &&
        (el.querySelector(".document-review-entry-text") ?? el).textContent.trim() === value);
      button?.click();
      return !!button;
    };
    window.fill = (selector, value) => {
      const input = q(selector);
      const prototype = input.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, "value").set.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };
    window.original = () => q('[aria-label="Original document"]');
    window.result = () => q('[data-pane="result"] .document-reading')?.textContent;
    window.setCaret = (start, end = start) => {
      original().focus();
      original().setSelectionRange(start, end);
    };
    window.phraseRange = phrase => {
      const walker = document.createTreeWalker(q('.document-mirror'), NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const start = node.textContent.indexOf(phrase);
        if (start < 0) continue;
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, start + phrase.length);
        return range;
      }
    };
    true`);

  await click("Pseudonymize", "nav");
  await until("q('.embedded-document').hidden && !!q('#document .document-input textarea')");
  await evaluate(`fill('[aria-label="Document input"]', fixture.source)`);
  await until(`[...document.querySelectorAll('.detect-toolbar button')].some(el => el.textContent.trim() === 'Detect' && !el.disabled)`);
  await evaluate("fixture.failImport = true");
  await click("Upload document", "#document");
  await until(`q('#document [role="alert"]')?.textContent.includes("previous document is still open")`);
  assert.equal(await evaluate(`q('[aria-label="Document input"]').value === fixture.source`), true);
  await evaluate("fixture.failImport = false");
  await click("Detect", ".detect-toolbar");
  await until(`q("#review .detected-text-link") !== null && q(".embedded-document").hidden`);
  await click("Accept all", "#review");
  await click("Pseudonymize", ".processing-options");
  await until(`result()?.includes("PERSON_002")`);
  await until(`q('.document-view-controls [aria-pressed="true"]').textContent === 'Side by side'`);

  await exportAs("txt");
  assert.match(await evaluate(`fixture.exports[0].text`), /PERSON_001 met PERSON_002/);

  assert.ok(await evaluate(`(() => {
    const y = q('.document-action-bar').getBoundingClientRect().top;
    original().scrollTop = original().scrollHeight;
    return original().scrollTop > 0 && q('.document-action-bar').getBoundingClientRect().top === y;
  })()`));
  await until(`q('.document-mirror').scrollTop === original().scrollTop`);
  await evaluate(`original().scrollTop = 0; setCaret(fixture.source.indexOf("."))`);
  await keys("!");
  await until(`original().value.includes("Jules Vale!.") && q('.document-stale') !== null`);
  assert.equal(await evaluate(`original().selectionStart === fixture.source.indexOf(".") + 1
    && document.activeElement === original()
    && document.querySelectorAll('.document-mirror .accepted').length === 3
    && ![...document.querySelectorAll('.document-view-bar button')].some(button => button.textContent === 'Export')
    && fixture.exports.length === 1`), true);
  await shortcut("z");
  await until(`original().value === fixture.source`);
  await shortcut("y");
  await until(`original().value.includes("Jules Vale!.")`);
  await shortcut("z");
  await until(`original().value === fixture.source`);
  await evaluate(`setCaret(fixture.source.indexOf("Jules") + 2)`);
  await keys("x");
  await until(`q('.document-mirror .pending')?.textContent === "Juxles Vale"`);
  assert.equal(await evaluate(`document.querySelectorAll('.document-mirror .accepted').length`), 2);
  await shortcut("z");
  await until(`original().value === fixture.source && q('.document-mirror .pending')?.textContent === 'Jules Vale'`);
  await click("Jules Vale", "#review");
  await click("Accept", ".document-context");
  await click("Pseudonymize", ".processing-options");
  await until(`result()?.includes("PERSON_002") && !q('.document-stale')`);
  await until(`q('#document-review') === null`);
  await firstSourceHighlight();
  await until(`q('#pseudonym-scope')?.textContent.includes('all 2 linked occurrences')`);
  assert.equal(await evaluate(`document.activeElement === original()`), true);
  await evaluate(`fill('.document-context input', 'PERSON_002')`);
  await click("Save pseudonym", ".document-context");
  await until(`q('.document-context [role="alert"]')?.textContent.includes('Choose a different pseudonym')`);
  assert.match(await evaluate(`result()`), /PERSON_001 met PERSON_002/);
  await evaluate(`fill('.document-context input', 'Rowan Quinn')`);
  await click("Save pseudonym", ".document-context");
  await until(`result()?.startsWith("𝄞 Rowan Quinn met PERSON_002.\\nRowan Quinn returned the blue ledger.")`);

  await click("Original", ".document-view-controls");
  const [from, to] = JSON.parse(await evaluate(`(() => {
    const range = phraseRange("blue ledger");
    return JSON.stringify([true, false].map(start => {
      const edge = range.cloneRange();
      edge.collapse(start);
      const box = edge.getBoundingClientRect();
      return { x: Math.round(box.left), y: Math.round(box.top + box.height / 2) };
    }));
  })()`));
  await pointer([{ type: "pointerMove", ...from }, { type: "pointerDown", button: 0 },
    { type: "pointerMove", ...to, duration: 150 }, { type: "pointerUp", button: 0 }]);
  assert.equal(await evaluate(`original().value.slice(original().selectionStart, original().selectionEnd)`), "blue ledger");
  await click("Add to protection", '[data-pane="original"]');
  await evaluate(`q('.document-context select').value = "INDIRECT_IDENTIFIER";
    q('.document-context select').dispatchEvent(new Event("change", { bubbles: true }));
    fill('.document-context input', "Project Lantern"); true`);
  await click("Add for review", ".document-context");
  await until(`q('.document-mirror .pending')?.textContent === 'blue ledger'`);
  await click("Accept", ".document-context");
  await click("Pseudonymize", ".processing-options");
  await until(`result()?.includes("Project Lantern")`);

  await evaluate(`setCaret(fixture.source.indexOf("Mira") + 1)`);
  await shortcut("\uE007");
  await until(`q('.document-context strong')?.textContent === 'Mira Vale' && document.activeElement.textContent === 'Close'`);
  await evaluate(`fill('#review .review-toolbar input', 'Mira Vale')`);
  await click("Pseudonymized", ".document-view-controls");
  await until(`q('[data-pane="original"]').hidden && !q('.document-context') && !q('#document-review .review-toolbar')`);
  assert.equal(await evaluate(`!q("#document").getClientRects().length && !q("#review").getClientRects().length`), true);
  assert.equal(await evaluate(`!q('#document-review').textContent.includes('Mira Vale')
    && !q('#document-review').textContent.includes('Jules Vale')
    && !q('#document-review').textContent.includes('blue ledger')
    && original().selectionStart === original().selectionEnd`), true);
  await click("Rowan Quinn", ".document-result-review");
  await until(`q('.document-context input')?.value === "Rowan Quinn"`);
  assert.match(await evaluate(`q('.document-context').textContent`), /all 2 linked occurrences/);
  assert.doesNotMatch(await evaluate(`q('.document-context').textContent`), /Mira Vale|Jules Vale|blue ledger/);
  await keys("\uE00C");
  await until(`!q('.document-context')`);
  await click("Rowan Quinn", ".document-result-review");
  await evaluate(`fill('.document-context input', "Robin Quill")`);
  await click("Save pseudonym", ".document-context");
  await until(`result()?.match(/Robin Quill/g)?.length === 2 && result()?.includes("PERSON_002")`);

  await command("browsingContext.setViewport", { context, viewport: { width: 500, height: 740 } });
  await until(`q('.document-view-controls').textContent.includes('Side by side')`);
  await click("Original", ".document-view-controls");
  await evaluate(`original().scrollTop = original().scrollHeight`);
  await click("Mira Vale", "#review");
  await until(`q('.document-context strong')?.textContent === 'Mira Vale'`);
  assert.equal(await evaluate(`(() => {
    const mark = q('.document-mirror [data-current="true"]').getClientRects()[0];
    return mark.top >= original().getBoundingClientRect().top
      && mark.bottom <= original().getBoundingClientRect().bottom;
  })()`), true);
  await evaluate(`setCaret(fixture.source.indexOf("Mira"), fixture.source.indexOf("Mira") + 4)`);
  await shortcut("\uE007");
  await until(`q('.document-context')?.textContent.includes('overlaps “Mira Vale”')`);
  assert.equal(await evaluate(`q('.document-context button[type="submit"]').disabled`), true);
  await click("Pseudonymized", ".document-view-controls");
  await until(`!q('.document-context') && q('[data-pane="original"]').hidden`);
  assert.equal(await evaluate(`!q('#document-review').textContent.includes('Mira Vale')`), true);
  await click("Close review", ".document-review");
  await click("Review", ".document-review-actions");
  assert.equal(await evaluate(`document.activeElement.textContent`), "Close review");
  await click("Close review", ".document-review");
  for (const format of ["txt", "pdf", "docx"]) {
    await exportAs(format);
    assert.match(await evaluate(`fixture.exports.filter(entry => entry.format === "${format}").at(-1).text`),
      /Robin Quill met PERSON_002[.]\nRobin Quill returned the Project Lantern[.]/);
  }

  for (const [outcome, message, saved] of [
    ["cancelled", "Export cancelled.", 0],
    ["saved_open_failed", "File saved. Veil could not open it automatically.", 1],
    ["saved_sync_failed", "File saved, but Veil could not sync the destination folder.", 1],
  ]) {
    const before = await evaluate("fixture.exports.length");
    await evaluate(`fixture.exportOutcome = ${JSON.stringify(outcome)}`);
    await exportAs("txt");
    await until(`q('.document-action-status[role=status]')?.textContent === ${JSON.stringify(message)}`);
    assert.equal(await evaluate("fixture.exports.length"), before + saved);
  }
  await evaluate("delete fixture.exportOutcome");

  await click("Original", ".document-view-controls");
  await evaluate(`setCaret(fixture.source.indexOf("Mira"), fixture.source.indexOf("Mira") + 4)`);
  await shortcut("\uE007");
  await until(`q('.document-context')?.textContent.includes('overlaps “Mira Vale”')`);
  await evaluate(`q('.document-context select').value = "GIVEN_NAME";
    q('.document-context select').dispatchEvent(new Event("change", { bubbles: true }));
    q('.document-context input[type="checkbox"]').click(); true`);
  await click("Add for review", ".document-context");
  await until(`q('.document-mirror .pending')?.textContent === "Mira"`);
  await click("Accept", ".document-context");
  await click("Pseudonymize", ".processing-options");
  await until("!!q('.document-reading')");
  await click("Pseudonymized", ".document-view-controls");
  await until(`result()?.startsWith("𝄞 GIVEN_001 Vale met PERSON_002.")`);

  await click("Anonymize", "nav");
  await click("Anonymize", ".processing-options");
  await until(`q('[aria-label="Anonymized document"]')?.textContent.includes('PERSON_001')`);
  await click("Vault", "nav");
  await until(`q('#vault-tab-history') !== null`);
  await click("Document history", ".vault-view");
  await until(`document.querySelectorAll('.vault-record').length === fixture.records.size`);
  assert.equal(await evaluate(`document.querySelectorAll('.vault-record[open]').length`), 0);
  await evaluate(`[...document.querySelectorAll('.vault-record')].at(-1).querySelector('summary').click()`);
  await until(`!!q('.vault-record[open] .vault-record-preview')`);
  await click("Restore original", ".vault-record[open]");
  await until(`q('textarea[aria-label="Restored original text"]')?.value === fixture.source`);
  await click("Pseudonymize", "nav");
  await evaluate(`fill('[aria-label="Document input"]', '🧪 Mira Vale Mira Vale')`);
  await click("Detect", ".detect-toolbar");
  await until("q('#review button[aria-label=\"Reject Mira Vale\"]') !== null");
  await click("Accept all", "#review");
  await evaluate(`q('#review button[aria-label="Reject Mira Vale"]').click()`);
  await evaluate(`{
    const input = q('[aria-label="Document input"]');
    input.focus();
    input.setSelectionRange(3, 13);
  }`);
  await keys("\uE003");
  await until(`q('[aria-label="Document input"]').value === '🧪 Mira Vale'`);
  await click("Pseudonymize", ".processing-options");
  await until(`result()?.trim() === '🧪 PERSON_001'`);
  await click("Vault", "nav");
  await click("Restore from file", ".vault-view");
  await click("Open file", "#vault-panel-restore");
  await click("Find exact history matches", "#vault-panel-restore");
  await until("typeof fixture.finishRestoration === 'function'");
  await click("Cancel search", "#vault-panel-restore");
  await evaluate("fixture.finishRestoration()");
  await until("q('#vault-panel-restore').textContent.includes('Restoration search cancelled.')");
  await until("[...q('#vault-panel-restore').querySelectorAll('button')].some(button => button.textContent === 'Find exact history matches' && !button.disabled)");
  assert.ok(await evaluate("!q('#vault-panel-restore').textContent.includes('late-rec')"));
  console.log("Document editor, repeated occurrence decisions, undo, exports, history and stale search cancellation passed in Firefox with mocked desktop commands.");
} finally {
  if (userContext) await command("browser.removeUserContext", { userContext }).catch(() => {});
  await command("session.end").catch(() => {});
  socket.close();
}
