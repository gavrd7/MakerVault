import test from "node:test";
import assert from "node:assert/strict";
import {restoreCuraDraftOptions, resumeCuraDraftRecipe} from "../src/components/slicerCuraDraft.js";
import {curaSwatchKey} from "../src/components/slicerCuraColour.js";

const selection = {version: "5.14.0", machine: "ultimaker_s5", quality: "normal",
  material: "pla", material_2: "pla"};
const receipt = "a".repeat(64);
const recipe = {...selection, sourceReceipt: receipt, bed: {tower_width_mm: 40, colour_tower: true}};
const saved = {selection, receipt, instances: ["left", "right"], tools: [1, 0], prime_tower: {x: 55, y: 60, tools: [{min_volume_mm3: 12}, {wipe_inactive_nozzle: false}]}};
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

test("two S5 colour masks only reopen a tower for the same source, models and qualification", () => {
  const objects = [model("left"), model("right")];
  const pair = {...saved, tools: [], brush: {mode: "colour", auto_supports: false, swatches: []}};
  const signed = {...recipe, bed: {...recipe.bed, colour_pair: true, colour_pair_tower: true}};
  assert.deepEqual(restoreCuraDraftOptions(pair, signed, objects.slice().reverse()).tower, saved.prime_tower);
  assert.equal(restoreCuraDraftOptions(pair, {...signed, bed: {...signed.bed, colour_pair_tower: false}}, objects).tower, null);
  assert.equal(restoreCuraDraftOptions(pair, signed, [objects[0], model("replacement")]).tower, null);
  assert.equal(restoreCuraDraftOptions({...pair, receipt: "b".repeat(64)}, signed, objects).tower, null);
});

test("larger colour drafts reopen once all original instances and the signed limit match", () => {
  const objects = ["left", "middle", "right"].map(instance_id => ({
    ...model(instance_id), colour_paint: {palette: [{label: "Blue", color: "#0000ff"}]},
  }));
  const draft = {...saved, tools: [], instances: objects.map(object => object.instance_id),
    brush: {mode: "colour", auto_supports: false, swatches: objects.map(object => ({
      instance_id: object.instance_id, swatches: [{slot: 0, tool: 1}],
    }))}};
  const signed = {...recipe, bed: {...recipe.bed,
    colour_pair: true, colour_pair_tower: true, multi_model_colour_limit: 12}};
  const restored = restoreCuraDraftOptions(draft, signed, objects.slice().reverse());
  assert.deepEqual(restored.tower, saved.prime_tower);
  assert.deepEqual(Object.values(restored.swatches), [1, 1, 1]);
  assert.deepEqual(restoreCuraDraftOptions(draft, {...signed, bed: {...signed.bed,
    multi_model_colour_limit: undefined}}, objects).swatches, {});
});

test("paired colour and support restores the prime tower only with the exact signed combination", () => {
  const selected = {...recipe, bed: {...recipe.bed,
    colour_pair: true, colour_pair_tower: true, colour_pair_support: true}};
  const objects = [model("left"), model("right")];
  const draft = {...saved, tools: [], brush: {mode: "colour+support", auto_supports: true, swatches: []}};
  const restored = restoreCuraDraftOptions(draft, selected, objects);
  assert.equal(restored.autoSupports, true);
  assert.equal(restored.tower, null);
  const signed = {...selected, bed: {...selected.bed, colour_pair_support_tower: true}};
  assert.deepEqual(restoreCuraDraftOptions(draft, signed, objects).tower, saved.prime_tower);
  assert.equal(restoreCuraDraftOptions(draft, {...selected, bed: {...selected.bed, colour_pair_support: false}},
    objects).autoSupports, false);
});

test("larger combined colour/support drafts require a signed support count, not just colour", () => {
  const objects = ["left", "middle", "right"].map(model);
  const selected = {...recipe, bed: {...recipe.bed, colour_pair: true, colour_pair_support: true,
    colour_pair_support_tower: true, multi_model_colour_limit: 12}};
  const draft = {...saved, tools: [], instances: objects.map(row => row.instance_id),
    brush: {mode: "colour+support", auto_supports: true, swatches: []}};
  assert.equal(restoreCuraDraftOptions(draft, selected, objects).autoSupports, false);
  const qualified = {...selected, bed: {...selected.bed, multi_model_colour_support_limit: 12}};
  const result = restoreCuraDraftOptions(draft, qualified, objects.slice().reverse());
  assert.equal(result.autoSupports, true);
  assert.deepEqual(result.tower, saved.prime_tower);
});

