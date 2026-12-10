import {curaPlateProcess, curaExteriorPatterns, exactSavedCuraNozzle, isCuraSparseInfillPattern, MAX_CURA_NOZZLE_MODELS, curaDisplayProcessDefaults} from "./slicerCuraNozzle.js";
import {curaToolStandby} from "./slicerCuraStandby.js";
import {curaSwatchKey} from "./slicerCuraColour.js";

// Reapply routing only to the original instances on the exact signed recipe.
// A rebuilt runtime can reuse its version string, but not its saved receipt.
export function restoreCuraDraftOptions(saved, recipe, objects) {
  const empty = {tools: {}, autoSupports: false, swatches: {}, tower: null};
  if (!saved?.selection || !/^[a-f0-9]{64}$/.test(saved.receipt || "") ||
      saved.receipt !== recipe.sourceReceipt ||
      !["version", "machine", "quality", "material", "material_2", "variant_path", "variant_quality_path"]
        .every(key => recipe[key] === saved.selection[key])) return empty;

  const instances = saved.instances || [];
  const current = new Set(objects.map(model => model.instance_id));
  const assigned = Array.isArray(saved.tools) ? saved.tools : [];
  const tools = Object.fromEntries(assigned.flatMap((tool, index) =>
    current.has(instances[index]) && (tool === 0 || tool === 1) ? [[instances[index], tool]] : []));
  const sameBrushModels = objects.length === 1 && objects[0].instance_id === instances[0];
  const brushLimit = recipe.bed.multi_model_brush_limit || (recipe.bed.two_model_brush ? 2 : 0);
  const samePlate = objects.length >= 2 && objects.length <= brushLimit && instances.length === objects.length &&
    new Set(instances).size === instances.length && instances.every(id => current.has(id));
  const colourLimit = recipe.bed.colour_pair === true ? (recipe.bed.multi_model_colour_limit || 2) : 0;
  const colourSupportLimit = recipe.bed.colour_pair_support === true ? (recipe.bed.multi_model_colour_support_limit || 2) : 0;
  const colourSupportPlate = objects.length >= 2 && objects.length <= colourSupportLimit &&
    saved.brush?.mode === "colour+support";
  const plainRoutes = Array.isArray(saved.brush?.swatches) &&
    saved.brush.swatches.some(row => Array.isArray(row?.swatches) && row.swatches.length === 0);
  const supportOnly = plainRoutes && objects.some(model => model.support_paint?.regions?.length &&
    saved.brush.swatches.some(row => row?.instance_id === model.instance_id && row.swatches?.length === 0));
  const sameColourPlate = (!plainRoutes || recipe.bed.colour_plain_companions === true) &&
    (!supportOnly || recipe.bed.colour_support_companions === true) && objects.length >= 2 && objects.length <= colourLimit && instances.length === objects.length &&
    new Set(instances).size === instances.length && instances.every(id => current.has(id)) &&
    (saved.brush?.mode === "colour" || colourSupportPlate);
  const brush = saved.brush && (sameBrushModels ||
    (samePlate && ["support", "seam", "seam+support"].includes(saved.brush.mode))) ? saved.brush : null;
  const pairedSwatches = sameColourPlate && Array.isArray(saved.brush.swatches) ? saved.brush.swatches : [];
  const swatches = Object.fromEntries(objects.flatMap(model => {
    const rows = sameColourPlate
      ? pairedSwatches.find(row => row?.instance_id === model.instance_id)?.swatches
      : model === objects[0] ? brush?.swatches : null;
    return (Array.isArray(rows) ? rows : []).flatMap(({slot, tool}) => {
      const key = curaSwatchKey(model, slot);
      return key && (tool === 0 || tool === 1) ? [[key, tool]] : [];
    });
  }));
  const completeDualPlate = objects.length === assigned.length && Object.keys(tools).length === objects.length &&
    new Set(Object.values(tools)).size === 2;
  const hasTower = recipe.bed.tower_width_mm && (sameColourPlate
    ? (colourSupportPlate ? recipe.bed.colour_pair_support_tower === true : recipe.bed.colour_pair_tower === true)
    : brush ? (brush.mode === "colour+support" ? recipe.bed.colour_support_tower === true : recipe.bed.colour_tower)
      : completeDualPlate);
  const samePlainPlate = objects.length > 0 && objects.length <= MAX_CURA_NOZZLE_MODELS &&
    instances.length === objects.length && new Set(instances).size === instances.length &&
    current.size === objects.length && instances.every(id => current.has(id));
  const controls = samePlainPlate && recipe.nozzle && !recipe.nozzle.plain_only &&
    ["skirt", "brim", "none", "raft"].includes(saved.plate_controls?.adhesion) &&
    typeof saved.plate_controls?.auto_supports === "boolean" ? saved.plate_controls : null;
  const process = recipe.bed.object_walls === true ? curaPlateProcess(controls) : {};
  const exterior = recipe.bed.object_walls === true ? curaExteriorPatterns(controls) : {};
  const paintedAdhesion = recipe.nozzle && !recipe.nozzle.plain_only && sameBrushModels &&
    ["seam", "support", "seam+support"].includes(brush?.mode) && typeof brush.auto_supports === "boolean" &&
    ["brim", "none"].includes(saved.model_adhesion) ? saved.model_adhesion : null;
  const standby = (recipe.bed.tool_standby === true && (completeDualPlate ||
    sameColourPlate || ["colour", "colour+support"].includes(brush?.mode))) ? curaToolStandby(saved.tool_standby) : null;
  return {tools, ...(standby ? {standby} : {}), autoSupports: controls ? controls.auto_supports :
    (colourSupportPlate && sameColourPlate ? saved.brush : brush)?.auto_supports === true, swatches,
    ...(Object.keys(exterior).length ? {exterior} : {}),
    ...(Object.keys(process).length ? {process} : {}),
    ...(isCuraSparseInfillPattern(controls?.sparse_infill_pattern) && recipe.bed.object_walls === true
      ? {sparseInfillPattern: controls.sparse_infill_pattern} : {}),
    ...(["nearest", "rear", "random"].includes(controls?.seam_position) && recipe.bed.object_walls === true
      ? {seamPosition: controls.seam_position} : {}),
    ...(["top", "topmost"].includes(controls?.ironing_type) && recipe.bed.object_walls === true
      ? {ironingType: controls.ironing_type} : {}),
    ...(controls?.spiral_vase === true ? {spiralVase: true} : {}),
    ...(controls?.adaptive_layers === true ? {adaptiveLayers: true} : {}),
    ...(controls?.support_placement === "buildplate" ? {supportPlacement: "buildplate"} : {}),
    ...(controls?.support_structure === "tree" ? {supportStructure: "tree"} : {}),
    ...(controls || paintedAdhesion ? {adhesion: controls?.adhesion ?? paintedAdhesion} : {}),
    tower: hasTower && saved.prime_tower ? saved.prime_tower : null};
}

