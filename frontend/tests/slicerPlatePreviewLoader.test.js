import test from "node:test";
import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import { createPlatePreviewLoader, fetchPlateMesh, platePreviewKey } from "../src/components/slicerPlatePreviewLoader.js";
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

test("a device preview starts before upload acknowledgement and is reused after it", async () => {
  const file = new File([stl], "device.stl");
  const key = platePreviewKey("", "blob:local-file");
  let decodes = 0;
  const loader = createPlatePreviewLoader({
    load: () => assert.fail("local bytes should not be fetched again"),
    decoder: {
      canWarm: () => true,
      decode: buffer => { decodes++; return decodePlateMesh(buffer); },
      dispose() {},
    },
  });
  loader.warmLocal(key, file);
  loader.retain(new Set()); // A normal render while no upload has been accepted.
  await setImmediate();
  assert.equal(decodes, 1);
  const acknowledged = platePreviewKey("server-id", "blob:local-file");
  assert.equal(acknowledged, key);
  assert.equal((await loader.load(acknowledged, "blob:local-file")).dimensions.height, 2);
  assert.equal(decodes, 1);
  loader.dispose();
});

test("rejected uploads discard preview work that has not started", async () => {
  let decoded = 0;
  const stalled = new Promise(() => {});
  const loader = createPlatePreviewLoader({
    concurrency: 1,
    load: (_, signal) => Promise.race([stalled, new Promise((_, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason), {once: true});
    })]),
    decoder: {canWarm: () => true, decode: () => { decoded++; }, dispose() {}},
  });
  const remote = loader.load("busy", "/mesh");
  const cancelled = assert.rejects(remote, {name: "AbortError"});
  await setImmediate();
  loader.warmLocal("blob:rejected", new File([stl], "rejected.stl"));
  loader.discardLocal("blob:rejected");
  loader.retain(new Set());
  await cancelled;
  await setImmediate();
  assert.equal(decoded, 0);
  loader.dispose();
});

test("an asynchronous worker startup failure keeps the first saved model and warmed upload visible", async t => {
  let starts = 0;
  let requests = 0;
  const original = globalThis.Worker;
  globalThis.Worker = class {
    constructor() {
      starts++;
      queueMicrotask(() => this.onerror());
    }
    postMessage() { assert.fail("never transfer STL bytes before a worker is ready"); }
    terminate() {}
  };
  const loader = createPlatePreviewLoader({
    load: (_, signal, decode) => {
      requests++;
      signal.throwIfAborted();
      return decode(stl.slice(0));
    },
  });
  t.after(() => { loader.dispose(); globalThis.Worker = original; });
  const saved = loader.load("server-model", "/private/file.stl");
  loader.warmLocal("blob:local", new File([stl], "upload.stl"));
  assert.equal((await saved).dimensions.width, 4);
  assert.equal((await loader.load("blob:local", "blob:local")).dimensions.height, 2);
  assert.deepEqual([starts, requests], [1, 1]);
});

test("a worker crash after transfer rereads the STL once and falls back", async t => {
  let requests = 0;
  const original = globalThis.Worker;
  globalThis.Worker = class {
    constructor() { queueMicrotask(() => this.onmessage({data: {ready: true}})); }
    postMessage(message, transfer) {
      structuredClone(message, {transfer});
      assert.equal(message.buffer.byteLength, 0);
      queueMicrotask(() => this.onerror());
    }
    terminate() {}
  };
  const loader = createPlatePreviewLoader({
    load: (_, signal, decode) => {
      requests++;
      signal.throwIfAborted();
      return decode(stl.slice(0));
    },
  });
  t.after(() => { loader.dispose(); globalThis.Worker = original; });
  assert.equal((await loader.load("saved", "/private/file.stl")).dimensions.depth, 6);
  assert.equal(requests, 2);
});

test("a worker rejection for malformed geometry is not retried", async t => {
  let requests = 0;
  const original = globalThis.Worker;
  globalThis.Worker = class {
    constructor() { queueMicrotask(() => this.onmessage({data: {ready: true}})); }
    postMessage({id}) { queueMicrotask(() => this.onmessage({data: {id, error: "Invalid STL fixture."}})); }
    terminate() {}
  };
  const loader = createPlatePreviewLoader({
    load: (_, signal, decode) => {
      requests++;
      signal.throwIfAborted();
      return decode(stl.slice(0));
    },
  });
  t.after(() => { loader.dispose(); globalThis.Worker = original; });
  await assert.rejects(loader.load("saved", "/private/file.stl"), /Invalid STL fixture/);
  assert.equal(requests, 1);
});
