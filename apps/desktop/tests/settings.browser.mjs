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
  const onboarding = location.search.includes("setup-regression");
  const cachedAdvanced = location.search.includes("cached-advanced");
  let active = onboarding && !cachedAdvanced ? null : "fixture-default";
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
    if (onboarding) {
      if (cmd === "installer_setup_choice") return location.search.includes("choice")
        ? { id: cachedAdvanced ? "test-cached" : "test", mode: "advanced", language: "en" } : null;
      if (cmd === "engine_configuration" && args.action === "recommended_downloads")
        return [{ source: "local-test", size: 1234567 }];
      if (cmd === "start_model_download") {
        job = { id: args.source, source: args.source, status: args.source === "local-test" ? "running" : "finished" };
        return job;
      }
      if (cmd === "pause_model_download") { job = { ...job, status: "paused" }; return null; }
      if (cmd === "resume_model_download") { job = { ...job, status: "finished" }; return job; }
      if (cmd === "engine_configuration" && args.action === "profile_activate_recommended") {
        active = "fixture-default";
        return null;
      }
      if (cmd === "engine_configuration" && args.action === "profile_activate_advanced") {
        active = "fixture-advanced";
        return null;
      }
    }
    if (cmd === "runtime_diagnostics") return { schema: 1, platform: "fictional-runtime", verified: args.verify };
    if (cmd === "office_action") {
      const mode = window.veilTest.officeMode || "personal";
      return { mode, can_host:false, device_access:false, fingerprint:"fixture-host",
        identity: mode === "personal" ? null : { username:"casey", display_name:"Casey", role:window.veilTest.officeAdmin ? "admin" : "member", office:"Fictional Office" } };
    }
    if (cmd === "office_detect") return { detections: [
      { text:"Casey", start:10, end:15, entity_type:"PERSON", confidence:0.9 },
    ] };
    if (cmd === "office_workspace") {
      const action = args.action;
      if (action.operation?.action === "settings") return { result:"settings", overview:{
        name:"Fictional Office", database_bytes:2048, document_bytes:512, active_employees:[] } };
      if (action.operation?.action === "activity") return { result:"activity", events:[], next:null };
      const entry = { id:"fixture-document", name:"Fictional document", version:1, revision:1,
        archived:false, original_view:true, original_download:true, processed_view:true, edit:true, uploaded_at:null };
      if (action.operation?.action === "create_shared_project") {
        window.veilTest.project = { ...entry, id:"new-project", name:action.operation.name,
          edit:action.operation.creator_access, original_view:action.operation.creator_access, manage:true };
        return { result:"saved", id:"new-project" };
      }
      if (action.action === "pick_upload") return { result:"upload_selected", name:"Sample.txt",
        source:{ id:"uploaded", revision:1, version:1 } };
      if (window.veilTest.project && action.operation?.action === "project" && action.operation.id === "new-project")
        return { result:"project", item:window.veilTest.project };
      if (action.operation?.action === "browse") return { result:"entries", items:[entry], more:false };
      if (action.operation?.action === "project") return { result:"project", item:entry };
      if (action.action === "read_source") {
        window.veilTest.sourceReads = (window.veilTest.sourceReads || 0) + 1;
        if (window.veilTest.officeStale) return { result:"publication_failed", reason:"source_changed",
          message:"This Office document changed. Refresh its history before reviewing again." };
        return { result:"text", text:"Fictional Casey" };
      }
      if (action.action === "publish_review" && action.preview) return {
        result:"publication_text", text:action.review.mode === "anonymize" ? "[PERSON]" : "Fictional [PERSON_001]", confirmation:"fixture-confirmation", verification:{exact:0, token_matches:0},
      };
      if (action.action === "publish_review") {
        window.veilTest.publishAttempts = (window.veilTest.publishAttempts || 0) + 1;
        if (window.veilTest.publishAttempts === 1) return { result:"publication_failed",
          reason:"outcome_unknown", message:"The Office transfer was interrupted. Retry the same request." };
        return {result:"saved"};
      }
    }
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
          configurable: true, execution_status: "compatible", loaded: true, adapters: [], files: {} }],
        catalog: [
          { id: "installed-variant", name: "Fictional model", size: 10, revision: "test-1", license: "MIT",
            installed_id: "fixture", languages: ["en"] },
          { id: "gliner-boundary-v1", name: "GLiNER2.5 Multi (experimental)", size: 900000000, revision: "test-2", license: "MIT",
            installed_id: null, languages: ["en", "fr", "es", "ar"], experimental: true },
        ],
        profile_template: { name: "", schema: 1, policy: "static", legacy_nlp: false,
          languages: ["en"], budget: { max_latency_ms: 1750, max_memory_mb: 0, max_invocations: 50 }, steps: [] },
        recommended_profile: { name: "Veil Default", id: "veil.default", version: 1, saved_id: "fixture-default",
          models: [{ id: "fixture", name: "Verified variant", size: 500, source: "local-test",
            installed_id: onboarding && !cachedAdvanced ? null : "fixture" }] },
        ...(onboarding ? {
          tracer_pack: { ready: cachedAdvanced, source: "addon", size: 1200000000, runtime_ready: cachedAdvanced,
            runtime_download: cachedAdvanced ? null : { source: "runtime", size: 650000000 } },
          advanced_profile: { active: active === "fixture-advanced", available: cachedAdvanced },
        } : {}),
        profiles: [{ ...fixtureProfile, id: "fixture-default", name: "Default v1" }, fixtureProfile, ...(savedProfile ? [savedProfile] : [])],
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
    if (cmd === "list_vault_records") return args.projectId === "default" ? [{ id: "fixture", mode: "pseudonymize", count: 1, position: 0 }] : [];
    if (cmd === "read_vault_record") return { id: "fixture", mode: "pseudonymize", count: 1, text: "PERSON_001" };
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
      const bar = page.querySelector('.project-toolbar, .document-vault-control');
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
    '["Anonymize","Pseudonymize","Vault","Settings","Office","Help"]');
  await until("!findButton('.detect-toolbar button','Detect').disabled");
  assert.equal(await evaluate("window.veilTest.statusReads"), 1);
  // First launch reads any persisted download ticket. Idle startup must not keep polling.
  assert.ok(await evaluate(`(async () => {
    const startupReads = window.veilTest.polls;
    await new Promise(resolve => setTimeout(resolve, 500));
    return startupReads > 0 && window.veilTest.polls === startupReads
      && !window.veilTest.calls.some(([command]) => command === 'start_model_download');
  })()`));
  await evaluate("findButton('nav button','Pseudonymize').click()");
  await until("visible(document.querySelector('.document-vault-control'))");
  assert.equal(await evaluate("document.querySelector('.intro h1').textContent"), "Pseudonymize");
  const selectedBeforeDisclosure = await evaluate("localStorage.getItem('veil.detectionCategories.v3')");
  await click(".category-picker > summary");
  await verifyProjectScroll();
  await evaluate(`{
    findButton('.category-picker .settings-category-groups button', 'Custom categories').click();
    if (!document.querySelector('.category-picker .settings-category-content input')?.checked) throw Error('Custom category is missing or unchecked');
    findButton('.category-picker .settings-category-groups button', 'Person').click();
  }`);
  assert.equal(await evaluate("localStorage.getItem('veil.detectionCategories.v3')"), selectedBeforeDisclosure);
  await click(".category-picker > summary");
  for (const width of [850, 1180]) {
    await command("browsingContext.setViewport", { context, viewport: { width, height: 680 } });
    assert.equal(await evaluate("getComputedStyle(document.querySelector('.document-vault-control')).position"), "static");
    assert.ok(await evaluate("document.documentElement.scrollWidth <= " + width));
  }
  await command("browsingContext.setViewport", { context, viewport: { width: 850, height: 680 } });
  await evaluate(`findButton("nav button", "Settings").click()`);
  await click("#settings-tab-detection");
  await until("visible(document.querySelector('#settings-panel-detection'))");
  await verifyProjectScroll();
  assert.ok(await evaluate(`[...document.querySelectorAll('#settings-panel-detection input[type="checkbox"]')].every(el=>el.checked)`));
  await evaluate(`findButton("#settings-panel-detection .category-actions button","Clear all").click()`);
  await until(`document.querySelector('#settings-panel-detection .category-actions span').textContent.startsWith('0 of')`);
  await evaluate(`findButton('nav button','Anonymize').click()`);
  await until(`findButton('.detect-toolbar button','Detect').disabled`);
  await evaluate(`findButton('nav button','Settings').click()`);
  await click("#settings-panel-detection .settings-category-groups button");
  await evaluate(`document.querySelector('#settings-panel-detection .settings-category-content label:has(input)').click()`);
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
    actions:[{type:"keyDown",value:"\uE015"},{type:"keyUp",value:"\uE015"}]}] });
  await until("document.activeElement.id === 'settings-tab-security'");
  await click("#settings-tab-developer");
  await click('#settings-panel-developer input[type="checkbox"]:not([role="switch"])');
  await evaluate(`findButton("#settings-panel-developer button", "Generate runtime report").click()`);
  await until(`document.querySelector('#settings-panel-developer textarea[readonly]')?.value.includes('fictional-runtime')`);
  assert.ok(await evaluate(`window.veilTest.calls.some(([cmd, args]) => cmd === 'runtime_diagnostics' && args.verify === true)`));
  await click('#settings-panel-developer [role="switch"]');
  await until("visible(document.querySelector('#inference-panel-profiles'))");
  assert.ok(await evaluate("!window.veilTest.calls.some(call => call[0] === 'start_model_download')"));
  assert.equal(await evaluate("window.veilTest.statusReads"), 1);
  await evaluate("findButton('.profile-item:not(:first-of-type) button','Activate').click()");
  await until("document.querySelector('#inference-panel-profiles [role=alert]')?.textContent.includes('Fictional activation failed')");
  await until("!findButton('.profile-item:not(:first-of-type) button','Activate').disabled");
  await evaluate("window.veilTest.allowActivation = true; findButton('.profile-item:not(:first-of-type) button','Activate').click()");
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
  assert.ok(await evaluate(`[...document.querySelectorAll('#inference-panel-models .model-library-group > h3')].some(item =>
    item.textContent.includes('Available models · 1') && visible(item))`));
  await click("#inference-panel-models .engine-item summary");
  await evaluate(`findButton('#inference-panel-models button','Configure labels').click()`);
  await until(`visible(document.querySelector('#inference-panel-models .label-editor select'))`);
  await evaluate(`const labelSelect = document.querySelector('#inference-panel-models .label-editor select');
    labelSelect.value = 'PASSWORD';
    labelSelect.dispatchEvent(new Event('change', { bubbles: true }))`);
  await click("#inference-tab-profiles");
  await click("#inference-tab-models");
  assert.equal(await evaluate(`document.querySelector('#inference-panel-models .label-editor select').value`), "PASSWORD");
  await evaluate(`setValue('#inference-panel-models input[maxlength="640"]','fictional/repo')`);
  await until("!findButton('#inference-panel-models button','Download and install').disabled");
  await evaluate(`findButton('#inference-panel-models button','Download and install').click()`);
  await evaluate(`findButton('nav button','Anonymize').click()`);
  const previousPolls = await evaluate("window.veilTest.polls");
  await until(`window.veilTest.polls > ${previousPolls + 1}`);
  await until("window.veilTest.statusReads >= 5");
  const readsBeforeFinish = await evaluate("window.veilTest.statusReads");
  await evaluate("window.veilTest.finish()");
  await evaluate(`findButton('nav button','Settings').click()`);
  await until(`[...document.querySelectorAll('#inference-panel-models [role=status]')].some(el=>el.textContent.includes('Model download complete'))`);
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
  await until("[...document.querySelectorAll('#inference-panel-models [role=status]')].some(el=>el.textContent.includes('download cancelled'))");
  await click("#inference-tab-profiles");
  assert.equal(await evaluate(`document.querySelector('#inference-panel-profiles input[maxlength="80"]').value`), "Draft stays");
  assert.ok(await evaluate("window.veilRoleGroup.querySelector('input').checked"));
  await until("!findButton('#inference-panel-profiles button','Save profile')?.matches(':disabled')");
  await evaluate("findButton('#inference-panel-profiles button','Save profile').click()");
  await until("window.veilTest.calls.some(call => call[1]?.action === 'profile_save' && call[1].profile.steps.some(step => step.component === 'affiliated-roles-v1'))");
  await until("[...document.querySelectorAll('.profile-item')].some(item => item.textContent.includes('Draft stays'))");
  await click("#settings-tab-data");
  await verifyProjectScroll();
  assert.ok(await evaluate(`visible(findButton('#settings-panel-data button','Reset Vault'))`));
  await evaluate(`findButton('#settings-panel-data button','Clear workspace').click();
    findButton('#settings-panel-data button','Clear document history').click()`);
  assert.equal(await evaluate("window.veilTest.confirmed"), 2);
  assert.ok(await evaluate(`!window.veilTest.calls.some(call => call[0] === 'clear_vault_records')`));
  await evaluate(`{const button = findButton('#settings-panel-data button','Reset Vault'); button.focus(); button.click();}`);
  await until(`document.querySelector('dialog[open] input') !== null`);
  await evaluate("setValue('dialog[open] input','RESET VAULT')");

  await command("input.performActions", { context, actions: [{ type:"key", id:"keyboard",
    actions:[{type:"keyDown",value:"\uE00C"},{type:"keyUp",value:"\uE00C"}]}] });
  await until("!document.querySelector('dialog[open]') && document.activeElement === findButton('#settings-panel-data button','Reset Vault')");
  await evaluate("findButton('#settings-panel-data button','Reset Vault').click()");
  await until("document.querySelector('dialog[open] input')?.value === ''");
  await evaluate("findButton('dialog[open] button','Cancel').click()");
  assert.ok(await evaluate("!window.veilTest.calls.some(([name]) => name === 'reset_vault')"));

  await click("#settings-tab-phrases");
  assert.equal(await evaluate(`document.querySelector('#settings-panel-phrases textarea').value`), "Edited phrase");
  await click("#settings-tab-detection");
  await click('#settings-panel-detection .settings-category-groups button');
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
  assert.ok(await evaluate(`document.querySelector('.empty-results').textContent.includes('No detections yet.')`));
  await evaluate(`findButton('.detect-toolbar button','Detect').click()`);
  await until(`window.veilTest.calls.filter(call => call[0] === 'detect_with_rules').length === 2`);
  await evaluate(`window.veilTest.finishDetection()`);
  await until(`document.querySelector('.empty-results').textContent.includes('No detections to review.')`);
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
  await until(`document.querySelector('.detection-item button[aria-label~="john.smith@example.com"]') !== null`);
  for (const width of [500, 850, 1180]) {
    await command("browsingContext.setViewport", { context, viewport: { width, height: 680 } });
    assert.ok(await evaluate(`[...document.querySelectorAll('.detection-item button, .sidebar nav button')].filter(visible).every(button =>
      button.getBoundingClientRect().right <= innerWidth)`));
  }
  await evaluate("findButton('nav button','Vault').click()");
  await click("#vault-tab-history");
  assert.ok(await evaluate("!window.veilTest.calls.some(([name]) => name === 'read_vault_record')"));
  await click("#vault-panel-history details summary");
  await until("document.querySelector('.vault-record-preview')?.textContent === 'PERSON_001'");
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
  assert.ok(await evaluate("!!document.querySelector('.vault-reactive.is-open')"));
  await evaluate(`{ const previous = window.confirm;
    window.confirm = () => true;
    try { findButton('button','Lock Vault').click(); } finally { window.confirm = previous; }
  }`);
  await until("document.querySelector('.vault-locked .vault-door')?.getAnimations().some(animation => animation.playState === 'running')");
  await until("document.querySelector('.vault-reactive:not(.is-open)') && getComputedStyle(document.querySelector('.vault-reactive .vault-door')).transform === 'none'");
  await until("document.querySelector('.vault-locked .vault-door')?.getAnimations().length === 0");
  await evaluate("findButton('nav button','Anonymize').click()");
  await until("!document.querySelector('.vault-locked')");
  await until(`document.querySelector('[aria-label="Document input"]')?.value === ""`);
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
  await evaluate(`{
    const schedule = window.setTimeout.bind(window);
    window.setTimeout = (callback, delay, ...args) => schedule(callback, delay === 20_000 ? 1800 : delay, ...args);
    window.veilTest.officeMode = 'connected';
    findButton('nav button','Office').click();
  }`);
  async function officeButton(label) {
    const selector = JSON.stringify(label);
    await until(`!!findButton('main button',${selector})`);
    await evaluate(`findButton('main button',${selector}).click()`);
  }
  await officeButton("Review");
  await until("!!document.querySelector('.office-review-fields textarea')");
  await click(".office-review .input-methods button:first-child");
  await officeButton("Review manually");
  await evaluate(`{
    const input = document.querySelector('.office-review-fields textarea');
    input.focus(); input.setSelectionRange(10, 15); input.dispatchEvent(new KeyboardEvent("keyup", {key:"Shift", bubbles:true}));
  }`);
  await officeButton("Add information");
  await officeButton("Accept all");
  await until("!!document.querySelector('.office-review .review-row.accepted')");
  await officeButton("Reject");
  await until("!!document.querySelector('.office-review .review-row.rejected')");
  await officeButton("Accept");
  const officeCalls = await evaluate("window.veilTest.calls.filter(([cmd]) => cmd === 'office_action').length");
  await evaluate("document.querySelector('.nav-return-button').click()");
  await until("!visible(document.querySelector('.office-review')) && document.querySelector('nav [role=status]')?.textContent === 'Connected'");
  await evaluate("findButton('nav button','Office').click()");
  await until("visible(document.querySelector('.office-review .detected-text-link'))");
  assert.equal(await evaluate("window.veilTest.calls.filter(([cmd]) => cmd === 'office_action').length"), officeCalls);
  const firstSourceReads = await evaluate("window.veilTest.sourceReads");
  const approvedText = await evaluate("document.querySelector('.office-review .detected-text-link').textContent");
  assert.equal(approvedText, "Casey");
  await evaluate("window.veilTest.officeMode = 'disconnected'; document.querySelector('.office-connection-details').open = true");
  await officeButton("Office settings");
  await officeButton("Check connection");
  await until("document.querySelector('.office-review') && !visible(document.querySelector('.office-review'))");
  await evaluate("window.veilTest.officeMode = 'connected'");
  await officeButton("Reconnect");
  await officeButton("Shared projects");
  await until(`window.veilTest.sourceReads > ${firstSourceReads} && visible(document.querySelector('.office-review .detected-text-link')) && document.querySelector('.office-review .detected-text-link').textContent === ${JSON.stringify(approvedText)}`);
  await click(".office-review .continue-button");
  await until("document.querySelector('.office-publication .document-reading')?.textContent === '[PERSON]'");
  await until("document.activeElement.matches('.office-publication')");
  await officeButton("Return to review");
  await until("document.activeElement.matches('.office-review .continue-button')");
  await click(".office-review .continue-button");
  await officeButton("Confirm and publish this copy");
  await until("!!findButton('main button','Check or retry publication')");
  await evaluate("window.veilTest.officeMode = 'disconnected'; document.querySelector('.office-connection-details').open = true");
  await officeButton("Office settings");
  await officeButton("Check connection");
  await until("document.querySelector('.office-review') && !visible(document.querySelector('.office-review'))");
  const lastSourceReads = await evaluate("window.veilTest.sourceReads");
  await evaluate("window.veilTest.officeMode = 'connected'; window.veilTest.officeStale = true");
  await officeButton("Reconnect");
  await officeButton("Shared projects");
  await until(`window.veilTest.sourceReads > ${lastSourceReads} && !document.querySelector('.office-review textarea')`);
  await officeButton("Check or retry publication");
  await until("document.querySelector('.office-workspace [role=status]')?.textContent.includes('published')");
  assert.ok(await evaluate(`(() => {
    const [preview, first, retry] = window.veilTest.calls.filter(([, p]) => p?.action?.action === 'publish_review').map(([, p]) => p.action).slice(-3);
    return [first, retry].every(action => action.request_id === preview.request_id && action.confirmation === 'fixture-confirmation'
      && JSON.stringify(action.review) === JSON.stringify(preview.review));
  })()`));
  await evaluate(`window.veilTest.officeMode = 'disconnected'; document.querySelector('.nav-return-button').click()`);
  await until("!visible(document.querySelector('.office-workspace')) && !document.querySelector('nav [role=status]')");
  await evaluate("window.veilTest.officeMode = 'connected'");
  await until("document.querySelector('nav [role=status]')?.textContent === 'Connected'");
  await evaluate("window.veilTest.officeAdmin = true; window.veilTest.officeStale = false; findButton('nav button','Office').click()");
  await until("!!findButton('.office-projects button','New shared project')");
  await officeButton("New shared project");
  await until("!!document.querySelector('.office-dialog[open] input[name=name]')");
  await evaluate("setValue('.office-dialog input[name=name]', 'New case')");
  await officeButton("Create project");
  await until("document.querySelector('.office-project-title h2')?.textContent === 'New case'");
  assert.ok(await evaluate("window.veilTest.calls.some(([,p]) => p?.action?.operation?.action === 'create_shared_project' && !Object.hasOwn(p.action.operation, 'client') && p.action.operation.creator_access)"));
  await click('.office-upload');
  await until("document.querySelector('.office-review-fields textarea')?.value === 'Fictional Casey'");
  assert.ok(await evaluate("window.veilTest.calls.some(([,p]) => p?.action?.action === 'pick_upload' && p.action.project === 'new-project')"));
  await until("document.querySelector('.office-review .detect-button')?.disabled === false");
  await click(".office-review .detect-button");
  await until("document.querySelector('.office-review .review-row.pending strong')?.textContent === 'Casey'");
  await click(".office-review .detected-text-link");
  await until("visible(document.querySelector('.office-review .document-highlight'))");
  await click(".office-review .continue-button");
  await until("document.querySelector('.office-publication .document-reading .document-highlight')?.textContent === '[PERSON_001]'");
  await officeButton("Return to review");
  await until("visible(document.querySelector('.office-review .review-row.pending'))");
  assert.ok(await evaluate("window.veilTest.calls.some(([cmd,p]) => cmd === 'office_detect' && p.source.id === 'uploaded' && p.entities.length > 0)"));
  assert.ok(await evaluate("!window.veilTest.calls.some(([,p]) => p?.action?.operation?.action === 'settings')"));
  await officeButton("Office settings");
  await until("visible(document.querySelector('.office-metrics')) && document.querySelector('.office-edit input').value === 'Fictional Office'");
  await click("#settings-tab-office-activity");
  await until("document.querySelector('#settings-panel-office-activity').textContent.includes('No Office activity recorded yet.')");
  await click("#settings-tab-office-overview");
  await until("visible(document.querySelector('.office-metrics'))");
  // Isolate first-launch state from earlier profile and Office scenarios.
  await evaluate("localStorage.clear()");
  await command("browsingContext.navigate", { context, url: appUrl + "/?setup-regression", wait: "complete" });
  await until("window.veilTest.statusReads > 0 && !!document.querySelector('nav button')");
  await evaluate(`window.actButton = (text) => [...document.querySelectorAll('button')].find(
    el => el.getClientRects().length > 0 && !el.disabled && el.textContent.trim() === text);
    window.confirm = () => true;`);
  for (const action of ["Settings", "Automatic detection", "Download Advanced detection", "Pause download", "Resume download"]) {
    if (action === "Automatic detection") {
      await click("#settings-tab-automatic");
      continue;
    }
    await until(`!!actButton('${action}')`);
    await evaluate(`actButton('${action}').click()`);
  }
  await until("window.veilTest.calls.some(([,a]) => a?.action === 'profile_activate_advanced')");
  assert.equal(await evaluate(`JSON.stringify(window.veilTest.calls.filter(([cmd]) =>
    cmd === 'start_model_download').map(([,a]) => a.source))`), JSON.stringify(["local-test", "runtime", "addon"]));
  assert.equal(await evaluate("window.veilTest.calls.filter(([cmd]) => cmd === 'resume_model_download').length"), 1);
  await command("browsingContext.navigate", { context, url: appUrl + "/?setup-regression&choice", wait: "complete" });
  await until("!!document.querySelector('dialog.detection-onboarding[open] .primary')");
  await click("dialog.detection-onboarding[open] .primary");
  await until("window.veilTest.confirmed === 1");
  assert.equal(await evaluate("document.querySelector('dialog.detection-onboarding h2').textContent"), "Advanced detection");
  assert.equal(await evaluate("window.veilTest.calls.some(([cmd]) => cmd === 'start_model_download')"), false);
  await command("browsingContext.navigate", {
    context, url: appUrl + "/?setup-regression&choice&cached-advanced", wait: "complete",
  });
  await until("document.querySelector('dialog.detection-onboarding[open] .primary')?.textContent === 'Use Advanced detection'");
  await click("dialog.detection-onboarding[open] .primary");
  await until("document.querySelector('dialog.detection-onboarding[open] h2')?.textContent === 'Veil is ready to use.'");
  assert.equal(await evaluate("window.veilTest.confirmed"), 0);
  assert.equal(await evaluate("window.veilTest.calls.some(([cmd]) => cmd === 'start_model_download')"), false);
  console.log("Browser at 850px and 1180px: navigation, categories, profiles, model actions, history and Office receipt retry, project creation and upload passed (mock IPC).");
} finally {
  if (userContext) await command("browser.removeUserContext", { userContext }).catch(() => {});
  await command("session.end").catch(() => {});
  socket.close();
}
