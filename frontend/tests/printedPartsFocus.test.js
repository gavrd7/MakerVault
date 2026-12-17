import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const panel = fs.readFileSync(new URL("../src/components/PrintedPartsSection.jsx", import.meta.url), "utf8");

test("printed-part deep links and row buttons use the same single detail request", () => {
  assert.match(panel, /async function open\(partId = null, job = null\)/);
  assert.match(panel, /apiFetch\(`\/api\/printing\/parts\/\$\{partId\}\/\`\)/);
  assert.match(panel, /if \(!focusId\) return;\s*open\(focusId\);/);
  assert.match(panel, /onClick=\{\(\) => open\(part.id\)\}/);
  assert.doesNotMatch(panel, /apiFetch\([^\n]*\$\{focusId\}/);
});
