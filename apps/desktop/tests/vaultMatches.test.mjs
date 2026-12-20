import assert from "node:assert/strict";
import { test } from "node:test";
import { findVaultMatches } from "../src/vaultMatches.ts";

const identity = (original, entity_type = "PERSON") => ({ original, entity_type });

test("Vault matching finds literal, case-sensitive whole values at scalar offsets", () => {
  const source = "🧪 Maya Chen met Maya Chen. maya chen, Maya Chens. C++.";
  const result = findVaultMatches(source, [identity("Maya"), identity("Maya Chen"), identity("C++", "CODE")], ["PERSON", "CODE"]);
  assert.deepEqual(result.matches.map(({ start, text }) => [start, text]), [[2, "Maya Chen"], [16, "Maya Chen"], [38, "Maya"], [50, "C++"]]);
});

test("disabled categories and ambiguous identities do not become suggestions", () => {
  const result = findVaultMatches("Alex and dana@example.org", [
    identity("Alex"), identity("Alex", "ORGANIZATION"), identity("dana@example.org", "EMAIL_ADDRESS"),
  ], ["PERSON", "ORGANIZATION"]);
  assert.deepEqual(result, { matches: [], ambiguous: 1 });
});