test("S5 painted drafts with a plain companion need the signed companion capability", () => {
  const painted = {...model("left"), colour_paint: {palette: [{color: "#ff6600"}]}};
  const plain = model("right");
  const draft = {...saved, tools: [], brush: {mode: "colour+support", auto_supports: true, swatches: [
    {instance_id: "left", swatches: [{slot: 0, tool: 1}]}, {instance_id: "right", swatches: []},
  ]}};
  const bed = {...recipe.bed, colour_pair: true, colour_pair_support: true, colour_pair_support_tower: true};
  const objects = [plain, painted];
  assert.deepEqual(restoreCuraDraftOptions(draft, {...recipe, bed}, objects),
    {tools: {}, autoSupports: false, swatches: {}, tower: null});
  assert.deepEqual(restoreCuraDraftOptions(draft, {...recipe, bed: {...bed, colour_plain_companions: true}}, objects),
    {tools: {}, autoSupports: true, swatches: {[curaSwatchKey(painted, 0)]: 1}, tower: saved.prime_tower});
});

test("S5 drafts only reopen support-only companions with the distinct capability", () => {
  const painted = {...model("left"), colour_paint: {palette: [{color: "#ff6600"}]}};
  const support = {...model("right"), support_paint: {regions: [{}]}};
  const draft = {...saved, tools: [], brush: {mode: "colour+support", auto_supports: true, swatches: [
    {instance_id: "left", swatches: [{slot: 0, tool: 1}]}, {instance_id: "right", swatches: []},
  ]}};
  const bed = {...recipe.bed, colour_pair: true, colour_pair_support: true, colour_plain_companions: true,
    colour_pair_support_tower: true};
  assert.equal(restoreCuraDraftOptions(draft, {...recipe, bed}, [support, painted]).autoSupports, false);
  const qualified = {...recipe, bed: {...bed, colour_support_companions: true}};
  assert.deepEqual(restoreCuraDraftOptions(draft, qualified, [support, painted]),
    {tools: {}, autoSupports: true, swatches: {[curaSwatchKey(painted, 0)]: 1}, tower: saved.prime_tower});
});

test("one-click Cura resume preserves the saved version and exact profile identifiers", () => {
  const bed = {size_mm: [330, 240], tools: 2, offline_queue_available: true};
  const result = {engine: "cura", preview_only: true, version: selection.version,
    machine: selection.machine, source_receipt: receipt, bed};
  assert.deepEqual(resumeCuraDraftRecipe(saved, result), {
    ...selection, sourceReceipt: receipt, bed, printerLabel: selection.machine,
    qualityLabel: selection.quality, materialLabel: selection.material, material2Label: selection.material_2,
  });
  const single = {...selection, material_2: undefined};
  assert.equal(resumeCuraDraftRecipe({...saved, selection: single}, {...result, bed: {...bed, tools: 1}}).material2Label, null);
});

test("Cura draft resume fails closed after removal, receipt change, or admission loss", () => {
  const bed = {size_mm: [330, 240], tools: 2, offline_queue_available: true};
  const result = {engine: "cura", preview_only: true, version: selection.version,
    machine: selection.machine, source_receipt: receipt, bed};
  for (const candidate of [null, {...result, version: "5.13.0"}, {...result, machine: "other"},
    {...result, source_receipt: "b".repeat(64)}, {...result, bed: {...bed, offline_queue_available: false}},
    {...result, bed: {...bed, tools: 1}}, {...result, bed: {...bed, size_mm: [0, 240]}}]) {
    assert.throws(() => resumeCuraDraftRecipe(saved, candidate), /Your edits are intact/);
  }
});

test("a signed variant draft cannot resume from bed-only admission and silently select the default nozzle", () => {
  const signed = {...saved, selection: {...selection, material_2: undefined,
    variant_path: "variants/vendor/nozzle.inst.cfg", variant_quality_path: "quality/vendor/tool.inst.cfg"}};
  const placement = {engine: "cura", preview_only: true, version: selection.version,
    machine: selection.machine, source_receipt: receipt,
    bed: {tools: 1, size_mm: [235, 235], offline_queue_available: true}};
  assert.throws(() => resumeCuraDraftRecipe(signed, placement), /exact signed Cura nozzle profile/);
});

