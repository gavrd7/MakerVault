/** Pure matching rules, independently testable without the bundler. */
const ARTWORK = [
  { manufacturer: "creality", model: "k1",
    excludedVariants: ["max", "c", "se", "pro", "plus"],
    x: 220, y: 220, id: "creality-k1" },
  { manufacturer: "creality", model: "k2",
    excludedVariants: ["plus", "pro", "max", "se", "c"],
    x: 260, y: 260, id: "creality-k2" },
];

export function normalizePrinterArtworkName(name) {
  return String(name || "")
    .normalize("NFKC")
    .toLowerCase()
    .replace(/\bcombo\b/g, " ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

export function nativeBedArtworkId(printerName, width, depth) {
  const name = normalizePrinterArtworkName(printerName);
  const x = Number(width), y = Number(depth);
  if (!name || !Number.isFinite(x) || !Number.isFinite(y)) return null;
  const tokens = name.split(" ");
  const match = ARTWORK.find(item =>
    tokens[0] === item.manufacturer && tokens[1] === item.model &&
    !tokens.slice(2).some(token => item.excludedVariants.includes(token)) &&
    Math.abs(x - item.x) < 0.5 && Math.abs(y - item.y) < 0.5);
  return match?.id || null;
}

// Render the selected profile's vetted artwork first. The only bundled
// fallback is an already matched physical printer model/size; other printers
// fall through to the standard MakerVault 3D bed.
export async function loadPreferredBedArtwork(profile, bundled, load, signal) {
  for (const [source, url] of [["profile", profile], ["bundled", bundled]]) {
    if (signal?.aborted) return null;
    if (!url) continue;
    try {
      await load(url);
      return signal?.aborted ? null : source;
    } catch {
      // Missing/corrupt artwork must never remove the interactive plate.
    }
  }
  return null;
}

/** Place only the decorative mesh; the printable polygon is already centred.
 * Do not move a centre-origin model by its bounding-box midpoint: ears or
 * bevels often overhang asymmetrically, but native zero is still correct.
 */
export function nativeBedMeshPosition(origin, centerX, centerY, maxZ) {
  return [origin === "center" ? 0 : -centerX,
    origin === "center" ? 0 : -centerY, -maxZ - 0.55];
}
