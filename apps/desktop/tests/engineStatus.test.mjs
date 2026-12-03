import assert from "node:assert/strict";
import { test } from "node:test";
import { createEngineStatus } from "../src/engineStatus.ts";

const ready = snapshot => ({ state: "ready", snapshot });
const tick = () => new Promise(resolve => setImmediate(resolve));
function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

test("simultaneous reads and Strict Mode resubscription use one flight", async () => {
  const pending = deferred();
  let calls = 0;
  const status = createEngineStatus(() => { calls++; return pending.promise; });
  const stop = status.subscribe(() => {});
  const first = status.refresh();
  stop();
  let final;
  const unsubscribe = status.subscribe(() => { final = status.getSnapshot(); });
  assert.equal(status.refresh(), first);
  pending.resolve(ready("current"));
  await first;
  assert.equal(calls, 1);
  assert.deepEqual(final, { phase: "ready", snapshot: "current" });
  unsubscribe();
});

test("a delayed pre-mutation answer cannot overwrite a newer profile or cause a second read", async () => {
  const stale = deferred();
  const fresh = deferred();
  let calls = 0;
  const status = createEngineStatus(() => [stale.promise, fresh.promise][calls++]);
  const first = status.refresh();
  await tick();
  status.invalidate("model_operation");
  assert.equal(status.getSnapshot().phase, "model_operation");
  const queued = status.refresh();
  const same = status.refresh();
  fresh.resolve(ready("changed"));
  assert.equal(calls, 1);
  stale.resolve(ready("old"));
  await Promise.all([first, queued, same]);
  assert.equal(calls, 2);
  assert.equal(status.getSnapshot().snapshot, "changed");
});

test("a failed operation rechecks the previous profile and a real read failure remains visible", async () => {
  const replies = [ready("original"), Error("Catalog could not be read"), ready("original")];
  const status = createEngineStatus(async () => {
    const reply = replies.shift();
    if (reply instanceof Error) throw reply;
    return reply;
  });
  await status.refresh();
  status.invalidate("model_operation");
  await status.refresh();
  assert.equal(status.getSnapshot().phase, "error");
  assert.equal(status.getSnapshot().snapshot, "original");
  assert.match(status.getSnapshot().error, /could not be read/);
  await status.refresh();
  assert.deepEqual(status.getSnapshot(), { phase: "ready", snapshot: "original" });
});

test("contention backs off a bounded number of times and allows a manual retry", async () => {
  let count = 0;
  const delays = [];
  const status = createEngineStatus(async () => ++count <= 5 ? { state: "busy" } : ready("available"),
    async delay => { delays.push(delay); });
  await status.refresh();
  assert.deepEqual(delays, [100, 250, 500, 1000]);
  assert.deepEqual(status.getSnapshot(), { phase: "stale", snapshot: null });
  await status.refresh();
  assert.equal(status.getSnapshot().phase, "ready");
});

test("old failures after detection invalidation cannot publish a banner", async () => {
  const pending = deferred();
  let first = true;
  const status = createEngineStatus(() => first ? (first = false, pending.promise) : Promise.resolve(ready("retry")));
  const stale = status.refresh();
  await tick();
  status.invalidate("detection");
  pending.reject("outdated request");
  await stale;
  assert.deepEqual(status.getSnapshot(), { phase: "detection", snapshot: null });
  await status.refresh();
  assert.deepEqual(status.getSnapshot(), { phase: "ready", snapshot: "retry" });
});
