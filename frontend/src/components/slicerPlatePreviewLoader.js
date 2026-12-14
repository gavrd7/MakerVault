import { readPlateStl } from "./slicerImportLimits.js";
import { decodePlateMesh } from "./slicerPlateMeshData.js";

class PreviewWorkerUnavailable extends Error {}

function createDecoder() {
  let worker = null;
  let unavailable = typeof Worker === "undefined";
  let startup, startupTimer, rejectStartup;
  let nextId = 0;
  const pending = new Map();
  function stop(error) {
    clearTimeout(startupTimer);
    rejectStartup?.(error);
    rejectStartup = null;
    worker?.terminate();
    worker = null;
    unavailable = true;
    for (const job of pending.values()) job.reject(error);
    pending.clear();
  }
  return {
    canWarm: () => !unavailable,
    async decode(buffer, signal) {
      if (!unavailable && !worker) {
        try {
          worker = new Worker(new URL("./slicerPlateMesh.worker.js", import.meta.url), {type: "module"});
          let ready;
          startup = new Promise((resolve, reject) => {
            ready = resolve;
            rejectStartup = reject;
          });
          startupTimer = setTimeout(() =>
            stop(new PreviewWorkerUnavailable("STL preview worker did not become ready.")), 4000);
          worker.onmessage = ({data}) => {
            if (data?.ready === true) {
              clearTimeout(startupTimer);
              rejectStartup = null;
              ready();
              return;
            }
            const job = pending.get(data.id);
            if (!job) return;
            pending.delete(data.id);
            if (data.error) job.reject(new Error(data.error));
            else job.resolve(data.mesh);
          };
          worker.onerror = () => stop(new PreviewWorkerUnavailable("STL preview worker failed."));
          worker.onmessageerror = () => stop(new PreviewWorkerUnavailable("STL preview worker result could not be read."));
        } catch {
          unavailable = true;
        }
      }
      try {
        // Browsers can accept new Worker() then fail to run the script.
        // Don't transfer away the only copy before it confirms startup.
        if (!unavailable) await startup;
        signal?.throwIfAborted();
        if (!unavailable) return await new Promise((resolve, reject) => {
          const id = ++nextId;
          pending.set(id, {resolve, reject});
          try { worker.postMessage({id, buffer}, [buffer]); }
          catch { stop(new PreviewWorkerUnavailable("STL preview worker could not receive geometry.")); }
        });
      } catch (error) {
        // A crash after transfer is retried from the original source by the
        // loader. A malformed mesh is not a transport failure or retried.
        if (!(error instanceof PreviewWorkerUnavailable) || !buffer.byteLength) throw error;
      }
      signal?.throwIfAborted();
      return decodePlateMesh(buffer);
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

export function platePreviewKey(assetId, url) {
  return url.startsWith("blob:") ? url : JSON.stringify([assetId, url]);
}

export async function readLocalPlateMesh(file, signal, decode) {
  // The file picker has already enforced the browser's size ceiling. Unlike
  // an HTTP response, a local File has a known length and needs no staging
  // chunks or second concatenation allocation.
  const buffer = await file.arrayBuffer();
  signal.throwIfAborted();
  return decode(buffer);
}

/** The active viewport owns a bounded queue and one in-flight load per source.
 *  Unrelated file list refreshes or new objects do not restart an active load. */
export function createPlatePreviewLoader({load = fetchPlateMesh, concurrency = 2, decoder = createDecoder()} = {}) {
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
        .then(async () => {
          const {signal} = entry.controller;
          const decode = buffer => decoder.decode(buffer, signal);
          const read = () => {
            signal.throwIfAborted();
            return entry.file ? readLocalPlateMesh(entry.file, signal, decode) : load(entry.url, signal, decode);
          };
          try { return await read(); }
          catch (error) {
            if (!(error instanceof PreviewWorkerUnavailable)) throw error;
            return read();
          }
        })
        .then(entry.resolve, entry.reject)
        .finally(() => { running--; pump(); });
    }
  }
  function release(entry) {
    entry.controller.abort();
    if (!entry.started) entry.reject(new DOMException("Model removed.", "AbortError"));
  }
  function queue(key, url, file = null) {
    const entry = {url, file, provisional: Boolean(file), controller: new AbortController(), started: false};
    entry.promise = new Promise((resolve, reject) => { entry.resolve = resolve; entry.reject = reject; });
    entries.set(key, entry);
    pump();
    return entry;
  }
  return {
    warmLocal(key, file) {
      if (closed || !decoder.canWarm() || entries.has(key)) return;
      const entry = queue(key, key, file);
      // The server can still reject the upload. The real viewport handles
      // decode errors only if/when the asset is actually attached to it.
      entry.promise.catch(() => {});
    },
    discardLocal(key) {
      const entry = entries.get(key);
      if (!entry?.provisional) return;
      entries.delete(key);
      release(entry);
    },
    load(key, url) {
      if (closed) return Promise.reject(new DOMException("Plate closed.", "AbortError"));
      const entry = entries.get(key) || queue(key, url);
      entry.provisional = false;
      return entry.promise;
    },
    retain(keys) {
      for (const [key, entry] of entries) {
        if (entry.provisional || keys.has(key)) continue;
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
