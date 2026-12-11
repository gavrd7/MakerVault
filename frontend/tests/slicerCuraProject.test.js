import test from "node:test";
import assert from "node:assert/strict";
import {captureCuraProjectRecipe, restoreCuraProjectOptions} from "../src/components/slicerCuraProject.js";
import {curaSwatchKey} from "../src/components/slicerCuraColour.js";

const first = {instance_id: "first"};
const second = {instance_id: "second"};
const paint = {instance_id: "painted", colour_paint: {
  palette: [{color: "#112233", label: "Accent"}], regions: [{slot: 0}],
}};
const plates = [{id: "plate-one", objects: [first, second]}, {id: "plate-two", objects: [paint]}];
const recipe = {version: "5.14.0", machine: "ultimaker_s5", material: "pla", material_2: "pla", quality: "fast",
  sourceReceipt: "a".repeat(64), bed: {tools: 2, colour_brush: true, colour_support: true, tower_width_mm: 40}};
const key = curaSwatchKey(paint, 0);
const options = {tools: {second: 0, first: 1, removed: 0}, swatches: {[key]: 1},
  supports: {"plate-two": true}, towers: {"plate-one": {enabled: true, position: {x: 130, y: 170, tools: [{min_volume_mm3: 12}, {wipe_inactive_nozzle: false}]}}}};

test("Cura archives keep per-plate tower/support and stable tool and swatch assignments", () => {
  const saved = captureCuraProjectRecipe(plates, recipe, options);
  assert.equal(saved.receipt, recipe.sourceReceipt);
  assert.deepEqual(saved.plate_options["plate-one"].tools, {first: 1, second: 0});
  const reordered = [{...plates[0], objects: [second, first]}, plates[1]];
  const restored = restoreCuraProjectOptions(saved, recipe, reordered);
  assert.deepEqual(restored, {matched: true, tools: {first: 1, second: 0}, supports: options.supports,
    swatches: options.swatches, towers: options.towers});
  assert.deepEqual(captureCuraProjectRecipe(reordered, null, options, saved), saved);
});

test("reselecting changed receipt or profile doesn't reactivate archived options", () => {
  const saved = captureCuraProjectRecipe(plates, recipe, options);
  for (const next of [{...recipe, sourceReceipt: "b".repeat(64)}, {...recipe, quality: "fine"},
    {...recipe, material_2: "abs"}, {...recipe, machine: "ultimaker_s7"}]) {
    assert.deepEqual(restoreCuraProjectOptions(saved, next, plates),
      {matched: false, tools: {}, swatches: {}, supports: {}, towers: {}});
  }
});

test("a Cura archive keeps both exact signed nozzle selectors and cannot match the legacy recipe", () => {
  const single = {...recipe, bed: {tools: 1}, material_2: undefined,
    variant_path: "variants/vendor/nozzle.inst.cfg", variant_quality_path: "quality/vendor/tool.inst.cfg"};
  const saved = captureCuraProjectRecipe(plates, single, options);
  assert.equal(saved.selection.variant_path, single.variant_path);
  assert.equal(saved.selection.variant_quality_path, single.variant_quality_path);
  assert.equal(restoreCuraProjectOptions(saved, single, plates).matched, true);
  for (const changed of [{variant_path: undefined}, {variant_quality_path: "quality/other.inst.cfg"}]) {
    assert.equal(restoreCuraProjectOptions(saved, {...single, ...changed}, plates).matched, false);
  }
});

test("signed Cura plate adhesion is advisory until the exact nozzle recipe is reselected", () => {
  const one = [plates[0]];
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, brush_modes: ["support"]},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .6}};
  const settings = {...options, tools: {}, towers: {}, supports: {"plate-one": true}, adhesion: {"plate-one": "brim"}};
  const file = captureCuraProjectRecipe(one, signed, settings);
  assert.equal(file.plate_options["plate-one"].adhesion, "brim");
  assert.equal(captureCuraProjectRecipe(one, null, settings, file).plate_options["plate-one"].adhesion, "brim");
  assert.deepEqual(restoreCuraProjectOptions(file, signed, one).adhesion, {"plate-one": "brim"});
  assert.equal(restoreCuraProjectOptions(file, {...signed, variant_path: undefined}, one).adhesion, undefined);
});

