/** Match a G-code requirement by its original slicer tool number.
 * A filtered "used filaments" array is not indexed by the slicer tool ID.
 */
export function findSlicedRequirement(requirements, toolIndex) {
  return (requirements || []).find(item => item.tool_index === toolIndex);
}

const HEX_COLOUR = /^#[0-9a-f]{6}$/i;
const normaliseMaterial = value => typeof value === "string" ? value.trim().toUpperCase() : "";

/** Suggest only unambiguous, one-to-one matches for the actually used tools.
 * Explicit selections (including clearing a field) take precedence.
 */
export function buildCfsSelections(requirements, cfs, assignments = {}) {
  const hasSelection = tool => assignments[tool] != null;
  const reserved = new Set(requirements
    .map(row => assignments[row.tool_index])
    .filter(Boolean));
  const eligible = cfs?.verified && cfs.connected === true ? cfs.slots || [] : [];
  const candidates = requirements.map(row => {
    const material = normaliseMaterial(row.material);
    if (hasSelection(row.tool_index) || !material || !HEX_COLOUR.test(row.color_hex || "")) {
      return [];
    }
    const colour = row.color_hex.toLowerCase();
    return eligible.filter(slot => slot.label && !reserved.has(slot.label)
      && normaliseMaterial(slot.material) === material
      && slot.color_hex?.toLowerCase() === colour).map(slot => slot.label);
  });
  return requirements.map((row, i) => {
    const [bay] = candidates[i];
    const unique = candidates[i].length === 1
      && !candidates.some((others, j) => i !== j && others.includes(bay));
    return {
      tool_index: row.tool_index,
      slot_label: assignments[row.tool_index] ?? (unique ? bay : ""),
    };
  });
}

// This only selects the confirmation UI. The server independently checks the
// exact G-code, the saved slice receipt and the live CFS bays before dispatch.
export function crealityMappedStartKind(file, source) {
  if (source !== "makervault" || typeof file?.creality_test_sha256 !== "string" ||
      !/^[a-f0-9]{64}$/i.test(file.creality_test_sha256)) return null;
  const expanded = file.creality_expanded_supervised === true;
  const size = Number(file.size_bytes);
  if (!(size > 0 && size <= (expanded ? 8 : 2) * 1024 * 1024)) return null;
  return expanded ? "reviewed" : "legacy-test";
}
