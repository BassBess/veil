import assert from 'node:assert/strict';

const appUrl = process.env.VEIL_BROWSER_TEST_URL || "http://127.0.0.1:5178";
const socket = new WebSocket(process.env.VEIL_BROWSER_TEST_BIDI || "ws://127.0.0.1:9423/session");
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});
let id = 0;
const pending = new Map();
socket.addEventListener("message", event => {
  const response = JSON.parse(event.data);
  const callbacks = pending.get(response.id);
  if (!callbacks) return;
  pending.delete(response.id);
  if (response.type === "error") callbacks[1](Error(response.message));
  else callbacks[0](response.result);
});
function command(method, params = {}) {
  return new Promise((resolve, reject) => {
    pending.set(++id, [resolve, error => reject(Error(method + ": " + error.message))]);
    socket.send(JSON.stringify({ id, method, params }));
  });
}

function mock() {
  let job = null;
  let active = null;
  let generation = 0;
  let savedProfile = null;
  let vaultUnlocked = true;
  const phrases = { default: [{ phrase: "Initial phrase", entity_type: "INDIRECT_IDENTIFIER" }],
    second: [{ phrase: "Second project phrase", entity_type: "INDIRECT_IDENTIFIER" }] };
  const fixtureProfile = { id: "fixture-profile", name: "Fictional profile", schema: 1,
    policy: "static", languages: ["en"], steps: [], budget: {}, legacy_nlp: false };
  window.veilTest = { polls: 0, statusReads: 0, calls: [], finish: () => { job = { ...job, status: "finished" }; } };
  window.confirm = () => { window.veilTest.confirmed++; return false; };
  window.veilTest.confirmed = 0;
  const metadata = { currentWindow: { label: "main" }, currentWebview: { label: "main" } };
  window.__TAURI_INTERNALS__ = { metadata, transformCallback: () => 1, invoke: async (cmd, args) => {
    window.veilTest.calls.push([cmd, args]);
    if (cmd === "engine_configuration" && args.action === "profile_activate") {
      await new Promise(resolve => setTimeout(resolve, 150));
      if (!window.veilTest.allowActivation) throw new Error("Fictional activation failed");
      active = args.id;
      return active;
    }
    if (cmd === "engine_configuration") {
      if (args.action === "profile_save") {
        savedProfile = { ...args.profile, id: "saved-fixture" };
        return savedProfile;
      }
      if (args.action === "model_configuration") return {
        can_reset: true, categories: ["PASSWORD"],
        adapters: [{ adapter: "fixture", overrides: {}, missing: [],
          groups: [{ label: "PRIVATE_VALUE", automatic: null, suggested: "CUSTOM_PRIVATE_VALUE", reason: "custom" }] }],
      };
    }
    if (cmd === "engine_status") {
      window.veilTest.statusReads++;
      await new Promise(resolve => setTimeout(resolve, 150));
      return { state: "ready", snapshot: {
        models: [{ id: "fixture", name: "Fictional model", size: 10, version: "1",
          configurable: true, adapters: [], files: {} }],
        catalog: [
          { id: "installed-variant", name: "Fictional model", size: 10, revision: "test-1", license: "MIT",
            installed_id: "fixture", languages: ["en"] },
          { id: "gliner-boundary-v1", name: "GLiNER2.5 Multi (experimental)", size: 900000000, revision: "test-2", license: "MIT",
            installed_id: null, languages: ["en", "fr", "es", "ar"], experimental: true },
        ],
        profile_template: { name: "", schema: 1, policy: "static", legacy_nlp: false,
          languages: ["en"], budget: { max_latency_ms: 1750, max_memory_mb: 0, max_invocations: 50 }, steps: [] },
        recommended_profile: { name: "Veil Default", id: "veil.default", version: 1, saved_id: null,
          models: [{ id: "fixture", name: "Verified variant", size: 500, installed_id: null }] },
        profiles: savedProfile ? [fixtureProfile, savedProfile] : [fixtureProfile],
        active_profile: active, custom_categories: ["CUSTOM_CASE_TAG"],
        algorithms: [{ id: "affiliated-roles-v1", name: "Explicit affiliated roles", capabilities: ["span_detection"], experimental: true }],
        last_run: null,
      } };
    }
    if (cmd === "vault_status") return { unlocked: vaultUnlocked, exists: true, code_required: true };
    if (cmd === "lock_vault" || cmd === "unlock_vault") {
      vaultUnlocked = cmd === "unlock_vault";
      return null;
    }
    if (cmd === "list_projects") return [
      { id: "default", name: "Projet Général للتجربة · Etiqueta de prueba · A long fictional label", documents: 1, identities: 0 },
      { id: "second", name: "Second project", documents: 0, identities: 0 },
    ];
    if (cmd === "list_detection_rules") return phrases[args?.projectId ?? "default"];
    if (cmd === "save_detection_rules") { phrases[args.projectId] = args.rules; return null; }
    if (cmd === "list_vault_records") return [{ id: "fixture", mode: "pseudonymize", count: 1, text: "PERSON_001" }];
    if (cmd === "list_vault_occurrences") return { availability: "complete", count: 1, previous: null, next: null,
      items: [{ ordinal: 0, original: "Fictional example", token: "PERSON_001", category: "PERSON",
        historical_mapping_id: "fixture", group_ordinal: null, live_mapping: true }] };
    if (cmd === "preview_vault_restoration") return "Fictional example";
    if (cmd.startsWith("list_")) return [];
    if (cmd === "model_download_status") { window.veilTest.polls++; return job; }
    if (cmd === "start_model_download") {
      await new Promise(resolve => setTimeout(resolve, 200));
      job = { id: "fictional-" + ++generation, status: "running", progress: { file: "fictional.onnx", received: 4, total: 10 } };
      return job;
    }
    if (cmd === "cancel_model_download") { job = { ...job, status: "cancelled" }; return null; }
    if (cmd === "detect_with_rules") return new Promise(resolve => {
      window.veilTest.finishDetection = (detections = []) => resolve({ detections, suppressed: [] });
    });
    if (cmd === "plugin:window|scale_factor") return 1;
    return null;
  } };
  window.__TAURI_EVENT_PLUGIN_INTERNALS__ = { unregisterListener: () => {} };
}

