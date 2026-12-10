import test from "node:test";
import assert from "node:assert/strict";
import { isPrintableModelFile, printFileAccept, PRINT_MODEL_ACCEPT } from "../src/components/printFilePicker.js";

const filters = [PRINT_MODEL_ACCEPT, ".stl,.3mf", ".3mf"];

test("iOS model pickers omit system type filters, including iPad desktop mode", () => {
  const ios = [
    { userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)" },
    { userAgent: "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X)" },
    { userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", platform: "MacIntel", maxTouchPoints: 5 },
  ];
  for (const browser of ios) {
    for (const filter of filters) assert.equal(printFileAccept(filter, browser), undefined);
  }
});

test("desktop and Android retain the original picker hints", () => {
  for (const browser of [null, { platform: "MacIntel", maxTouchPoints: 0 }, {
    userAgent: "Mozilla/5.0 (Linux; Android 15)", platform: "Linux armv8l", maxTouchPoints: 5,
  }]) {
    for (const filter of filters) assert.equal(printFileAccept(filter, browser), filter);
  }
});

test("validate model filename suffix, not inconsistent file-provider MIME metadata", () => {
  assert.equal(isPrintableModelFile({ name: "Spool Loader.STL", type: "application/octet-stream" }), true);
  assert.equal(isPrintableModelFile({ name: "project.3mF", type: "" }), true);
  assert.equal(isPrintableModelFile({ name: "model.stl.zip", type: "model/stl" }), false);
  assert.equal(isPrintableModelFile({ name: "not-a-model.png", type: "model/stl" }), false);
  assert.equal(isPrintableModelFile(null), false);
});
