import test from "node:test";
import assert from "node:assert/strict";
import { checkedCuraNozzleOptions, curaNozzleLabel } from "../src/components/slicerCuraNozzle.js";

const receipt = "a".repeat(64);
const recipe = {
  version: "5.14.0", machine: "dagoma_sigma_pro", quality: "quality/dagoma/fine.inst.cfg",
  material: "materials/generic_pla_175.xml.fdm_material",
};
const option = (stem, name) => {
  const variant_path = `variants/dagoma/${stem}.inst.cfg`;
  const variant_quality_path = `quality/dagoma/${stem}_fine.inst.cfg`;
  return {variant_path, variant_quality_path, variant_name: name, nozzle: {
    resource: variant_path, sha256: receipt, diameter_mm: 0.4,
    tool_quality_resource: variant_quality_path, tool_quality_sha256: receipt,
  }};
};
const brass = option("brass_04", "Brass 0.4mm");
const steel = option("steel_04", "Steel 0.4mm");
const reply = catalogue => ({
  engine: "cura", preview_only: true, source_receipt: receipt, selection: recipe,
  nozzle_options: [], catalogue_nozzle_options: catalogue,
});

test("matching catalogue nozzles retain same-diameter identity without becoming executable", () => {
  const both = [brass, steel];
  assert.deepEqual(checkedCuraNozzleOptions(reply(both), recipe, receipt), []);
  assert.deepEqual(both.map(row => curaNozzleLabel(row, both)), ["Brass 0.4mm", "Steel 0.4mm"]);
  assert.equal(curaNozzleLabel(brass, [brass]), "0.4 mm");
  assert.throws(() => checkedCuraNozzleOptions(reply([brass, {...steel, variant_name: "\n"}]), recipe, receipt));
  assert.throws(() => checkedCuraNozzleOptions(reply([brass, brass]), recipe, receipt));
});
