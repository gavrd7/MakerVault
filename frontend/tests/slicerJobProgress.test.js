import test from "node:test";
import assert from "node:assert/strict";
import { sliceJobNativePercent, sliceJobProgressLabel } from "../src/components/slicerJobProgress.js";

test("shows known stage and elapsed time, never a percentage or estimate", () => {
  assert.equal(sliceJobProgressLabel({status: "queued", progress_phase: {stage: 1, stage_count: 4}}),
    "Stage 1 of 4 · Waiting in the slicing queue.");
  assert.equal(sliceJobProgressLabel({status: "running", message: "Waiting for worker.", progress_phase: {stage: 3, stage_count: 4, elapsed_seconds: 72}}),
    "Stage 3 of 4 · Waiting for worker. · 1m 12s elapsed");
  assert.equal(sliceJobProgressLabel({status: "running", progress: 5}), "Slice in progress.");
  assert.equal(sliceJobProgressLabel({status: "completed", progress: 100}), "");
});

test("labels native progress with the active engine and stage only", () => {
  const job = {status: "running", engine: "orcaslicer", message: "Working", progress_phase: {stage: 3, stage_count: 4},
    native_progress: {total_percent: 42}};
  assert.equal(sliceJobNativePercent(job), 42);
  assert.equal(sliceJobProgressLabel(job), "Stage 3 of 4 · Working · OrcaSlicer reports 42%");
  assert.equal(sliceJobProgressLabel({...job, engine: "bambustudio"}),
    "Stage 3 of 4 · Working · Bambu Studio reports 42%");
  assert.equal(sliceJobProgressLabel({...job, engine: "snapmakerorca", native_progress: null}),
    "Stage 3 of 4 · Working");
  assert.equal(sliceJobNativePercent({...job, progress_phase: {stage: 4}}), undefined);
  assert.equal(sliceJobNativePercent({...job, native_progress: {total_percent: 101}}), undefined);
  assert.equal(sliceJobNativePercent({...job, status: "failed"}), undefined);
});
