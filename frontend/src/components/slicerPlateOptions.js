/** Engine-native plate families; availability is always printer-profile scoped. */
export const ORCA_PLATE_TYPES = [
  ["default", "Native / profile default"],
  ["cool", "Smooth Cool Plate"],
  ["engineering", "Engineering Plate"],
  ["high_temp", "Smooth High Temp Plate"],
  ["textured_pei", "Textured PEI Plate"],
  ["textured_cool", "Textured Cool Plate"],
  ["supertack", "SuperTack Plate"],
];

const ORCA_FAMILY = new Set(["orcaslicer", "snapmakerorca", "elegooslicer", "anycubicslicernext"]);
export const hasNativePlateOptions = engine => ORCA_FAMILY.has(engine) ||
  engine === "crealityprint" || engine === "bambustudio";

/** Never advertise unknown plate types as supported by a selected printer. */
export function plateOptions(engine, bedTypes) {
  const fallback = ORCA_PLATE_TYPES.slice(0, 1);
  if (!hasNativePlateOptions(engine) || !bedTypes || bedTypes.default_source === "unavailable") return fallback;
  const explicitOptions = ORCA_PLATE_TYPES.slice(1).filter(([key]) => !bedTypes.excluded?.includes(key));
  const supported = Array.isArray(bedTypes.supported) ? bedTypes.supported : [];
  if (supported.length)
    return explicitOptions.filter(([key]) => supported.includes(key));
  // Unknown capabilities allow an operator to identify the actual fitted
  // surface where supported by the backend; do not label it a printer default.
  if (ORCA_FAMILY.has(engine) && !bedTypes.default && explicitOptions.length)
    return explicitOptions;
  return fallback;
}

/** A stored override is scoped to its printer/profile. Defaults are derived
 * from the current metadata, never copied from the previously selected printer. */
export function workbenchPlate(engine, bedTypes, choice = "default") {
  if (!hasNativePlateOptions(engine)) return "default";
  if (!bedTypes) return ORCA_PLATE_TYPES.some(([key]) => key === choice) ? choice : "default";
  const available = new Set(plateOptions(engine, bedTypes).map(([key]) => key));
  if (choice !== "default" && available.has(choice)) return choice;
  return available.has(bedTypes.default) ? bedTypes.default : "default";
}
