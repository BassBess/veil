import { test } from "node:test";
import assert from "node:assert/strict";
import { applyReviewDecision, groupDetections, manualScalarSelection, matchKey, prepareProcessing, reconcileScan } from "../src/reviewActions.ts";

function item(source, value, id, category = "PERSON", status = "pending", from = 0) {
  const offset = source.indexOf(value, from);
  assert.notEqual(offset, -1);
  const start = Array.from(source.slice(0, offset)).length;
  return { id, entity_type: category, text: value, start, end: start + Array.from(value).length, status, confidence: .9 };
}
test("finding repeated text preserves existing per-occurrence decisions", () => {
  const source = "John Smith met John Smith and John Smith.";
  const rows = [item(source, "John Smith", "1"), item(source, "John Smith", "2", "PERSON", "pending", 11), item(source, "John Smith", "3", "PERSON", "rejected", 25)];
  const result = applyReviewDecision(source, rows, ["1"], "accepted", true);
  assert.deepEqual(result.items.map(x => x.status), ["accepted", "pending", "rejected"]);
  assert.equal(result.changed, 1);
  assert.equal(result.added, 0);
});
test("accept finds missed full mentions with Unicode offsets and case/whitespace variation", () => {
  const source = "😀 John Smith met JOHN\nSMITH, not John Smithson or XJohn Smith.";
  const result = applyReviewDecision(source, [item(source, "John Smith", "1")], ["1"], "accepted", true);
  assert.equal(result.added, 1);
  assert.equal(result.items[1].status, "pending");
  assert.equal(result.items[1].requires_review, true);
  assert.deepEqual(result.items.map(x => x.text), ["John Smith", "JOHN\nSMITH"]);
  const chars = Array.from(source);
  for (const row of result.items) assert.equal(chars.slice(row.start, row.end).join(""), row.text);
});
test("disabling linked decisions changes one occurrence only", () => {
  const source = "John met John.";
  const rows = [item(source, "John", "1"), item(source, "John", "2", "PERSON", "pending", 5)];
  assert.deepEqual(applyReviewDecision(source, rows, ["1"], "accepted").items.map(x => x.status), ["accepted", "pending"]);
});
test("rejection preserves pending and accepted exceptions", () => {
  const source = "John John John";
  const rows = [item(source, "John", "1"), item(source, "John", "2", "PERSON", "pending", 5), item(source, "John", "3", "PERSON", "accepted", 10)];
  assert.deepEqual(applyReviewDecision(source, rows, ["1"], "rejected", true).items.map(x => x.status), ["rejected", "pending", "accepted"]);
});
test("category-scoped bulk review does not modify another category with the same text", () => {
  const source = "Paris Paris";
  const rows = [item(source, "Paris", "1", "PERSON"), item(source, "Paris", "2", "LOCATION", "pending", 6)];
  const ids = rows.filter(x => x.entity_type === "PERSON").map(x => x.id);
  assert.deepEqual(applyReviewDecision(source, rows, ids, "accepted").items.map(x => x.status), ["accepted", "pending"]);
});
test("bulk decisions cover matching items beyond the first display page", () => {
  const source = "John ".repeat(110);
  const rows = Array.from({length:110}, (_, i) => ({id:String(i),entity_type:"PERSON",text:"John",start:i*5,end:i*5+4,status:"pending",confidence:.9}));
  const result = applyReviewDecision(source, rows, rows.map(x => x.id), "accepted");
  assert.equal(result.changed, 110);
  assert.equal(prepareProcessing(source, result.items, false).length, 110);
});
test("stale or detached ranges are never bulk-accepted but can be rejected", () => {
  const source = "John";
  const rows = [{...item(source, "John", "1"), text:"Jane"}, {...item(source, "John", "2"),start:4,end:4,needsCorrection:true}];
  const result = applyReviewDecision(source, rows, ["1","2"], "accepted");
  assert.equal(result.skipped, 2);
  assert.ok(result.items.every(x => x.status === "pending"));
  assert.ok(applyReviewDecision(source, rows, ["1","2"], "rejected").items.every(x => x.status === "rejected"));
});
test("overlapping active ranges cannot be accepted together or processed", () => {
  const source = "John Smith";
  const rows = [item(source, "John Smith", "1"), item(source, "John", "2")];
  assert.equal(applyReviewDecision(source, rows, ["1","2"], "accepted").skipped, 2);
  assert.throws(() => prepareProcessing(source, rows, true), /overlap/);
});
test("a repeated match does not overwrite a conflicting category or revive rejection", () => {
  const source = "John Smith / John Smith / John Smith";
  const rows = [item(source, "John Smith", "1"), item(source, "John Smith", "2", "ORGANIZATION", "pending", 11), item(source, "John Smith", "3", "PERSON", "rejected", 24)];
  const result = applyReviewDecision(source, rows, ["1"], "accepted", true);
  assert.equal(result.items.length, 3);
  assert.equal(result.items[1].entity_type, "ORGANIZATION");
  assert.equal(result.items[1].status, "pending");
  assert.equal(result.items[2].status, "rejected");
});
test("literal names with regex characters do not broaden the match", () => {
  const source = "A. Smith / Ax Smith / A. Smith";
  const result = applyReviewDecision(source, [item(source, "A. Smith", "1")], ["1"], "accepted", true);
  assert.equal(result.items.length, 2);
  assert.ok(result.items.every(x => x.text === "A. Smith"));
});
test("quick processing includes pending and accepted, excluding explicit rejections", () => {
  const source = "John Sarah Alice";
  const rows = [item(source, "John", "1", "PERSON", "accepted"), item(source, "Sarah", "2"), item(source, "Alice", "3", "PERSON", "rejected")];
  assert.deepEqual(prepareProcessing(source, rows, true).map(x => x.id), ["1", "2"]);
  assert.deepEqual(prepareProcessing(source, rows, false).map(x => x.id), ["1"]);
  assert.deepEqual(rows.map(x => x.status), ["accepted", "pending", "rejected"]);
});
test("accepted-only processing does not wait for an unresolved pending correction", () => {
  const source = "John Sarah";
  const rows = [item(source, "John", "1", "PERSON", "accepted"), {...item(source, "Sarah", "2"), needsCorrection:true}];
  assert.equal(prepareProcessing(source, rows, false).length, 1);
  assert.throws(() => prepareProcessing(source, rows, true), /correction/);
});
test("normalization groups names only within their category", () => {
  assert.equal(matchKey({text:" John  Smith ",entity_type:"PERSON"}), matchKey({text:"JOHN SMITH",entity_type:"PERSON"}));
  assert.notEqual(matchKey({text:"John Smith",entity_type:"PERSON"}), matchKey({text:"John Smith",entity_type:"ORGANIZATION"}));
});

