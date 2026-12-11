// Only the explicit native Cura option. A blank tool retains the engine default.
export function curaToolStandby(value) {
  return Array.isArray(value) && value.length === 2 && value.some(v => v !== null) &&
    value.every(v => v === null || (Number.isFinite(v) && v >= 0 && v <= 350)) ? [...value] : null;
}
