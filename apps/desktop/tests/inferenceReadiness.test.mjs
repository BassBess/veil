import assert from "node:assert/strict";
import test from "node:test";
import { inferenceReadiness } from "../src/inferenceReadiness.ts";

const emptyCatalog = {
  profiles: [], active_profile: null, models: [],
  runtime_capabilities: { legacy: { languages: { en: false } } },
};

test("an empty Lite catalog requires setup when the language recognizer is absent", () => {
  assert.deepEqual(inferenceReadiness(emptyCatalog, "en"), {
    available: false,
    detail: "Automatic detection needs the local models and an active profile for this language. Manual review is available.",
    offerSetup: true,
  });
});

test("existing language assets remain usable without a selected profile", () => {
  const status = { ...emptyCatalog, runtime_capabilities: { legacy: { languages: { en: true } } } };
  assert.equal(inferenceReadiness(status, "en").available, true);
  assert.equal(inferenceReadiness(status, "ar").available, false);
});

test("an active model profile checks both its language and installed artifacts", () => {
  const status = { ...emptyCatalog, active_profile: "default",
    profiles: [{ id: "default", languages: ["en"], steps: [{ component: "model:example" }] }],
    models: [{ id: "example", execution_status: "compatible" }],
  };
  assert.equal(inferenceReadiness(status, "en").available, true);
  assert.equal(inferenceReadiness(status, "fr").available, false);
  assert.equal(inferenceReadiness({ ...status, models: [] }, "en").available, false);
  status.models[0].execution_status = "missing_artifacts";
  assert.equal(inferenceReadiness(status, "en").available, false);
});

test("a deliberately selected rules profile keeps detection available without library models", () => {
  const status = { ...emptyCatalog, active_profile: "rules",
    profiles: [{ id: "rules", languages: ["en"], steps: [] }],
  };
  assert.equal(inferenceReadiness(status, "en").available, true);
  assert.match(inferenceReadiness(status, "en").detail, /local recognizers/);
});

test("Tracer requires the optional runtime, a verified shared pack, and a matching language", () => {
  const status = { ...emptyCatalog, active_profile: "fr",
    profiles: [{ id: "fr", languages: ["fr"], steps: [{ component: "veil-tracer-79" }] }] };
  assert.equal(inferenceReadiness(status, "fr").available, false);
  assert.equal(inferenceReadiness({ ...status, tracer_pack: { ready: true, runtime_ready: false } }, "fr").available, false);
  assert.equal(inferenceReadiness({ ...status, tracer_pack: { ready: true } }, "fr").available, false);
  assert.equal(inferenceReadiness({ ...status, tracer_pack: { ready: false, runtime_ready: true } }, "fr").available, false);
  const ready = { ...status, tracer_pack: { ready: true, runtime_ready: true } };
  assert.equal(inferenceReadiness(ready, "fr").offerSetup, false);
  assert.equal(inferenceReadiness(ready, "fr").available, true);
  assert.equal(inferenceReadiness(ready, "ar").available, false);
});

test("Veil Default v1 remains available without Tracer", () => {
  const status = { ...emptyCatalog, active_profile: "default-v1",
    profiles: [{ id: "default-v1", languages: ["en"], steps: [
      { component: "model:horizon-small" }, { component: "model:nym-small" },
    ] }],
    models: ["horizon-small", "nym-small"].map(id => ({ id, execution_status: "compatible" })),
    tracer_pack: { ready: false, runtime_ready: false },
  };
  assert.equal(inferenceReadiness(status, "en").available, true);
});
