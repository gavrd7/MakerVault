import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { fileURLToPath } from "node:url";

const modal = fs.readFileSync(
  fileURLToPath(new URL("../src/components/PrinterStartGcodeModal.jsx", import.meta.url)),
  "utf8"
);

test("U1 native G-code requires a fresh per-file explicit acknowledgement", () => {
  assert.match(modal, /setSnapmakerNative\(data\.snapmaker_native === true\)/);
  assert.match(modal, /setSnapmakerAcknowledged\(false\)/);
  assert.match(modal, /snapmakerNative && !snapmakerAcknowledged/);
  assert.match(modal, /snapmaker_unverified_acknowledged: snapmakerNative && snapmakerAcknowledged/);
});

test("U1 hardware-warning and original mismatched-printer gates are preserved", () => {
  assert.match(modal, /Snapmaker U1 native submission — hardware not yet verified/);
  assert.match(modal, /UNVERIFIED SNAPMAKER U1/);
  assert.match(modal, /verdict\?\.status === "mismatch"/);
  assert.match(modal, /capabilities\?\.can_start/);
  assert.match(modal, /capabilities\.can_upload/);
  assert.match(modal, /window\.confirm/);
});

test("the U1 opt-in does not disable original Creality CFS and Bambu safeguards", () => {
  assert.match(modal, /creality_supervised_test: mappedCrealityKind !== null/);
  assert.match(modal, /cfs_mapping: mappedCfs \? selections : \[\]/);
  assert.match(modal, /Bambu LAN storage — file browser/);
});
