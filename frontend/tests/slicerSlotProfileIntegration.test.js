import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/components");
const scene = fs.readFileSync(path.join(root, "SlicerPrepareWorkspace.jsx"), "utf8");
const parent = fs.readFileSync(path.join(root, "SlicerWorkbench.jsx"), "utf8");

test("existing matching slot profiles are assigned only when an exact unique match exists",()=>{
  assert.match(scene,/matchLoadedSlotProfiles\(resolveSlotLibrarySpool\(slot,spools\)\.slot, filamentProfiles/);
  assert.match(scene,/\.filter\(\(\{match\}\) => match\.level === "exact"\)/);
  assert.match(scene,/const existing = new Set\(slotFilamentProfiles\.map/);
  assert.match(scene,/!existing\.has\(String\(slot\.id\)\)/);
  assert.match(scene,/suppressedSlotMatches\.includes/);
});
test("slot discovery filters before importing by authenticated printer and linked library spool",()=>{
  assert.match(scene,/slot_discovery: "1"/);
  assert.match(scene,/printer_id: String\(printerId\)/);
  assert.match(scene,/resolveSlotLibrarySpool\(slot,spools\)/);
  assert.match(scene,/manufacturer: matchingSlot\.manufacturer/);
  assert.match(scene,/Available official profiles|Available profiles/);
  assert.match(scene,/Import & assign/);
});
test("official catalogue search and import require an explicit slot selection",()=>{
  assert.match(scene,/findOfficialSlotProfiles = async slot/);
  assert.match(scene,/onClick=\{\(\) => findOfficialSlotProfiles\(slot\)\}/);
  assert.match(scene,/importOfficialSlotProfile = async \(slot, candidate\)/);
  assert.match(scene,/window\.confirm\("Import "/);
  assert.match(scene,/candidate\.vendor/);
  assert.match(scene,/onFilamentProfilesReload\?\.\(imported\)/);
  assert.doesNotMatch(scene,/onChange\(.*\bdownloadLatestEngine\b/);
});
test("slot import reloads profiles without overwriting global native filament selection",()=>{
  assert.match(parent,/onFilamentProfilesReload=\{async imported => \{/);
  assert.match(scene,/\.filter\(row=>String\(row\.slot_id\)!==slotId\)/);
  const handler=scene.slice(scene.indexOf("const importOfficialSlotProfile"), scene.indexOf("const [materialRefreshing"));
  assert.doesNotMatch(handler,/selectedProfiles\.filament_id\s*=/);
  assert.doesNotMatch(handler,/onChangeProfiles\(/);
});
test("profiles for unassigned loaded bays do not block one logical filament",()=>{
  assert.match(scene,/const activeSlotProfiles = slotFilamentProfiles\.filter/);
  assert.match(scene,/const materialRoutingPending = requiredMultiSlots\.length > 1/);
  assert.match(scene,/: false;/);
  assert.match(scene,/assignedSlots\.every\(slot => String\(slot\.printer_id\)/);
});


test("both loaded-filament entry points use the exact-version native search capability", () => {
  for (const engine of ["orcaslicer", "crealityprint", "bambustudio", "prusaslicer",
    "snapmakerorca", "elegooslicer", "anycubicslicernext"]) {
    assert.ok(scene.slice(scene.indexOf("const canSearchSlotProfiles"), scene.indexOf("const slotProfileContext"))
      .includes('"' + engine + '"'), engine);
  }
  assert.match(scene, /!profile && canSearchSlotProfiles &&/);
  assert.match(scene, /canSearchSlotProfiles && liveMaterials.filter/);
  assert.match(scene, /engine: lookupEngine, version: lookupVersion/);
  assert.match(scene, /slotProfileContextRef.current !== context/);
  assert.match(scene, /JSON.stringify\(\[row.vendor, row.sub_path, row.name\]\)/);
});
