import test from "node:test";
import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import { createPlatePreviewLoader, fetchPlateMesh } from "../src/components/slicerPlatePreviewLoader.js";
import { decodePlateMesh, geometryForPlateInstance } from "../src/components/slicerPlateMeshData.js";

const stl = new TextEncoder().encode([
  "solid triangle", "facet normal 0 0 1", "outer loop",
  "vertex 0 2 1", "vertex 4 2 1", "vertex 0 8 3",
  "endloop", "endfacet", "endsolid triangle",
].join("\n")).buffer;

test("worker decoder preserves facet order, dimensions and independent paint buffers", () => {
  const result = decodePlateMesh(stl);
  assert.deepEqual(result.dimensions, {width: 4, depth: 6, height: 2});
  assert.deepEqual([...result.position], [-2, -3, 0, 2, -3, 0, -2, 3, 2]);
  assert.equal(result.normal.length, 9);
  result.color = new Float32Array(9);
  const a = geometryForPlateInstance(result);
  const b = geometryForPlateInstance(result);
  assert.equal(a.attributes.position.array, b.attributes.position.array);
  assert.notEqual(a.attributes.position, b.attributes.position);
  a.attributes.color.array[0] = 1;
  a.dispose();
  assert.equal(b.attributes.color.array[0], 0);
  assert.deepEqual(b.boundingBox.min.toArray(), [-2, -3, 0]);
  b.dispose();
});

test("plate loader coalesces copies, retains relevant active requests, and bounds parallel loads", async () => {
  const calls = [];
  const loader = createPlatePreviewLoader({load(url, signal) {
    return new Promise((resolve, reject) => {
      calls.push({url, signal, resolve});
      signal.addEventListener("abort", () => reject(signal.reason), {once: true});
    });
  }});
  const a = loader.load("a", "/a");
  loader.load("b", "/b").catch(() => {});
  const c = loader.load("c", "/c");
  assert.equal(loader.load("a", "/a"), a);
  await setImmediate();
  assert.deepEqual(calls.map(call => call.url), ["/a", "/b"]);
  loader.retain(new Set(["a", "c"]));
  await setImmediate();
  assert.deepEqual(calls.map(call => call.url), ["/a", "/b", "/c"]);
  assert.equal(calls[0].signal.aborted, false);
  assert.equal(calls[1].signal.aborted, true);
  calls[2].resolve("c");
  calls[0].resolve("a");
  assert.deepEqual(await Promise.all([a, c]), ["a", "c"]);
  assert.equal(await loader.load("a", "/a"), "a");
  loader.dispose();
});

test("closing plate rejects queued work without starting a fetch", async () => {
  const started = [];
  const loader = createPlatePreviewLoader({concurrency: 1, load(url, signal) {
    started.push(url);
    return new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
  }});
  const first = loader.load("a", "/a");
  const second = loader.load("b", "/b");
  const failures = Promise.allSettled([first, second]);
  await setImmediate();
  loader.dispose();
  assert.deepEqual((await failures).map(result => result.reason.name), ["AbortError", "AbortError"]);
  assert.deepEqual(started, ["/a"]);
});

test("bounded fetch decodes a local STL and honours abort before parse", async () => {
  const url = URL.createObjectURL(new Blob([stl]));
  try {
    const controller = new AbortController();
    assert.equal((await fetchPlateMesh(url, controller.signal, decodePlateMesh)).dimensions.height, 2);
    controller.abort();
    await assert.rejects(fetchPlateMesh(url, controller.signal, () => assert.fail("aborted parse")), {name: "AbortError"});
  } finally { URL.revokeObjectURL(url); }
});
