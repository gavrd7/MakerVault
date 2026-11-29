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
