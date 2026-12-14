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
  const source = "🧪 Mira Vale met Jules Vale.\nMira Vale returned the blue ledger.";
  window.fixture = { source, exports, records };
  window.confirm = () => true;
  const metadata = { currentWindow: { label: "main" }, currentWebview: { label: "main" } };
  window.__TAURI_INTERNALS__ = { metadata, transformCallback: () => 1, invoke: async (cmd, args) => {
    if (cmd === "office_action") return { mode: "personal" };
    if (cmd === "vault_status") return { unlocked: true, exists: true };
    if (cmd === "list_projects") return [{ id: "default", name: "General", documents: records.size, identities: 2 }];
    if (cmd === "list_vault_records") return [...records.values()].reverse();
    if (cmd.startsWith("list_")) return [];
    if (cmd === "engine_status") return { state: "ready", snapshot: {
      active_profile: "fiction", custom_categories: [],
      models: [], catalog: [], algorithms: [],
      profiles: [{ id: "fiction", name: "Fictional profile", languages: ["en"], steps: [] }],
    } };
    if (cmd === "detect_with_rules") {
      return { detections: [...args.text.matchAll(/Mira Vale|Jules Vale/g)].map(hit => {
        const start = Array.from(args.text.slice(0, hit.index)).length;
        return { start, end: start + hit[0].length, text: hit[0], entity_type: "PERSON", confidence: .9 };
      }) };
    }
    if (cmd === "invalidate_review_export") return 1;
    if (cmd === "process_reviewed_text") {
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
      const record = { id: args.operationId, mode: args.mode, count: items.length, text, replacements };
      if (args.mode === "pseudonymize") records.set(record.id, record);
      return record;
    }
    if (cmd === "export_processed_text") {
      exports.push({ format: args.format, id: args.recordId, text: records.get(args.recordId).text });
      return true;
    }
    if (cmd === "restore_vault_record" && records.has(args.id)) return source;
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

  await command("browsingContext.navigate", { context, url: appUrl, wait: "complete" });
  await command("browsingContext.setViewport", { context, viewport: { width: 1180, height: 860 } });
  await until("document.querySelector('nav button') !== null");
  await evaluate(`window.q = selector => document.querySelector(selector);
    window.clickText = (scope, value) => {
      const button = [...document.querySelectorAll(scope + " button")].find(el =>
        el.getClientRects().length && !el.disabled && el.textContent.trim() === value);
      button?.click();
      return !!button;
    };
    window.fill = (selector, value) => {
      const input = q(selector);
      const prototype = input.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, "value").set.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };
    window.key = (selector, value) => q(selector).dispatchEvent(new KeyboardEvent("keydown", { key: value, bubbles: true }));
    window.phraseRange = phrase => {
      const reading = q('[data-pane="original"] .document-reading');
      const walker = document.createTreeWalker(reading, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const start = node.textContent.indexOf(phrase);
        if (start < 0) continue;
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, start + phrase.length);
        return range;
      }
    };
    window.selectPhrase = phrase => {
      const range = phraseRange(phrase);
      window.getSelection().removeAllRanges();
      window.getSelection().addRange(range);
      range.startContainer.parentElement.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
      return true;
    };
    true`);
  await click("Pseudonymize", "nav");
  await evaluate(`fill('[aria-label="Document input"]', fixture.source)`);
  await until(`[...document.querySelectorAll('.detect-toolbar button')].some(el => el.textContent.trim() === 'Detect' && !el.disabled)`);
  await click("Detect", ".detect-toolbar");
  await until(`document.querySelectorAll('[data-pane="original"] .document-highlight.pending').length === 3`);
  await click("Pseudonymize eligible detections", ".processing-options");
  await until(`q('[data-pane="result"] .document-reading')?.textContent.includes("PERSON_002")`);
  assert.equal(await evaluate(`q('[data-pane="original"] .document-reading').textContent === fixture.source`), true);

  await evaluate(`key('[data-pane="original"] [data-occurrence]', "Enter")`);
  await until(`q('#pseudonym-scope')?.textContent.includes('all 2 linked occurrences')`);
  await evaluate(`fill('.document-context input', 'PERSON_002')`);
  await click("Save pseudonym", ".document-context");
  await until(`q('.document-context [role="alert"]')?.textContent.includes('Choose a different pseudonym')`);
  assert.match(await evaluate(`q('[data-pane="result"] .document-reading').textContent`), /PERSON_001 met PERSON_002/);
  await evaluate(`fill('.document-context input', 'Rowan Quinn')`);
  await click("Save pseudonym", ".document-context");
  await until(`q('[data-pane="result"] .document-reading')?.textContent.includes("Rowan Quinn")`);
  assert.equal(await evaluate(`q('[data-pane="result"] .document-reading').textContent`),
    "🧪 Rowan Quinn met PERSON_002.\nRowan Quinn returned the blue ledger.");
  await evaluate(`key('[data-pane="result"] [data-occurrence]', "Enter")`);
  await until(`q('.document-context input')?.value === "Rowan Quinn"`);
  await evaluate(`key('.document-context input', "Escape")`);
  await until("!q('.document-context')");
  assert.equal(await evaluate(`document.activeElement.closest('[data-pane="result"]') !== null`), true);

  await click("Original only", ".document-view-controls");
  assert.equal(await evaluate(`q('[data-pane="result"]').hidden`), true);
  const [from, to] = JSON.parse(await evaluate(`(() => {
    q('[data-pane="original"] .document-reading').scrollIntoView({ block: "center", behavior: "instant" });
    const range = phraseRange("blue ledger");
    return JSON.stringify([true, false].map(start => {
      const edge = range.cloneRange();
      edge.collapse(start);
      const box = edge.getBoundingClientRect();
      return { x: Math.round(box.left), y: Math.round(box.top + box.height / 2) };
    }));
  })()`));
  await command("input.performActions", { context, actions: [{
    type: "pointer", id: "mouse", parameters: { pointerType: "mouse" }, actions: [
      { type: "pointerMove", ...from }, { type: "pointerDown", button: 0 },
      { type: "pointerMove", ...to, duration: 150 }, { type: "pointerUp", button: 0 },
    ],
  }] });
  assert.equal(await evaluate("window.getSelection().toString()"), "blue ledger");
  await click("Add to protection", ".document-workspace-tools");
  await evaluate(`q('.document-context select').value = "INDIRECT_IDENTIFIER";
    q('.document-context select').dispatchEvent(new Event("change", { bubbles: true }));
    fill('.document-context input', "Project Lantern"); true`);
  await click("Add for review", ".document-context");
  await until(`[...document.querySelectorAll('[data-pane="original"] .pending')].some(el => el.textContent === 'blue ledger')`);
  await evaluate(`[...document.querySelectorAll('[data-pane="original"] [data-occurrence]')]
    .find(el => el.textContent === 'blue ledger').click()`);
  await click("Accept", ".document-context");
  await click("Pseudonymize accepted", ".processing-options");
  await click("Pseudonymized only", ".document-view-controls");
  await until(`q('[data-pane="result"] .document-reading')?.textContent.includes('Project Lantern')`);
  assert.equal(await evaluate(`q('[data-pane="original"]').hidden`), true);

  await command("browsingContext.setViewport", { context, viewport: { width: 500, height: 740 } });
  await until(`!q('.document-view-controls').textContent.includes('Both')`);
  await click("Original only", ".document-view-controls");
  assert.ok(await evaluate(`selectPhrase("Mira")`));
  await click("Add to protection", ".document-workspace-tools");
  assert.match(await evaluate(`q('.document-context').textContent`), /overlaps “Mira Vale”/);
  assert.equal(await evaluate(`q('.document-context button[type="submit"]').disabled`), true);
  await click("Close", ".document-context");
  await click("Pseudonymized only", ".document-view-controls");

  for (const [label, format] of [["Export TXT", "txt"], ["Export PDF", "pdf"], ["Export text-derived DOCX", "docx"]]) {
    await click(label, ".processed-output");
    await until(`fixture.exports.some(entry => entry.format === "${format}") && q('.processed-output button').disabled === false`);
    assert.equal(await evaluate(`fixture.exports.find(entry => entry.format === "${format}").text`),
      "🧪 Rowan Quinn met PERSON_002.\nRowan Quinn returned the Project Lantern.");
  }

  await click("Original only", ".document-view-controls");
  assert.ok(await evaluate(`selectPhrase("Mira")`));
  await click("Add to protection", ".document-workspace-tools");
  await evaluate(`q('.document-context select').value = "GIVEN_NAME";
    q('.document-context select').dispatchEvent(new Event("change", { bubbles: true }));
    q('.document-context input[type="checkbox"]').click(); true`);
  await click("Add for review", ".document-context");
  await until(`q('[data-pane="original"] .pending')?.textContent === 'Mira'`);
  await evaluate(`q('[data-pane="original"] .pending').click()`);
  await click("Accept", ".document-context");
  await click("Pseudonymize accepted", ".processing-options");
  await click("Pseudonymized only", ".document-view-controls");
  await until(`q('[data-pane="result"] .document-reading')?.textContent.startsWith("🧪 GIVEN_001 Vale")`);

  await click("Anonymize", "nav");
  await click("Anonymize accepted", ".processing-options");
  await until(`q('textarea[aria-label="Processed text"]')?.value.includes('PERSON_001')`);
  await click("Vault", "nav");
  await until(`q('#vault-tab-history') !== null`);
  await click("Document history", ".vault-view");
  await until(`document.querySelectorAll('.vault-record').length === 4`);
  await click("Restore original", ".vault-record");
  await until(`q('textarea[aria-label="Restored original text"]')?.value === fixture.source`);
  console.log("Document workspace, export routing, history restoration, and Anonymize passed in Firefox with mocked desktop commands.");
} finally {
  if (userContext) await command("browser.removeUserContext", { userContext }).catch(() => {});
  await command("session.end").catch(() => {});
  socket.close();
}
