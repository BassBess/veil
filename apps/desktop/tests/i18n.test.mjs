import test from "node:test";
import assert from "node:assert/strict";
import french from "../src/fr.json" with { type: "json" };
import { privacyCategories } from "../src/taxonomy.ts";

test("language choice persists independently of the document language", async () => {
  const values = new Map([["veil.interfaceLanguage", "en"]]);
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
    getItem: key => values.get(key), setItem: (key, value) => values.set(key, value),
  } });
  try {
    const ui = await import("../src/i18n.ts");
    assert.equal(ui.t("Settings"), "Settings");
    ui.changeLanguage("fr");
    assert.equal(ui.t("Settings"), "Paramètres");
    assert.equal(ui.t("Accept {0}", "Settings {0} $&"), "Accepter Settings {0} $&");
    assert.equal(ui.t("Unknown diagnostic"), "Unknown diagnostic");
    assert.equal((await import("../src/i18n.ts?restart")).language, "fr");
    assert.deepEqual([...values], [["veil.interfaceLanguage", "fr"]]);
    ui.changeLanguage("en");
    assert.equal(ui.t("Accept {0}", "Mira"), "Accept Mira");
  } finally {
    delete globalThis.localStorage;
  }
});

test("French covers the taxonomy and keeps all interpolation slots", () => {
  for (const { label, group } of privacyCategories) {
    assert.ok(french[label], label);
    assert.ok(french[group] || group === "Contact", group);
  }
  const slots = text => (text.match(/\{\d+\}/g) ?? []).sort();
  for (const [key, value] of Object.entries(french)) {
    assert.deepEqual(slots(value), slots(key), key);
  }
});