test("a signed nozzle draft resumes only after both resource digests are revalidated", () => {
  const signed = {...saved, selection: {...selection, material_2: undefined,
    variant_path: "variants/vendor/nozzle.inst.cfg", variant_quality_path: "quality/vendor/tool.inst.cfg"}};
  signed.nozzle = {resource: signed.selection.variant_path, tool_quality_resource: signed.selection.variant_quality_path,
    sha256: "b".repeat(64), tool_quality_sha256: "c".repeat(64), diameter_mm: .6};
  const choice = {...signed.selection, nozzle: signed.nozzle,
    process_defaults: {layer_height: .2, outer_wall_width_percent: 100, sparse_infill_density: 0, ignored: 7}};
  const placement = {engine: "cura", preview_only: true, version: selection.version,
    machine: selection.machine, source_receipt: receipt,
    bed: {tools: 1, size_mm: [235, 235], offline_queue_available: true}};
  const resumed = resumeCuraDraftRecipe(signed, {...placement, verifiedNozzleOptions: [choice]});
  assert.deepEqual(resumed.nozzle, signed.nozzle);
  assert.deepEqual(resumed.processDefaults, {layer_height: .2, outer_wall_width_percent: 100, sparse_infill_density: 0});
  assert.equal(restoreCuraDraftOptions(signed, resumed, []).process, undefined);
  for (const changed of [{sha256: "d".repeat(64)}, {tool_quality_sha256: "d".repeat(64)}, {diameter_mm: .4}]) {
    assert.throws(() => resumeCuraDraftRecipe(signed, {
      ...placement, verifiedNozzleOptions: [{...choice, nozzle: {...signed.nozzle, ...changed}}],
    }), /exact signed Cura nozzle profile/);
  }
});

test("plain Cura nozzle controls resume only on the original verified signed draft", () => {
  const picked = {...selection, material_2: undefined, variant_path: "variants/nozzle.inst.cfg",
    variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...picked, sourceReceipt: receipt, bed: {}, nozzle: {diameter_mm: .6}};
  const draft = {selection: picked, receipt, instances: ["plain"], plate_controls: {adhesion: "none", auto_supports: true}};
  assert.deepEqual(restoreCuraDraftOptions(draft, signed, [model("plain")]),
    {tools: {}, autoSupports: true, swatches: {}, adhesion: "none", tower: null});
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("replaced")]).adhesion, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, sourceReceipt: "b".repeat(64)}, [model("plain")]).autoSupports, false);
});

test("signed Cura plain pair restores one plate setting to the same two bodies", () => {
  const selection = {version: "5.14.0", variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...selection, sourceReceipt: receipt, nozzle: {diameter_mm: .6}, bed: {}};
  const draft = {selection, receipt, instances: ["cantilever", "cube"], plate_controls: {adhesion: "brim", auto_supports: true}};
  assert.deepEqual(restoreCuraDraftOptions(draft, signed, [model("cube"), model("cantilever")]),
    {tools: {}, autoSupports: true, swatches: {}, adhesion: "brim", tower: null});
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("cantilever")]).adhesion, undefined);
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("cantilever"), model("replacement")]).autoSupports, false);
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("cantilever"), model("cantilever")]).autoSupports, false);
});

test("signed paint draft restores native adhesion only to its original model and eligible nozzle", () => {
  const selection = {version: "5.14.0", variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...selection, sourceReceipt: receipt, nozzle: {diameter_mm: .4}, bed: {}};
  const draft = {selection, receipt, instances: ["painted"], brush: {mode: "seam", auto_supports: false},
    model_adhesion: "brim"};
  assert.deepEqual(restoreCuraDraftOptions(draft, signed, [model("painted")]),
    {tools: {}, autoSupports: false, swatches: {}, adhesion: "brim", tower: null});
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("replacement")]).adhesion, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, nozzle: null}, [model("painted")]).adhesion, undefined);
  assert.deepEqual(restoreCuraDraftOptions({...draft, brush: {mode: "seam+support", auto_supports: true},
    model_adhesion: "none"}, signed, [model("painted")]),
    {tools: {}, autoSupports: true, swatches: {}, adhesion: "none", tower: null});
  assert.equal(restoreCuraDraftOptions({...draft, brush: {mode: "support", auto_supports: false}},
    signed, [model("painted")]).adhesion, "brim");
  assert.equal(restoreCuraDraftOptions({...draft, brush: {mode: "colour", auto_supports: false}},
    signed, [model("painted")]).adhesion, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, nozzle: {...signed.nozzle, plain_only: true}},
    [model("painted")]).adhesion, undefined);
});