// An installed version number alone does not identify a saved runtime.
// Reuse only the original receipt; another build needs explicit selection.
export function resumeCuraDraftRecipe(saved, result, {requireQueue = true} = {}) {
  const selection = saved?.selection;
  const {bed} = result || {};
  const variant = selection && ("variant_path" in selection || "variant_quality_path" in selection);
  const options = result?.verifiedNozzleOptions || [];
  const nozzle = variant && exactSavedCuraNozzle(saved, options);
  const processDefaults = nozzle ? curaDisplayProcessDefaults(options.find(row => row.nozzle === nozzle)?.process_defaults) : {};
  if (variant && !nozzle) {
    throw new Error("This draft needs its exact signed Cura nozzle profile. Your edits are intact.");
  }
  if (!selection || !/^[a-f0-9]{64}$/.test(saved.receipt || "") ||
      result?.engine !== "cura" || result.preview_only !== true ||
      result.version !== selection.version || result.machine !== selection.machine ||
      result.source_receipt !== saved.receipt || (requireQueue && bed?.offline_queue_available !== true) ||
      (bed.tools ?? 1) !== (selection.material_2 ? 2 : 1) ||
      !Array.isArray(bed.size_mm) || bed.size_mm.length !== 2 ||
      bed.size_mm.some(size => !Number.isFinite(size) || size <= 0)) {
    throw new Error("The exact signed Cura profiles for this draft are not available. Your edits are intact. Choose signed Cura profiles to continue.");
  }
  return {
    ...selection, ...(nozzle ? {nozzle, processDefaults} : {}), bed, sourceReceipt: saved.receipt, printerLabel: selection.machine,
    qualityLabel: selection.quality, materialLabel: selection.material,
    material2Label: selection.material_2 || null,
  };
}
