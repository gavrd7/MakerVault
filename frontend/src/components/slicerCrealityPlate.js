// Shared shape check for the Slice controls and submit handler. Runtime,
// profiles and slot ownership remain authoritative on the server.
export function crealityExpandedPlainPlate(objects) {
  if (!Array.isArray(objects) || objects.length < 3 || objects.length > 16) return false;
  if (!objects.every(item => item?.material_slot?.slot_id &&
      !item.modifier_volumes?.length && !item.negative_volumes?.length &&
      !item.variable_layer_profile?.bands?.length &&
      !Object.keys(item.process_overrides || {}).length &&
      ["colour_paint", "support_paint", "seam_paint", "fuzzy_skin_paint"].every(key =>
        !item[key]?.regions?.length && !Object.keys(item[key]?.faces || {}).length))) return false;
  const used = new Set(objects.map(item => String(item.material_slot.slot_id))).size;
  return used >= 3 && used <= 16;
}
