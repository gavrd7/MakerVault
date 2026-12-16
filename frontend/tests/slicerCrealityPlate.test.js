import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {crealityExpandedPlainPlate} from "../src/components/slicerCrealityPlate.js";

const plate = slots => slots.map(slot_id => ({material_slot: slot_id ? {slot_id} : null}));

test("four imported Creality parts can use three PLA slots without the unused bay", () => {
  assert.equal(crealityExpandedPlainPlate(plate(["1", "4", "3", "4"])), true);
  assert.equal(crealityExpandedPlainPlate(plate(["1", "4", "3", "2"])), true);
  assert.equal(crealityExpandedPlainPlate(plate(["1", "4", "1", "4"])), false);
  assert.equal(crealityExpandedPlainPlate(plate(["1", "4", "3", null])), false);
});

test("expanded routing rejects painted and modified parts", () => {
  for (const flag of [
    {colour_paint: {regions: [{}]}}, {fuzzy_skin_paint: {faces: {0: 1}}},
    {process_overrides: {wall_loops: 4}}, {negative_volumes: [{}]},
  ]) {
    const objects = plate(["1", "4", "3", "4"]);
    Object.assign(objects[0], flag);
    assert.equal(crealityExpandedPlainPlate(objects), false);
  }
});

test("Creality readiness and the actual submit handler share the expanded plate check", () => {
  const read = file => readFileSync(new URL(`../src/components/${file}`, import.meta.url), "utf8");
  const prepare = read("SlicerPrepareWorkspace.jsx");
  const workbench = read("SlicerWorkbench.jsx");
  assert.match(prepare, /crealityExpandedPlainPlate\(objects\)/);
  assert.ok(prepare.includes("!(multiMaterialReadyForExport || crealityTwoStlReady || crealityPaintReady || crealityExpandedReady)"));
  assert.match(workbench, /const expanded = crealityExpandedPlainPlate\(plateObjects\)/);
  assert.doesNotMatch(prepare, /currently supports two models using two filaments/);
});
