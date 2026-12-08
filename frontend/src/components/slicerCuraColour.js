/** Cura logical tool swatches are separate from loaded printer bay metadata. */
export const CURA_COLOUR_SWATCHES = [
  {color: "#58b5e4", label: "Cura T0"},
  {color: "#f59e0b", label: "Cura T1"},
];

export function curaSwatchKey(model, slot) {
  const swatch = model?.colour_paint?.palette?.[slot];
  return swatch ? JSON.stringify([model.instance_id, slot, swatch.label, swatch.color,
    swatch.printer_id, swatch.slot_id, swatch.slot_index]) : null;
}

export function curaSwatchTool(model, slot, assignments) {
  const key = curaSwatchKey(model, slot);
  if (!key) return undefined;
  if (Object.hasOwn(assignments, key)) return assignments[key];
  const swatch = model.colour_paint.palette[slot];
  // Only the deliberately generated Cura palette has preassigned tools.
  // Imported or existing swatches must be explicitly mapped, never inferred
  // from display colour or a printer bay.
  const tool = CURA_COLOUR_SWATCHES.findIndex(entry =>
    entry.label === swatch.label && entry.color === swatch.color && !swatch.slot_id && !swatch.printer_id);
  return tool < 0 ? undefined : tool;
}

export function curaPaintedSwatches(model, assignments) {
  return [...new Set((model?.colour_paint?.regions || []).map(region => region.slot))]
    .sort((a, b) => a - b)
    .map(slot => ({slot, tool: curaSwatchTool(model, slot, assignments)}));
}
