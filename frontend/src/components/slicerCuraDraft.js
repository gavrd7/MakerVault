import {curaSwatchKey} from "./slicerCuraColour.js";

// Reapply routing only to the original instances on the exact signed recipe.
// A rebuilt runtime can reuse its version string, but not its saved receipt.
export function restoreCuraDraftOptions(saved, recipe, objects) {
  const empty = {tools: {}, autoSupports: false, swatches: {}, tower: null};
  if (!saved?.selection || !/^[a-f0-9]{64}$/.test(saved.receipt || "") ||
      saved.receipt !== recipe.sourceReceipt ||
      !["version", "machine", "quality", "material", "material_2"]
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
  const brush = saved.brush && (sameBrushModels ||
    (samePlate && ["support", "seam", "seam+support"].includes(saved.brush.mode))) ? saved.brush : null;
  const swatches = Object.fromEntries((Array.isArray(brush?.swatches) ? brush.swatches : []).flatMap(({slot, tool}) => {
    const key = curaSwatchKey(objects[0], slot);
    return key && (tool === 0 || tool === 1) ? [[key, tool]] : [];
  }));
  const completeDualPlate = objects.length === assigned.length && Object.keys(tools).length === objects.length &&
    new Set(Object.values(tools)).size === 2;
  const hasTower = recipe.bed.tower_width_mm && (brush ? recipe.bed.colour_tower : completeDualPlate);
  return {tools, autoSupports: brush?.auto_supports === true, swatches,
    tower: hasTower && saved.prime_tower ? saved.prime_tower : null};
}