test("automatic adaptive layers restore only for the same signed single-tool plate", () => {
  const chosen = {...recipe, material_2: undefined, nozzle: {diameter_mm: .4},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg"};
  const draft = {selection: {...selection, material_2: undefined,
    variant_path: chosen.variant_path, variant_quality_path: chosen.variant_quality_path},
    receipt, instances: ["left"], plate_controls: {adhesion: "none", auto_supports: false, adaptive_layers: true}};
  assert.equal(restoreCuraDraftOptions(draft, chosen, [model("left")]).adaptiveLayers, true);
  assert.equal(restoreCuraDraftOptions(draft, {...chosen, nozzle: {plain_only: true}}, [model("left")]).adaptiveLayers, undefined);
  assert.equal(restoreCuraDraftOptions(draft, chosen, [model("right")]).adaptiveLayers, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...chosen, sourceReceipt: "b".repeat(64)}, [model("left")]).adaptiveLayers, undefined);
});

test("native tree support restores independently of automatic support enable", () => {
  const chosen = {...recipe, material_2: undefined, nozzle: {diameter_mm: .4},
    variant_path: "variants/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg"};
  const draft = {selection: {...selection, material_2: undefined,
    variant_path: chosen.variant_path, variant_quality_path: chosen.variant_quality_path},
    receipt, instances: ["left"], plate_controls: {adhesion: "none", auto_supports: false, support_structure: "tree"}};
  const restored = restoreCuraDraftOptions(draft, chosen, [model("left")]);
  assert.equal(restored.supportStructure, "tree");
  assert.equal(restored.autoSupports, false);
  assert.equal(restoreCuraDraftOptions(draft, chosen, [model("replacement")]).supportStructure, undefined);
});

test("build-plate-only Cura supports restore independently of the plate switch", () => {
  const picked = {...selection, material_2: undefined, variant_path: "variants/nozzle.inst.cfg",
    variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...picked, sourceReceipt: receipt, bed: {}, nozzle: {diameter_mm: .4}};
  const draft = {selection: picked, receipt, instances: ["plain"],
    plate_controls: {adhesion: "none", auto_supports: false, support_placement: "buildplate"}};
  const restored = restoreCuraDraftOptions(draft, signed, [model("plain")]);
  assert.equal(restored.supportPlacement, "buildplate");
  assert.equal(restored.autoSupports, false);
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("replacement")]).supportPlacement, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, sourceReceipt: "b".repeat(64)}, [model("plain")]).supportPlacement, undefined);
});

test("only exact signed Cura drafts restore supported ironing modes", () => {
  const picked = {...selection, material_2: undefined, variant_path: "variants/nozzle.inst.cfg",
    variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...picked, sourceReceipt: receipt, bed: {object_walls: true}, nozzle: {diameter_mm: .4}};
  const controls = {adhesion: "none", auto_supports: false, ironing_type: "topmost"};
  const draft = {selection: picked, receipt, instances: ["plain"], plate_controls: controls};
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("plain")]).ironingType, "topmost");
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("replacement")]).ironingType, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, sourceReceipt: "b".repeat(64)}, [model("plain")]).ironingType, undefined);
  assert.equal(restoreCuraDraftOptions({...draft, plate_controls: {...controls, ironing_type: "solid"}}, signed, [model("plain")]).ironingType, undefined);
});

test("only the exact signed draft restores a supported seam choice", () => {
  const picked = {...selection, material_2: undefined, variant_path: "variants/nozzle.inst.cfg",
    variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...picked, sourceReceipt: receipt, bed: {object_walls: true}, nozzle: {diameter_mm: .4}};
  const controls = {adhesion: "none", auto_supports: false, seam_position: "nearest"};
  const draft = {selection: picked, receipt, instances: ["plain"], plate_controls: controls};
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("plain")]).seamPosition, "nearest");
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("replacement")]).seamPosition, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, sourceReceipt: "b".repeat(64)}, [model("plain")]).seamPosition, undefined);
  assert.equal(restoreCuraDraftOptions({...draft, plate_controls: {...controls, seam_position: "aligned"}}, signed, [model("plain")]).seamPosition, undefined);
});

test("only the exact signed receipt restores a bounded Cura sparse infill pattern", () => {
  const picked = {...selection, material_2: undefined, variant_path: "variants/nozzle.inst.cfg",
    variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...picked, sourceReceipt: receipt, bed: {object_walls: true}, nozzle: {diameter_mm: .4}};
  const controls = {adhesion: "none", auto_supports: false, sparse_infill_pattern: "honeycomb"};
  const draft = {selection: picked, receipt, instances: ["plain"], plate_controls: controls};
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("plain")]).sparseInfillPattern, "honeycomb");
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("replacement")]).sparseInfillPattern, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, sourceReceipt: "b".repeat(64)}, [model("plain")]).sparseInfillPattern, undefined);
  assert.equal(restoreCuraDraftOptions({...draft, plate_controls: {...controls, sparse_infill_pattern: "octagramspiral"}}, signed, [model("plain")]).sparseInfillPattern, undefined);
});

