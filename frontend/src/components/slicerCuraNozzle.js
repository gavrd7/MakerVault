const OPTION_KEYS = ["variant_path", "variant_quality_path"];
const SOURCE_KEYS = ["resource", "tool_quality_resource", "sha256", "tool_quality_sha256", "diameter_mm"];
const PROFILE_KEYS = ["version", "machine", "quality", "material"];
const SHA = /^[a-f0-9]{64}$/;

export const MAX_CURA_NOZZLE_MODELS = 2;
export const CURA_PLATE_PROCESS = Object.freeze({
  sparse_infill_density: {label: "Plate sparse infill (%)", min: 0, max: 100, step: "any"},
  sparse_infill_width_percent: {label: "Sparse infill line width (% of nozzle)", min: 75, max: 150, step: "any"},
  outer_wall_width_percent: {label: "Outer wall line width (% of nozzle)", min: 75, max: 150, step: "any"},
  inner_wall_width_percent: {label: "Inner wall line width (% of nozzle)", min: 75, max: 150, step: "any"},
  skin_width_percent: {label: "Solid skin line width (% of nozzle)", min: 75, max: 150, step: "any"},
  wall_loops: {label: "Plate wall loops", min: 1, max: 12, step: 1},
  top_shell_layers: {label: "Top shell layers", min: 0, max: 20, step: 1},
  bottom_shell_layers: {label: "Bottom shell layers", min: 0, max: 20, step: 1},
  layer_height: {label: "Layer height (mm)", min: .05, max: .8, step: "any", nozzleBound: true},
  initial_layer_print_height: {label: "First layer height (mm)", min: .05, max: .8, step: "any", nozzleBound: true},
  outer_wall_speed: {label: "Outer wall speed (mm/s)", min: 5, max: 150, step: "any"},
  inner_wall_speed: {label: "Inner wall speed (mm/s)", min: 5, max: 150, step: "any"},
  sparse_infill_speed: {label: "Sparse infill speed (mm/s)", min: 5, max: 150, step: "any"},
  travel_speed: {label: "Travel speed (mm/s)", min: 10, max: 300, step: "any"},
  initial_layer_speed: {label: "First layer print speed (mm/s)", min: 5, max: 150, step: "any"},
  initial_layer_travel_speed: {label: "First layer travel speed (mm/s)", min: 10, max: 300, step: "any"},
  initial_layer_width_percent: {label: "First layer line width (%)", min: 80, max: 150, step: "any"},
  support_threshold_angle: {label: "Support overhang angle (°)", min: 0, max: 89, step: "any"},
  support_top_z_distance: {label: "Top support gap (mm)", min: 0, max: 2, step: "any"},
  support_bottom_z_distance: {label: "Bottom support gap (mm)", min: 0, max: 2, step: "any", modelLanding: true},
  support_interface_top_layers: {label: "Top support interface layers", min: 0, max: 10, step: 1},
  support_interface_bottom_layers: {label: "Bottom support interface layers", min: 0, max: 10, step: 1, modelLanding: true},
  support_interface_top_density: {label: "Top support interface density (%)", min: 1, max: 100, step: "any"},
  support_interface_bottom_density: {label: "Bottom support interface density (%)", min: 1, max: 100, step: "any", modelLanding: true},
  skirt_loops: {label: "Skirt loops", min: 1, max: 20, step: 1, adhesion: "skirt"},
  skirt_distance: {label: "Skirt distance (mm)", min: 0, max: 30, step: "any", adhesion: "skirt"},
  brim_width: {label: "Brim width (mm)", min: .1, max: 30, step: "any", adhesion: "brim"},
});

export function curaDisplayProcessDefaults(values) {
  return Object.fromEntries(Object.keys(CURA_PLATE_PROCESS).flatMap(key => {
    const value = values?.[key];
    return Number.isFinite(value) && value >= 0 && value <= 10000 ? [[key, value]] : [];
  }));
}

export function curaPlateProcess(controls) {
  return Object.fromEntries(Object.entries(CURA_PLATE_PROCESS).flatMap(([key, {min, max, step}]) => {
    const value = controls?.[key];
    if (typeof value !== "number" || !Number.isFinite(value) || value < min || value > max ||
        (step === 1 && !Number.isInteger(value)) || (key === "sparse_infill_density" && value > 0 && value < 1)) return [];
    return [[key, step === 1 ? value : Number(value.toFixed(4))]];
  }));
}

