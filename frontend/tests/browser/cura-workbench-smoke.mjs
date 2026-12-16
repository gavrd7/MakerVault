/**
 * Loopback-only Workbench and G-code Library smoke in Chromium. Standalone
 * mode uses strict fixtures; --live proxies to the isolated Django test server.
 * Neither mode accesses a deployment or a printer.
 */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {mkdtemp, readFile, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {createServer} from "vite";

const CURA_PLATE_INPUTS = [
  ["sparse_infill_density", "Plate sparse infill (%)"],
  ["sparse_infill_width_percent", "Sparse infill line width (% of nozzle)"], ["wall_loops", "Plate wall loops"],
  ["outer_wall_width_percent", "Outer wall line width (% of nozzle)"],
  ["inner_wall_width_percent", "Inner wall line width (% of nozzle)"],
  ["skin_width_percent", "Solid skin line width (% of nozzle)"],
  ["top_shell_layers", "Top shell layers"], ["bottom_shell_layers", "Bottom shell layers"],
  ["layer_height", "Layer height (mm)"], ["initial_layer_print_height", "First layer height (mm)"],
  ["outer_wall_speed", "Outer wall speed (mm/s)"], ["inner_wall_speed", "Inner wall speed (mm/s)"],
  ["sparse_infill_speed", "Sparse infill speed (mm/s)"], ["travel_speed", "Travel speed (mm/s)"],
  ["initial_layer_speed", "First layer print speed (mm/s)"], ["initial_layer_travel_speed", "First layer travel speed (mm/s)"],
  ["initial_layer_width_percent", "First layer line width (%)"], ["support_interface_bottom_layers", "Bottom support interface layers"],
  ["support_threshold_angle", "Support overhang angle (°)"], ["support_top_z_distance", "Top support gap (mm)"],
  ["support_interface_top_density", "Top support interface density (%)"],
  ["support_interface_bottom_density", "Bottom support interface density (%)"],
  ["support_bottom_z_distance", "Bottom support gap (mm)"], ["support_interface_top_layers", "Top support interface layers"],
  ["skirt_loops", "Skirt loops"], ["skirt_distance", "Skirt distance (mm)"], ["brim_width", "Brim width (mm)"],
];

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
  settings: {workflow: "interactive", plate_label: "Workbench plate", plate_objects: [model], plate_volumes: [cutter],
    save_gcode_to_library: true, cura_offline: {selection, receipt}},
};
const sample = ";FLAVOR:Marlin\n;LAYER:0\nG0 X10 Y10 Z0.2\nG1 X14 Y10 E1\n";
const gcodeReport = {cura_offline: true, preview: sample, analysis: {slicer_preview: {
  complete: true, sampled: false, segments: [[10, 10, 14, 10, 0.2, "WALL-OUTER", 1, 0]],
  signed_bed_size_mm: [235, 235], segment_count: 1, layers: [0.2], feature_counts: {"WALL-OUTER": 1},
}}};
const engine = {key: "cura", label: "UltiMaker Cura", available: false,
  cura_installed_versions: [version], cura_selected_version: version};
const approved = {version, status: "baseline_qualified", candidate_only: true, source_receipt_sha256: receipt};

async function selectCuraSettingsGroup(page, name) {
  await page.getByRole("navigation", {name: "Process settings groups"})
    .getByRole("button", {name, exact: true}).click();
  await page.getByRole("region", {name: name + " native process controls"}).waitFor();
}

function curaInputGroup(key) {
  if (["wall_loops", "sparse_infill_density", "top_shell_layers", "bottom_shell_layers"].includes(key)) return "Strength";
  if (key.startsWith("support_")) return "Supports";
  if (key.startsWith("skirt_") || key.startsWith("brim_")) return "Others";
  if (key.endsWith("_speed")) return "Speed";
  return "Quality";
}

async function editSolidPlate(page) {
  const tools = page.getByRole("toolbar", {name: "Model editing tools"});
  const selectModel = (index, pattern) => page.getByRole("button", {name: new RegExp(`^${index}\\. .* ${pattern}`)});
  await page.getByRole("button", {name: /^1\. editing-block/}).click();
  await tools.getByRole("button", {name: "Drill", exact: true}).click();
  const drill = page.getByRole("dialog", {name: "drill model geometry"});
  await drill.getByLabel("Hole radius (mm)").fill("4.5");
  await drill.getByLabel("Centre X (mm)").fill("5");
  await drill.getByLabel("Centre Y (mm)").fill("2");
  await drill.getByRole("button", {name: "Apply mesh edit"}).click();
  await drill.waitFor({state: "hidden"});
  await tools.getByRole("button", {name: "Cut", exact: true}).click();
  const cut = page.getByRole("dialog", {name: "cut model geometry"});
  await cut.getByLabel("Cut plane axis").selectOption("x");
  await cut.getByLabel("Cut plane position (mm)").fill("-4");
  await cut.getByLabel("Keep pieces").selectOption("both");
  await cut.getByRole("button", {name: "Apply mesh edit"}).click();
  await cut.waitFor({state: "hidden"});
  for (const [index, x, y, rotation, scale] of [[1, -45, -20, 0, 90], [2, 50, 20, 37, 120]]) {
    await selectModel(index, `cut-${index}`).click();
    await page.getByLabel("X position (mm)", {exact: true}).fill(String(x));
    await page.getByLabel("Y position (mm)", {exact: true}).fill(String(y));
    await page.getByLabel("Rotation around Z (degrees)", {exact: true}).fill(String(rotation));
    await page.getByLabel("Uniform scale (%)", {exact: true}).fill(String(scale));
  }
}

