import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";

const localRequire = createRequire(import.meta.url);

// Vite's serve middleware can return a dependency WASM URL as raw
// application/wasm even when it was imported as ?url&inline, which isn't a
// JavaScript module. The production bundler already embeds it correctly.
// Make dev and the real browser tests use the same inline bytes.
const wasmImport = "manifold-3d/manifold.wasm?url&inline";
const inlineManifoldDuringServe = {
  name: "makervault-manifold-inline-dev",
  apply: "serve",
  enforce: "pre",
  resolveId(id) {
    if (id === wasmImport) return "\0makervault:manifold-inline-dev";
  },
  async load(id) {
    if (id !== "\0makervault:manifold-inline-dev") return;
    const bytes = await readFile(localRequire.resolve("manifold-3d/manifold.wasm"));
    return `export default ${JSON.stringify("data:application/wasm;base64," + bytes.toString("base64"))};`;
  },
};

export default defineConfig({
  plugins: [inlineManifoldDuringServe, react()],
  // Emscripten's WASM loader must resolve its own bundled asset rather than
  // being prebundled by Vite's dev dependency optimizer.
  optimizeDeps: { exclude: ["manifold-3d"] },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    cssCodeSplit: false,
    rollupOptions: {
      output: {
        entryFileNames: "assets/app.js",
        chunkFileNames: "assets/chunk-[name]-[hash].js",
        assetFileNames: (assetInfo) => assetInfo.name?.endsWith(".css") ? "assets/app.css" : "assets/[name][extname]"
      }
    }
  }
});
