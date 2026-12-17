import assert from "node:assert/strict";
import test from "node:test";

const {activeJobKey, mergeJobProgress, requiresFullJobRefresh} = await import("../src/components/useSlicerJobPolling.js");

test("poll payload contains only active job IDs and remains bounded", () => {
  assert.equal(activeJobKey([{id: "b", status: "queued"}, {id: "a", status: "running"},
    {id: "b", status: "queued"}, {id: "c", status: "failed"}]), "a,b");
  assert.equal(activeJobKey(Array.from({length: 105}, (_, index) =>
    ({id: String(index), status: "queued"}))).split(",").length, 100);
});

test("tracking completion or disappearance requests full output metadata", () => {
  assert.equal(requiresFullJobRefresh(["a"], [{id: "a", status: "running"}]), false);
  assert.equal(requiresFullJobRefresh(["a"], [{id: "a", status: "completed"}]), true);
  assert.equal(requiresFullJobRefresh(["a"], []), true);
});

test("progress is merged without erasing settings or reverting finished state", () => {
  const finished = {id: "c", status: "completed", output_asset: {id: "file"}};
  const running = {id: "b", status: "running", settings: {paint: "private geometry"}};
  assert.deepEqual(mergeJobProgress([{id: "a", status: "queued", settings: {}}, running, finished], [
    {id: "a", status: "running", progress_phase: {stage: 3, elapsed_seconds: 9}},
    {id: "b", status: "queued"},
    {id: "c", status: "running"},
  ]), [
    {id: "a", status: "running", settings: {}, progress_phase: {stage: 3, elapsed_seconds: 9}},
    running, finished,
  ]);
});
