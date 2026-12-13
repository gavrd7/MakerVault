// Loopback-only Workbench smoke: check the visible warning and controls;
// the engine, native profile and STL responses are test fixtures.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const { chromium } = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const root = fileURLToPath(new URL("../../", import.meta.url));
const stl = await readFile(new URL("../../../slicer_worker/fixtures/tetrahedron.stl", import.meta.url));
const server = await createServer({ root, configFile: false, server: { host: "127.0.0.1", port: 0 }, logLevel: "error" });
await server.listen();
const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
const browser = await chromium.launch({ headless: true, executablePath: process.env.MAKERVAULT_CHROMIUM,
  args: ["--no-sandbox", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"] });
const engine = "orcaslicer";
const engine_version = "2.5.3";
const profiles = ["printer", "filament", "process"].map(kind => ({ id: kind, name: kind + " fixture", kind, engine, engine_version }));
const job = {
  id: "draft", engine, engine_version, status: "draft", plate: "default", nozzle_mm: "0.4",
  input_asset: { id: "mesh", name: "fixture.stl", filename: "fixture.stl", url: "/fixture.stl" },
  printer: { id: "printer", name: "Workbench test printer" },
  printer_profile_id: "printer", printer_preset: "printer fixture",
  filament_profile_id: "filament", filament_preset: "filament fixture",
  process_profile_id: "process", process_preset: "process fixture",
  settings: { plate_objects: [{
    instance_id: "2b9f93a7-d1d7-44a2-a4c3-e6c442b5282f", asset_id: "mesh",
    x_mm: 0, y_mm: 0, rotation_deg: 0, scale_percent: 100, color: "#77aa99",
  }] },
};
try {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 850 }, hasTouch: width < 500 });
    let release;
    const waitForMetadata = new Promise(resolve => { release = resolve; });
    try {
      await page.route("**/*", async route => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        if (url.pathname === "/fixture.stl") return route.fulfill({ body: stl });
        if (url.pathname === "/api/printing/slicer/engines/") {
          return route.fulfill({ json: { deployment_enabled: true, worker_configured: true,
            engines: [{ key: engine, label: "OrcaSlicer", available: true, installed_version: engine_version }] } });
        }
        if (url.pathname === "/api/printing/slicer/jobs/") {
          assert.equal(route.request().method(), "GET");
          return route.fulfill({ json: { jobs: [job] } });
        }
        if (url.pathname === "/api/printing/slicer/profiles/") return route.fulfill({ json: { profiles } });
        if (url.pathname === "/api/printing/slicer/profiles/printer/plate/") {
          await waitForMetadata;
          return route.fulfill({ json: { plate: { status: "available", size_mm: [235, 235, 250],
            bed_types: { default: null, supported: ["high_temp", "textured_pei"] } } } });
        }
        if (url.pathname.startsWith("/api/")) return route.fulfill({ json: {} });
        return route.continue();
      });
      await page.goto(origin + "/tests/browser/cura-workbench.html", { waitUntil: "domcontentloaded" });
      const slice = page.getByRole("button", { name: "Slice", exact: true });
      await page.getByText(/Checking the printer profile for a default build plate/).first().waitFor();
      assert.equal(await slice.isDisabled(), true);
      release();

      await page.getByText(/No default build plate is declared/).first().waitFor();
      assert.equal(await slice.isDisabled(), true);
      assert.equal(await page.getByRole("button", { name: "Save draft", exact: true }).isEnabled(), true);

      await page.getByRole("button", { name: "Choose build plate", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: "Change slicing profiles" });
      await dialog.getByTitle("Smooth High Temp Plate", { exact: true }).click();
      await dialog.getByRole("button", { name: "Done", exact: true }).click();
      await page.waitForFunction(() => [...document.querySelectorAll("button")].some(
        button => button.textContent.trim() === "Slice" && !button.disabled));
      assert.equal(await page.getByText(/No default build plate is declared/).count(), 0);
      console.log(`${width}px: bed warning and slice gate clear after manual selection; draft saving unaffected`);
    } finally {
      release();
      await page.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
