import test from "node:test";
import assert from "node:assert/strict";
import { nativeBedArtworkId, normalizePrinterArtworkName, loadPreferredBedArtwork, nativeBedMeshPosition } from "../src/components/slicerNativePlateMatcher.js";
import fs from "node:fs";

test("Combo is a removable whole-word descriptor in any position", () => {
  assert.equal(normalizePrinterArtworkName("Creality K2 COMBO 0.4 nozzle - Custom"), "creality k2 0 4 nozzle custom");
  assert.equal(normalizePrinterArtworkName("Creality Combo K2"), "creality k2");
  assert.equal(normalizePrinterArtworkName("Creality K2 Combobox"), "creality k2 combobox");
});

test("base K1 and K2 artwork applies to Combo and nozzle/profile variants", () => {
  for (const name of ["Creality K2", "Creality K2 Combo", "Creality K2 COMBO 0.4 nozzle - Custom", "Creality Combo K2"]) {
    assert.equal(nativeBedArtworkId(name, 260, 260), "creality-k2", name);
  }
  assert.equal(nativeBedArtworkId("Creality K1 (0.4 nozzle)", 220, 220), "creality-k1");
  assert.equal(nativeBedArtworkId("Creality K1 Combo", 220, 220), "creality-k1");
});

test("distinct model variants never inherit base model artwork", () => {
  for (const name of ["Creality K2 Pro", "Creality K2 Plus", "Creality K2 Max",
    "Creality K2 SE", "Creality K2 Pro Combo", "Creality K2 Combo Plus"]) {
    assert.equal(nativeBedArtworkId(name, 260, 260), null, name);
  }
  for (const name of ["Creality K1 Max", "Creality K1C", "Creality K1 SE", "Creality K1 Pro"]) {
    assert.equal(nativeBedArtworkId(name, 220, 220), null, name);
  }
});

test("manufacturer and build volume still have to match validated assets", () => {
  assert.equal(nativeBedArtworkId("Creality K2 Combo", 300, 300), null);
  assert.equal(nativeBedArtworkId("Creality K2 Combo", 260, 260.8), null);
  assert.equal(nativeBedArtworkId("Other K2 Combo", 260, 260), null);
  assert.equal(nativeBedArtworkId("Creality K2 Combo", NaN, 260), null);
  assert.equal(nativeBedArtworkId("Creality K1", 260, 260), null);
});

test("native plate texture assets are bundled in the Vite module, never loaded from root-relative paths", () => {
  const src = fs.readFileSync(new URL("../src/components/slicerNativePlateArt.js", import.meta.url), "utf8");
  assert.ok(src.includes('creality-k1.svg?raw'));
  assert.ok(src.includes('creality-k2.svg?raw'));
  assert.ok(src.includes('data:image/svg+xml'));
  assert.ok(!src.includes('asset: "/slicer-bed-art/'));

});

