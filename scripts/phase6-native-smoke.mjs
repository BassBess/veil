import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, readlinkSync } from "node:fs";
import { dirname, join } from "node:path";
import { performance } from "node:perf_hooks";

const [application, scenario = "manual"] = process.argv.slice(2);
const endpoint = process.env.VEIL_WEBDRIVER ?? "http://127.0.0.1:4444";
const delay = (ms) => new Promise(resolve => setTimeout(resolve, ms));
const started = performance.now();
const scriptBudget = scenario === "mixed" ? 240_000 : 115_000;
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
  const readyStatus = async () => {
    for (let attempt=0; attempt<200; attempt++) {
      const response = await invoke("engine_status");
      if (response.state === "ready") return response.snapshot;
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    throw Error("Initial engine status did not become ready.");
  };
  (async () => { ${source} })().then(value => done({ ok: true, value }),
    error => done({ok: false, error: typeof error === "object" ? error.message : String(error)}));`,
});
async function checked(source, ...args) {
  const result = await action(source, ...args);
  assert.ok(result.ok, result.error);
  return result.value;
}

function processInfo(pid) {
  try {
    const stat = readFileSync(`/proc/${pid}/stat`, "utf8");
    const fields = stat.slice(stat.lastIndexOf(")") + 2).split(" ");
    return { start: fields[19], live: fields[0] !== "Z" };
  } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }
}

function descendants(root, found = new Map()) {
  if (found.has(root)) return found;
  const info = processInfo(root);
  if (!info) return found;
  found.set(root, info);
  const tasks = `/proc/${root}/task`;
  try {
    for (const task of readdirSync(tasks)) {
      try {
        const children = readFileSync(`${tasks}/${task}/children`, "utf8").trim();
        if (children) children.split(/\s+/).forEach(pid => descendants(Number(pid), found));
      } catch (error) {
        if (error.code !== "ENOENT") throw error;
      }
    }
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
  return found;
}

async function crashProbe(stage) {
  const variant = process.env.VEIL_SMOKE_RUNTIME_PROFILE ?? "default";
  assert.ok(["default", "optional", "mixed"].includes(variant));
  const root = process.env.VEIL_SMOKE_STAGE;
  const binary = process.env.VEIL_SMOKE_BINARY;
  assert.equal(dirname(application), root, "Crash probe needs the disposable smoke launcher");
  const launcher = Number(readFileSync(join(root, "app-launcher.pid"), "utf8"));
  assert.ok(Number.isSafeInteger(launcher) && launcher > 1);
  const pid = [...descendants(launcher).keys()].find(candidate => {
    try { return readlinkSync(`/proc/${candidate}/exe`) === binary; }
    catch { return false; }
  });
  assert.ok(pid, "Could not identify the packaged app in the fixture process tree");
  const loaded = await checked(`
    const snapshot = await readyStatus();
    if (args[0] === "idle") return 0;
    let profile;
    if (args[1] !== "optional") {
      profile = await invoke("engine_configuration", {action:"profile_save_recommended"});
    }
    if (args[1] !== "default") {
      const optional = snapshot.models.find(model => model.runtime === "Optional GLiNER CPU runtime");
      check(!!optional, "The disposable catalog has no optional model");
      const step = {component:"model:" + optional.id, capability:"span_detection"};
      const steps = args[1] === "optional" ? [step,
        {component:"exact-span", capability:"detection_fusion"},
        {component:"veil-ranking", capability:"entity_ranking"}
      ] : [...profile.steps];
      if (args[1] === "mixed") {
        steps.splice(steps.findIndex(item => item.capability !== "span_detection"), 0, step);
      }
      profile = await invoke("engine_configuration", {action:"profile_save", profile:{
        schema:1, name:"Fictional crash profile", policy:"static", legacy_nlp:false,
        languages:["en"], budget:{}, steps
      }});
    }
    await invoke("engine_configuration", {action:"profile_activate", id:profile.id});
    const loaded = (await readyStatus()).models.filter(model => model.loaded).length;
    if (args[0] === "processing") {
      let failure;
      void invoke("detect_with_rules", {text:"Fictional Avery Example spoke to Blair Example. ".repeat(1250),
        entities:["PERSON"], options:{language:"en"}}).catch(error => { failure = String(error); });
      for (let attempts = 0; attempts < 30; attempts++) {
        await new Promise(resolve => setTimeout(resolve, 100));
        if (failure) throw Error(failure);
        if ((await invoke("engine_status")).state === "busy") return loaded;
      }
      throw Error("Did not observe an in-flight detection");
    }
    return loaded;
  `, stage, variant);
  if (stage !== "idle") assert.ok(loaded >= { default: 2, optional: 1, mixed: 3 }[variant]);
  const tree = descendants(pid);
  assert.ok(tree.size >= 2, "No worker descendant was observed");
  assert.equal(processInfo(pid)?.start, tree.get(pid).start, "App PID changed");
  process.kill(pid, "SIGKILL");
  for (let attempt = 0; attempt < 50; attempt++) {
    const live = [...tree].some(([child, before]) => {
      const now = processInfo(child);
      return now?.live && now.start === before.start;
    });
    if (!live) {
      const locks = join(root, "data/com.tauri.dev/privacy-engine/.locks");
      let checked = 0;
      for (const name of readdirSync(locks).filter(name => /^[a-f0-9]{64}$/.test(name))) {
        assert.equal(spawnSync("flock", ["-n", join(locks, name), "true"]).status, 0,
          "A model lease remained held after parent death");
        checked++;
      }
      if (loaded) assert.ok(checked >= loaded);
      return { stage, variant, loaded, tracked: tree.size, leasesChecked: checked, cleanupMsAtMost: (attempt + 1) * 100 };
    }
    await delay(100);
  }
  throw Error("The terminated application's tracked processes were still alive");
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

try {
  await request("POST", route + "/timeouts", { script: scriptBudget });
  let ready = false;
  for (let attempt = 0; attempt < 40; attempt++) {
    ready = await script("return !!(window.__TAURI_INTERNALS__ && document.querySelector('nav'));");
    if (ready) break;
    await delay(200);
  }
  assert.ok(ready, "Native WebKit frontend did not mount.");
  const startupMs = Math.round(performance.now() - started);
  for (let attempt = 0; attempt < 160; attempt++) {
    assert.equal(await script("return document.body.innerText.includes('The local engine is busy.');"), false,
      "Idle startup showed a worker contention error.");
    if (await script("return document.querySelector('.detect-button')?.disabled === false;")) break;
    if (attempt === 159) {
      const status = await script(`return {
        statuses: [...document.querySelectorAll('[role=status]')].filter(el => el.getClientRects().length).map(el => el.innerText),
        alerts: [...document.querySelectorAll('[role=alert]')].filter(el => el.getClientRects().length).map(el => el.innerText),
        detect: document.querySelector('.detect-button')?.outerHTML,
        sourceLength: document.querySelector('[aria-label="Document input"]')?.value.length,
      };`);
      assert.fail("Engine status did not enable the Detect button. " + JSON.stringify(status));
    }
    await delay(250);
  }
  await script(`
    const nav = label => [...document.querySelectorAll('nav button')].find(button => button.textContent.trim() === label);
    nav('Settings').click();
    setTimeout(() => {
      document.querySelector('#settings-tab-inference').click();
      document.querySelector('#inference-tab-models').click();
      document.querySelector('#inference-tab-profiles').click();
      nav('Anonymize').click();
    }, 0);
  `);
  await delay(200);
  assert.equal(await script("return document.body.innerText.includes('The local engine is busy.');"), false);
  if (["crash-idle", "crash-loaded", "crash-processing"].includes(scenario)) {
    console.log(JSON.stringify(await crashProbe(scenario.slice("crash-".length))));
  } else if (scenario === "startup") {
    const result = await checked(`
      const status = await readyStatus();
      check(Array.isArray(status.profiles), "Engine status did not return profiles");
      const source = "Fictional fixture: reader@example.com";
      const options = { language:"en" };
      const detection = await invoke("detect_with_rules", {text:source, entities:["EMAIL_ADDRESS"], options});
      check(detection.detections.some(item => item.text === "reader@example.com"), "Startup detection differs");
      return { startupMs: args[0], detection: true };
    `, startupMs);
    console.log(JSON.stringify(result));
  } else if (scenario === "manual") {
    const origin = await script("return location.href;");
    const csp = await script(`
      let evalBlocked = false;
      try { Function('return 1')(); } catch { evalBlocked = true; }
      const tag = document.createElement('script');
      tag.textContent = 'window.__veilInjected = true';
      document.head.append(tag);
      const font = document.fonts.check('16px "Archivo Narrow"');
      return { evalBlocked, inlineBlocked: !window.__veilInjected, font };
    `);
    assert.ok(csp.evalBlocked && csp.inlineBlocked, "Production CSP must deny injected script and eval.");
    await script("setTimeout(() => { location.href = 'https://example.invalid/'; }, 10); return true;");
    await delay(300);
    assert.equal(await script("return location.href;"), origin, "External top-level navigation was permitted.");

    const verification = await checked(`
      check(!(await invoke("vault_status")).exists, "Synthetic Vault should be absent");
      const engine = await readyStatus();
      check(!engine.active_profile && !engine.models.length, "Synthetic catalog should start empty");
      const source = "🧪 مَرْحَبًا Morgan Example met Morgan Example. e\\u0301 👩‍🔬 東京 <img src=x onerror=alert(1)>";
      const value = "Morgan Example";
      const start = Array.from(source.slice(0, source.indexOf(value))).length;
      const spans = [{id:"manual", entity_type:"PER", text:value, start, end:start+value.length}];
      const revision = await invoke("invalidate_review_export");
      const result = await invoke("process_reviewed_text", {
        text:source, detections:spans, mode:"anonymize", reviewRevision:revision,
      });
      check(result.text === source.replace(value,"PERSON_001"), "Manual anonymous replacement differs");
      check(result.verification.exact === 1, "Known residual missing");
      check(!(await invoke("vault_status")).exists, "Anonymous replacement created a Vault");
      await invoke("invalidate_review_export");
      let stale = false;
      try { await invoke("process_reviewed_text", {text:source, detections:spans, mode:"anonymize", reviewRevision:revision}); }
      catch { stale = true; }
      check(stale, "Stale source revision was accepted");
      let unauthorized = false;
      try { await invoke("parse_dropped_document",{path:"/not-authorized.txt"}); } catch { unauthorized = true; }
      check(unauthorized, "Unauthorized document path accepted");
      let unreviewed = false;
      try { await invoke("export_processed_text", {recordId:result.id, format:"txt", acknowledgeResidual:true}); }
      catch { unreviewed = true; }
      check(unreviewed, "Stale output remained exportable");
      const pass = "synthetic Phase 6 fixture";
      await invoke("unlock_vault",{password:pass,create:true,useAccount:false,requireAuthentication:false});
      const linkedSource = "🧪 Morgan Example spoke with Example. e\\u0301";
      const entities = ["Morgan Example","Example"].map((name,index) => {
        const at = index ? linkedSource.lastIndexOf(name) : linkedSource.indexOf(name);
        const point = Array.from(linkedSource.slice(0, at)).length;
        return {id:String(index),entity_type:index?"FAMILY_NAME":"PERSON",text:name,start:point,end:point+name.length};
      });
      const proposals = await invoke("propose_identity_links",{text:linkedSource,detections:entities,projectId:"default"});
      const linked = await invoke("process_reviewed_text",{text:linkedSource,detections:entities,
        mode:"pseudonymize",confirmedIdentityLinks:[proposals[0].id],operationId:crypto.randomUUID()});
      check(linked.text === "🧪 PERSON_001 spoke with PERSON_001. e\\u0301", "Linked output differs");
      await invoke("verify_vault_integrity");
      await invoke("lock_vault");
      let denied = false;
      try { await invoke("restore_vault_record",{id:linked.id}); } catch { denied = true; }
      check(denied, "Restore allowed after lock");
      let wrongPass = false;
      try { await invoke("unlock_vault",{password:"incorrect synthetic fixture",create:false,useAccount:false,requireAuthentication:false}); } catch { wrongPass = true; }
      check(wrongPass, "Wrong passphrase was accepted");
      await invoke("unlock_vault",{password:pass,create:false,useAccount:false,requireAuthentication:false});
      check(await invoke("restore_vault_record",{id:linked.id}) === linkedSource, "Exact reopened history differs");
      const page = await invoke("list_vault_occurrences", {id:linked.id, start:0, projectId:"default"});
      check(page.availability === "complete" && page.count === 2 && page.items[1].group_ordinal === 0,
        "Saved occurrence group differs");
      check(await invoke("preview_vault_restoration", {id:linked.id, occurrences:[1], projectId:"default"}) ===
        "🧪 PERSON_001 spoke with Example. e\u0301", "Selective preview differs");
      let wrongProject = false;
      try { await invoke("list_vault_occurrences", {id:linked.id, start:0, projectId:"invalid-project"}); }
      catch { wrongProject = true; }
      check(wrongProject, "Occurrence details crossed project boundaries");
      await invoke("lock_vault");
      let ledgerLocked = false;
      try { await invoke("preview_vault_restoration",{id:linked.id, occurrences:[0]}); } catch { ledgerLocked = true; }
      check(ledgerLocked, "Selective restoration allowed after lock");
      return { manual: true, residuals: result.verification.exact, reopened: true, ledger: true };
    `);
    const gui = await checked(`
      const eventually = async (predicate, label) => {
        for (let i=0; i<50; i++) {
          const value = predicate();
          if (value) return value;
          await new Promise(resolve => setTimeout(resolve, 100));
        }
        throw Error(label + " did not become available");
      };
      const button = label => [...document.querySelectorAll("button")].find(
        item => item.textContent.trim() === label && !item.disabled);
      const textarea = document.querySelector('[aria-label="Document input"]');
      const setTextarea = text => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,"value").set.call(textarea,text);
        textarea.dispatchEvent(new InputEvent("input", {bubbles:true, inputType:"insertText"}));
      };
      const name = "Morgan Example";
      const source = "🧪 " + name + " <img id=fixture-only onerror=alert(1)>";
      setTextarea("مَرْحَبًا بكم");
      check(getComputedStyle(textarea).direction === "rtl", "Arabic editor direction differs");
      check(innerWidth >= 600 && innerHeight >= 460, "Desktop viewport is unexpectedly small");
      setTextarea(source);
      (await eventually(() => button("Review manually"), "Manual review")).click();
      await eventually(() => button("Add missed information"), "Manual mode");
      textarea.focus();
      textarea.dispatchEvent(new MouseEvent("mousedown", {bubbles:true}));
      textarea.setSelectionRange(3, 3 + name.length);
      textarea.dispatchEvent(new MouseEvent("mouseup", {bubbles:true}));
      textarea.dispatchEvent(new KeyboardEvent("keyup", {bubbles:true, key:"Shift"}));
      (await eventually(() => button("Add information"), "Manual selection")).click();
      (await eventually(() => document.querySelector('button[aria-label="Accept Morgan Example"]'),
        "Manual review item")).click();
      (await eventually(() => button("Anonymize accepted"), "Reviewed processing")).click();
      const output = await eventually(() => document.querySelector('[aria-label="Processed text"]'),
        "Processed preview");
      check(output.value === source.replace(name,"PERSON_001"), "Manual GUI result differs");
      check(!document.querySelector("#fixture-only"), "Document markup was executed");
      setTextarea(source + ".");
      await eventually(() => !document.querySelector('[aria-label="Processed text"]'), "Stale preview invalidation");
      return true;
    `);
    const dialogs = process.env.VEIL_SMOKE_FIXTURES;
    const exports = [];
    if (dialogs) {
      const importing = checked('return invoke("parse_document");');
      await enterFilename("Open|Select|File", `${dialogs}/input.txt`);
      const imported = await importing;
      assert.equal(imported.text, "Fictional Morgan Example\n");
      const makePreview = () => checked(`
        const revision = await invoke("invalidate_review_export");
        return invoke("process_reviewed_text", {text:args[0],mode:"anonymize",reviewRevision:revision,
          detections:[{id:"native-file",entity_type:"PERSON",text:"Morgan Example",start:10,end:24}]});
      `, imported.text);
      for (const format of ["txt", "pdf", "docx"]) {
        const path = `${dialogs}/reviewed.${format}`;
        const preview = await makePreview();
        const saving = checked('return invoke("export_processed_text",{recordId:args[0],format:args[1]});', preview.id, format);
        await enterFilename("Save", path);
        assert.equal(await saving, "saved");
        assert.ok(existsSync(path));
        exports.push(format);
      }
      assert.equal(readFileSync(`${dialogs}/reviewed.txt`, "utf8"), "Fictional PERSON_001\n");
      assert.equal(readFileSync(`${dialogs}/input.txt`, "utf8"), "Fictional Morgan Example\n");
      const importingProfile = checked('return invoke("import_engine_file",{kind:"profile"});');
      await enterFilename("Open|Select|File", `${dialogs}/profile.json`);
      assert.equal((await importingProfile).name, "Fictional imported profile");
      const importingModel = checked('return invoke("import_engine_file",{kind:"model_file"});');
      await enterFilename("Open|Select|File", `${dialogs}/fixture.gguf`);
      assert.deepEqual((await importingModel).adapters, []);
      assert.equal(readFileSync(`${dialogs}/fixture.gguf`, "utf8"), "Synthetic unsupported data artifact\n");
    }
    console.log(JSON.stringify({ scenario, startupMs, csp, ...verification, gui, exports,
      packagedImportDialogs: !!dialogs }));
  } else if (scenario === "verified") {
    const result = await checked(`
      const before = await readyStatus();
      check(before.recommended_profile.models.every(model => model.installed_id), "Verified default assets missing");
      const optional = before.models.find(model => model.runtime === "Optional GLiNER CPU runtime");
      if (optional) {
        check(optional.execution_status === "missing_runtime", "Unexpected optional runtime status");
        const gliner = await invoke("engine_configuration", {action:"profile_save", profile:{
          schema:1, name:"Unavailable runtime fixture", policy:"static", legacy_nlp:false,
          languages:["en"], budget:{}, steps:[
            {component:"model:" + optional.id, capability:"span_detection"},
            {component:"exact-span", capability:"detection_fusion"},
            {component:"veil-ranking", capability:"entity_ranking"},
          ],
        }});
        let rejected = false;
        try { await invoke("engine_configuration", {action:"profile_activate", id:gliner.id}); }
        catch (error) { rejected = String(error).includes("GLiNER"); }
        check(rejected, "An unavailable GLiNER profile was accepted");
        check((await readyStatus()).active_profile === before.active_profile, "Failed activation changed the profile");
      }
      const recipe = await invoke("engine_configuration", {action:"profile_save_recommended"});
      await invoke("engine_configuration", {action:"profile_activate",id:recipe.id});
      const text = "🧪 Case no.00123/08, 23456/09 and 34567/10. Section 00123/08. Case 00123/08. Contact a(at)example(dot)com.";
      const options = {text, entities:["ID_NUMBER","EMAIL_ADDRESS"], options:{language:"en"}};
      const detection = await invoke("detect_with_rules", options);
      const expected = ["00123/08","23456/09","34567/10","00123/08","a(at)example(dot)com"];
      check(JSON.stringify(detection.detections.map(item => item.text)) === JSON.stringify(expected), "Verified default spans differ");
      const running = invoke("detect_with_rules", {...options, text: text.repeat(3600)}).then(() => false, error => String(error).includes("cancelled"));
      await new Promise(resolve => setTimeout(resolve, 150));
      await invoke("cancel_detection");
      check(await running, "Detection cancellation failed");
      check((await invoke("detect_with_rules", options)).detections.length === 5, "Retry after cancellation failed");
      return { verifiedSpans: 5, cancellationRetry: true, optionalMissing: !!optional };
    `);
    console.log(JSON.stringify({ scenario, startupMs, ...result }));
  } else if (scenario === "mixed") {
    const result = await checked(`
      const status = await readyStatus();
      const capability = status.runtime_capabilities;
      check(capability.gliner.installed && capability.gliner.usable, "Optional runtime is unavailable");
      check(capability.onnx.usable && capability.worker_isolation === "linux_namespaces",
            "Packaged engine containment is unavailable");
      const model = status.models.find(model => model.runtime === "Optional GLiNER CPU runtime");
      check(model?.artifact_status === "present", "Optional artifacts are missing");
      const specialist = status.models.find(item => item.applicable_languages?.join() === "ar");
      check(specialist, "Arabic specialist fixture is missing");
      const arabicStep = {component: "model:" + specialist.id, capability:"span_detection"};
      const step = {component: \`model:\${model.id}\`, capability: "span_detection"};
      const configuration = (action, values = {}) => invoke("engine_configuration", {action, ...values});
      const recipe = await configuration("profile_save_recommended");
      const save = profile => configuration("profile_save", {profile});
      const activate = id => configuration("profile_activate", {id});
      const detect = (text, language) => invoke("detect_with_rules",
          {text, entities:["PERSON","ORGANIZATION","LOCATION"], options:{language}});
      const firstStage = {schema: 1, name: "Fictional GLiNER-only", legacy_nlp: false,
                          policy: "static", languages: ["ar","en"], budget: {},
                          steps: [step, {component: "exact-span", capability: "detection_fusion"},
                                  {component: "veil-ranking", capability: "entity_ranking"}]};
      const gliner = await save(firstStage);
      let timer = performance.now();
      await activate(gliner.id);
      const loadMs = Math.round(performance.now() - timer);
      const source = "Fictional Morgan Example met Ariana Vale in Paris.";
      timer = performance.now();
      const only = await detect(source, "en");
      const detectMs = Math.round(performance.now() - timer);
      check(only.detections.some(item => item.provenance?.includes(step.component)), "No GLiNER-only evidence");
      const {id, recipe: recipeIdentity, ...reference} = recipe;
      check(recipeIdentity?.version === 1, "Unexpected default recipe version");
      const steps = [...reference.steps];
      steps.splice(steps.findIndex(item => item.capability !== "span_detection"), 0, step, arabicStep);
      const mixed = await save({...reference, name: "Fictional mixed profile", steps});
      await activate(mixed.id);
      const combined = await detect(source, "en");
      check(combined.detections.length > 0, "Mixed English inference returned no detections");
      const metric = async () => (await configuration("status")).last_run.metrics
        .find(item => item.component === arabicStep.component);
      check((await metric())?.decision === "skipped_language", "Arabic specialist ran on English");
      const arabic = await detect("قابلت مريم خالد في بيروت.", "ar");
      check(arabic.detections.length > 0, "Mixed Arabic inference returned no detections");
      check((await metric())?.model_calls > 0, "Arabic specialist did not execute on Arabic");
      const running = detect(source.repeat(2800), "en").then(() => false, error => String(error).includes("cancelled"));
      await new Promise(resolve => setTimeout(resolve, 250));
      await invoke("cancel_detection");
      check(await running, "Optional request cancellation failed");
      check((await detect(source, "en")).detections.length === combined.detections.length, "Mixed retry differed");
      await activate(id);
      const final = await configuration("status");
      check(final.active_profile === id, "Default profile was not restored");
      return {loadMs, detectMs, optionalCount: only.detections.length, mixedCount:combined.detections.length,
              arabicCount:arabic.detections.length, arabicSpecialistLanguageGate:true,
              cancellationRetry:true, revertedToDefault:true};
    `);
    console.log(JSON.stringify({ scenario, startupMs, ...result }));
  } else {
    throw Error("Choose manual, verified or mixed scenario");
  }
} finally {
  await request("DELETE", route);
}
