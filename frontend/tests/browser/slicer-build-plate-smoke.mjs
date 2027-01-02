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
const patternOnly = process.env.MAKERVAULT_PATTERN_ONLY === "1";
const topSliceOnly = process.env.MAKERVAULT_TOP_SLICE_ONLY === "1";
const failedCleanupOnly = process.env.MAKERVAULT_FAILED_CLEANUP_ONLY === "1";
const blockPreviewWorker = process.env.MAKERVAULT_BLOCK_PREVIEW_WORKER === "1";
const browser = await chromium.launch({ headless: true, executablePath: process.env.MAKERVAULT_CHROMIUM,
  args: ["--no-sandbox", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"] });
const engine = "orcaslicer";
const engine_version = "2.5.3";
const otherEngine = "crealityprint";
const otherVersion = "7.3.1";
const profiles = ["printer", "filament", "process"].map(kind => ({ id: kind, name: kind + " fixture", kind, engine, engine_version }));
const patternFields = {
  top_surface_pattern: "Top surface pattern",
  bottom_surface_pattern: "Bottom surface pattern",
  sparse_infill_pattern: "Sparse infill pattern",
  internal_solid_infill_pattern: "Internal solid infill pattern",
};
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
  for (const width of (topSliceOnly || failedCleanupOnly) ? [1440, 390, 320] : [1440, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 850 }, hasTouch: width < 500 });
    let release;
    const waitForMetadata = new Promise(resolve => { release = resolve; });
    let releaseUpload;
    let blockedWorkers = 0;
    let sliceRequests = 0;
    let cleanupRequests = 0;
    let oldHistoryResponse = null;
    let history = failedCleanupOnly ? [
      {...job, id:"shown-failed", status:"failed", input_asset:{...job.input_asset,name:"failed-visible.stl"}},
      job,
      {...job, id:"kept-completed", status:"completed"},
      {...job, id:"kept-stale", status:"stale", input_asset:{...job.input_asset,name:"stale-history.stl"}},
      {...job, id:"removed-history", status:"stale", removed_gcode_history:true},
      ...Array.from({length:96}, (_, i) => ({...job, id:"older-draft-"+i})),
      {...job, id:"hidden-failed", status:"failed"},
      {...job, id:"hidden-removed-history", status:"stale", removed_gcode_history:true},
    ] : [job];
    const waitForApproval = new Promise(resolve => { releaseUpload = resolve; });
    try {
      await page.addInitScript(() => {
        // This test exercises controls and data, not rasterisation. Keep
        // software-WebGL buffers small on headless CI runners.
        document.addEventListener("DOMContentLoaded", () => {
          const style = document.createElement("style");
          style.textContent = ".slicerPlateCanvas { width: 160px !important; height: 160px !important; min-height: 0 !important; }";
          document.head.append(style);
        }, {once: true});
        window.deviceMeshDecodes = 0;
        const post = Worker.prototype.postMessage;
        Worker.prototype.postMessage = function (message, ...args) {
          if (message?.buffer instanceof ArrayBuffer) window.deviceMeshDecodes++;
          return post.call(this, message, ...args);
        };
      });
      await page.route("**/*", async route => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        if (blockPreviewWorker && /\/slicerPlateMesh\.worker[^/]*\.js$/.test(url.pathname)) {
          blockedWorkers++;
          return route.abort();
        }
        if (url.pathname === "/fixture.stl") return route.fulfill({ body: stl });
        if (url.pathname === "/api/printing/slicer/engines/") {
          return route.fulfill({ json: { deployment_enabled: true, worker_configured: true,
            engines: [{ key: engine, label: "OrcaSlicer", available: true, installed_version: engine_version },
              { key: otherEngine, label: "Creality Print", available: true, installed_version: otherVersion }] } });
        }
        if (url.pathname === "/api/printing/slicer/jobs/") {
          if (topSliceOnly && route.request().method() === "POST") {
            sliceRequests++;
            return route.fulfill({ status: 201, json: {job:{...job,id:"new-slice"}} });
          }
          assert.equal(route.request().method(), "GET");
          const listed = oldHistoryResponse || history;
          oldHistoryResponse = null;
          return route.fulfill({ json: { jobs: listed.slice(0,100), can_delete:failedCleanupOnly } });
        }
        if (failedCleanupOnly && url.pathname === "/api/printing/slicer/jobs/bulk-delete/") {
          assert.equal(route.request().method(), "POST");
          const mode = cleanupRequests < 2 ? "failed" : "removed_gcode_history";
          assert.deepEqual(route.request().postDataJSON(), {mode,ids:null});
          cleanupRequests++;
          if (cleanupRequests === 1) oldHistoryResponse = history;
          const matching = row => mode === "failed" ? row.status === "failed" : row.removed_gcode_history === true;
          const deleted_ids = history.filter(matching).map(row => row.id);
          history = history.filter(row => !matching(row));
          return route.fulfill({json:{deleted:deleted_ids.length,deleted_ids,files_preserved:true}});
        }
        if (topSliceOnly && url.pathname === "/api/printing/slicer/jobs/new-slice/start/") {
          assert.equal(route.request().method(), "POST");
          sliceRequests++;
          return route.fulfill({ json: {job:{...job,id:"new-slice",status:"queued"}} });
        }
        if (url.pathname === "/api/printing/slicer/profiles/process/settings/") {
          return route.fulfill({json:{fields:Object.fromEntries(Object.entries(patternFields)
            .map(([key,label]) => [key,{label,category:"Strength",section:"Pattern",current:"rectilinear",options:[
              {value:"rectilinear",label:"Rectilinear"}, {value:"concentric",label:"Concentric"}]}]))}});
        }
        if (url.pathname === "/api/printing/slicer/profiles/") return route.fulfill({ json: { profiles } });
        if (url.pathname === "/api/printing/slicer/meshes/temporary/") {
          assert.equal(route.request().method(), "POST");
          const body = route.request().postDataBuffer();
          if (body.includes(Buffer.from("rejected.stl")))
            return route.fulfill({ status: 400, json: { error: "Test server rejected that model." } });
          await waitForApproval;
          return route.fulfill({ status: 201, json: { asset_id: "device-upload", temporary: true } });
        }
        if (url.pathname === "/api/printing/slicer/profiles/printer/plate/") {
          await waitForMetadata;
          return route.fulfill({ json: { plate: { status: "available", size_mm: [235, 235, 250],
            bed_types: { default: null, supported: ["high_temp", "textured_pei"] } } } });
        }
        if (url.pathname.startsWith("/api/")) return route.fulfill({ json: {} });
        return route.continue();
      });
      await page.goto(origin + "/tests/browser/cura-workbench.html", { waitUntil: "domcontentloaded" });
      if (failedCleanupOnly) {
        release();
        await page.getByRole("button",{name:"Saved drafts (100)",exact:true}).click();
        const saved = page.getByRole("dialog",{name:"Saved slicing drafts",exact:true});
        const toolbar = saved.locator(".slicerSavedJobToolbar");
        const controls = toolbar.getByRole("button");
        assert.equal(await controls.count(),7);
        const boxes = await controls.evaluateAll(nodes => nodes.map(node => {
          const {x,y,right,bottom} = node.getBoundingClientRect(); return {x,y,right,bottom};
        }));
        assert.ok(boxes.every(box => box.x >= 0 && box.right <= width && box.bottom > box.y),
          "all removal controls fit without horizontal overflow");
        assert.equal(new Set(boxes.map(box=>Math.round(box.y))).size,width>700?1:4);
        const failed = saved.getByRole("button",{name:"Remove failed slices",exact:true});
        const cancel = page.waitForEvent("dialog").then(async dlg => {
          assert.match(dlg.message(), /ALL failed slicing entries \(including older entries\)/);
          await dlg.dismiss();
        });
        await failed.click();
        await cancel;
        assert.equal(cleanupRequests,0,"declining confirmation preserves all rows");
        const confirm = page.waitForEvent("dialog").then(dlg => dlg.accept());
        await failed.click();
        await confirm;
        await saved.getByText(/2 slicing entries removed/).waitFor();
        assert.equal(cleanupRequests,1);
        assert.equal(history.some(row=>row.status==="failed"),false);
        assert.equal(history.some(row=>row.status==="completed"),true);
        assert.equal(history.length,101);
        await saved.getByText("stale-history.stl · Workbench test printer").waitFor();
        assert.equal(await saved.getByText("failed-visible.stl · Workbench test printer").count(),0,
          "a stale list response cannot restore a server-confirmed deleted job");
        const again = page.waitForEvent("dialog").then(dlg => dlg.accept());
        await failed.click();
        await again;
        await saved.getByText(/No failed entries matched in your full slicing history/).waitFor();
        assert.equal(cleanupRequests,2);
        const clearHistory = saved.getByRole("button",{name:"Clear removed G-code history",exact:true});
        const clear = page.waitForEvent("dialog").then(async dlg => {
          assert.match(dlg.message(), /history entries left by removing unsaved G-code/);
          await dlg.accept();
        });
        await clearHistory.click();
        await clear;
        await saved.getByText(/2 slicing entries removed/).waitFor();
        assert.equal(cleanupRequests,3);
        assert.equal(history.some(row=>row.removed_gcode_history),false);
        assert.equal(history.some(row=>row.id==="kept-stale"),true);
        console.log(`${width}px: failed-only bulk cleanup and compact toolbar passed`);
        continue;
      }
      const slice = page.getByRole("button", { name: "Slice", exact: true });
      const topSlice = page.getByRole("button", {name:"Slice from top",exact:true});
      await page.getByText(/Checking the printer profile for a default build plate/).first().waitFor();
      assert.equal(await slice.isDisabled(), true);
      assert.equal(await topSlice.isDisabled(), true);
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
      assert.equal(await topSlice.isEnabled(), true);
      const profileButton = page.getByRole("button", {name:"Change profiles",exact:true});
      const header = await topSlice.boundingBox();
      const profilesButton = await profileButton.boundingBox();
      assert.ok(Math.abs(header.y - profilesButton.y) < 3, "header actions share a row");
      assert.ok(header.x >= 0 && header.x + header.width <= width, "top Slice remains inside the viewport");
      const topOptions = page.getByRole("button", {name:"Top slice options",exact:true});
      await topOptions.click();
      const menu = page.getByRole("menu").filter({has:page.getByRole("menuitem",{name:"Slice active plate"})});
      await menu.waitFor();
      const menuBounds = await menu.boundingBox();
      assert.ok(menuBounds.y > header.y && menuBounds.x >= 0 && menuBounds.x + menuBounds.width <= width,
        "header options open downwards within the viewport");
      // A bounding box alone does not detect sticky pane tabs painting over
      // the menu. Playwright's trial clicks require the actual menu items to
      // receive pointer events without queuing a real slice.
      for (const label of ["Slice active plate", /Slice all plates/])
        await menu.getByRole("menuitem",{name:label}).click({trial:true,timeout:5000});
      await topOptions.press("Escape");
      assert.equal(await topOptions.getAttribute("aria-expanded"), "false");
      if (topSliceOnly) {
        await topSlice.click();
        await page.getByText(/Slicing queued\./i).first().waitFor();
        assert.equal(sliceRequests, 2, "top action saves the draft and queues exactly one job");
        console.log(`${width}px: top Slice layout, guards, menu and queue passed`);
        continue;
      }
      await profileButton.click();
      await dialog.getByLabel("Nozzle diameter (mm)").fill("0.6");
      await dialog.getByRole("button", { name: "Done", exact: true }).click();

      // The actual Workbench settings must expose selected thumbnails, a keyboard
      // selection path and a touch/pointer choice, at both responsive widths.
      if (width < 500) await page.getByRole("tab", {name:"Print Settings",exact:true}).tap();
      await page.getByRole("button", {name:"Strength",exact:true}).click();
      for (const label of Object.values(patternFields)) {
        const choice = page.getByRole("combobox", {name:label,exact:true});
        await choice.waitFor();
        assert.equal(await choice.locator("svg").count(), 1);
        await choice.click();
        const list = page.getByRole("listbox", {name:label,exact:true});
        await list.waitFor();
        assert.equal(await list.locator('[role="option"] svg').count(), 2);
        assert.equal(await list.getByRole("option", {name:"Rectilinear"}).getAttribute("aria-selected"), "true");
        if (width < 500) await list.getByRole("option", {name:"Concentric"}).tap();
        else {
          await choice.press("ArrowDown");
          await choice.press("Enter");
        }
        await page.waitForFunction(label => [...document.querySelectorAll('[role="combobox"]')]
          .some(node => node.getAttribute("aria-label") === label && node.textContent.includes("Concentric")), label);
        assert.equal(await choice.getAttribute("aria-expanded"), "false");
        await choice.click();
        await choice.press("Escape");
        assert.equal(await choice.getAttribute("aria-expanded"), "false");
      }

      if (patternOnly) {
        console.log(`${width}px: four illustrated pattern controls passed`);
        continue;
      }
      if (width < 500) await page.getByRole("tab", {name:"Build",exact:true}).tap();
      const reset = page.getByRole("button", { name: "New project / Reset slicer", exact: true });
      const deletePlate = async () => {
        const confirmation = page.waitForEvent("dialog").then(prompt => prompt.accept());
        await reset.click();
        await confirmation;
        await page.getByText(/Your engine, printer and profiles are unchanged/).first().waitFor();
      };
      await deletePlate();
      assert.equal(await slice.isDisabled(), true, "reset does not leave the old model on the plate");
      assert.equal(await page.getByRole("button", {name: "Save project (.3mf)", exact: true}).first().isDisabled(), true);
      await page.getByRole("button", { name: "Change profiles", exact: true }).click();
      for (const kind of ["printer", "filament", "process"]) {
        const count = `1 of 1 installed ${kind} profiles`;
        await dialog.getByText(count, { exact: true }).waitFor();
        assert.equal(await dialog.locator(".slicerChangeProfileChoice")
          .filter({hasText: count}).locator("select").inputValue(), kind);
      }
      assert.equal(await dialog.getByLabel("Nozzle diameter (mm)").inputValue(), "0.6");
      assert.equal(await dialog.getByRole("combobox", { name: "Printer", exact: true }).inputValue(), "printer");
      assert.equal(await dialog.getByTitle("Smooth High Temp Plate", { exact: true }).getAttribute("aria-pressed"), "true");
      await dialog.getByRole("button", { name: "Done", exact: true }).click();
      await page.getByRole("button", { name: "← Slicer setup", exact: true }).click();

      const setup = page.getByRole("region", { name: "Slicer setup", exact: true });
      const version = setup.getByLabel("Engine version");
      const setupPrinter = setup.locator("select").filter({
        has: page.getByRole("option", {name: "Choose an owned printer", exact: true}),
      });
      await version.waitFor();
      assert.equal(await version.inputValue(), engine_version);
      await page.getByLabel("Existing STL from Files").selectOption("mesh");
      await page.getByRole("button", { name: "Add STL to plate" }).click();
      await page.getByText(/1 model on the plate/).waitFor();
      await deletePlate();
      assert.equal(await page.getByText(/1 model on the plate/).count(), 0);
      assert.equal(await version.inputValue(), engine_version);
      assert.equal(await setupPrinter.inputValue(), "printer");
      assert.equal(await page.locator(".slicerSelectedProfiles select")
        .filter({has: page.locator('option[value="process"]')}).inputValue(), "process");
      const nextEngine = page.locator(`input[name="slicer-engine"][value="${otherEngine}"]`);
      await nextEngine.locator("..").click();
      assert.equal(await nextEngine.isChecked(), true);
      assert.equal(await version.inputValue(), otherVersion);
      assert.equal(await setupPrinter.inputValue(), "printer");
      const picker = page.locator('input[data-slicer-action="upload-models"]');
      await picker.setInputFiles({name: "rejected.stl", mimeType: "model/stl", buffer: stl});
      await page.getByText("Test server rejected that model.", {exact: true}).waitFor();
      assert.equal(await page.getByText(/1 model on the plate/).count(), 0);
      await page.evaluate(() => { window.deviceMeshDecodes = 0; });
      await picker.setInputFiles({name: "device.stl", mimeType: "model/stl", buffer: stl});
      await page.getByText(/Uploading and checking device\.stl/).waitFor();
      if (!blockPreviewWorker) await page.waitForFunction(() => window.deviceMeshDecodes >= 1);
      assert.equal(await page.getByText(/1 model on the plate/).count(), 0, "no object before server acknowledgement");
      releaseUpload();
      await page.getByText(/1 model on the plate.*Plate ready/).waitFor();
      assert.equal(await page.evaluate(() => window.deviceMeshDecodes), blockPreviewWorker ? 0 : 1,
        "avoid transfer to a broken worker; reuse one worker decode when available");
      if (blockPreviewWorker) assert.ok(blockedWorkers > 0, "simulate a worker URL that fails after construction");
      console.log(`${width}px: reset keeps setup; saved and uploaded models appear with ${blockPreviewWorker ? "worker blocked" : "worker active"}`);
    } finally {
      release();
      releaseUpload();
      await page.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
