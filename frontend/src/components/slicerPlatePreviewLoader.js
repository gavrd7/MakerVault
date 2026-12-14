import { readPlateStl } from "./slicerImportLimits.js";
import { decodePlateMesh } from "./slicerPlateMeshData.js";

function createDecoder() {
  let worker = null;
  let unavailable = typeof Worker === "undefined";
  let nextId = 0;
  const pending = new Map();
  function stop(error) {
    worker?.terminate();
    worker = null;
    unavailable = true;
    for (const job of pending.values()) job.reject(error);
    pending.clear();
  }
  return {
    decode(buffer) {
      if (!unavailable && !worker) {
        try {
          worker = new Worker(new URL("./slicerPlateMesh.worker.js", import.meta.url), {type: "module"});
          worker.onmessage = ({data}) => {
            const job = pending.get(data.id);
            if (!job) return;
            pending.delete(data.id);
            if (data.error) job.reject(new Error(data.error));
            else job.resolve(data.mesh);
          };
          worker.onerror = () => stop(new Error("Could not start the STL preview worker."));
          worker.onmessageerror = () => stop(new Error("Could not read the STL preview worker result."));
        } catch {
          unavailable = true;
        }
      }
      if (unavailable) return Promise.resolve().then(() => decodePlateMesh(buffer));
      return new Promise((resolve, reject) => {
        const id = ++nextId;
        pending.set(id, {resolve, reject});
        try { worker.postMessage({id, buffer}, [buffer]); }
        catch (error) { pending.delete(id); reject(error); }
      });
    },
    dispose() { stop(new DOMException("Plate closed.", "AbortError")); },
  };
}

export async function fetchPlateMesh(url, signal, decode) {
  const response = await fetch(url, {credentials: "same-origin", signal});
  if (!response.ok) throw new Error("Could not load a selected STL.");
  const buffer = await readPlateStl(response);
  signal.throwIfAborted();
  return decode(buffer);
}

/** The active viewport owns a bounded queue and one in-flight load per source.
 *  Unrelated file list refreshes or new objects do not restart an active load. */
export function createPlatePreviewLoader({load = fetchPlateMesh, concurrency = 2} = {}) {
  const decoder = createDecoder();
  const entries = new Map();
  let running = 0;
  let closed = false;
  function pump() {
    if (closed) return;
    for (const entry of entries.values()) {
      if (running >= concurrency) return;
      if (entry.started) continue;
      entry.started = true;
      running++;
      Promise.resolve()
        .then(() => {
          entry.controller.signal.throwIfAborted();
          return load(entry.url, entry.controller.signal, buffer => decoder.decode(buffer));
        })
        .then(entry.resolve, entry.reject)
        .finally(() => { running--; pump(); });
    }
  }
  function release(entry) {
    entry.controller.abort();
    if (!entry.started) entry.reject(new DOMException("Model removed.", "AbortError"));
  }
  return {
    load(key, url) {
      if (closed) return Promise.reject(new DOMException("Plate closed.", "AbortError"));
      if (entries.has(key)) return entries.get(key).promise;
      const entry = {url, controller: new AbortController(), started: false};
      entry.promise = new Promise((resolve, reject) => { entry.resolve = resolve; entry.reject = reject; });
      entries.set(key, entry);
      pump();
      return entry.promise;
    },
    retain(keys) {
      for (const [key, entry] of entries) {
        if (keys.has(key)) continue;
        entries.delete(key);
        release(entry);
      }
    },
    dispose() {
      closed = true;
      for (const entry of entries.values()) release(entry);
      entries.clear();
      decoder.dispose();
    },
  };
}
