/** Compare native layer schedules semantically, not raw editor array order.
 *
 * This mirrors the backend's validated, three-decimal layer-band comparison.
 * The backend remains authoritative for limits, overlap and native admission.
 */
export function anycubicIndependentLayerSchedules(objects) {
  if (!Array.isArray(objects) || objects.length !== 2) return false;
  const canonical = item => {
    const bands = item?.variable_layer_profile?.bands || [];
    if (!Array.isArray(bands)) return null;
    const rows = bands.map(band => {
      if (!band || typeof band !== "object") return null;
      const values = ["from_mm", "to_mm", "layer_mm"].map(key =>
        band[key] === null || band[key] === undefined || band[key] === "" ? NaN : Number(band[key]));
      if (values.some(value => !Number.isFinite(value))) return null;
      return values.map(value => Number(value.toFixed(3)));
    });
    if (rows.some(row => row === null)) return null;
    rows.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
    return JSON.stringify(rows);
  };
  const first = canonical(objects[0]);
  const second = canonical(objects[1]);
  return first === null || second === null || first !== second;
}
