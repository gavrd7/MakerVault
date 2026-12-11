/** Signed corner-origin bounds to the shared centre-origin plate scene. */
export function plateExclusionOverlays(bounds, width, depth) {
  if (!Array.isArray(bounds) || bounds.length > 32 ||
      !Number.isFinite(width) || !Number.isFinite(depth)) return [];
  return bounds.flatMap(box => {
    if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isFinite)) return [];
    const [x0, y0, x1, y1] = box;
    if (!(0 <= x0 && x0 < x1 && x1 <= width && 0 <= y0 && y0 < y1 && y1 <= depth)) return [];
    return [{x: (x0 + x1 - width) / 2, y: (y0 + y1 - depth) / 2, width: x1 - x0, depth: y1 - y0}];
  });
}
