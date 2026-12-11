import test from "node:test";
import assert from "node:assert/strict";
import { plateExclusionOverlays } from "../src/components/slicerPlateExclusions.js";

test("Cura clip and edge strips stay aligned with the centre-origin plate", () => {
  assert.deepEqual(plateExclusionOverlays([[0, 0, 235, 9.5], [220, 210, 235, 235]], 235, 235), [
    {x: 0, y: -112.75, width: 235, depth: 9.5},
    {x: 110, y: 105, width: 15, depth: 25},
  ]);
  assert.deepEqual(plateExclusionOverlays([[-1, 0, 9, 9], [0, 0, 235, 236], [0, 9, 1, 9], [0, 0, NaN, 6]], 235, 235), []);
  assert.deepEqual(plateExclusionOverlays(null, 235, 235), []);
});