async function workbenchFlow(page, origin, live = false, batch = false, archive = false, selectedNozzle = null, recipe = selection, plateControls = null, printerLabel = null, objectWalls = null, objectInfill = null, objectSupport = null, objectFuzzy = null, objectShells = null, solidEdits = false) {
  await page.goto(origin + "/tests/browser/cura-workbench.html");
  await page.getByText(/Cura plate loaded/).waitFor();
  assert.equal(await page.getByRole("button", {name: "Slice", exact: true}).isDisabled(), true);
  const configure = async () => {
    const openChange = async () => {
      const change = page.getByRole("dialog", {name: "Change slicing profiles"});
      if (!await change.isVisible()) await page.getByRole("button", {name: "Change profiles", exact: true}).first().click();
      return change;
    };
    const paths = {printer: "definitions/" + recipe.machine + ".def.json", process: recipe.quality, filament: recipe.material};
    const search = async (kind, path = paths[kind]) => {
      const change = await openChange();
      await change.getByRole("button", {name: "Search official " + kind + " profiles"}).click();
      const dialog = page.getByRole("dialog", {name: "Search official profiles"});
      await dialog.getByRole("heading", {name: "Search official slicer profiles"}).waitFor();
      assert.equal(await dialog.getByLabel("Profile type").inputValue(), kind);
      if (kind !== "filament") {
        await dialog.getByLabel("Manufacturer / upstream catalogue").selectOption("all");
        await dialog.getByLabel("Manual printer/model search (optional)").fill(path);
      } else await dialog.getByLabel("Search official presets (optional)").fill(path);
      await dialog.getByRole("button", {name: "Search official profiles", exact: true}).click();
      const row = dialog.locator(".slicerOfficialProfileRow").filter({hasText:path});
      await row.getByRole("button", {name:"Import profile", exact:true}).click();
      await dialog.getByRole("status").filter({hasText:/ imported as a /}).first().waitFor();
      await dialog.getByRole("button", {name:"← Back to selected profiles"}).click();
    };
    await search("printer");
    await search("process");
    if (printerLabel === "Artillery Sidewinder X1 · Artillery") {
      await search("filament", "materials/generic_petg_175.xml.fdm_material");
      const change = await openChange();
      const option = change.getByRole("option", {name:"0.3 mm (catalogue only)", exact:true});
      await option.waitFor({state:"attached"});
      assert.equal(await option.isDisabled(), true);
    }
    await search("filament");
    const change = await openChange();
    if (selectedNozzle !== null) {
      await change.getByLabel("Nozzle diameter (mm)").selectOption({label:`${selectedNozzle} mm`});
    }
    if (selectedNozzle === null && !live) {
      await change.getByText("No alternate nozzle sizes match the selected Cura printer, filament and process.", {exact:false}).waitFor();
    }
    await change.getByRole("button", {name:"Done", exact:true}).click();
    await change.waitFor({state:"hidden"});
  };
  await configure();
  await page.getByRole("button", {name: "Change profiles", exact: true}).first().waitFor();
  assert.equal(await page.getByRole("button", {name: "Change Cura profiles", exact: true}).count(), 0);
  if (!live) {
    const tab = page.getByRole("tab", {name:"Printer & Filament"});
    if (await tab.isVisible()) await tab.click();
    const card = page.getByRole("region", {name:"Selected printer configuration"});
    await card.getByRole("img", {name:"Creality Ender-3", exact:true}).waitFor();
    assert.equal(await card.getByRole("img", {name:"Creality K1", exact:true}).count(), 0);
    if (await tab.isVisible()) await page.getByRole("tab", {name:"Build", exact:true}).click();
  }
  if (solidEdits) await editSolidPlate(page);
  if (selectedNozzle !== null) await page.getByText(new RegExp(`signed ${selectedNozzle} mm nozzle`)).waitFor();
  if (objectWalls !== null) {
    const settings = page.getByRole("tab", {name: "Print Settings", exact: true});
    if (await settings.isVisible()) await settings.click();
    await page.getByRole("group", {name: "Setting scope"}).getByRole("button", {name: "Object", exact: true}).click();
    await selectCuraSettingsGroup(page, "Strength");
    const count = page.getByRole("combobox", {name: /^Wall loops ·/}).last();
    await count.selectOption(String(objectWalls));
    for (const [key, label] of [["top_shell_layers", /^Top shell layers ·/], ["bottom_shell_layers", /^Bottom shell layers ·/]]) {
      if (objectShells?.[key] != null) await page.getByRole("combobox", {name: label}).last().selectOption(String(objectShells[key]));
    }
    if (objectInfill !== null) {
      const density = page.getByRole("spinbutton", {name: /^Sparse infill % ·/}).last();
      await density.fill(String(objectInfill));
      await density.blur();
    }
    if (objectSupport !== null) {
      await selectCuraSettingsGroup(page, "Supports");
      await page.getByRole("combobox", {name: /^Automatic supports ·/}).last().selectOption(objectSupport);
    }
    if (objectFuzzy !== null) {
      await selectCuraSettingsGroup(page, "Others");
      await page.getByRole("combobox", {name: /^Fuzzy skin ·/}).last().selectOption(objectFuzzy);
    }
    const build = page.getByRole("tab", {name: "Build", exact: true});
    if (await build.isVisible()) await build.click();
  }
  if (plateControls) {
    const settings = page.getByRole("tab", {name: "Print Settings", exact: true});
    if (await settings.isVisible()) await settings.click();
    await page.getByRole("group", {name: "Setting scope"}).getByRole("button", {name: "Global", exact: true}).click();
    if ("adaptive_layers" in plateControls) {
      await selectCuraSettingsGroup(page, "Quality");
      await page.getByLabel("Automatic adaptive layers").setChecked(plateControls.adaptive_layers);
    }
    if ("support_structure" in plateControls) {
      await selectCuraSettingsGroup(page, "Supports");
      await page.getByLabel("Support structure").selectOption(plateControls.support_structure);
    }
    for (const [key, name] of [["top_surface_pattern", "Top surface pattern"], ["bottom_surface_pattern", "Bottom surface pattern"]]) {
      if (key in plateControls) {
        await selectCuraSettingsGroup(page, "Quality");
        const selector = page.getByRole("combobox", {name, exact: true});
        await selector.click();
        const list = page.getByRole("listbox", {name, exact: true});
        if (key === "bottom_surface_pattern") assert.equal(await list.locator('[data-pattern-value="monotonic_lines"]').count(), 0);
        await list.locator('[data-pattern-value="' + plateControls[key] + '"]').click();
        assert.equal(await selector.locator("svg").count(), 1);
      }
    }
    if ("sparse_infill_pattern" in plateControls) {
      await selectCuraSettingsGroup(page, "Strength");
      await page.getByRole("combobox", {name: "Sparse infill pattern", exact: true}).click();
      await page.getByRole("listbox", {name: "Sparse infill pattern", exact: true})
        .locator('[data-pattern-value="' + plateControls.sparse_infill_pattern + '"]').click();
    }
    if ("seam_position" in plateControls) {
      await selectCuraSettingsGroup(page, "Quality");
      const seam = page.getByRole("combobox", {name: "Seam position", exact: true});
      assert.equal(await seam.locator('option[value="aligned"]').isDisabled(), true);
      await seam.selectOption(plateControls.seam_position);
    }
    if ("ironing_type" in plateControls) {
      await selectCuraSettingsGroup(page, "Quality");
      const selector = page.getByRole("combobox", {name: "Ironing type"});
      assert.equal(await selector.locator('option[value="solid"]').isDisabled(), true);
      await selector.selectOption(plateControls.ironing_type);
    }
    if ("support_placement" in plateControls) {
      await selectCuraSettingsGroup(page, "Supports");
      await page.getByLabel("Support placement").selectOption(plateControls.support_placement);
    }
    await selectCuraSettingsGroup(page, "Supports");
    await page.getByLabel("Model adhesion").selectOption("skirt");
    if ("auto_supports" in plateControls) await page.getByLabel("Generate automatic supports").uncheck();
    await page.getByLabel("Model adhesion").selectOption(plateControls.adhesion);
    for (const [key, name] of CURA_PLATE_INPUTS) {
      if (key in plateControls) {
        await selectCuraSettingsGroup(page, curaInputGroup(key));
        const input = page.getByRole("spinbutton", {name, exact: true});
        await input.fill(String(plateControls[key]));
        await input.blur();
      }
    }
    if ("auto_supports" in plateControls) {
      await selectCuraSettingsGroup(page, "Supports");
      await page.getByLabel("Generate automatic supports").setChecked(plateControls.auto_supports);
    }
    const build = page.getByRole("tab", {name: "Build", exact: true});
    if (await build.isVisible()) await build.click();
  }
  if (batch) {
    const project = page.getByRole("group", {name: "Project build plates"});
    await project.getByRole("button", {name: "Add build plate"}).click();
    await project.getByRole("button", {name: /^Workbench plate/}).click();
    await page.getByRole("button", {name: /^2\. tetrahedron/}).click();
    await page.getByLabel(/Move 1 selected to plate/).selectOption({label: "Plate 2"});
    await page.getByRole("button", {name: "Move models", exact: true}).click();
    const dialog = page.getByRole("dialog", {name: "Saved slicing drafts"});
    if (archive) {
      const original = page.getByRole("button", {name: "Saved drafts (1)", exact: true});
      await page.getByRole("button", {name: "Save project (.3mf)", exact: true}).click();
      const save = page.getByRole("dialog", {name: "Save project (.3mf)"});
      await save.getByLabel("Project name").fill("Signed Cura two plates");
      const download = page.waitForEvent("download");
      await save.getByRole("button", {name: "Save project", exact: true}).click();
      const file = await download;
      assert.equal(file.suggestedFilename(), "Signed Cura two plates.3mf");
      await page.getByText(/Downloaded Signed Cura two plates.3mf with all Cura plates/).waitFor();
      await original.waitFor();
      page.once("dialog", prompt => prompt.accept());
      await page.getByLabel("Choose MakerVault project 3MF").setInputFiles({
        name: file.suggestedFilename(), mimeType: "model/3mf", buffer: await readFile(await file.path()),
      });
      await page.getByText(/Cura project opened with 2 plates/).waitFor();
      await original.waitFor();
      assert.equal(await page.getByRole("button", {name: "Slice", exact: true}).isDisabled(), true);
      await project.getByRole("button", {name: /^Workbench plate/}).waitFor();
      await project.getByRole("button", {name: /^Plate 2/}).waitFor();
      await configure();
    } else {
      await page.getByRole("button", {name: "Save all plates as drafts"}).click();
      await dialog.getByText("2 Cura plates saved as separate private drafts. Nothing was sliced.").waitFor();
      await dialog.getByRole("button", {name: "Close"}).click();
    }
    await page.getByRole("button", {name: "More slicing options"}).click();
    await page.getByRole("menuitem", {name: "Slice all plates (2)"}).click();
    await dialog.getByText("2 Cura plates queued to the private G-code Library.").waitFor();
    // Both plates must finish; the real broker is asynchronous and the
    // first completed plate does not imply the second one reached the Library.
    await dialog.getByRole("button", {name: "Preview G-code", exact: true}).nth(1).waitFor({timeout: 90_000});
    return;
  }
  if (!live) {
    // The proxy can return a successful but unreadable response. A missing
    // acknowledgement is not a saved job and must not crash the Workbench
    // or trigger a second POST automatically.
    await page.route("**/slicer/jobs/", route => route.fulfill({
      status: 200, body: "<html>Response unavailable</html>", contentType: "text/html",
    }), {times: 1});
    await page.getByRole("button", {name: "Save draft", exact: true}).click();
    await page.getByRole("alert").filter({hasText: "could not confirm the Cura draft save"}).first().waitFor();
    const draftDialog = page.getByRole("dialog", {name: "Saved slicing drafts"});
    await draftDialog.getByRole("button", {name: "Close"}).click();
  }
  await page.getByRole("button", {name: "Save draft", exact: true}).click();
  await page.getByRole("heading", {name: "Saved slicing drafts", exact: true}).waitFor();
  await page.getByRole("dialog", {name: "Saved slicing drafts"}).getByText(/Active Cura plate saved as a private draft/).waitFor();
  const saved = page.locator(".slicerSavedJobRow").filter({hasText: "Workbench plate:"}).first();
  await saved.getByText("Configuration saved; not sliced", {exact: true}).waitFor();
  await saved.getByRole("button", {name: "Edit draft", exact: true}).click();
  await page.getByText(/Cura plate loaded/).first().waitFor();
  const resume = page.getByRole("button", {name: "Reuse saved profiles", exact: true});
  if (!live) {
    // A reinstall under the same version must not replace the draft receipt.
    await page.route("**/cura-preview/placement/", route => route.fulfill({json: {
      engine: "cura", version, machine, preview_only: true, source_receipt: "b".repeat(64),
      bed: {size_mm: [235, 235], offline_queue_available: true},
    }}), {times: 1});
    await resume.click();
    await page.getByText(/The exact signed Cura profiles for this draft are not available/).first().waitFor();
    assert.equal(await page.getByRole("button", {name: "Slice", exact: true}).isDisabled(), true);
    await page.getByRole("button", {name: "Change profiles", exact: true}).first().waitFor();
  }
  await resume.click();
  await page.getByText("Saved signed Cura profiles restored. Review the plate before slicing.", {exact: true}).first().waitFor();
  if (selectedNozzle !== null) await page.getByText(new RegExp(`signed ${selectedNozzle} mm nozzle`)).waitFor();
  if (objectWalls !== null) {
    const settings = page.getByRole("tab", {name: "Print Settings", exact: true});
    if (await settings.isVisible()) await settings.click();
    await page.getByRole("group", {name: "Setting scope"}).getByRole("button", {name: "Object", exact: true}).click();
    await selectCuraSettingsGroup(page, "Strength");
    const count = page.getByRole("combobox", {name: /^Wall loops ·/}).last();
    assert.equal(await count.inputValue(), String(objectWalls));
    for (const [key, label] of [["top_shell_layers", /^Top shell layers ·/], ["bottom_shell_layers", /^Bottom shell layers ·/]]) {
      if (objectShells?.[key] != null) assert.equal(await page.getByRole("combobox", {name: label}).last().inputValue(), String(objectShells[key]));
    }
    if (objectInfill !== null) {
      assert.equal(await page.getByRole("spinbutton", {name: /^Sparse infill % ·/}).last().inputValue(), String(objectInfill));
    }
    if (objectSupport !== null) {
      await selectCuraSettingsGroup(page, "Supports");
      assert.equal(await page.getByRole("combobox", {name: /^Automatic supports ·/}).last().inputValue(), objectSupport);
    }
    if (objectFuzzy !== null) {
      await selectCuraSettingsGroup(page, "Others");
      assert.equal(await page.getByRole("combobox", {name: /^Fuzzy skin ·/}).last().inputValue(), objectFuzzy);
    }
    const build = page.getByRole("tab", {name: "Build", exact: true});
    if (await build.isVisible()) await build.click();
  }
  if (plateControls) {
    const settings = page.getByRole("tab", {name: "Print Settings", exact: true});
    if (await settings.isVisible()) await settings.click();
    await page.getByRole("group", {name: "Setting scope"}).getByRole("button", {name: "Global", exact: true}).click();
    await selectCuraSettingsGroup(page, "Supports");
    assert.equal(await page.getByLabel("Model adhesion").inputValue(), plateControls.adhesion);
    for (const [key, name] of [["top_surface_pattern", "Top surface pattern"], ["bottom_surface_pattern", "Bottom surface pattern"]]) {
      if (key in plateControls) {
        await selectCuraSettingsGroup(page, "Quality");
        assert.equal(await page.getByRole("combobox", {name, exact: true}).getAttribute("data-pattern-value"), plateControls[key]);
      }
    }
    for (const [key, name] of CURA_PLATE_INPUTS) {
      if (key in plateControls) {
        await selectCuraSettingsGroup(page, curaInputGroup(key));
        assert.equal(await page.getByRole("spinbutton", {name, exact: true}).inputValue(), String(plateControls[key]));
      }
    }
    if ("sparse_infill_pattern" in plateControls) {
      await selectCuraSettingsGroup(page, "Strength");
      assert.equal(await page.getByRole("combobox", {name: "Sparse infill pattern", exact: true}).getAttribute("data-pattern-value"), plateControls.sparse_infill_pattern);
    }
    if ("seam_position" in plateControls) {
      await selectCuraSettingsGroup(page, "Quality");
      assert.equal(await page.getByRole("combobox", {name: "Seam position", exact: true}).inputValue(), plateControls.seam_position);
    }
    if ("ironing_type" in plateControls) {
      await selectCuraSettingsGroup(page, "Quality");
      assert.equal(await page.getByRole("combobox", {name: "Ironing type"}).inputValue(), plateControls.ironing_type);
    }
    if ("support_placement" in plateControls) {
      await selectCuraSettingsGroup(page, "Supports");
      assert.equal(await page.getByLabel("Support placement").inputValue(), plateControls.support_placement);
    }
    if ("support_structure" in plateControls) {
      await selectCuraSettingsGroup(page, "Supports");
      assert.equal(await page.getByLabel("Support structure").inputValue(), plateControls.support_structure);
    }
    if ("adaptive_layers" in plateControls) {
      await selectCuraSettingsGroup(page, "Quality");
      assert.equal(await page.getByLabel("Automatic adaptive layers").isChecked(), plateControls.adaptive_layers);
    }
    if ("auto_supports" in plateControls) {
      await selectCuraSettingsGroup(page, "Supports");
      assert.equal(await page.getByLabel("Generate automatic supports").isChecked(), plateControls.auto_supports);
    }
    const build = page.getByRole("tab", {name: "Build", exact: true});
    if (await build.isVisible()) await build.click();
  }
  const inspectPath = path => /^\/api\/files\/[^/]+\/gcode\/inspect\/$/.test(path);
  const previewInspection = page.waitForResponse(response =>
    response.ok() && inspectPath(new URL(response.url()).pathname), {timeout: live ? 100_000 : 18_000});
  await page.getByRole("button", {name: "Slice", exact: true}).click();
  const previewDialog = page.getByRole("dialog", {name: "Sliced G-code preview"});
  await previewDialog.waitFor({timeout: live ? 90_000 : 18_000});
  const inspection = await previewInspection;
  const assetId = decodeURIComponent(new URL(inspection.url()).pathname.split("/")[3]);
  const report = await inspection.json();
  assert.equal(report.cura_offline, true);
  const submission = report.cura_submission_available === true;
  const queuedOutput = await page.evaluate(async id => {
    const response = await fetch("/api/printing/slicer/jobs/", {credentials: "same-origin"});
    if (!response.ok) throw new Error("Could not read completed Cura jobs: " + response.status);
    const {jobs} = await response.json();
    const exact = jobs.find(job => job.engine === "cura" && job.status === "completed" && job.output_asset?.id === id);
    return exact ? {submission: exact.output_asset.cura_submission_available === true} : null;
  }, assetId);
  assert.deepEqual(queuedOutput, {submission}, "the completed job and its exact G-code report must agree");
  if (!submission) await previewDialog.getByText(/Saved Cura slice for inspection/).waitFor();
  // Desktop exposes the actions directly; only the narrow layout has a toggle.
  const toggle = previewDialog.locator(".slicerMobileActionsToggle");
  if (await toggle.isVisible()) {
    assert.equal(await toggle.innerText(), submission ? "File & printer actions" : "File actions");
    await toggle.click();
  }
  await previewDialog.getByRole("link", {name: "Download G-code"}).waitFor();
  assert.equal(await previewDialog.getByRole("button", {name: /Upload to printer|Upload and start print/}).count(), submission ? 2 : 0);
  await previewDialog.getByRole("button", {name: "← Back to slicing jobs"}).click();
  const completedDrafts = page.getByRole("dialog", {name: "Saved slicing drafts", exact: true});
  await completedDrafts.waitFor();
  assert.equal(await completedDrafts.getByRole("button", {name: "Print from slicer", exact: true}).count(), submission ? 1 : 0);
  await completedDrafts.getByRole("button", {name: "Open G-code library"}).click();
  await page.getByRole("heading", {name: "G-code library"}).waitFor();
  const libraryInspection = page.waitForResponse(response =>
    response.ok() && new URL(response.url()).pathname === new URL(inspection.url()).pathname);
  await page.getByRole("button", {name: "Inspect", exact: true}).click();
  const reopened = await (await libraryInspection).json();
  assert.equal(reopened.cura_offline, true);
  assert.equal(reopened.cura_submission_available === true, submission);
  const transfer = page.getByRole("button", {name: "Send to printer", exact: true});
  if (submission) await transfer.waitFor();
  else {
    await page.getByText(/Saved Cura slice for inspection/).waitFor();
    assert.equal(await transfer.count(), 0);
  }
}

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
    let drafts = 0;
    let removalEnabled = false;
    let manualTree = false;
    let plainPatterns = false;
    const treeControls = {adhesion: "none", auto_supports: false, support_structure: "tree"};
    const variantFields = {variant_path: "variants/ender3_04.inst.cfg",
      variant_quality_path: "quality/creality/ender3_04.inst.cfg"};
    const nozzle = {diameter_mm: .4, resource: variantFields.variant_path,
      tool_quality_resource: variantFields.variant_quality_path,
      sha256: "e".repeat(64), tool_quality_sha256: "f".repeat(64)};
    const treeBrush = {mode: "support", auto_supports: false};
    const treeJob = {...job, settings: {workflow: "interactive", plate_label: "Workbench plate",
      plate_objects: [{...model, paint_asset_id: "paint"}], save_gcode_to_library: true,
      cura_offline: {selection: {...selection, ...variantFields}, receipt, nozzle, brush: treeBrush,
        plate_controls: treeControls}}};
    const plainPatternJob = {...job, settings:{workflow:"interactive", plate_label:"Workbench plate",
      plate_objects:[model], cura_offline:{selection:{...selection,...variantFields}, receipt,nozzle}}};
    let oldInstalled = true;
    const oldVersion = "5.13.0";
    const removals = [];
    const imported = new Map();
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
      if (p === "/api/printing/slicer/engines/") return json({engines: [engine], worker_configured: true, can_verify_profiles: true});
      if (p === "/api/printing/slicer/profiles/") return json({profiles: [...imported.values()]});
      if (p === "/api/printing/slicer/engines/operations/") {
        if (method === "POST") {
          removals.push(request.postDataJSON());
          assert.deepEqual(removals.at(-1), {
            engine: "cura", action: "remove", version: oldVersion, release_sha256: "0".repeat(64),
          });
          assert.ok(removalEnabled && oldInstalled);
          oldInstalled = false;
          return json({status: "removed"});
        }
        return json({
          cura_preview_selected_version: version, cura_preview_slice_allowed: true,
          cura_preview_versions: [approved, ...(oldInstalled ? [{...approved, version: oldVersion}] : [])],
          cura_removal_enabled: removalEnabled, host_updater_connected: true, can_manage: true,
        });
      }
      if (p === "/api/printing/slicer/official-profiles/") {
        if (method === "POST") {
          const selected = request.postDataJSON();
          assert.equal(selected.source_receipt, receipt);
          const profile = {id:selected.kind, name:selected.name, engine:"cura", engine_version:version,
            kind:selected.kind, cura_source:{receipt, path:selected.sub_path, family:"creality_base",
              ...(selected.kind === "printer" ? {machine, native_tools:1} : {})}};
          imported.set(selected.kind, profile);
          return json({profile, engine_version:version, parent_chain_length:1});
        }
        const kind = url.searchParams.get("kind");
        if (["catalogues", "models", "brands"].some(k => url.searchParams.has(k))) return json({
          official_search_available:true, source_engine_version:version,
          vendors:[{id:"all",label:"All manufacturers"},{id:"Creality",label:"Creality"}],
          models:["Ender-3"], brands:["Generic"],
        });
        const row = {
          printer:{name:"Ender-3", sub_path:"definitions/" + machine + ".def.json", vendor:"Creality"},
          process:{name:"Super quality", sub_path:quality},
          filament:{name:"PLA", sub_path:material},
        }[kind];
        return json({engine:"cura", engine_version:version, kind, profiles:[{...row, source_receipt:receipt}],
          total_matches:1, page:1, page_size:40, total_pages:1, ref:version});
      }
      if (p === "/api/printing/slicer/official-cura-artwork/") return route.fulfill({status: 404, json: {}});
      if (p === "/api/printing/slicer/cura-preview/nozzles/" && method === "POST") {
        const {source_receipt, ...recipe} = request.postDataJSON();
        return json({engine: "cura", preview_only: true, source_receipt, selection: recipe,
          nozzle_options: (manualTree || plainPatterns) ? [{...variantFields, nozzle, process_defaults: {layer_height: .2}}] : []});
      }
      if (p === "/api/printing/slicer/cura-preview/placement/" && method === "POST") {
        posts.push([p, request.postDataJSON()]);
        return json({engine: "cura", machine, version, preview_only: true, source_receipt: receipt,
          bed: {size_mm: [235, 235], height_mm: 250, center_origin: false, offline_queue_available: true,
            negative_cutter_limit: 2, infill_modifier: true, brush_modes: ["seam", "support"],
            ...((manualTree || plainPatterns) ? {object_walls: true} : {})}});
      }
      if (p === "/api/printing/slicer/paint-assets/paint/" && manualTree) return json({
        paint: {support_paint: {version: 2, signature: "fixture", regions: [{slot: 0,
          patches: [{face: 0, polygon: [[0, 0, 0], [1, 0, 0], [0, 1, 0]]}]}]}},
      });
      if (p === "/api/printing/slicer/paint-assets/" && method === "POST" && manualTree) return json({asset_id: "paint"});
      if (p === "/api/printing/slicer/jobs/" && method === "POST") {
        posts.push([p, request.postDataJSON()]);
        if (manualTree) return route.fulfill({status: 201, json: {job: {...treeJob, id: `paint-saved-${++drafts}`}}});
        return route.fulfill({status: 201, json: {job: {...job, id: ++drafts === 1 ? "saved-plate" : "slice"}}});
      }
      if (p === "/api/printing/slicer/jobs/slice/start/" && method === "POST") {
        posts.push([p, request.postDataJSON()]);
        queued = true;
        return route.fulfill({status: 202, json: {job: {...job, id: "slice", status: "queued"}, queued: true}});
      }
      if (p === "/api/printing/slicer/jobs/" && method === "GET") return json({jobs: queued
        ? [{...job, id: "slice", status: "completed", output_asset: output, output_asset_id: output.id, gcode_in_library: true}, job]
        : [plainPatterns ? plainPatternJob : manualTree ? treeJob : job]});
      if (p === "/api/files/gcode/gcode/inspect/") return json(gcodeReport);
      if (p === "/api/files/gcode/gcode/layers/") return json({layers: []});
      if (p === "/api/files/gcode/gcode/layer/") return json({segments: gcodeReport.analysis.slicer_preview.segments});
      if (p === "/api/printing/slicer/jobs/slice/thumbnail/") return route.fulfill({status: 404, json: {}});
      surprises.push(`${method} ${p}`);
      return route.fulfill({status: 404, json: {error: "Unexpected smoke request"}});
    });

    // A qualified Cura runtime is installed even though the generic worker
    // cannot directly slice it. Profiles are separate from engine installation.
    await page.goto(origin + "/tests/browser/cura-workbench.html?setup=1");
    const curaRadio = page.getByRole("radio", {name: /UltiMaker Cura/});
    await curaRadio.waitFor();
    assert.match(await curaRadio.locator("..").innerText(), /Installed · 5\.14\.0/);
    await curaRadio.check();
    await page.getByRole("button", {name: "View engine installations"}).click();
    const installations = page.getByRole("dialog", {name: "Slicer engine installations"});
    const engineVersion = installations.getByRole("combobox", {name: /Cura version$/});
    await engineVersion.waitFor();
    assert.equal(await engineVersion.inputValue(), `local:${version}`);
    assert.equal(await installations.getByLabel("Qualified candidate version").count(), 0);
    const uninstall = installations.getByRole("button", {name: "Uninstall", exact: true});
    assert.ok(await uninstall.isDisabled(), "uninstall is off in ordinary staging");
    removalEnabled = true; // fixture state only; no real installer is connected.
    await installations.getByRole("button", {name: "Refresh", exact: true}).click();
    await engineVersion.selectOption(`local:${oldVersion}`);
    page.once("dialog", dialog => dialog.dismiss());
    await uninstall.click();
    assert.equal(removals.length, 0, "cancelling removal should not make a request");
    page.once("dialog", dialog => {
      assert.match(dialog.message(), /Remove Cura 5\.13\.0/);
      return dialog.accept();
    });
    await uninstall.click();
    await installations.getByText(`Cura ${oldVersion}: removed`, {exact: true}).waitFor();
    await engineVersion.getByRole("option", {name: /5\.13\.0/}).waitFor({state: "detached"});
    assert.equal(removals.length, 1);
    assert.equal(await engineVersion.inputValue(), `local:${version}`);
    await installations.getByRole("button", {name: "Close"}).click();
    await page.getByRole("complementary", {name: "Profile management"}).getByRole("button", {name: "Search official profiles"}).click();
    const signedSetup = page.getByRole("dialog", {name: "Search official profiles"});
    await signedSetup.getByLabel("Official profile engine version").waitFor();
    assert.equal(await signedSetup.getByLabel("Official profile engine version").inputValue(), version);

    // Exercise cancellation against the real candidate browser before the
    // normal draft/slice flow. Hold a catalogue response until the picker
    // closes, then verify the browser actually aborts the HTTP request.
    await page.goto(origin + "/tests/browser/cura-workbench.html");
    await page.getByText(/Cura plate loaded/).waitFor();
    const openProfiles = async () => {
      await page.getByRole("button", {name:"Change profiles", exact:true}).first().click();
      await page.getByRole("button", {name:"Search official printer profiles"}).click();
      await page.getByLabel("Official profile engine version").waitFor();
    };
    await openProfiles();
    const heldPattern = "**/official-profiles/?*q=cancel-witness*";
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    const hold = async route => {
      await gate;
      await route.fulfill({status: 503, json: {error: "Obsolete catalogue response"}}).catch(() => {});
    };
    await page.route(heldPattern, hold);
    try {
      await page.getByLabel("Search official presets (optional)").fill("cancel-witness");
      const started = page.waitForRequest(request => new URL(request.url()).searchParams.get("q") === "cancel-witness");
      await page.getByRole("button", {name: "Search official profiles", exact:true}).click();
      const request = await started;
      const cancelled = page.waitForEvent("requestfailed", {predicate: failed => failed === request});
      await page.getByRole("dialog", {name: "Search official profiles"}).getByRole("button", {name: "Close"}).click();
      await cancelled;
      release();
      await openProfiles();
      await page.route("**/official-profiles/?*q=unreadable-witness*", route => route.fulfill({
        status: 200, body: "<html>Response unavailable</html>", contentType: "text/html",
      }), {times: 1});
      await page.getByLabel("Search official presets (optional)").fill("unreadable-witness");
      await page.getByRole("button", {name: "Search official profiles", exact: true}).click();
      await page.getByRole("alert").filter({hasText: "official profile catalogue returned an unreadable response"}).waitFor();
      await page.getByLabel("Search official presets (optional)").fill("");
      await page.getByRole("button", {name: "Search official profiles", exact:true}).click();
      await page.locator(".slicerOfficialProfileRow").getByText("Ender-3", {exact:true}).waitFor();
      assert.equal(await page.getByText("Official Cura profile candidates could not be inspected.").count(), 0);
    } finally {
      release();
      await page.unroute(heldPattern, hold);
    }

    const verifyCuraPatterns = async () => {
      plainPatterns = true;
      queued = false;
      await page.goto(origin + "/tests/browser/cura-workbench.html");
      await page.getByText(/Cura plate loaded/).waitFor();
      await page.getByRole("button", {name:"Reuse saved profiles", exact:true}).click();
      await page.getByText("Saved signed Cura profiles restored. Review the plate before slicing.", {exact:true}).waitFor();
      const settingsTab = page.getByRole("tab", {name:"Print Settings", exact:true});
      if (await settingsTab.isVisible()) await settingsTab.click();
      for (const [label, group, value] of [
        ["Top surface pattern", "Quality", "monotonic_lines"],
        ["Bottom surface pattern", "Quality", "concentric"],
        ["Sparse infill pattern", "Strength", "trihexagon"],
      ]) {
        await selectCuraSettingsGroup(page, group);
        const selector = page.getByRole("combobox", {name:label,exact:true});
        await selector.click();
        const list = page.getByRole("listbox", {name:label,exact:true});
        const option = list.locator('[data-pattern-value="' + value + '"]');
        assert.equal(await option.locator("svg").count(), 1);
        await option.click();
        assert.equal(await selector.getAttribute("data-pattern-value"), value);
        await selector.click();
        await list.getByRole("option", {name:"Profile default",exact:true}).click();
        assert.equal(await selector.getAttribute("data-pattern-value"), "");
      }
      console.log(`Passed ${mobile ? "mobile" : "desktop"} Cura illustrated pattern controls`);
    };
    if (process.env.MAKERVAULT_CURA_PATTERN_ONLY === "1") {
      await verifyCuraPatterns();
      return;
    }

    await workbenchFlow(page, origin);
    assert.equal(seen.has("/api/files/gcode/gcode/inspect/"), true);
    assert.deepEqual(posts.map(([path]) => path), [
      "/api/printing/slicer/cura-preview/placement/", "/api/printing/slicer/jobs/",
      "/api/printing/slicer/cura-preview/placement/", "/api/printing/slicer/jobs/", "/api/printing/slicer/jobs/slice/start/",
    ]);
    assert.deepEqual(posts[1][1].cura_selection, selection);
    assert.equal(posts[1][1].source_receipt, receipt);
    assert.equal(posts[1][1].plate_label, "Workbench plate");
    assert.deepEqual(posts[3][1], posts[1][1]);
    assert.equal(posts[1][1].plate_objects[0].rotation_deg, model.rotation_deg);
    assert.deepEqual(posts[1][1].plate_volumes.map(x => x.id), [cutter.id]);
    console.log(`Passed ${mobile ? "mobile" : "desktop"} Cura draft → Slice → private Library`);
    manualTree = true;
    queued = false;
    await page.goto(origin + "/tests/browser/cura-workbench.html");
    await page.getByText(/Cura plate loaded/).waitFor();
    await page.getByRole("button", {name: "Reuse saved profiles", exact: true}).click();
    await page.getByText("Saved signed Cura profiles restored. Review the plate before slicing.", {exact: true}).waitFor();
    const settings = page.getByRole("tab", {name: "Print Settings", exact: true});
    if (await settings.isVisible()) await settings.click();
    await page.getByRole("button", {name: "Expand settings", exact: true}).click();
    const expanded = page.getByRole("dialog", {name: "Expanded print settings"});
    await expanded.getByRole("group", {name: "Setting scope"}).getByRole("button", {name: "Global", exact: true}).waitFor();
    await expanded.getByRole("button", {name: "Close expanded settings", exact: true}).click();
    await expanded.waitFor({state: "hidden"});
    await selectCuraSettingsGroup(page, "Quality");
    const lowered = page.getByRole("region", {name: "Quality native process controls"})
      .getByRole("spinbutton", {name: "Layer height (mm)", exact: true});
    await lowered.waitFor();
    assert.equal(await lowered.getAttribute("placeholder"), "0.2");
    assert.equal(await lowered.isDisabled(), true);
    assert.equal(await lowered.evaluate(field => getComputedStyle(field).marginBlockStart), "6px");
    assert.equal(await page.getByText(/To test blockers against automatic supports/).count(), 0);
    await selectCuraSettingsGroup(page, "Strength");
    const strength = page.getByRole("region", {name: "Strength native process controls"});
    assert.equal(await strength.getByRole("spinbutton", {name: "Plate wall loops", exact: true}).isDisabled(), true);
    assert.equal(await strength.getByRole("spinbutton", {name: "Plate sparse infill (%)", exact: true}).isDisabled(), true);
    await selectCuraSettingsGroup(page, "Supports");
    const tree = page.getByLabel("Support structure");
    assert.equal(await tree.inputValue(), "tree");
    assert.equal(await tree.getByRole("option", {name: "Tree", exact: true}).isDisabled(), false);
    assert.equal(await page.getByLabel("Model adhesion").inputValue(), "none");
    await page.getByLabel("Model adhesion").selectOption("brim");
    assert.equal(await tree.getByRole("option", {name: "Tree", exact: true}).isDisabled(), true);
    await page.getByLabel("Model adhesion").selectOption("none");
    const build = page.getByRole("tab", {name: "Build", exact: true});
    if (await build.isVisible()) await build.click();
    await page.getByRole("button", {name: "Save draft", exact: true}).click();
    await page.getByRole("dialog", {name: "Saved slicing drafts"}).getByText(/Active Cura plate saved as a private draft/).waitFor();
    assert.deepEqual(posts.at(-1)[1].plate_controls, treeControls);
    assert.deepEqual(posts.at(-1)[1].brush, treeBrush);
    assert.equal(posts.at(-1)[1].model_adhesion, undefined);
    assert.equal(posts.at(-1)[1].plate_objects[0].paint_asset_id, "paint");
    assert.deepEqual(surprises, []);
    assert.deepEqual(errors, []);
    console.log(`Passed ${mobile ? "mobile" : "desktop"} Cura manual tree paint draft controls`);

    await page.getByRole("dialog", {name: "Saved slicing drafts"}).getByRole("button", {name: "Close"}).click();
    if (await settings.isVisible()) await settings.click();
    assert.equal(await page.getByRole("option", {name: "Raft", exact: true}).count(), 0);
    await tree.selectOption("normal");
    await page.getByLabel("Model adhesion").selectOption("raft");
    if (await build.isVisible()) await build.click();
    await page.getByRole("button", {name: "Save draft", exact: true}).click();
    await page.getByRole("dialog", {name: "Saved slicing drafts"}).getByText(/Active Cura plate saved as a private draft/).waitFor();
    assert.deepEqual(posts.at(-1)[1].plate_controls, {adhesion: "raft", auto_supports: false});
    assert.deepEqual(posts.at(-1)[1].brush, treeBrush);
    assert.equal(posts.at(-1)[1].model_adhesion, undefined);
    assert.equal(posts.at(-1)[1].plate_objects[0].paint_asset_id, "paint");
    assert.deepEqual(surprises, []);
    assert.deepEqual(errors, []);
    console.log(`Passed ${mobile ? "mobile" : "desktop"} Cura manual raft paint draft controls`);
    await verifyCuraPatterns();
  } finally {
    await context.close();
  }
}

