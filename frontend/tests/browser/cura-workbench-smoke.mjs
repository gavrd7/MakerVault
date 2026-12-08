/**
 * Loopback-only browser contract smoke. The real React Workbench and Library
 * run in Chromium, while a strict fixture supplies API replies. No printer,
 * deployed website, installer or native executable is accessed.
 */
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {fileURLToPath} from "node:url";
import {createServer} from "vite";

const {chromium} = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const root = fileURLToPath(new URL("../../", import.meta.url));
const stl = await readFile(new URL("../../../slicer_worker/fixtures/tetrahedron.stl", import.meta.url));
const version = "5.14.0";
const machine = "creality_ender3";
const quality = "quality/creality/base/base_global_super.inst.cfg";
const material = "materials/eryone_pla.xml.fdm_material";
const receipt = "a".repeat(64);
const selection = {version, machine, quality, material};
const output = {id: "gcode", name: "fixture.gcode", filename: "fixture.gcode", printer_submission_verified: false};
const model = {
  instance_id: "2b9f93a7-d1d7-44a2-a4c3-e6c442b5282f", asset_id: "mesh",
  x_mm: 5, y_mm: -12, rotation_deg: 17, scale_percent: 100, color: "#77aa99",
};
const cutter = {
  id: "50f45313-9e35-49de-801b-af510fdc6ddc", kind: "negative", shape: "box",
  coordinate_space: "world", width_mm: 4, depth_mm: 3, height_mm: 4,
  x_mm: 5, y_mm: -12, z_mm: 2, rotation_xyz_deg: [0, 0, 0],
  scale_xyz_percent: [100, 100, 100], settings: {},
};
const job = {
  id: "draft", engine: "cura", engine_version: version, status: "draft",
  input_asset: {id: "mesh", name: "fixture.stl", filename: "fixture.stl", url: "/fixture.stl"},
  printer: {id: "printer", name: "Workbench test printer"},
  printer_preset: machine, process_preset: quality, filament_preset: material, nozzle_mm: "0.40",
  settings: {workflow: "interactive", plate_objects: [model], plate_volumes: [cutter],
    save_gcode_to_library: true, cura_offline: {selection, receipt}},
};
const sample = ";FLAVOR:Marlin\n;LAYER:0\nG0 X10 Y10 Z0.2\nG1 X14 Y10 E1\n";
const gcodeReport = {cura_offline: true, preview: sample, analysis: {slicer_preview: {
  complete: true, sampled: false, segments: [[10, 10, 14, 10, 0.2, "WALL-OUTER", 1, 0]],
  signed_bed_size_mm: [235, 235], segment_count: 1, layers: [0.2], feature_counts: {"WALL-OUTER": 1},
}}};
const engine = {key: "cura", label: "UltiMaker Cura", available: false};
const approved = {version, status: "baseline_qualified", candidate_only: true, source_receipt_sha256: receipt};