test("native exterior skin choices restore independently, never a shared skin alias", () => {
  const picked = {...selection, material_2: undefined, variant_path: "variants/nozzle.inst.cfg",
    variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...picked, sourceReceipt: receipt, bed: {object_walls: true}, nozzle: {diameter_mm: .4}};
  const exterior = {top_surface_pattern: "monotonic_lines", bottom_surface_pattern: "concentric"};
  const draft = {selection: picked, receipt, instances: ["plain"], plate_controls: {adhesion: "none", auto_supports: false, ...exterior}};
  assert.deepEqual(restoreCuraDraftOptions(draft, signed, [model("plain")]).exterior, exterior);
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("other")]).exterior, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, sourceReceipt: "b".repeat(64)}, [model("plain")]).exterior, undefined);
  assert.deepEqual(restoreCuraDraftOptions({...draft, plate_controls: {...draft.plate_controls,
    bottom_surface_pattern: "monotonic_lines", top_bottom_pattern: "concentric"}}, signed, [model("plain")]).exterior,
  {top_surface_pattern: "monotonic_lines"});
});

test("Cura draft restores zero plate process overrides only on the original signed plate", () => {
  const picked = {...selection, material_2: undefined, variant_path: "variants/nozzle.inst.cfg",
    variant_quality_path: "quality/tool.inst.cfg"};
  const signed = {...picked, sourceReceipt: receipt, bed: {object_walls: true}, nozzle: {diameter_mm: .4}};
  const process = {sparse_infill_density: 0, wall_loops: 4, top_shell_layers: 0, bottom_shell_layers: 7};
  const draft = {selection: picked, receipt, instances: ["plain"], plate_controls: {adhesion: "none", auto_supports: false, ...process}};
  assert.deepEqual(restoreCuraDraftOptions(draft, signed, [model("plain")]).process, process);
  assert.equal(restoreCuraDraftOptions(draft, signed, [model("replacement")]).process, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...signed, sourceReceipt: "b".repeat(64)}, [model("plain")]).process, undefined);
  assert.deepEqual(restoreCuraDraftOptions({...draft, plate_controls: {...draft.plate_controls, wall_loops: 0,
    sparse_infill_density: .2, top_shell_layers: 3.5}}, signed, [model("plain")]).process, {bottom_shell_layers: 7});
});

test("Spiral vase resumes only on the exact signed nozzle draft and same model", () => {
  const {material_2, ...single} = selection;
  const selected = {...single, variant_path: "variants/vendor/nozzle.inst.cfg", variant_quality_path: "quality/tool.inst.cfg"};
  const current = {...selected, sourceReceipt: receipt, bed: {object_walls: true}, nozzle: {diameter_mm: .4}};
  const draft = {selection: selected, receipt, instances: ["left"], plate_controls: {
    adhesion: "skirt", auto_supports: false, spiral_vase: true,
  }};
  assert.equal(restoreCuraDraftOptions(draft, current, [model("left")]).spiralVase, true);
  assert.equal(restoreCuraDraftOptions(draft, current, [model("different")]).spiralVase, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...current, sourceReceipt: "b".repeat(64)}, [model("left")]).spiralVase, undefined);
  assert.equal(restoreCuraDraftOptions(draft, {...current, nozzle: {plain_only: true}}, [model("left")]).spiralVase, undefined);
});

test("standby draft restores explicit zero and defaults only on the exact signed two-tool plate", () => {
  const options = {...saved, tool_standby: [0, null]};
  const qualified = {...recipe, bed: {...recipe.bed, tool_standby: true}};
  const both = [model("left"), model("right")];
  assert.deepEqual(restoreCuraDraftOptions(options, qualified, both).standby, [0, null]);
  assert.equal(restoreCuraDraftOptions(options, qualified, [both[0]]).standby, undefined);
  assert.equal(restoreCuraDraftOptions(options, recipe, both).standby, undefined);
  assert.equal(restoreCuraDraftOptions(options, {...qualified, sourceReceipt: "b".repeat(64)}, both).standby, undefined);
  for (const value of [[null, null], [NaN, null], [null, true], [351, null], [-1, null]]) {
    assert.equal(restoreCuraDraftOptions({...options, tool_standby: value}, qualified, both).standby, undefined);
  }
});
