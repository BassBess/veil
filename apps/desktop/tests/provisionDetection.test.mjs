import assert from "node:assert/strict";
import { test } from "node:test";
import { provisionDetection } from "../src/provisionDetection.ts";

const bundles = [{ size: 15, source: "fixture-first" }, { size: 25, modelId: "fixture-repair" }];
const first = status => ({ id: "first", source: bundles[0].source, status });
const second = status => ({ id: "second", model_id: bundles[1].modelId, status });

function fixture(replies, shouldStop = () => false) {
  const updates = [];
  const calls = [];
  const command = async (name, args) => {
    calls.push([name, args?.action ?? args?.id ?? args?.source ?? args?.modelId]);
    assert.ok(replies.length, "Unexpected extra command " + name);
    const [expected, reply] = replies.shift();
    assert.equal(name, expected);
    return reply;
  };
  return { calls, updates, options: { command, wait: async () => {}, stopped: shouldStop,
    update: (job, total, completed) => updates.push([job.status, total, completed]) } };
}

test("verified cached files only activate the standard profile", async () => {
  const { calls, options } = fixture([["model_download_status", null], ["engine_configuration"]]);
  assert.equal(await provisionDetection([], options), "ready");
  assert.deepEqual(calls[1], ["engine_configuration", "profile_activate_recommended"]);
});

test("download, repair, and activate in order with combined progress", async () => {
  const { calls, updates, options } = fixture([
    ["model_download_status", null], ["start_model_download", first("running")],
    ["model_download_status", first("finished")], ["engine_configuration"],
    ["start_model_download", second("finished")], ["engine_configuration"],
  ]);
  assert.equal(await provisionDetection(bundles, options), "ready");
  assert.deepEqual(calls[3], ["engine_configuration", "prepare_standard_repair"]);
  assert.deepEqual(calls[5], ["engine_configuration", "profile_activate_recommended"]);
  assert.deepEqual(updates, [["running", 40, 0], ["finished", 40, 0], ["finished", 40, 15]]);
});

test("pause or interruption leaves activation untouched and resume reuses the ticket", async () => {
  for (const status of ["paused", "interrupted"]) {
    const { options } = fixture([
      ["model_download_status", null], ["start_model_download", first("running")],
      ["model_download_status", first(status)],
    ]);
    assert.equal(await provisionDetection(bundles, options), status);
    const retry = fixture([
      ["model_download_status", first(status)], ["resume_model_download", first("finished")],
      ["engine_configuration"],
    ]);
    assert.equal(await provisionDetection([bundles[0]], retry.options), "ready");
    assert.deepEqual(retry.calls[1], ["resume_model_download", "first"]);
  }
});

test("cancellation stops activation even if publication wins the race", async () => {
  let checks = 0;
  const { options } = fixture([
    ["model_download_status", null], ["start_model_download", first("running")],
    ["cancel_model_download"], ["model_download_status", first("finished")],
  ], () => ++checks > 1);
  assert.equal(await provisionDetection(bundles, options), "cancelled");
});

test("an unrelated saved transfer is preserved and failed verification cannot activate", async () => {
  const blocked = fixture([["model_download_status", { ...first("paused"), source: "other" }]]);
  assert.equal(await provisionDetection(bundles, blocked.options), "blocked");
  const failed = fixture([["model_download_status", null], ["start_model_download", first("failed")]]);
  assert.equal(await provisionDetection(bundles, failed.options), "failed");
});

test("transient polling failure never starts a second transfer or loses Advanced activation", async () => {
  const { calls, options } = fixture([
    ["model_download_status", null], ["start_model_download", first("running")],
    ["model_download_status", first("finished")], ["engine_configuration"],
  ]);
  let polls = 0;
  const command = (name, args) => {
    if (name === "model_download_status" && ++polls === 2) return Promise.reject(new Error("transient"));
    return options.command(name, args);
  };
  assert.equal(await provisionDetection([bundles[0]], {
    ...options, command, activation: "profile_activate_advanced",
  }), "ready");
  assert.equal(polls, 3);
  assert.equal(calls.filter(([name]) => name === "start_model_download").length, 1);
  assert.deepEqual(calls.at(-1), ["engine_configuration", "profile_activate_advanced"]);
});

test("a sustained poll failure stops after three attempts without activating", async () => {
  const { options } = fixture([]);
  let attempts = 0;
  const command = async name => {
    assert.equal(name, "model_download_status");
    attempts++;
    throw new Error("unavailable");
  };
  await assert.rejects(provisionDetection([], { ...options, command }), /unavailable/);
  assert.equal(attempts, 3);
});
