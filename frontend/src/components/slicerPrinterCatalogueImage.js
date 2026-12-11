// Printer covers identify the hardware, not the slicer. Do not match by
// dimensions, substrings or a neighbouring SKU (e.g. K1 versus K1 Max).
const key = value => String(value || "").normalize("NFKC").toLowerCase().replace(/[^a-z0-9]/g, "");
function identities(row) {
  const maker = key(row.manufacturer);
  const model = key(row.name);
  if (!maker || !model) return [];
  return [...new Set([model.startsWith(maker) ? model : maker + model, key(row.display_name)].filter(Boolean))];
}

export function curaCataloguePrinterImage(recipe, catalogue, ownedPrinterCatalogue) {
  if (!recipe) return null;
  const machine = key(recipe.machine);
  const labels = String(recipe.printerLabel || "").split(/\s+\/\s+/);
  const labelKeys = labels.map(key);
  const rows = [...catalogue];
  if (ownedPrinterCatalogue?.id && !rows.some(row => row.id === ownedPrinterCatalogue.id)) {
    rows.push(ownedPrinterCatalogue);
  }
  const matching = keys => rows.filter(row => identities(row).some(value => keys.includes(value)));
  const exact = matching([machine]);
  // A signed definition may name more than one model, as with Ender-3 / V2.
  // Use an explicitly selected matching model, otherwise prefer the exact
  // canonical definition identity. Never choose an arbitrary alias.
  const ownedMaker = key(ownedPrinterCatalogue?.manufacturer);
  const trustedLabels = ownedMaker && labelKeys[0].startsWith(ownedMaker)
    ? [...labelKeys, ...labelKeys.slice(1).filter(label => !label.startsWith(ownedMaker)).map(label => ownedMaker + label)]
    : labelKeys;
  const owned = ownedPrinterCatalogue && identities(ownedPrinterCatalogue)
    .some(value => trustedLabels.includes(value) || value === machine)
    ? matching(identities(ownedPrinterCatalogue)).find(row => row.id === ownedPrinterCatalogue.id)
    : null;
  const named = labels.length === 1 ? matching(labelKeys) : [];
  const match = owned || (exact.length === 1 ? exact[0] : exact.length === 0 && named.length === 1 ? named[0] : null);
  return match?.image ? {url: match.image, alt: match.display_name || match.name} : null;
}
