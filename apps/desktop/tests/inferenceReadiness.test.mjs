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
