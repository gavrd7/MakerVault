export function signedCuraSelection(version, printer, filament, process, second) {
  if (!printer || !filament || !process) return null;
  const p = printer.cura_source;
  const receipt = p?.receipt;
  const dual = p?.native_tools === 2;
  if (dual && !second) return null;
  const entries = [printer, filament, process, ...(dual ? [second] : [])];
  if (!/^[a-f0-9]{64}$/.test(receipt || "") ||
      ![1, 2].includes(p?.native_tools) ||
      entries.some(item => item.engine !== "cura" || item.engine_version !== version || item.cura_source?.receipt !== receipt)) {
    throw new Error("Select profiles from the same installed Cura release.");
  }
  if (![p.machine, p.family].includes(process.cura_source.family)) {
    throw new Error("Select an official process profile for this printer.");
  }
  return {receipt, selection: {version, machine:p.machine, quality:process.cura_source.path,
    material:filament.cura_source.path, ...(dual ? {material_2:second.cura_source.path} : {})},
    labels: {printerLabel:printer.name, qualityLabel:process.name, materialLabel:filament.name,
      material2Label:dual ? second.name : null}};
}
