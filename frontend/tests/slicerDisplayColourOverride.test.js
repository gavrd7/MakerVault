import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const scene = readFileSync(new URL("../src/components/SlicerPrepareWorkspace.jsx", import.meta.url), "utf8");
test("user can override and clear thumbnail-only colour", () => {
  assert.match(scene, /display_color_override: hex/);
  assert.match(scene, /display_color_override: undefined/);
  assert.match(scene, /Use loaded filament colour/);
  assert.match(scene, /type="color"/);
});

test("live colour is shown unless a deliberate manual colour exists", () => {
  assert.match(scene, /const effectivePreviewColour = model =>/);
  assert.match(scene, /if \(model\.display_color_override\) return model\.display_color_override/);
  assert.match(scene, /validSlotColor\(live\)/);
  assert.match(scene, /value=\{effectivePreviewColour\(object\)\}/);
});
