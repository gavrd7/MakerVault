import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"..");
const workbench=fs.readFileSync(path.join(root,"src/components/SlicerWorkbench.jsx"),"utf8");

test("all installed engines use unified source-scoped filament catalogue browsing",()=>{
  assert.match(workbench,/brands:"1",unified_filaments:"1"/);
  assert.match(workbench,/if \(importKind==="filament"\) \{/);
  assert.match(workbench,/params\.set\("unified_filaments","1"\)/);
  assert.match(workbench,/value=\{officialBrand\}/);
  assert.match(workbench,/All manufacturers/);
});

test("cross-vendor imports preserve candidate-native source identity",()=>{
  assert.match(workbench,/vendor: candidate\.vendor \|\| officialVendor/);
  assert.match(workbench,/candidate\.vendor && candidate\.vendor/);
  assert.match(workbench,/officialResults\.partial_catalogues > 0/);
});

test("switching search type clears obsolete search results",()=>{
  assert.match(workbench,/setImportKind\(kind\);setOfficialResults\(null\)/);
  assert.match(workbench,/setOfficialBrand\(""\)/);
});