let userContext;
try {
  await command("session.new", { capabilities: { alwaysMatch: { acceptInsecureCerts: false } } });
  await command("script.addPreloadScript", { functionDeclaration: mock.toString() });
  ({ userContext } = await command("browser.createUserContext"));
  const { context } = await command("browsingContext.create", { type: "tab", userContext });
  const target = { context };
  async function evaluate(expression) {
    const answer = await command("script.evaluate", { expression, target, awaitPromise: true });
    if (answer.type === "exception") throw Error(answer.exceptionDetails.text);
    return answer.result.value;
  }
  async function until(expression) {
    for (let tries = 0; tries < 70; tries++) {
      if (await evaluate(expression)) return;
      await new Promise(resolve => setTimeout(resolve, 75));
    }
    throw Error("Timed out waiting for " + expression);
  }
  async function click(selector) {
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  }

  async function verifyProjectScroll() {
    await command("browsingContext.setViewport", { context, viewport: { width: 850, height: 460 } });
    assert.ok(await evaluate(`(async () => {
      const page = document.querySelector('main');
      const bar = page.querySelector('.project-toolbar');
      const selected = bar.querySelector('select').value;
      page.scrollTo({top: 0, behavior: 'instant'});
      const top = bar.getBoundingClientRect().top;
      page.scrollTo({top: 300, behavior: 'instant'});
      const followsPage = page.scrollTop > 0 && Math.abs(top - bar.getBoundingClientRect().top - page.scrollTop) < 2;
      page.scrollTo({top: 0, behavior: 'smooth'});
      for (let attempt = 0; page.scrollTop && attempt < 15; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 40));
      }
      return followsPage && getComputedStyle(bar).position === 'static'
        && Math.abs(bar.getBoundingClientRect().top - top) < 2 && bar.querySelector('select').value === selected;
    })()`));
    await command("browsingContext.setViewport", { context, viewport: { width: 850, height: 680 } });
  }

  await command("browsingContext.navigate", { context, url: appUrl, wait: "complete" });
  await command("browsingContext.setViewport", { context, viewport: { width: 850, height: 680 } });
  await until("document.querySelector('nav button') !== null && localStorage.getItem('veil.detectionCategories.v3') !== null");
  await evaluate(`window.visible = el => !!el && el.getClientRects().length > 0;
    window.findButton = (selector, text) => [...document.querySelectorAll(selector)].find(el => visible(el) && el.textContent.trim() === text);
    window.setValue = (selector, value) => {
      const el=document.querySelector(selector);
      const p=el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(p,"value").set.call(el,value);
      el.dispatchEvent(new Event("input",{bubbles:true}));
    }`);
  assert.equal(await evaluate(`JSON.stringify([...document.querySelectorAll('nav[aria-label="Main navigation"] button')].map(el=>el.textContent.trim()))`),
    '["Anonymize","Pseudonymize","Vault","Settings"]');
  await until("!findButton('.detect-toolbar button','Detect').disabled");
  assert.equal(await evaluate("window.veilTest.statusReads"), 1);
  assert.equal(await evaluate("window.veilTest.polls"), 0);
  await evaluate("findButton('nav button','Pseudonymize').click()");
  await until("visible(document.querySelector('.document-project-toolbar'))");
  assert.equal(await evaluate("document.querySelector('.intro h1').textContent"), "Pseudonymize");
  const selectedBeforeDisclosure = await evaluate("localStorage.getItem('veil.detectionCategories.v3')");
  await click(".category-picker > summary");
  await verifyProjectScroll();
  assert.ok(await evaluate("[...document.querySelectorAll('.category-picker .taxonomy-group')].every(group => !group.open)"));
  await evaluate(`{
    const group = [...document.querySelectorAll('.category-picker .taxonomy-group')].find(item => item.textContent.includes('Custom categories'));
    group.querySelector('summary').click();
    if (!group.open || !group.querySelector('input').checked) throw Error('Custom category is missing or unchecked');
    group.querySelector('summary').click();
  }`);
  assert.equal(await evaluate("localStorage.getItem('veil.detectionCategories.v3')"), selectedBeforeDisclosure);
  await click(".category-picker > summary");
  for (const width of [850, 1180]) {
    await command("browsingContext.setViewport", { context, viewport: { width, height: 680 } });
    assert.equal(await evaluate("getComputedStyle(document.querySelector('.document-project-toolbar')).position"), "static");
    assert.ok(await evaluate("document.documentElement.scrollWidth <= " + width));
  }
  await command("browsingContext.setViewport", { context, viewport: { width: 850, height: 680 } });
  await evaluate(`findButton("nav button", "Settings").click()`);
  await until("visible(document.querySelector('#settings-panel-detection'))");
  await verifyProjectScroll();
  assert.ok(await evaluate(`[...document.querySelectorAll('#settings-panel-detection input[type="checkbox"]')].every(el=>el.checked)`));
  await evaluate(`findButton("#settings-panel-detection .category-actions button","Clear all").click()`);
  await until(`document.querySelector('#settings-panel-detection .category-actions span').textContent.startsWith('0 of')`);
  await evaluate(`findButton('nav button','Anonymize').click()`);
  await until(`findButton('.detect-toolbar button','Detect').disabled`);
  await evaluate(`findButton('nav button','Settings').click()`);
  await click("#settings-panel-detection .taxonomy-group > summary");
  await evaluate(`document.querySelector('#settings-panel-detection label:has(input)').click()`);
  await until(`document.querySelector('#settings-panel-detection .category-actions span').textContent.startsWith('1 of')`);
  await evaluate(`findButton("#settings-panel-detection .category-actions button","Select all").click()`);
  await until(`findButton("#settings-panel-detection .category-actions button","Select all").disabled`);
  await click("#settings-panel-detection .settings-text-link");
  await until("document.querySelector('#settings-panel-phrases textarea')?.value === 'Initial phrase'");
  await evaluate(`{
    const select = document.querySelector('main .project-toolbar select');
    select.value = 'second';
    select.dispatchEvent(new Event('change', {bubbles:true}));
  }`);
  await until("document.querySelector('#settings-panel-phrases textarea')?.value === 'Second project phrase'");
  await evaluate(`setValue('#settings-panel-phrases textarea','Second project edited')`);
  await evaluate("findButton('#settings-panel-phrases button','Save phrases').click()");
  await until("window.veilTest.calls.some(([name,args]) => name === 'save_detection_rules' && args.projectId === 'second' && args.rules[0].phrase === 'Second project edited')");
  await verifyProjectScroll();
  await evaluate(`{
    const select = document.querySelector('main .project-toolbar select');
    select.value = 'default';
    select.dispatchEvent(new Event('change', {bubbles:true}));
  }`);
  await until("document.querySelector('#settings-panel-phrases textarea')?.value === 'Initial phrase'");
  await evaluate(`setValue('#settings-panel-phrases textarea','Edited phrase')`);
  await evaluate(`document.querySelector('#settings-tab-phrases').focus()`);
  await command("input.performActions", { context, actions: [{ type:"key", id:"keyboard",
    actions:[{type:"keyDown",value:"\uE014"},{type:"keyUp",value:"\uE014"}]}] });
  await until("document.activeElement.id === 'settings-tab-inference' && visible(document.querySelector('#inference-panel-profiles'))");
  assert.ok(await evaluate("document.querySelector('#inference-panel-profiles').textContent.includes('Install the missing variants')"));
  assert.ok(await evaluate("!window.veilTest.calls.some(call => call[0] === 'start_model_download')"));
  assert.equal(await evaluate("window.veilTest.statusReads"), 1);
  await evaluate("findButton('.profile-item button','Activate').click()");
  await until("document.querySelector('#inference-panel-profiles [role=alert]')?.textContent.includes('Fictional activation failed')");
  await until("!findButton('.profile-item button','Activate').disabled");
  await evaluate("window.veilTest.allowActivation = true; findButton('.profile-item button','Activate').click()");
  await until("document.querySelector('.active-engine-profile').textContent.includes('Fictional profile')");
  await until("!findButton('#inference-panel-profiles button','Create profile').disabled");
  await evaluate(`findButton('#inference-panel-profiles button','Create profile').click()`);
  await until(`!!document.querySelector('#inference-panel-profiles input[maxlength="80"]')`);
  await evaluate(`setValue('#inference-panel-profiles input[maxlength="80"]','Draft stays')`);
  assert.ok(await evaluate("[...document.querySelectorAll('.profile-form .engine-disclosure')].every(group => !group.open)"));
  await evaluate(`{
    const group = [...document.querySelectorAll('.profile-form details')].find(item => item.textContent.includes('Explicit affiliated roles'));
    group.querySelector('summary').click();
    window.veilRoleGroup = group;
    void 0;
  }`);
  await until("!window.veilRoleGroup.querySelector('input').matches(':disabled')");
  await evaluate("window.veilRoleGroup.querySelector('input').click()");
  await until("window.veilRoleGroup.querySelector('summary').textContent.includes('1 selected')");
  await click("#inference-tab-models");
  assert.ok(await evaluate(`document.querySelector('#inference-panel-models').textContent.includes('GLiNER2.5 Multi')
    && !document.querySelector('#inference-panel-models').textContent.includes('GLiNER2.5 Multi (experimental)')`));
  assert.ok(await evaluate(`[...document.querySelectorAll('#inference-panel-models > details')].some(item =>
    item.querySelector('summary').textContent.includes('Available models · 1') && !item.open)`));
  await click("#inference-panel-models .engine-item summary");
  await evaluate(`findButton('#inference-panel-models button','Configure labels').click()`);
  await until(`visible(document.querySelector('#inference-panel-models .label-editor select'))`);
  await evaluate(`const labelSelect = document.querySelector('#inference-panel-models .label-editor select');
    labelSelect.value = 'PASSWORD';
    labelSelect.dispatchEvent(new Event('change', { bubbles: true }))`);
  await click("#inference-tab-profiles");
  await click("#inference-tab-models");
  assert.equal(await evaluate(`document.querySelector('#inference-panel-models .label-editor select').value`), "PASSWORD");
  await evaluate(`[...document.querySelectorAll('#inference-panel-models summary')].find(item=>item.textContent==='Add a model').click();
    setValue('#inference-panel-models input[maxlength="640"]','fictional/repo')`);
  await until("!findButton('#inference-panel-models button','Download and install').disabled");
  await evaluate(`findButton('#inference-panel-models button','Download and install').click()`);
  await evaluate(`findButton('nav button','Anonymize').click()`);
  const previousPolls = await evaluate("window.veilTest.polls");
  await until(`window.veilTest.polls > ${previousPolls + 1}`);
  await until("window.veilTest.statusReads >= 5");
  const readsBeforeFinish = await evaluate("window.veilTest.statusReads");
  await evaluate("window.veilTest.finish()");
  await evaluate(`findButton('nav button','Settings').click()`);
  await until(`document.querySelector('#inference-panel-models .engine-download-status')?.textContent.includes('Model download complete')`);
  await until("window.veilTest.statusReads === " + (readsBeforeFinish + 1));
  assert.equal(await evaluate(`window.veilTest.calls.find(call=>call[0]==='start_model_download')[1].authorized`), true);
  assert.equal(await evaluate(`document.querySelector('#inference-panel-models input[maxlength="640"]').value`), "fictional/repo");
  await until("!findButton('#inference-panel-models button','Download and install').disabled");
  await evaluate("findButton('#inference-panel-models button','Download and install').click()");
  await until("!!findButton('#inference-panel-models button','Cancel download')");
  await click("#inference-tab-profiles");
  await until("!!findButton('#inference-panel-profiles button','Cancel download')");
  await evaluate("findButton('#inference-panel-profiles button','Cancel download').click()");
  await click("#inference-tab-models");
  await until("document.querySelector('#inference-panel-models .engine-download-status')?.textContent.includes('download cancelled')");
  await click("#inference-tab-profiles");
  assert.equal(await evaluate(`document.querySelector('#inference-panel-profiles input[maxlength="80"]').value`), "Draft stays");
  assert.ok(await evaluate("window.veilRoleGroup.querySelector('input').checked"));
  await until("!findButton('#inference-panel-profiles button','Save profile')?.matches(':disabled')");
  await evaluate("findButton('#inference-panel-profiles button','Save profile').click()");
  await until("window.veilTest.calls.some(call => call[1]?.action === 'profile_save' && call[1].profile.steps.some(step => step.component === 'affiliated-roles-v1'))");
  await until("[...document.querySelectorAll('.profile-item')].some(item => item.textContent.includes('Draft stays'))");
  await click("#settings-tab-data");
  await verifyProjectScroll();
  assert.ok(await evaluate(`visible(findButton('#settings-panel-data button','Reset entire Vault'))`));
  await evaluate(`findButton('#settings-panel-data button','Clear workspace').click();
    findButton('#settings-panel-data button','Clear document history').click()`);
  assert.equal(await evaluate("window.veilTest.confirmed"), 2);
  assert.ok(await evaluate(`!window.veilTest.calls.some(call => call[0] === 'clear_vault_records')`));
  await evaluate(`findButton('#settings-panel-data button','Reset entire Vault').click()`);
  await until(`document.querySelector('dialog[open] input') !== null`);
  await evaluate(`document.querySelector('dialog[open]').close()`);
  await click("#settings-tab-phrases");
  assert.equal(await evaluate(`document.querySelector('#settings-panel-phrases textarea').value`), "Edited phrase");
  await click("#settings-tab-detection");
  await evaluate("document.querySelector('#settings-panel-detection .taxonomy-group').open = true; void 0");
  await evaluate(`document.querySelector('#settings-panel-detection label:has(input)').click()`);
  await evaluate(`findButton('nav button','Anonymize').click()`);
  assert.equal(await evaluate("document.querySelector('.intro h1').textContent"), "Anonymize");
  await until("!findButton('.detect-toolbar button','Detect').disabled");
  await evaluate(`findButton('.detect-toolbar button','Detect').click()`);
  await until("typeof window.veilTest.finishDetection === 'function'");
  await evaluate(`findButton('nav button','Settings').click();`);
  await evaluate(`window.veilTest.finishDetection()`);
  await evaluate(`findButton('nav button','Anonymize').click()`);
  await until("!findButton('.detect-toolbar button','Detect').disabled");
  assert.ok(await evaluate(`!document.querySelector('.empty-results').textContent.includes('in the enabled categories')`));
  await evaluate(`findButton('.detect-toolbar button','Detect').click()`);
  await until(`window.veilTest.calls.filter(call => call[0] === 'detect_with_rules').length === 2`);
  await evaluate(`window.veilTest.finishDetection()`);
  await until(`document.querySelector('.empty-results').textContent.includes('in the enabled categories')`);
  assert.ok(await evaluate(`!window.veilTest.calls.find(call=>call[0]==='detect_with_rules')[1].entities.includes('PERSON')`));
  assert.equal(await evaluate("document.documentElement.scrollWidth"), 850);
  await until("!findButton('.detect-toolbar button','Detect').disabled");
  await evaluate("findButton('.detect-toolbar button','Detect').click()");
  await until("window.veilTest.calls.filter(call => call[0] === 'detect_with_rules').length === 3");
  await evaluate(`{
    const text = "john.smith@example.com";
    const start = document.querySelector('[aria-label="Document input"]').value.indexOf(text);
    window.veilTest.finishDetection([{ text, start, end: start + text.length, entity_type: "EMAIL_ADDRESS", confidence: .99 }]);
  }`);
  await until("document.querySelector('.detection-item .confidence')?.textContent.includes('0.99')");
  for (const width of [850, 1180]) {
    await command("browsingContext.setViewport", { context, viewport: { width, height: 680 } });
    assert.ok(await evaluate(`[...document.querySelectorAll('.detection-item .confidence')].every(score =>
      score.scrollWidth <= score.clientWidth && score.getBoundingClientRect().right <= innerWidth)`));
  }
  await evaluate("findButton('nav button','Vault').click()");
  await click("#vault-tab-history");
  await evaluate("findButton('#vault-panel-history button','View occurrences').click()");
  await until("!!document.querySelector('#vault-panel-history input[type=checkbox]')");
  await click("#vault-panel-history input[type=checkbox]");
  await evaluate("findButton('#vault-panel-history button','Preview restoration (1)').click()");
  await until("document.querySelector('#vault-panel-history textarea')?.value === 'Fictional example'");
  await evaluate("findButton('nav button','Settings').click();");
  await evaluate("findButton('nav button','Vault').click();");
  await until("!document.querySelector('#vault-panel-history textarea')");
  await until("document.querySelector('.vault-reactive.is-open') !== null");
  await evaluate("findButton('button','Lock Vault').click()");
  await until("document.querySelector('.vault-locked .vault-door')?.getAnimations().some(animation => animation.playState === 'running')");
  await until("document.querySelector('.vault-reactive:not(.is-open)') && getComputedStyle(document.querySelector('.vault-reactive .vault-door')).transform === 'none'");
  await until("document.querySelector('.vault-locked .vault-door')?.getAnimations().length === 0");
  await evaluate("findButton('nav button','Anonymize').click()");
  await until("!document.querySelector('.vault-locked')");
  await evaluate("findButton('nav button','Vault').click()");
  assert.ok(await evaluate(`[...document.querySelectorAll('.vault-locked .vault-door, .vault-locked .vault-wheel')]
    .filter(element => getComputedStyle(element).transform === 'none' && getComputedStyle(element).animationName === 'none').length === 2`));
  await evaluate(`setValue('.vault-unlock input[type="password"]','fixture-password');
    findButton('.vault-unlock button','Unlock Vault').click()`);
  await until("document.querySelector('.vault-reactive.is-open') && getComputedStyle(document.querySelector('.vault-reactive .vault-door')).transform !== 'none'");
  await evaluate("findButton('nav button','Anonymize').click()");
  await until("document.querySelector('.vault-reactive:not(.is-open)') && getComputedStyle(document.querySelector('.vault-reactive .vault-door')).transform === 'none'");
  await evaluate("findButton('nav button','Vault').click()");
  await until("document.querySelector('.vault-reactive.is-open') && getComputedStyle(document.querySelector('.vault-reactive .vault-door')).transform !== 'none'");
  console.log("Browser at 850px and 1180px: navigation, categories, profiles, model actions and history passed (mock IPC).");
} finally {
  if (userContext) await command("browser.removeUserContext", { userContext }).catch(() => {});
  await command("session.end").catch(() => {});
  socket.close();
}
