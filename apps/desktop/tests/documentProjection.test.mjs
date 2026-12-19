import { test } from "node:test";
import assert from "node:assert/strict";
import { documentProjection } from "../src/documentProjection.ts";
import { manualScalarSelection } from "../src/reviewActions.ts";

test("projects repeated and adjacent occurrences across Unicode source and result panes", () => {
  const source = "🧪 Mira Vale met Jules Vale.\nMira Vale returned the blue ledger. دفتر";
  function row(id, text, from = 0, status = "accepted") {
    const start = source.indexOf(text, from);
    return { id, ...manualScalarSelection(source, start, start + text.length),
      status, entity_type: "PERSON", confidence: null };
  }
  const first = row("first", "Mira Vale");
  const jules = row("jules", "Jules Vale");
  const second = row("second", "Mira Vale", 12);
  const phrase = row("phrase", "blue ledger");
  const punctuation = row("adjacent", ". ", source.indexOf("ledger"));
  const alias = row("overlapping-rejected", "Mira", 0, "rejected");
  const output = { text: "🧪 Rowan Quinn met PERSON_002.\nRowan Quinn returned the Project Lantern! دفتر",
    replacements: [first, jules, second, phrase, punctuation].map(({ start, end, text }, i) =>
      ({ start, end, text, replacement: ["Rowan Quinn", "PERSON_002", "Rowan Quinn", "Project Lantern", "! "][i] })) };
  const projection = documentProjection(source, [first, jules, alias, second, phrase, punctuation], output);
  assert.equal(projection.original.map(part => part.text).join(""), source);
  assert.equal(projection.result.map(part => part.text).join(""), output.text);
  assert.deepEqual(projection.result.filter(part => part.id).map(part => part.id), ["first", "jules", "second", "phrase", "adjacent"]);
  assert.deepEqual(projection.groups.get("Rowan Quinn"), ["first", "second"]);
  assert.deepEqual(projection.groups.get("PERSON_002"), ["jules"]);
  assert.ok(!projection.original.some(part => part.id === alias.id));
});

test("bracketed output keeps the raw token for edits and groups", () => {
  const source = "🧪 Ann and Ann";
  const first = { id: "first", text: "Ann", start: 2, end: 5, status: "accepted", entity_type: "PERSON", confidence: null };
  const second = { ...first, id: "second", start: 10, end: 13 };
  const output = {
    text: "🧪 [PERSON_001] and [PERSON_001]",
    bracketed_pseudonyms: true,
    replacements: [first, second].map(row => ({ ...row, replacement: "[PERSON_001]" })),
  };
  const projection = documentProjection(source, [first, second], output);
  assert.equal(projection.result.map(part => part.text).join(""), output.text);
  assert.equal(projection.assigned.get("first"), "PERSON_001");
  assert.deepEqual(projection.groups.get("PERSON_001"), ["first", "second"]);
});
