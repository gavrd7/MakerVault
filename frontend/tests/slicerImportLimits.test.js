import assert from "node:assert/strict";
import test from "node:test";
import { strToU8, unzipSync, zipSync } from "three/examples/jsm/libs/fflate.module.js";
import { MAX_PLATE_STL_BYTES, MAX_3MF_IMPORT_BYTES, plateImportError, readPlateStl } from "../src/components/slicerImportLimits.js";
import { geometryOnly3mfArchive } from "../src/components/slicer3mfGeometryArchive.js";

const MiB = 1024 * 1024;
const rels = strToU8('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>');
const model = strToU8('<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" unit="millimeter"><resources><object id="1" type="model"><mesh><vertices><vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/><vertex x="0" y="10" z="1"/></vertices><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object></resources><build><item objectid="1"/></build></model>');

test("plate admission allows the previously rejected sizes, with separate format errors", () => {
  assert.equal(plateImportError({ name: "Spool Loader.STL", size: 34_300_000 }), "");
  assert.equal(plateImportError({ name: "large.3MF", size: 17 * MiB }), "");
  assert.equal(MAX_PLATE_STL_BYTES, 128 * MiB);
  assert.equal(MAX_3MF_IMPORT_BYTES, MAX_PLATE_STL_BYTES);
  for (const name of ["large.stl", "large.3mf"]) {
    assert.equal(plateImportError({ name, size: 65 * MiB }), "");
    assert.equal(plateImportError({ name, size: 128 * MiB }), "");
  }
  assert.equal(plateImportError({ name: "part.stl", size: MAX_PLATE_STL_BYTES }), "");
  assert.match(plateImportError({ name: "part.stl", size: MAX_PLATE_STL_BYTES + 1 }), /STL plate import/);
  assert.match(plateImportError({ name: "plate.3mf", size: MAX_3MF_IMPORT_BYTES + 1 }), /3MF archive/);
  assert.match(plateImportError({ name: "empty.stl", size: 0 }), /empty/);
  assert.match(plateImportError({ name: "plate.zip", size: 12 }), /Choose an STL or 3MF/);
});

test("a 3MF above the old compressed cap can import geometry without expanding vendor metadata", () => {
  const archive = zipSync({
    "_rels/.rels": rels, "3D/3dmodel.model": model,
    "Metadata/project_settings.config": new Uint8Array(17 * MiB),
  }, { level: 0 });
  assert.ok(archive.byteLength > 16 * MiB);
  assert.ok(archive.byteLength <= MAX_3MF_IMPORT_BYTES);
  const filtered = unzipSync(new Uint8Array(geometryOnly3mfArchive(archive)));
  assert.deepEqual(Object.keys(filtered).sort(), ["3D/3dmodel.model", "_rels/.rels"]);
  assert.deepEqual(filtered["3D/3dmodel.model"], model);
  assert.deepEqual(filtered["_rels/.rels"], rels);
});

test("a small compressed archive with too much expanded model XML stays rejected", () => {
  const archive = zipSync({ "_rels/.rels": rels, "3D/3dmodel.model": new Uint8Array(32 * MiB + 1) });
  assert.ok(archive.length < MiB);
  assert.throws(() => geometryOnly3mfArchive(archive), /expanded geometry exceeds/);
});

test("3MF still needs a real model part and package relationship", () => {
  assert.throws(() => geometryOnly3mfArchive(zipSync({ "Metadata/project.json": model })), /no supported printable geometry/);
});

test("an existing plate STL is read identically with or without a Content-Length", async () => {
  for (const headers of [{}, { "Content-Length": "4" }]) {
    const stream = new ReadableStream({ start(controller) {
      controller.enqueue(Uint8Array.of(1, 2));
      controller.enqueue(Uint8Array.of(3, 4));
      controller.close();
    } });
    const parsed = await readPlateStl(new Response(stream, { headers }), 4);
    assert.deepEqual([...new Uint8Array(parsed)], [1, 2, 3, 4]);
  }
});

test("plate preview enforces the byte limit even when the length is not reported", async () => {
  let cancelled = false;
  const stream = new ReadableStream({
    start(controller) { controller.enqueue(new Uint8Array(5)); },
    cancel() { cancelled = true; },
  });
  await assert.rejects(readPlateStl(new Response(stream), 4), /plate preview limit/);
  assert.equal(cancelled, true);
});
