import test from "node:test";
import assert from "node:assert/strict";
import { buildCfsSelections, crealityMappedStartKind, findSlicedRequirement } from "../src/utils/gcodeMapping.js";

test("a single used slicer filament 3 still resolves to PLA for slot validation", () => {
  const used = [{ tool_index: 2, material: "PLA", color_hex: "#ffffff" }];
  const requirement = findSlicedRequirement(used, 2);
  assert.equal(requirement?.material, "PLA");
  assert.equal(requirement?.color_hex, "#ffffff");
  assert.equal(findSlicedRequirement(used, 0), undefined);
});

test("sparse multicolour tool IDs are looked up by identity, not array position", () => {
  const used = [
    { tool_index: 0, material: "PLA", color_hex: "#ffffff" },
    { tool_index: 3, material: "PETG", color_hex: "#000000" },
  ];
  assert.equal(findSlicedRequirement(used, 3)?.material, "PETG");
  assert.equal(findSlicedRequirement(used, 1), undefined);
});

const inventory = {
  verified: true, connected: true,
  slots: [
    { label: "1A", material: "PLA", color_hex: "#000000" },
    { label: "1B", material: "ABS", color_hex: "#F2754E" },
    { label: "1C", material: "ABS", color_hex: "#000000" },
    { label: "1D", material: "ABS", color_hex: "#FADD4D" },
  ],
};
const blackAbs = { tool_index: 0, material: "ABS", color_hex: "#000000" };

test("newly sliced black ABS matches loaded CFS bay 1C, not black PLA or orange ABS", () => {
  assert.deepEqual(buildCfsSelections([blackAbs], inventory), [
    { tool_index: 0, slot_label: "1C" },
  ]);
  assert.deepEqual(buildCfsSelections([blackAbs, {
    tool_index: 3, material: " abs ", color_hex: "#fadd4d",
  }], inventory), [
    { tool_index: 0, slot_label: "1C" }, { tool_index: 3, slot_label: "1D" },
  ]);
});

test("ambiguous, competing and stale CFS matches stay unassigned", () => {
  const two = [blackAbs, { ...blackAbs, tool_index: 2 }];
  const unassigned = { tool_index: 0, slot_label: "" };
  assert.deepEqual(buildCfsSelections(two, inventory), [
    unassigned, { tool_index: 2, slot_label: "" },
  ]);
  const twoBays = { ...inventory, slots: [...inventory.slots, {
    label: "2C", material: "ABS", color_hex: "#000000",
  }] };
  assert.deepEqual(buildCfsSelections([blackAbs], twoBays), [unassigned]);
  assert.deepEqual(buildCfsSelections([blackAbs], { ...inventory, verified: false }), [unassigned]);
  assert.deepEqual(buildCfsSelections([{ ...blackAbs, color_hex: "" }], inventory), [unassigned]);
});

test("explicit CFS choices reserve their bays and an explicit clear stays clear", () => {
  const two = [blackAbs, { ...blackAbs, tool_index: 2 }];
  assert.deepEqual(buildCfsSelections(two, inventory, { 2: "1C" }), [
    { tool_index: 0, slot_label: "" }, { tool_index: 2, slot_label: "1C" },
  ]);
  assert.deepEqual(buildCfsSelections([blackAbs], inventory, { 0: "" }), [
    { tool_index: 0, slot_label: "" },
  ]);
  assert.deepEqual(buildCfsSelections(two, inventory, { 2: "1B" }), [
    { tool_index: 0, slot_label: "1C" }, { tool_index: 2, slot_label: "1B" },
  ]);
});

test("audited expanded Creality jobs use ordinary print review; legacy tests keep the extra prompt", () => {
  const asset = { creality_test_sha256: "a".repeat(64), size_bytes: 2 * 1024 * 1024 };
  assert.equal(crealityMappedStartKind(asset, "makervault"), "legacy-test");
  assert.equal(crealityMappedStartKind(
    { ...asset, creality_expanded_supervised: true, size_bytes: 8 * 1024 * 1024 }, "makervault"
  ), "reviewed");
  assert.equal(crealityMappedStartKind({ ...asset, creality_expanded_supervised: "true" }, "makervault"), "legacy-test");
});

test("the shortcut never treats uploaded, missing, or oversized G-code as a reviewed slice", () => {
  const asset = { creality_test_sha256: "a".repeat(64), creality_expanded_supervised: true, size_bytes: 16000 };
  for (const source of ["printer", "new"]) assert.equal(crealityMappedStartKind(asset, source), null);
  for (const changes of [
    { creality_test_sha256: null }, { size_bytes: 0 },
    { size_bytes: Infinity }, { size_bytes: 8 * 1024 * 1024 + 1 },
  ]) assert.equal(crealityMappedStartKind({ ...asset, ...changes }, "makervault"), null);
  assert.equal(crealityMappedStartKind(null, "makervault"), null);
});