async function exercise(browser, origin, viewport, mobile) {
  const context = await browser.newContext({viewport, isMobile: mobile, hasTouch: mobile});
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(18_000);
    const posts = [];
    const seen = new Set();
    const errors = [];
    const surprises = [];
    let queued = false;
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/*", async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== origin) return route.abort();
      const p = url.pathname;
      const json = body => route.fulfill({json: body});
      if (p === "/fixture.stl") return route.fulfill({body: stl, contentType: "model/stl"});
      if (!p.startsWith("/api/")) return route.continue();
      const method = request.method();
      seen.add(p);

      if (p === "/api/printing/" && method === "GET") return json({printers: [{id: "printer", slots: []}]});
      if (p === "/api/printing/slicer/engines/") return json({engines: [engine], worker_configured: true});
      if (p === "/api/printing/slicer/profiles/") return json({profiles: []});
      if (p === "/api/printing/slicer/engines/operations/") return json({
        cura_preview_selected_version: version, cura_preview_slice_allowed: true,
        cura_preview_versions: [approved], host_updater_connected: true,
      });
      if (p === "/api/printing/slicer/official-cura-profiles/") {
        if (url.searchParams.has("action")) return json({versions: [approved]});
        const kind = url.searchParams.get("kind");
        const items = {
          printers: [{name: "Ender-3", manufacturer: "Creality", definition_id: machine, version, native_extruder_trains: 1}],
          instances: [{name: "Super quality", resource_path: quality, version}],
          materials: [{name: "PLA", resource_path: material, version}],
        }[kind];
        return json({engine: "cura", engine_version: version, kind, status: "preview_only", execution_available: false,
          items, total: 1, next_page: null});
      }
      if (p === "/api/printing/slicer/official-cura-artwork/") return route.fulfill({status: 404, json: {}});
      if (p === "/api/printing/slicer/cura-preview/placement/" && method === "POST") {
        posts.push([p, request.postDataJSON()]);
        return json({engine: "cura", machine, version, preview_only: true,
          bed: {size_mm: [235, 235], height_mm: 250, center_origin: false, offline_queue_available: true,
            negative_cutter_limit: 2, infill_modifier: true, brush_modes: ["seam", "support"]}});
      }
      if (p === "/api/printing/slicer/jobs/" && method === "POST") {
        posts.push([p, request.postDataJSON()]);
        return route.fulfill({status: 201, json: {job: {...job, id: "slice"}}});
      }
      if (p === "/api/printing/slicer/jobs/slice/start/" && method === "POST") {
        posts.push([p, request.postDataJSON()]);
        queued = true;
        return route.fulfill({status: 202, json: {job: {...job, id: "slice", status: "queued"}, queued: true}});
      }
      if (p === "/api/printing/slicer/jobs/" && method === "GET") return json({jobs: queued
        ? [{...job, id: "slice", status: "completed", output_asset: output, output_asset_id: output.id, gcode_in_library: true}, job]
        : [job]});
      if (p === "/api/files/gcode/gcode/inspect/") return json(gcodeReport);
      if (p === "/api/files/gcode/gcode/layers/") return json({layers: []});
      if (p === "/api/files/gcode/gcode/layer/") return json({segments: gcodeReport.analysis.slicer_preview.segments});
      if (p === "/api/printing/slicer/jobs/slice/thumbnail/") return route.fulfill({status: 404, json: {}});
      surprises.push(`${method} ${p}`);
      return route.fulfill({status: 404, json: {error: "Unexpected smoke request"}});
    });

    await page.goto(origin + "/tests/browser/cura-workbench.html");
    await page.getByText(/Cura plate loaded/).waitFor();
    assert.equal(await page.getByRole("button", {name: "Slice", exact: true}).isDisabled(), true);
    await page.getByRole("button", {name: "Change profiles", exact: true}).click();
    await page.getByRole("button", {name: "Browse official Cura candidate profiles"}).click();
    await page.getByLabel("Qualified candidate version").getByRole("option", {name: version}).waitFor({state: "attached"});
    const search = () => page.getByRole("button", {name: "Search candidates"}).click();
    await search();
    await page.getByRole("button", {name: "Ender-3 · Creality"}).click();
    await page.getByLabel("Profile category").selectOption("instances");
    await search();
    await page.getByRole("button", {name: "Use as preview quality"}).click();
    await page.getByLabel("Profile category").selectOption("materials");
    await search();
    await page.getByRole("button", {name: "Use as preview material"}).click();
    await page.getByRole("button", {name: "Use Cura for prepared plate"}).click();
    await page.getByRole("button", {name: "Slice", exact: true}).click();
    await page.getByRole("heading", {name: "Sliced G-code preview"}).waitFor();
    await page.getByText(/Saved Cura slice for inspection/).waitFor();
    const fileActions = page.getByRole("button", {name: /^File actions/});
    await fileActions.click();
    assert.equal(await page.getByRole("button", {name: /Upload to printer|Upload and start print/}).count(), 0);
    await page.getByRole("link", {name: "Download G-code"}).waitFor();
    await page.getByRole("button", {name: "← Back to slicing jobs"}).click();
    await page.getByRole("heading", {name: "Saved slicing drafts", exact: true}).waitFor();
    assert.equal(await page.getByRole("button", {name: "Print from slicer", exact: true}).count(), 0);
    await page.getByRole("button", {name: "Open G-code library"}).click();
    await page.getByRole("heading", {name: "G-code library"}).waitFor();
    await page.getByRole("button", {name: "Inspect", exact: true}).click();
    await page.getByText(/Saved Cura slice for inspection/).waitFor();
    assert.equal(await page.getByText("Send to printer", {exact: true}).count(), 0);
    assert.equal(seen.has("/api/files/gcode/gcode/inspect/"), true);
    assert.deepEqual(posts.map(([path]) => path), [
      "/api/printing/slicer/cura-preview/placement/", "/api/printing/slicer/jobs/", "/api/printing/slicer/jobs/slice/start/",
    ]);
    assert.deepEqual(posts[1][1].cura_selection, selection);
    assert.equal(posts[1][1].plate_objects[0].rotation_deg, model.rotation_deg);
    assert.deepEqual(posts[1][1].plate_volumes.map(x => x.id), [cutter.id]);
    assert.deepEqual(surprises, []);
    assert.deepEqual(errors, []);
    console.log(`Passed ${mobile ? "mobile" : "desktop"} Cura draft → Slice → private Library`);
  } finally {
    await context.close();
  }
}

const server = await createServer({root, server: {host: "127.0.0.1", port: 0}});
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({
    executablePath: process.env.MAKERVAULT_CHROMIUM,
    args: ["--no-sandbox", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
  });
  await exercise(browser, origin, {width: 1440, height: 900}, false);
  await exercise(browser, origin, {width: 390, height: 844}, true);
} finally {
  await browser?.close();
  await server.close();
}
