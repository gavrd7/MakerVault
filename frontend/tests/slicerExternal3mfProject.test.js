import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = file => fs.readFileSync(path.join(root, "src", file), "utf8");
const workbench = read("components/SlicerWorkbench.jsx");
const plate = read("components/SlicerPlateEditor.jsx");
const dialog = read("components/SlicerExternalProjectReview.jsx");

test("Open project preserves the native round trip and sends external projects to review", () => {
  assert.match(workbench, /apiFetch\("\/api\/printing\/slicer\/projects\/import\/"/);
  assert.match(workbench, /if \(result\.external_import_token\)[\s\S]*setExternalPreview[\s\S]*return/);
  assert.match(workbench, /setProjectPlates\(result\.plates\.map\(canonicalPlate\)\)/);
  assert.match(workbench, /setOpenedCuraProject\(\{recipe: config\.cura_project/);
  assert.match(plate, /await threeMfGeometryToStl\(original\)/);
});

test("external import confirmation preserves workspace profiles and sets all plate assets", () => {
  const commit = workbench.split("async function commitExternalProject")[1].split("async function applyExternalProcessSettings")[0];
  assert.match(commit, /data\.append\("external_import_token", token\)/);
  assert.match(commit, /setProjectPlates\(result\.plates\.map\(canonicalPlate\)\)/);
  assert.match(commit, /setPlateLocalAssets\(current => \[\.\.\.current, \.\.\.result\.files\]\)/);
  assert.match(commit, /setForm\(current => \(\{\.\.\.current, input_asset_id:/);
  assert.doesNotMatch(commit, /printer_profile_id|filament_profile_id|process_profile_id|engine_version/);
});

test("imported names only prefill catalogue search; settings use existing profile schema", () => {
  assert.match(workbench, /openOfficialSearch\(kind, name\)/);
  assert.match(workbench, /setOfficialQuery\(projectHint\.slice\(0, 80\)\)/);
  assert.match(workbench, /native\.profile_id !== profileId \|\| native\.engine !== form\.engine/);
  assert.match(workbench, /field\.minimum && value <= field\.maximum/);
  assert.match(dialog, /Colours do not assign a physical slot/);
  assert.match(dialog, /!preview && <button.*onSearch/);
});
