// Stock references are exact names from the installed beta's native catalogue.
// A filename search is not a substitute for printer-scoped compatibility.
export const isPrusa3Stock = (engine, version) =>
  engine === "prusaslicer" && version === "3.0.0-beta1";

export function stockSearchNeedsPrinter(kind) {
  return kind === "process" || kind === "filament";
}

export function stockSearchParams({kind, vendor, version, model, query}) {
  if (stockSearchNeedsPrinter(kind) && !model)
    throw new Error("Choose the stock printer profile to see compatible presets.");
  const q = String(query || "").trim();
  if (q.length > 80) throw new Error("Search terms must not exceed 80 characters.");
  const params = new URLSearchParams({engine:"prusaslicer", version, kind, vendor, q});
  if (model) params.set("model",model);
  return params;
}

/** Mirror the explicit, stock-only application admission; keep edits saved as drafts. */
export function stockSliceBlock({objects=[],plates=[],plateVolumes=[],primeTower=null,
  flushSettings=null,slotFilamentProfiles=[],prusaNativeTools=null,processOverrides={}}) {
  if (!objects.length) return "";
  if (objects.length!==1 || plates.length>1 || plateVolumes.length || primeTower || flushSettings ||
    slotFilamentProfiles.length || prusaNativeTools ||
    Object.keys(processOverrides).some(key=>!["layer_height","wall_loops","sparse_infill_density"].includes(key)))
    return "Prusa 3 beta currently slices one centred stock STL with layer height, wall loops and infill controls only.";
  const row=objects[0];
  const transforms=["x_mm","y_mm","z_mm","rotation_deg"].some(key=>Number(row[key]??0)!==0) ||
    Number(row.scale_percent??100)!==100 ||
    (row.rotation_xyz_deg||[0,0]).some(value=>Number(value)!==0) ||
    (row.scale_xyz_percent||[100,100,100]).some(value=>Number(value)!==100);
  if (transforms || row.material_slot || row.modifier_volumes?.length || row.paint_asset_id ||
    row.colour_paint || row.support_paint || row.seam_paint || row.fuzzy_skin_paint ||
    row.variable_layer_profile || row.text_model || row.assembly_id || Object.keys(row.process_overrides||{}).length)
    return "Prusa 3 beta requires an unchanged, centred, unscaled STL with no native tool assignments or object edits.";
  return "";
}

export function stockProfileMatchesPrinter(profile, printer) {
  return profile.kind==="printer" || !printer || Boolean(printer.source_scope && profile.source_scope===printer.source_scope);
}
