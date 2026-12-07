/** Advisory only: never restrict engines or imply verified profile/G-code support. */
const normalized = value => String(value || "").toLowerCase()
  .replace(/[^a-z0-9]+/g, " ").trim();

const rules = [
  { engine: "crealityprint", maker: /\bcreality\b/, model: /\b(?:k1|k2|ender|cr ?\d+|sermoon|halot)\b/ },
  { engine: "snapmakerorca", maker: /\bsnapmaker\b/, model: /\b(?:u1|artisan|j1|a250|a350|ray)\b/ },
  { engine: "anycubicslicernext", maker: /\banycubic\b/, model: /\b(?:kobra(?:\s+(?:x|s1|\d+(?:\s+(?:max|plus|pro|neo))?))?|vyper|chiron|4max|i3\s+mega)\b/ },
  { engine: "elegooslicer", maker: /\belegoo\b/, model: /\b(?:centauri|neptune|orangestorm)\b/ },
  { engine: "prusaslicer", maker: /\bprusa\b/, model: /\b(?:mk\d|xl|core one|mini|indx)\b/ },
  { engine: "bambustudio", maker: /\b(?:bambu|bambulab)\b/, model: /\b(?:a1|p1s|p1p|x1c|x1e|h2d|h2s)\b/ },
];

/**
 * Suggest the manufacturer's native engine only for recognizable registered
 * hardware. Manufacturer fields take priority; model/name may provide evidence
 * where older printer records omit them. Never change the selected engine.
 */
export function recommendedSlicerEngines(printer) {
  if (!printer) return [];
  const maker = normalized([printer.manufacturer, printer.brand].filter(Boolean).join(" "));
  const model = normalized(printer.model || printer.name);
  const combined = normalized([printer.manufacturer, printer.brand, printer.model, printer.name].filter(Boolean).join(" "));
  if (!combined) return [];
  return rules.filter(rule => {
    if (maker && !rule.maker.test(maker)) return false;
    return rule.maker.test(combined) && rule.model.test(model);
  }).map(rule => rule.engine);
}
