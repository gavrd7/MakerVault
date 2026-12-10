// iOS maps HTML accept hints to system content types, which can hide valid STL
// or 3MF files. Let Files show them and validate the filename after selection.
export const PRINT_MODEL_ACCEPT = ".stl,.3mf,model/stl,application/vnd.ms-package.3dmanufacturing-3dmodel+xml";

export function printFileAccept(accept, browser = globalThis.navigator) {
  const { userAgent = "", platform = "", maxTouchPoints = 0 } = browser || {};
  const isIOS = /iPhone|iPad|iPod/.test(userAgent) ||
    (platform === "MacIntel" && maxTouchPoints > 1);
  return isIOS ? undefined : accept;
}

export function isPrintableModelFile(file) {
  return /\.(stl|3mf)$/i.test(file?.name || "");
}