const sharedExteriorPatterns = Object.freeze({lines: "Lines", concentric: "Concentric", zigzag: "Zig Zag"});
export const CURA_EXTERIOR_SURFACES = Object.freeze({
  top_surface_pattern: {label: "Top surface pattern", options: {...sharedExteriorPatterns, monotonic_lines: "Monotonic Lines"}},
  bottom_surface_pattern: {label: "Bottom surface pattern", options: sharedExteriorPatterns},
});

export function curaExteriorPatterns(controls) {
  return Object.fromEntries(Object.entries(CURA_EXTERIOR_SURFACES)
    .filter(([key, {options}]) => typeof controls?.[key] === "string" && Object.hasOwn(options, controls[key]))
    .map(([key]) => [key, controls[key]]));
}

export const CURA_SPARSE_INFILL_PATTERNS = Object.freeze({
  lines: "Lines", grid: "Grid", triangles: "Triangles", cubic: "Cubic", trihexagon: "Tri-Hexagon",
  gyroid: "Gyroid", zigzag: "Zig Zag", concentric: "Concentric", cubicsubdiv: "Cubic Subdivision",
  quarter_cubic: "Quarter Cubic", lightning: "Lightning", honeycomb: "Honeycomb",
});
export const isCuraSparseInfillPattern = value =>
  typeof value === "string" && Object.hasOwn(CURA_SPARSE_INFILL_PATTERNS, value);
export const curaNozzleOptionsPath = "/api/printing/slicer/cura-preview/nozzles/";

export function curaNozzleFields(recipe) {
  const has = OPTION_KEYS.some(key => recipe?.[key] != null);
  if (!has) return {};
  if (!OPTION_KEYS.every(key => typeof recipe[key] === "string" && recipe[key].length > 0)) {
    throw new Error("Both signed Cura nozzle selectors are required.");
  }
  return Object.fromEntries(OPTION_KEYS.map(key => [key, recipe[key]]));
}

export function sameCuraNozzle(a, b) {
  return !!a && !!b && Number.isFinite(a.diameter_mm) &&
    SHA.test(a.sha256 || "") && SHA.test(a.tool_quality_sha256 || "") &&
    SOURCE_KEYS.every(key => a[key] === b[key]) && a.plain_only === b.plain_only &&
    (a.plain_only === undefined || a.plain_only === true);
}

export function curaNozzleRequest(recipe, sourceReceipt) {
  return {...Object.fromEntries(PROFILE_KEYS.map(key => [key, recipe[key]])), source_receipt: sourceReceipt};
}

export function checkedCuraNozzleOptions(reply, recipe, receipt) {
  if (!SHA.test(receipt || "") || reply?.engine !== "cura" || reply.preview_only !== true ||
      reply.source_receipt !== receipt || !PROFILE_KEYS.every(key => reply.selection?.[key] === recipe[key]) ||
      !Array.isArray(reply.nozzle_options) ||
      (reply.catalogue_nozzle_options != null && !Array.isArray(reply.catalogue_nozzle_options)) ||
      reply.nozzle_options.length + (reply.catalogue_nozzle_options?.length || 0) > 16) {
    throw new Error("The signed Cura nozzle list no longer matches the selected profiles.");
  }
  const seen = new Set();
  for (const value of [...reply.nozzle_options, ...(reply.catalogue_nozzle_options || [])]) {
    if (!value || !OPTION_KEYS.every(key => typeof value[key] === "string" && value[key].length > 0) ||
        ("variant_name" in value && (typeof value.variant_name !== "string" ||
          !value.variant_name.trim() || value.variant_name.length > 200 || /[\u0000-\u001f\u007f]/u.test(value.variant_name))) ||
        value.nozzle?.resource !== value.variant_path ||
        value.nozzle?.tool_quality_resource !== value.variant_quality_path ||
        !sameCuraNozzle(value.nozzle, value.nozzle) || value.nozzle.diameter_mm < .1 ||
        value.nozzle.diameter_mm > 2 || seen.has(value.variant_path)) {
      throw new Error("The signed Cura nozzle list is invalid.");
    }
    seen.add(value.variant_path);
  }
  return reply.nozzle_options;
}

export function exactSavedCuraNozzle(saved, options) {
  return options.find(item => OPTION_KEYS.every(key => item[key] === saved.selection[key]) &&
    sameCuraNozzle(item.nozzle, saved.nozzle))?.nozzle;
}

export function curaNozzleLabel(option, matchingOptions) {
  const diameter = option.nozzle.diameter_mm;
  return (matchingOptions.some(other => other.variant_path !== option.variant_path &&
    other.nozzle.diameter_mm === diameter) && option.variant_name) || `${diameter} mm`;
}
