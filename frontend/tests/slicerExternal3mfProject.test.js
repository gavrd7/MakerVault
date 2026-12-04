import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = file => fs.readFileSync(path.join(root, "src", file), "utf8");
const workbench = read("components/SlicerWorkbench.jsx");
const plate = read("components/SlicerPlateEditor.jsx");
const api = read("api.js");

test("project import tries full MakerVault restoration first", () => {
  assert.match(workbench, /apiFetch\("\/api\/printing\/slicer\/projects\/import\/"/);
  assert.match(workbench, /setProjectPlates\(result\.plates\.map\(canonicalPlate\)\)/);
  assert.match(workbench, /if \(err\.code !== "external_3mf_project"\) throw err/);
});

test("external 3MF project uses the existing geometry and private STL route", () => {
  assert.match(workbench, /await threeMfGeometryToStl\(file\)/);
  assert.match(workbench, /apiFetch\("\/api\/printing\/slicer\/meshes\/temporary\/"/);
  assert.match(workbench, /const instance=newPlateInstance\(assetId, 0, selectedSpoolHex\)/);
  assert.match(workbench, /setProjectPlates\(\[\{id:plateId,name:"Plate 1",objects:\[instance\],volumes:\[\]\}\]\)/);
  assert.match(workbench, /update\("input_asset_id",assetId\)/);
  assert.match(workbench, /Native manufacturer settings, painting and separate part editing were not restored/);
  assert.match(plate, /await threeMfGeometryToStl\(original\)/);
});

test("structured errors differentiate external geometry from damaged MakerVault projects", () => {
  assert.match(api, /error\.code = data\.code \|\| null/);
  assert.doesNotMatch(workbench, /if \(err\.status === 422\)/);
});
