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