test("a native raft stays bound to its exact signed portable recipe", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, object_walls: true},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const saved = captureCuraProjectRecipe(plates, signed, {...options, adhesion: {"plate-one": "raft"}});
  assert.equal(saved.plate_options["plate-one"].adhesion, "raft");
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].adhesion, "raft");
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).adhesion, {"plate-one": "raft"});
  assert.equal(restoreCuraProjectOptions(saved, {...signed, sourceReceipt: "b".repeat(64)}, plates).adhesion, undefined);
});

test("archive retains adaptive intent without rebinding a different runtime or nozzle", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const saved = captureCuraProjectRecipe(plates, signed, {...options, adaptive: {"plate-one": true}});
  assert.equal(saved.plate_options["plate-one"].adaptive_layers, true);
  assert.equal(saved.plate_options["plate-two"].adaptive_layers, undefined);
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].adaptive_layers, true);
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).adaptive, {"plate-one": true});
  assert.equal(restoreCuraProjectOptions(saved, {...signed, quality: "other"}, plates).adaptive, undefined);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).adaptive, undefined);
});

test("native tree support choice is advisory until the signed single-tool recipe matches", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const saved = captureCuraProjectRecipe(plates, signed, {...options, supportStructure: {"plate-one": "tree"}});
  assert.equal(saved.plate_options["plate-one"].support_structure, "tree");
  assert.equal(saved.plate_options["plate-two"].support_structure, undefined);
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].support_structure, "tree");
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).supportStructure, {"plate-one": "tree"});
  assert.equal(restoreCuraProjectOptions(saved, {...signed, sourceReceipt: "b".repeat(64)}, plates).supportStructure, undefined);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).supportStructure, undefined);
});

test("build-plate-only intent stays advisory until the exact signed nozzle is reselected", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const chosen = {...options, supportPlacement: {"plate-one": "buildplate"}};
  const saved = captureCuraProjectRecipe(plates, signed, chosen);
  assert.equal(saved.plate_options["plate-one"].support_placement, "buildplate");
  assert.equal(captureCuraProjectRecipe(plates, null, chosen, saved).plate_options["plate-one"].support_placement, "buildplate");
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).supportPlacement, {"plate-one": "buildplate"});
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).supportPlacement, undefined);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, sourceReceipt: "b".repeat(64)}, plates).supportPlacement, undefined);
});

test("Cura ironing is portable advice per plate until the exact recipe is reselected", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, object_walls: true},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const chosen = {...options, ironing: {"plate-one": "topmost", "plate-two": "solid"}};
  const saved = captureCuraProjectRecipe(plates, signed, chosen);
  assert.equal(saved.plate_options["plate-one"].ironing_type, "topmost");
  assert.equal(saved.plate_options["plate-two"].ironing_type, undefined);
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).ironing, {"plate-one": "topmost"});
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].ironing_type, "topmost");
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).ironing, undefined);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, sourceReceipt: "b".repeat(64)}, plates).ironing, undefined);
});

test("Cura seam position is per plate, advisory and does not remap Aligned", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, object_walls: true},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const chosen = {...options, seamPosition: {"plate-one": "rear", "plate-two": "aligned"}};
  const saved = captureCuraProjectRecipe(plates, signed, chosen);
  assert.equal(saved.plate_options["plate-one"].seam_position, "rear");
  assert.equal(saved.plate_options["plate-two"].seam_position, undefined);
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).seamPosition, {"plate-one": "rear"});
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].seam_position, "rear");
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).seamPosition, undefined);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, sourceReceipt: "b".repeat(64)}, plates).seamPosition, undefined);
});

