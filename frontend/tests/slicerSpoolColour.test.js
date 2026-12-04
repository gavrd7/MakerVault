import test from "node:test";
import assert from "node:assert/strict";
import { slicerSpoolHex, recolorUnmodifiedPlate } from "../src/components/slicerSpoolColour.js";

test("only validated recorded hex colours are accepted", () => {
  assert.equal(slicerSpoolHex({ color_hex: " #a1B2c3 " }), "#A1B2C3");
  assert.equal(slicerSpoolHex({ color_name: "Grey" }), null);
  assert.equal(slicerSpoolHex({ color_hex: "red" }), null);
  assert.equal(slicerSpoolHex({ color_hex: "#fff" }), null);
});
test("spool selection preserves manually edited object colours", () => {
  const models = [{ instance_id: "a", color: "#000000" }, { instance_id: "b", color: "#F59E0B" }];
  assert.deepEqual(recolorUnmodifiedPlate(models, "#AABBCC", new Set(["b"])), [
    { instance_id: "a", color: "#AABBCC" }, { instance_id: "b", color: "#F59E0B" },
  ]);
  assert.equal(recolorUnmodifiedPlate(models, null), models);
});


test("new printable objects use the selected spool colour or one stable default, never an index palette", async () => {
  const {readFileSync} = await import("node:fs");
  const editor = readFileSync(new URL("../src/components/SlicerPlateEditor.jsx", import.meta.url), "utf8");
  const factory = editor.slice(editor.indexOf("export function newPlateInstance"), editor.indexOf("function positionOrientedMesh"));
  const newInstance = new Function("plateUuid", "PALETTE", factory.replace("export function", "function") + "; return newPlateInstance;")(() => "id", ["#58b5e4", "#f59e0b"]);
  for (let i = 0; i < 10; i++) {
    assert.equal(newInstance("a", i).color, "#58b5e4");
    assert.equal(newInstance("a", i, "#FADD4D").color, "#FADD4D");
  }
  assert.match(editor, /newPlateInstance\(id, objects.length, defaultColor\)/);
  assert.match(editor, /newPlateInstance\(id, objects.length \+ additions.length, defaultColor\)/);
  assert.match(editor, /newPlateInstance\(id,objects.length\+index,defaultColor\)/);
  assert.match(editor, /color: selectedObject.color \|\| defaultColor \|\| PALETTE\[0\]/);
});