test("group repeated values while retaining occurrence decisions and categories", () => {
  const source = "John met JOHN and Hiba";
  const rows = [item(source, "John", "1"), item(source, "JOHN", "2", "PERSON", "rejected"), item(source, "Hiba", "3"), item(source, "John", "4", "ORGANIZATION")];
  const groups = groupDetections(rows);
  assert.deepEqual(groups.map(group => group.map(hit => hit.id)), [["1", "2"], ["3"], ["4"]]);
  assert.equal(groups[0][1].status, "rejected");
  assert.deepEqual(groupDetections(rows.filter(hit => hit.status === "rejected"))[0].map(hit => hit.id), ["2"]);
});

test("Jordan and Apple homonyms require occurrence-specific acceptance", () => {
  for (const [source, name, category, later] of [
    ["🧪 Jordan approved the report. They travelled to Jordan.", "Jordan", "PERSON", "Jordan"],
    ["Apple shipped the parts. An apple was left on the table.", "Apple", "ORGANIZATION", "apple"],
  ]) {
    const first = item(source, name, "first", category);
    const selected = applyReviewDecision(source, [first], ["first"], "accepted");
    assert.equal(selected.items.length, 1);
    const discovery = applyReviewDecision(source, selected.items, ["first"], "accepted", true);
    assert.equal(discovery.items[1].text, later);
    assert.equal(discovery.items[1].requires_review, true);
    assert.deepEqual(prepareProcessing(source, discovery.items, true).map(x => x.id), ["first"]);
    const corrected = {...discovery.items[1], entity_type: "LOCATION"};
    const reviewed = applyReviewDecision(source, [first, corrected], [corrected.id], "accepted");
    assert.deepEqual(prepareProcessing(source, reviewed.items, false).map(x => x.entity_type), ["LOCATION"]);
  }
});