test("Cura sparse infill uses the explicit native pattern and does not approximate foreign names", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, object_walls: true},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const chosen = {...options, sparseInfillPattern: {"plate-one": "cubicsubdiv", "plate-two": "adaptivecubic"}};
  const saved = captureCuraProjectRecipe(plates, signed, chosen);
  assert.equal(saved.plate_options["plate-one"].sparse_infill_pattern, "cubicsubdiv");
  assert.equal(saved.plate_options["plate-two"].sparse_infill_pattern, undefined);
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).sparseInfillPattern, {"plate-one": "cubicsubdiv"});
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].sparse_infill_pattern, "cubicsubdiv");
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).sparseInfillPattern, undefined);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, sourceReceipt: "b".repeat(64)}, plates).sparseInfillPattern, undefined);
});

test("native Cura top and bottom skin patterns are portable and isolated by plate", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, object_walls: true},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const exterior = {"plate-one": {top_surface_pattern: "zigzag", bottom_surface_pattern: "concentric"}};
  const chosen = {...options, exterior: {...exterior, "plate-two": {bottom_surface_pattern: "monotonic_lines"}}};
  const saved = captureCuraProjectRecipe(plates, signed, chosen);
  assert.equal(saved.plate_options["plate-one"].top_surface_pattern, "zigzag");
  assert.equal(saved.plate_options["plate-one"].bottom_surface_pattern, "concentric");
  assert.equal(saved.plate_options["plate-two"].bottom_surface_pattern, undefined);
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).exterior, exterior);
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].bottom_surface_pattern, "concentric");
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).exterior, undefined);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, sourceReceipt: "b".repeat(64)}, plates).exterior, undefined);
});

test("Cura portable process values are per-plate and preserve explicit zero", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, object_walls: true},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const process = {"plate-one": {sparse_infill_density: 0, wall_loops: 4, top_shell_layers: 0, bottom_shell_layers: 7}};
  const saved = captureCuraProjectRecipe(plates, signed, {...options, process});
  assert.equal(saved.plate_options["plate-one"].top_shell_layers, 0);
  assert.equal(saved.plate_options["plate-two"].top_shell_layers, undefined);
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, plates).process, process);
  assert.equal(captureCuraProjectRecipe(plates, null, options, saved).plate_options["plate-one"].sparse_infill_density, 0);
  assert.equal(restoreCuraProjectOptions(saved, {...signed, nozzle: {plain_only: true}}, plates).process, undefined);
});

test("portable Spiral vase intent follows the matching signed Cura recipe, not another nozzle", () => {
  const signed = {...recipe, material_2: undefined, bed: {tools: 1, object_walls: true},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg", nozzle: {diameter_mm: .4}};
  const one = [{...plates[0], objects: [first]}];
  const settings = {...options, towers: {}, spiral: {"plate-one": true}};
  const saved = captureCuraProjectRecipe(one, signed, settings);
  assert.equal(saved.plate_options["plate-one"].spiral_vase, true);
  assert.equal(captureCuraProjectRecipe(one, null, settings, saved).plate_options["plate-one"].spiral_vase, true);
  assert.deepEqual(restoreCuraProjectOptions(saved, signed, one).spiral, {"plate-one": true});
  assert.equal(restoreCuraProjectOptions(saved, {...signed, variant_quality_path: "quality/other.inst.cfg"}, one).spiral, undefined);
});

test("Cura portable standby is separate from tower and is restored only on exact source", () => {
  const enabled = {...recipe, bed: {...recipe.bed, tool_standby: true}};
  const standby = {"plate-one": [null, 165]};
  const archive = captureCuraProjectRecipe(plates, enabled, {...options, standby});
  assert.deepEqual(archive.plate_options["plate-one"].tool_standby, standby["plate-one"]);
  assert.equal(archive.plate_options["plate-two"].tool_standby, undefined);
  assert.deepEqual(restoreCuraProjectOptions(archive, enabled, plates).standby, standby);
  assert.equal(restoreCuraProjectOptions(archive, recipe, plates).standby, undefined);
  assert.equal(restoreCuraProjectOptions(archive, {...enabled, sourceReceipt: "b".repeat(64)}, plates).standby, undefined);
});