test("failed official artwork keeps the user's toggle selected and reports a useful fallback", () => {
  const editor = fs.readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  assert.ok(!editor.includes("setShowNativeArtwork(false)"));
  assert.ok(editor.includes("setNativeArtworkError("));
  assert.ok(editor.includes("useProceduralFallback();"));
  assert.match(editor, /loadPreferredBedArtwork\(profileArtwork, bundledArtwork/);
  assert.match(editor, /allowBundledArtwork \? nativeBedArtwork/);
  const workbench = fs.readFileSync(new URL("../src/components/SlicerWorkbench.jsx", import.meta.url), "utf8");
  const prepare = fs.readFileSync(new URL("../src/components/SlicerPrepareWorkspace.jsx", import.meta.url), "utf8");
  assert.equal(workbench.match(/allowBundledArtwork=\{!customBed.enabled\}/g)?.length, 2);
  assert.match(prepare, /allowBundledArtwork=\{allowBundledArtwork\}/);
  assert.ok(editor.includes('role="status" className="integrationError"'));
});

test("native official artwork uses high-resolution SVG rasterisation and shows a 3D plate", () => {
  const editor = fs.readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  assert.match(editor, /canvas.width = 2048/);
  assert.match(editor, /canvas.height = 2048/);
  assert.match(editor, /const canvas = bedTexture\.image/);
  assert.doesNotMatch(editor, /bedArtwork = new THREE\.Mesh/);
  assert.match(editor, /new THREE.CanvasTexture\(canvas\)/);
  assert.match(editor, /texture.anisotropy/);
  assert.match(editor, /bevelEnabled: true/);
  assert.match(editor, /const drawReferenceGrid = !showNativeArtwork/);
  assert.match(editor, /plateBody.visible = false/);
  assert.match(editor, /artworkTextureController\?\.abort\(\)/);
  assert.match(editor, /nativeBedMesh\.userData\.decorativeBed = true/);
});

test("fallback 3D plate includes authentic bundled MakerVault logo without a broken URL", () => {
  const editor = fs.readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  const logo = fs.readFileSync(new URL("../src/assets/slicer-bed-art/makervault-official-logo.svg", import.meta.url), "utf8");
  assert.match(editor, /makervault-official-logo\.svg\?raw/);
  assert.match(editor, /encodeURIComponent\(makerVaultLogoSvg\)/);
  assert.doesNotMatch(editor, /logo\.src = "\/slicer-bed-art\//);
  assert.match(editor, /new THREE\.ExtrudeGeometry\(plateShape/);
  assert.match(editor, /bevelEnabled: true/);
  assert.ok(logo.includes("<svg"));
  assert.ok(logo.includes("data:image/png;base64,"));
});


test("official art is default and the print sheet sits over a separate wider machine bed", () => {
  const editor = fs.readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  assert.match(editor, /useState\(true\)/);
  assert.match(editor, /const artworkPath = showNativeArtwork/);
  assert.match(editor, /plateBody\.scale\.set\(1\.035, 1\.035, 1\)/);
  assert.match(editor, /plateRim\.position\.z = -2\.1/);
  assert.match(editor, /plateBody\.position\.z = -plateDepth/);
  assert.match(editor, /polygonOffset: true/);
  assert.match(editor, /plateBody\.material\.forEach\(material => material\.dispose\(\)\)/);
});


test("MakerVault fallback logo is composited without a white rectangular badge", () => {
  const editor = fs.readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  assert.doesNotMatch(editor, /ctx\.fillRect\(361, 875, 302, 109\)/);
  assert.match(editor, /iconCtx\.getImageData/);
  assert.match(editor, /pixels\[index \* 4 \+ 3\] = 0/);
  assert.match(editor, /ctx\.drawImage\(iconCanvas, 371, 890, 78, 87\)/);
  assert.match(editor, /ctx\.fillText\("Maker", labelStart, labelTop\)/);
  assert.match(editor, /ctx\.fillText\("Vault", labelStart \+ ctx\.measureText\("Maker"\)\.width, labelTop\)/);
});


test("fallback build plate grid is continuous through the logo's transparent area", () => {
  const editor = fs.readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  assert.match(editor, /if \(inside\(x, \(y \+ yy\) \/ 2\)\) target\.push/);
  assert.match(editor, /if \(inside\(\(x \+ xx\) \/ 2, y\)\) target\.push/);
  assert.doesNotMatch(editor, /useMakerVaultBed &&\s*\(x \+ bedX \/ 2\)/);
  assert.doesNotMatch(editor, /useMakerVaultBed &&\s*\(y \+ bedY \/ 2\)/);
});


test("matching bundled art is used only after missing native artwork, independently of engine", async () => {
  const calls = [];
  const load = async url => { calls.push(url); if (url === "missing") throw new Error("404"); };
  assert.equal(await loadPreferredBedArtwork("native", "k2", load), "profile");
  assert.deepEqual(calls.splice(0), ["native"]);
  assert.equal(await loadPreferredBedArtwork("missing", "k2", load), "bundled");
  assert.deepEqual(calls.splice(0), ["missing", "k2"]);
  assert.equal(await loadPreferredBedArtwork("missing", null, load), null);
  assert.deepEqual(calls.splice(0), ["missing"]);
  assert.equal(await loadPreferredBedArtwork(null, null, load), null);
  assert.equal(await loadPreferredBedArtwork("native", "k2", load, AbortSignal.abort()), null);
  assert.deepEqual(calls, []);
});

test("Creality K2 native STL stays under the centred printable area", () => {
  // Measured bounds of the official 7.3.1 K2 model. Its front tabs extend
  // beyond -130 mm, but the XY reference is still the bed centre.
  const mesh = { min: [-139.05, -156.2325], max: [139.05, 138.2325, -2.35] };
  const [x, y, z] = nativeBedMeshPosition("center", 130, 130, mesh.max[2]);
  assert.deepEqual([x, y], [0, 0]);
  for (const axis of [0, 1]) {
    assert.ok(mesh.min[axis] <= -130 && mesh.max[axis] >= 130);
  }
  assert.ok(Math.abs(mesh.max[2] + z + 0.55) < 1e-9);
  assert.deepEqual(nativeBedMeshPosition("machine", 128, 128, 0), [-128, -128, -0.55]);
  const editor = fs.readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  assert.match(editor, /nativeBedMesh\.position\.set\(\.\.\.nativeBedMeshPosition\(/);
});
