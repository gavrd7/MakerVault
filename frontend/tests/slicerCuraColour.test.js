import assert from "node:assert/strict";
import test from "node:test";
import {CURA_COLOUR_SWATCHES, curaPaintedSwatches, curaSwatchKey} from "../src/components/slicerCuraColour.js";

const model = (palette, slots = [1, 0, 1]) => ({
  instance_id: "fixture", colour_paint: {palette, regions: slots.map(slot => ({slot}))},
});

test("Cura generates its own T0/T1 palette and sends only used swatches", () => {
  assert.deepEqual(curaPaintedSwatches(model(CURA_COLOUR_SWATCHES, [1, 1]), {}), [{slot: 1, tool: 1}]);
  assert.deepEqual(curaPaintedSwatches(model(CURA_COLOUR_SWATCHES), {}), [{slot: 0, tool: 0}, {slot: 1, tool: 1}]);
});

test("matching RGB or printer bay does not assign an imported palette", () => {
  const imported = model([{color: "#58b5e4", label: "My colour"},
    {...CURA_COLOUR_SWATCHES[1], slot_id: "printer bay", printer_id: "printer"}]);
  assert.deepEqual(curaPaintedSwatches(imported, {}), [{slot: 0, tool: undefined}, {slot: 1, tool: undefined}]);
  const assignments = {[curaSwatchKey(imported, 1)]: 1};
  assert.equal(curaPaintedSwatches(imported, assignments)[1].tool, 1);
  const replaced = model([imported.colour_paint.palette[0],
    {...imported.colour_paint.palette[1], color: "#123abc"}]);
  assert.equal(curaPaintedSwatches(replaced, assignments)[1].tool, undefined);
});
