import {curaToolStandby} from "./slicerCuraStandby.js";
import {curaPaintedSwatches, curaSwatchKey} from "./slicerCuraColour.js";
import {curaPlateProcess, curaExteriorPatterns, isCuraSparseInfillPattern} from "./slicerCuraNozzle.js";

const SELECTION_KEYS = ["version", "machine", "quality", "material", "material_2", "variant_path", "variant_quality_path"];
const isTool = value => value === 0 || value === 1;

// Plate options live in a non-executable archive manifest, not in a SliceJob.
// Keep stable model IDs rather than positional assignments across plates.
export function captureCuraProjectRecipe(plates, live, options, archived) {
  if (!live && !archived) return null;
  const selection = live
    ? Object.fromEntries(SELECTION_KEYS.filter(key => live[key] != null).map(key => [key, live[key]]))
    : archived.selection;
  const plateOptions = {};
  for (const plate of plates) {
    const old = archived?.plate_options[plate.id];
    const tools = {}, swatches = {};
    for (const model of plate.objects) {
      const id = model.instance_id;
      const tool = live ? options.tools[id] : old?.tools[id];
      if (isTool(tool)) tools[id] = tool;
      const mapping = Object.fromEntries(curaPaintedSwatches(model, live ? options.swatches : {})
        .map(row => [row.slot, live ? row.tool : old?.swatches[id]?.[row.slot]])
        .filter(([, assigned]) => isTool(assigned)));
      if (Object.keys(mapping).length) swatches[id] = mapping;
    }
    const standby = curaToolStandby(live ? (live.bed.tool_standby && options.standby?.[plate.id]) : old?.tool_standby);
    const tower = live ? (options.towers[plate.id]?.enabled ? options.towers[plate.id].position : null)
      : old?.prime_tower;
    const adhesion = live ? (live.nozzle ? options.adhesion?.[plate.id] : null) : old?.adhesion;
    const spiral = live ? (live.nozzle && options.spiral?.[plate.id] === true) : old?.spiral_vase;
    const adaptive = live ? (live.nozzle && options.adaptive?.[plate.id] === true) : old?.adaptive_layers;
    const tree = live ? (live.nozzle && options.supportStructure?.[plate.id] === "tree") : old?.support_structure === "tree";
    const buildplate = live ? (live.nozzle && options.supportPlacement?.[plate.id] === "buildplate")
      : old?.support_placement === "buildplate";
    const ironing = live ? (live.nozzle ? options.ironing?.[plate.id] : null) : old?.ironing_type;
    const seam = live ? (live.nozzle ? options.seamPosition?.[plate.id] : null) : old?.seam_position;
    const pattern = live ? (live.nozzle ? options.sparseInfillPattern?.[plate.id] : null) : old?.sparse_infill_pattern;
    const exterior = live ? (live.nozzle ? options.exterior?.[plate.id] : null) : old;
    const process = live ? (live.nozzle ? options.process?.[plate.id] : null) : old;
    plateOptions[plate.id] = {tools, swatches, ...curaExteriorPatterns(exterior), ...curaPlateProcess(process),
      ...(isCuraSparseInfillPattern(pattern) ? {sparse_infill_pattern: pattern} : {}),
      ...(["nearest", "rear", "random"].includes(seam) ? {seam_position: seam} : {}),
      ...(["top", "topmost"].includes(ironing) ? {ironing_type: ironing} : {}),
      ...(buildplate ? {support_placement: "buildplate"} : {}),
      ...(tree ? {support_structure: "tree"} : {}),
      ...(spiral === true ? {spiral_vase: true} : {}),
      ...(adaptive === true ? {adaptive_layers: true} : {}),
      ...(adhesion && adhesion !== "skirt" ? {adhesion} : {}),
      auto_supports: live ? !!options.supports[plate.id] : old?.auto_supports === true,
      ...(tower ? {prime_tower: tower} : {}), ...(standby ? {tool_standby: standby} : {})};
  }
  return {selection, receipt: live?.sourceReceipt || archived.receipt, plate_options: plateOptions};
}

export function restoreCuraProjectOptions(saved, recipe, plates) {
  const result = {matched: false, tools: {}, swatches: {}, supports: {}, towers: {}};
  // Opening a file alone cannot bind a runtime. Restore recipe options only
  // after a fresh, explicit signed selection confirms the entire identity.
  if (!saved || saved.receipt !== recipe.sourceReceipt ||
      !SELECTION_KEYS.every(key => saved.selection[key] === recipe[key])) return result;
  result.matched = true;
  for (const plate of plates) {
    const entry = saved.plate_options[plate.id];
    if (!entry) continue;
    const plainSupport = recipe.nozzle && !recipe.nozzle.plain_only && recipe.bed.object_walls === true;
    if (entry.auto_supports && (plainSupport || recipe.bed.colour_support || recipe.bed.brush_modes?.includes("support"))) {
      result.supports[plate.id] = true;
    }
    const process = curaPlateProcess(entry);
    if (plainSupport && Object.keys(process).length) (result.process ||= {})[plate.id] = process;
    const exterior = curaExteriorPatterns(entry);
    if (plainSupport && Object.keys(exterior).length) (result.exterior ||= {})[plate.id] = exterior;
    if (isCuraSparseInfillPattern(entry.sparse_infill_pattern) && plainSupport) {
      (result.sparseInfillPattern ||= {})[plate.id] = entry.sparse_infill_pattern;
    }
    if (["nearest", "rear", "random"].includes(entry.seam_position) && plainSupport) {
      (result.seamPosition ||= {})[plate.id] = entry.seam_position;
    }
    if (["top", "topmost"].includes(entry.ironing_type) && plainSupport) {
      (result.ironing ||= {})[plate.id] = entry.ironing_type;
    }
    if (entry.support_placement === "buildplate" && recipe.nozzle && !recipe.nozzle.plain_only) {
      (result.supportPlacement ||= {})[plate.id] = "buildplate";
    }
    if (entry.support_structure === "tree" && recipe.nozzle && !recipe.nozzle.plain_only) {
      (result.supportStructure ||= {})[plate.id] = "tree";
    }
    if (entry.spiral_vase === true && plainSupport) (result.spiral ||= {})[plate.id] = true;
    if (entry.adaptive_layers === true && recipe.nozzle && !recipe.nozzle.plain_only) {
      (result.adaptive ||= {})[plate.id] = true;
    }
    if (recipe.nozzle && ["brim", "none", "raft"].includes(entry.adhesion)) {
      (result.adhesion ||= {})[plate.id] = entry.adhesion;
    }
    const standby = recipe.bed.tool_standby === true && curaToolStandby(entry.tool_standby);
    if (standby) (result.standby ||= {})[plate.id] = standby;
    if (entry.prime_tower && recipe.bed.tower_width_mm) {
      result.towers[plate.id] = {enabled: true, position: entry.prime_tower};
    }
    if (recipe.bed.tools !== 2) continue;
    for (const model of plate.objects) {
      const tool = entry.tools[model.instance_id];
      if (isTool(tool)) result.tools[model.instance_id] = tool;
      if (!recipe.bed.colour_brush) continue;
      for (const [slot, mapped] of Object.entries(entry.swatches[model.instance_id] || {})) {
        const key = curaSwatchKey(model, Number(slot));
        if (key && isTool(mapped)) result.swatches[key] = mapped;
      }
    }
  }
  return result;
}