test("discovery respects detector suppression and implicit processing preserves review requirements", () => {
  const source = "Jordan and Jordan.";
  const first = item(source, "Jordan", "first");
  const excluded = item(source, "Jordan", "excluded", "PERSON", "pending", 7);
  assert.equal(applyReviewDecision(source, [first], ["first"], "accepted", true, [excluded]).added, 0);
  assert.throws(() => prepareProcessing(source, [{...first, requires_review: true}], true), /No detections/);
});

test("partial processing can exclude an unresolved correction but never an accepted stale span", () => {
  const source = "John Sarah Jordan";
  const rows = [
    item(source, "John", "1", "PERSON", "accepted"),
    { ...item(source, "Sarah", "2"), needsCorrection: true },
    { ...item(source, "Jordan", "3"), requires_review: true },
  ];
  assert.deepEqual(prepareProcessing(source, rows, true, true).map(hit => hit.id), ["1"]);
  assert.throws(() => prepareProcessing(source, [{ ...rows[1], status: "accepted" }], true, true), /correction/);
  assert.deepEqual(prepareProcessing(source, [rows[2]], false, true), []);
});

test("manual selection uses UTF-16 input, requires whole graphemes, and publishes scalar offsets", () => {
  const value = "🧪e\u0301👩‍🔬مَ\u200f川";
  assert.equal(manualScalarSelection(value, 1, 2), null);
  assert.equal(manualScalarSelection(value, 2, 3), null);
  assert.equal(manualScalarSelection(value, 4, 6), null);
  assert.equal(manualScalarSelection(value, 9, 10), null);
  assert.deepEqual(manualScalarSelection(value, 2, 9), { start: 1, end: 6, text: "e\u0301👩‍🔬" });
  assert.deepEqual(manualScalarSelection(value, 9, 11), { start: 6, end: 8, text: "مَ" });
});

test("an employee ID and a review-only SKU have separate review groups", () => {
  const text = "Employee ID: HR-88319\nInventory SKU: HR-88319";
  const employee = item(text, "HR-88319", "1", "EMPLOYEE_ID");
  const stock = {...item(text, "HR-88319", "2", "EMPLOYEE_ID", "pending", employee.end), requires_review:true};
  assert.equal(groupDetections([employee, stock]).length, 2);
  assert.deepEqual(prepareProcessing(text, [employee, stock], true).map(x => x.start), [employee.start]);
});

test("repeat discovery reports remaining matches and can continue after the cap", () => {
  for (const remaining of [199, 200, 201, 250]) {
    const source = "Mira ".repeat(remaining + 2);
    const selected = item(source, "Mira", "1");
    const rejected = item(source, "Mira", "2", "PERSON", "rejected", 5);
    const first = applyReviewDecision(source, [selected, rejected], ["1"], "accepted", true);
    assert.equal(first.added, Math.min(200, remaining));
    assert.equal(first.truncated, remaining > 200);
    const second = applyReviewDecision(source, first.items, ["1"], "accepted", true);
    assert.equal(second.added, Math.max(0, remaining - 200));
    assert.equal(second.items.find(row => row.id === rejected.id).status, "rejected");
  }
});

test("rescans preserve exact Office choices and flag missing manual or reviewed work", () => {
  const source = "🌿 Casey met Pat";
  const first = { ...item(source, "Casey", "a", "PERSON", "accepted"),
    identity: { choice: "existing", token: "PERSON_002" }, requires_review: true };
  const other = item(source, "Pat", "b");
  const preserve = previous => ({ identity: previous?.identity });
  const scan = [item(source, "Casey", "new")];
  const result = reconcileScan([first, other], scan, preserve);
  assert.equal(result.removesWork, false);
  assert.deepEqual(result.items, [first]);
  assert.ok(reconcileScan([first, {...other, confidence: null}], scan, preserve).removesWork);
  const changed = reconcileScan([first], [item(source, "Casey", "x", "LOCATION")], preserve);
  assert.ok(changed.removesWork);
  assert.equal(changed.items[0].identity, undefined);
  assert.equal(changed.items[0].status, "pending");
});
