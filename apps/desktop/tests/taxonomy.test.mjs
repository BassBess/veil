import { test } from "node:test";
import assert from "node:assert/strict";
import { categoryLabels, enabledCategories, foldedCategories, privacyCategories,
  restoreCategoryPreferences, setAllCategories, toggleCategorySelection } from "../src/taxonomy.ts";

const assignments = ["CUSTOM_CASE_TAG", "CUSTOM_PROJECT_CODE"];

test("new installations enable every built-in and available custom category", () => {
  const selected = restoreCategoryPreferences(null);
  assert.deepEqual(selected.selected, privacyCategories.map(category => category.value));
  assert.ok(selected.selected.every(code => categoryLabels.has(code)));
  assert.deepEqual(enabledCategories(selected, assignments).slice(-2), assignments);
});

test("migration preserves category lists, including the ambiguous old default and explicit empty list", () => {
  const prior = ["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "LOCATION", "ORGANIZATION"];
  const migrated = restoreCategoryPreferences(null, null, JSON.stringify(prior));
  assert.deepEqual(new Set(migrated.selected), new Set(prior));
  assert.ok(!migrated.selected.includes("PASSWORD"));
  assert.ok(!migrated.selected.includes("GIVEN_NAME"));
  assert.deepEqual(restoreCategoryPreferences(null, "[]", '["PERSON"]').selected, []);
  assert.deepEqual(restoreCategoryPreferences("malformed", '["COUNTRY",8,"UNKNOWN"]', '["PERSON"]').selected, ["COUNTRY"]);
});

test("clear all and custom overrides persist through reload and later profile changes", () => {
  const cleared = setAllCategories(false);
  assert.deepEqual(enabledCategories(cleared, assignments), []);
  const one = toggleCategorySelection(cleared, [assignments[0]]);
  const reloaded = restoreCategoryPreferences(JSON.stringify(one), '["PERSON"]');
  assert.deepEqual(enabledCategories(reloaded, ["CUSTOM_NEW_TYPE"]), []);
  assert.deepEqual(enabledCategories(reloaded, assignments), [assignments[0]]);
  assert.deepEqual(enabledCategories(setAllCategories(true), assignments).slice(-2), assignments);
});

test("known selections persist without auto-enabling categories added to the taxonomy", () => {
  const existing = { selected: ["PASSWORD"], custom: { CUSTOM_CASE_TAG: false }, includeNewCustom: true };
  const reloaded = restoreCategoryPreferences(JSON.stringify(existing));
  assert.deepEqual(reloaded.selected, ["PASSWORD"]);
  assert.deepEqual(enabledCategories(reloaded, assignments), ["PASSWORD", assignments[1]]);
});

test("groups and individual subtypes can be selected independently", () => {
  const pair = ["PERSON", "GIVEN_NAME", "FAMILY_NAME"];
  const original = toggleCategorySelection(setAllCategories(false), ["FAMILY_NAME", "CITY"]);
  const group = toggleCategorySelection(original, pair);
  assert.deepEqual(new Set(group.selected), new Set(["CITY", ...pair]));
  assert.deepEqual(toggleCategorySelection(group, pair).selected, ["CITY"]);
  assert.deepEqual(toggleCategorySelection(original, ["FAMILY_NAME"]).selected, ["CITY"]);
  assert.ok(foldedCategories.has("FAMILY_NAME"));
  assert.ok(!foldedCategories.has("PASSWORD"));
});