// In live mode Django starts this script with one isolated test session over
// stdin. The browser uses real API responses; fixture mode remains standalone.
const live = process.argv.includes("--live") ? JSON.parse(readFileSync(0, "utf8")) : null;
if (live) assert.match(live.origin, /^http:\/\/127\.0\.0\.1:[1-9]\d*$/);
// Preserve the browser Host header so Django's real CSRF Origin check remains
// active even though Vite forwards requests to a separate loopback port.
const upstream = live ? {target: live.origin, changeOrigin: false} : null;
const proxy = upstream ? {"/api/": upstream, "/media/": upstream} : undefined;
const cacheDir = await mkdtemp(join(tmpdir(), "mv-cura-vite-"));

async function exerciseLive(browser, origin, mobile) {
  const viewport = mobile ? {width: 390, height: 844} : {width: 1440, height: 900};
  const context = await browser.newContext({viewport, isMobile: mobile, hasTouch: mobile, serviceWorkers: "block"});
  let page;
  try {
    await context.addCookies(Object.entries(live.cookies).map(([name, value]) => ({name, value, url: origin, httpOnly: name === live.sessionCookie})));
    await context.addInitScript(draftId => { window.curaLiveFixture = {draftId}; }, live.draftId);
    page = await context.newPage();
    page.setDefaultTimeout(30_000);
    const errors = [];
    const attemptedPrinterRoutes = [];
    const jobStarts = [];
    const solidUploads = [];
    const wasmFetches = [];
    const inspections = [];
    const mediaResponses = [];
    const rejected = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", request => {
      if (/\.wasm$/.test(new URL(request.url()).pathname)) wasmFetches.push(request.url());
    });
    page.on("response", response => {
      const path = new URL(response.url()).pathname;
      if ((path.startsWith("/api/") || path.startsWith("/media/")) && response.status() >= 400) rejected.push([response.status(), path]);
      if (response.status() === 201 && path === "/api/printing/slicer/meshes/temporary/") solidUploads.push(path);
      if (response.status() === 202 && /\/slicer\/jobs\/[^/]+\/start\/$/.test(path)) jobStarts.push(path);
      if (response.ok() && /\/gcode\/inspect\/$/.test(path)) inspections.push(path);
    });
    await page.route("**/*", async route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (url.pathname.startsWith("/media/")) {
        // Capture the real authenticated response before the browser can
        // navigate or reload. DevTools may discard its body on navigation.
        const response = await route.fetch({maxRedirects: 0});
        if (response.ok()) mediaResponses.push(await response.body());
        return route.fulfill({response});
      }
      if (route.request().method() === "POST" && /^\/api\/printing\//.test(url.pathname)
          && !/^\/api\/printing\/slicer\/(projects\/(?:export-cura|import)\/|meshes\/temporary\/|paint-assets\/|official-profiles\/|cura-preview\/(?:placement|nozzles)\/|jobs\/(?:[^/]+\/start\/)?)$/.test(url.pathname)) {
        attemptedPrinterRoutes.push(url.pathname);
        return route.abort();
      }
      return route.continue();
    });
    try {
      await workbenchFlow(page, origin, true, live.batch, live.archive, live.nozzle ?? null, live.recipe || selection, live.plateControls, live.printerLabel, live.objectWalls ?? null, live.objectInfill ?? null, live.objectSupport ?? null, live.objectFuzzy ?? null, live.objectShells ?? null, live.solidEdits === true);
    } catch (error) {
      console.error("Live Workbench alerts:", await page.getByRole("alert").allTextContents());
      console.error("Rejected API requests:", rejected);
      console.error("Visible Workbench:", (await page.locator("body").innerText()).slice(-6500));
      throw error;
    }
    assert.equal(jobStarts.length, live.batch ? 0 : 1, "batch uses one separate API request for all queued work");
    assert.ok(mediaResponses.length > 0, "the Workbench loads the owner’s STL over HTTP");
    const expectedMeshes = [live.expectedStl, live.companionStl].filter(Boolean).map(data => Buffer.from(data, "base64"));
    assert.equal(solidUploads.length, live.solidEdits ? 3 : 0);
    if (live.solidEdits) assert.deepEqual(wasmFetches, [], "the local solid editor uses bundled WASM");
    for (const body of live.solidEdits ? [] : mediaResponses) {
      assert.ok(expectedMeshes.some(expected => expected.equals(body)), "the Workbench receives decrypted STL bytes");
    }
    for (const mesh of expectedMeshes) {
      assert.ok(mediaResponses.some(body => body.equals(mesh)), "both distinct prepared meshes are loaded");
    }
    if (!live.batch) {
      assert.ok(inspections.length >= 2, "inspect the native preview and independently reopen it in the Library");
      assert.equal(new Set(inspections).size, 1, "both inspections reference the same file");
    }
    assert.deepEqual(attemptedPrinterRoutes, []);
    assert.deepEqual(errors, []);
    console.log(`Passed ${mobile ? "mobile" : "desktop"} Cura Workbench to signed worker and private Library`);
  } finally {
    try {
      // Archive import can leave an authenticated media handler in flight
      // after assertions pass. Drain it before disposing its API response.
      await page?.unrouteAll({behavior: "wait"});
    } finally {
      await context.close();
    }
  }
}

let browser, server;
try {
  // Load the normal Vite config without writing a bundled config beside it.
  // The hosted Chromium user can read the checkout, but cannot modify it.
  server = await createServer({root, cacheDir, configLoader: "runner",
    server: {host: "127.0.0.1", port: 0, proxy}});
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({
    executablePath: process.env.MAKERVAULT_CHROMIUM,
    args: ["--no-sandbox", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
  });
  if (live) {
    await exerciseLive(browser, origin, live.mobile);
  } else {
    await exercise(browser, origin, {width: 1440, height: 900}, false);
    await exercise(browser, origin, {width: 390, height: 844}, true);
  }
} finally {
  await browser?.close();
  await server?.close();
  await rm(cacheDir, {recursive: true, force: true});
}
