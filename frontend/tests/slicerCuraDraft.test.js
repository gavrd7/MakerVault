import test from "node:test";
import assert from "node:assert/strict";
import {restoreCuraDraftOptions} from "../src/components/slicerCuraDraft.js";
import {curaSwatchKey} from "../src/components/slicerCuraColour.js";

const selection = {version: "5.14.0", machine: "ultimaker_s5", quality: "normal",
  material: "pla", material_2: "pla"};
const receipt = "a".repeat(64);
const recipe = {...selection, sourceReceipt: receipt, bed: {tower_width_mm: 40, colour_tower: true}};
const saved = {selection, receipt, instances: ["left", "right"], tools: [1, 0], prime_tower: {x: 55, y: 60}};
const model = instance_id => ({instance_id});

test("dual Cura draft restores tools by instance and only restores tower on the complete plate", () => {
  const reversed = [model("right"), model("left")];
  const expected = {tools: {left: 1, right: 0}, autoSupports: false, swatches: {}, tower: saved.prime_tower};
  assert.deepEqual(restoreCuraDraftOptions(saved, recipe, reversed), expected);
  assert.deepEqual(restoreCuraDraftOptions(saved, recipe, [model("left")]), {
    ...expected, tools: {left: 1}, tower: null,
  });
  assert.equal(restoreCuraDraftOptions(saved, recipe, [...reversed, model("new")]).tower, null);
});

test("Cura draft never reapplies routing from a changed source or profile", () => {
  const expected = {tools: {}, autoSupports: false, swatches: {}, tower: null};
  for (const changes of [{sourceReceipt: "b".repeat(64)}, {quality: "draft"}, {material_2: "abs"}]) {
    assert.deepEqual(restoreCuraDraftOptions(saved, {...recipe, ...changes}, [model("left"), model("right")]), expected);
  }
  assert.deepEqual(restoreCuraDraftOptions(null, recipe, [model("left")]), expected);
});

test("Cura draft only restores brush choices for the matching painted model", () => {
  const painted = {instance_id: "painted", colour_paint: {palette: [{label: "Blue", color: "#0000ff"}]}};
  const draft = {selection, receipt, instances: [painted.instance_id],
    brush: {auto_supports: true, swatches: [{slot: 0, tool: 1}]}};
  const restored = restoreCuraDraftOptions(draft, recipe, [painted]);
  assert.equal(restored.autoSupports, true);
  assert.deepEqual(Object.values(restored.swatches), [1]);
  assert.equal(restoreCuraDraftOptions(draft, recipe, [{...painted, instance_id: "replacement"}]).autoSupports, false);
  assert.deepEqual(restoreCuraDraftOptions(draft, recipe, [painted, model("new")]).swatches, {});
});

test("paired support options restore only to the same model instances and qualified signed recipe", () => {
  const selected = {...recipe, bed: {...recipe.bed, two_model_brush: true}};
  const pair = {...saved, instances: ["left", "right"], tools: [],
    brush: {mode: "seam+support", auto_supports: true}, prime_tower: null};
  assert.equal(restoreCuraDraftOptions(pair, selected, [model("right"), model("left")]).autoSupports, true);
  assert.equal(restoreCuraDraftOptions(pair, selected, [model("left"), model("replacement")]).autoSupports, false);
  assert.equal(restoreCuraDraftOptions(pair, recipe, [model("left"), model("right")]).autoSupports, false);
});

test("two S5 colour masks restore swatches by saved model ID, not list order", () => {
  const first = {...model("left"), colour_paint: {palette: [{label: "Warm", color: "#ff6600"}]}};
  const second = {...model("right"), colour_paint: {palette: [{label: "Warm", color: "#ff6600"}]}};
  const selected = {...recipe, bed: {...recipe.bed, colour_pair: true}};
  const draft = {...saved, tools: [], instances: ["left", "right"], brush: {
    mode: "colour", auto_supports: false, swatches: [
      {instance_id: "right", swatches: [{slot: 0, tool: 1}]},
      {instance_id: "left", swatches: [{slot: 0, tool: 0}]},
    ],
  }};
  const restored = restoreCuraDraftOptions(draft, selected, [second, first]).swatches;
  assert.equal(restored[curaSwatchKey(second, 0)], 1);
  assert.equal(restored[curaSwatchKey(first, 0)], 0);
  assert.deepEqual(restoreCuraDraftOptions(draft, recipe, [second, first]).swatches, {});
  assert.deepEqual(restoreCuraDraftOptions(draft, selected, [second, model("foreign")]).swatches, {});
});
