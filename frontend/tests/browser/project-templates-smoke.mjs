/** Local Chromium check; no deployment is contacted. Uses the same optional
 * MAKERVAULT_PLAYWRIGHT_MODULE/MAKERVAULT_CHROMIUM as other browser smoke tests. */
import assert from "node:assert/strict";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {createServer} from "vite";

import {assertMobileFormScroll, launchFormBrowser} from "./mobile-form-dialog.mjs";

const playwright = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const root = fileURLToPath(new URL("../../", import.meta.url));
const cacheDir = await mkdtemp(join(tmpdir(), "mv-templates-vite-"));
const server = await createServer({root, cacheDir, configLoader: "runner", server: {host: "127.0.0.1", port: 0}});
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await launchFormBrowser(playwright);
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 850}, hasTouch: width < 500, isMobile: width < 500});
    const writes = [];
    let updated;
    const issues = [];
    page.on("pageerror", error => issues.push(error.message));
    await page.route("**/*", route => {
      const path = new URL(route.request().url());
      if (path.origin !== origin) return route.abort();
      const method = route.request().method();
      if (path.pathname === "/api/project-templates/" && method === "GET") return route.fulfill({json: {rows: [{id: "saved", name: "Saved template", kind: "bom"}]}});
      if (!path.pathname.startsWith("/api/")) return route.continue();
      if (method === "GET" && path.pathname === "/api/projects/existing/") return route.fulfill({json: {project: {
        id: "existing", name: "Original", status: "active", status_label: "Active",
        bom: [{id: "screws", name: "Screws", quantity: 3, allocated_quantity: 0, remaining_quantity: 3, unit: "item", allocations: []}],
        bom_summary: {line_count: 1, unallocated_lines: 1}, files: [], gallery: [], repositories: [], inventory: [],
      }}});
      if (method === "GET") return route.fulfill({json: {rows: []}});
      const body = route.request().postDataJSON();
      writes.push([method, path.pathname, body]);
      if (path.pathname.endsWith("/clone/")) return route.fulfill({json: {project: {name: "Original copy"}}});
      if (path.pathname.endsWith("/apply/")) return route.fulfill({json: {project: {name: "Original"}}});
      updated = {id: "bom-test", name: body.name, kind: "bom", snapshot: body.snapshot,
        updated_at: method === "PATCH" ? "later" : "first"};
      return route.fulfill({json: {template: updated}});
    });
    await page.goto(origin + "/tests/browser/project-templates.html?mode=clone");
    await assertMobileFormScroll(page, "Clone project");
    const copy = page.getByRole("checkbox", {name: "Build guide"});
    const requirements = page.getByRole("heading", {name: "Requirements (2)"}).locator("..");
    const screws = await requirements.getByText("Screws", {exact: true}).locator("../..").boundingBox();
    const washers = await requirements.getByText("Washers", {exact: true}).locator("../..").boundingBox();
    assert.ok(washers.y - (screws.y + screws.height) >= 8, "requirement cards do not touch");
    const checkbox = await copy.boundingBox();
    const label = await page.getByText("Build guide", {exact: true}).boundingBox();
    assert.ok(label.x >= checkbox.x + checkbox.width + 6, "checkbox sits to the left of its label");
    assert.ok(Math.abs((checkbox.y + checkbox.height / 2) - (label.y + label.height / 2)) <= 1,
      "checkbox and label are vertically aligned");
    assert.equal(await copy.isChecked(), false);
    assert.equal(writes.length, 0);
    await copy.check();
    await page.getByRole("button", {name: "Clone project", exact: true}).click();
    await page.waitForFunction(() => document.title === "Original copy");
    assert.deepEqual(writes[0], ["POST", "/api/projects/existing/clone/", {
      name: "Original copy", attachment_ids: ["guide"], copy_cover: false, expected_updated_at: "current",
    }]);
    await page.goto(origin + "/tests/browser/project-templates.html");
    const toolbarButton = page.getByRole("button", {name: "New BOM template"});
    const templateCard = page.getByText("Saved template", {exact: true}).locator("../..");
    await templateCard.waitFor();
    const toolbar = await toolbarButton.locator("..").boundingBox();
    const card = await templateCard.boundingBox();
    assert.ok(card.y - (toolbar.y + toolbar.height) >= 8, "saved templates are separated from the buttons");
    await toolbarButton.click();
    await page.getByLabel("Template name").fill("Workshop stock");
    await page.getByRole("button", {name: "Add requirement"}).click();
    await assertMobileFormScroll(page, "Add BOM item");
    await page.getByLabel("Name", {exact: true}).fill("M3 screw");
    await page.getByLabel("Required quantity").fill("2.125");
    await page.getByRole("button", {name: "Save BOM item"}).click();
    await page.getByRole("button", {name: "Save template"}).click();
    await page.getByRole("dialog", {name: "Review template"}).waitFor();
    assert.equal(updated.snapshot.bom[0].quantity, "2.125");
    await page.getByRole("button", {name: "Edit template"}).click();
    const requirementRow = await page.getByRole("button", {name: "Edit requirement 1"}).locator("../..").boundingBox();
    const addRequirement = await page.getByRole("button", {name: "Add requirement", exact: true}).boundingBox();
    assert.ok(addRequirement.y - (requirementRow.y + requirementRow.height) >= 8,
      "Add requirement is separated from the last requirement card");
    await page.getByRole("button", {name: "Edit requirement 1"}).click();
    await assertMobileFormScroll(page, "Edit BOM item");
    await page.getByLabel("Required quantity").fill("3.5");
    await page.getByRole("button", {name: "Save BOM item"}).click();
    await page.getByRole("button", {name: "Save template"}).click();
    await page.getByRole("dialog", {name: "Review template"}).waitFor();
    assert.equal(updated.snapshot.bom[0].quantity, "3.5");
    await assertMobileFormScroll(page, "Review template");
    await page.getByLabel("Add requirements to project").selectOption("existing");
    assert.equal(writes.length, 3, "the preview has not written to the project");
    await page.getByRole("button", {name: "Add BOM requirements"}).click();
    await page.waitForFunction(() => document.title === "Original");
    assert.deepEqual(writes[3], ["POST", "/api/project-templates/bom-test/apply/", {
      expected_updated_at: "later", project_id: "existing",
    }]);
    await page.goto(origin + "/tests/browser/project-templates.html?mode=workspace");
    await page.getByRole("heading", {name: "Bill of materials"}).waitFor();
    await page.getByText("No interactive wiring diagrams yet.", {exact: false}).waitFor();
    const workspace = page.locator(".projectDetailScroll");
    const actions = workspace.getByRole("group", {name: "Project workspace actions", exact: true});
    for (const [label, expected] of [
      ["Project", ["Edit", "Mark as complete"]],
      ["Reuse", ["Clone project", "Save as template"]],
      ["Attachments", ["Cover", "Add photo", "Add file", "Add repository"]],
      ["Tools", ["MakerTags"]],
    ]) {
      const group = actions.getByRole("group", {name: label, exact: true});
      assert.deepEqual(await group.getByRole("button").allTextContents(), expected);
      const buttons = group.getByRole("button");
      let lastBottom = 0;
      for (const button of await buttons.all()) {
        const box = await button.boundingBox();
        assert.ok(box.x >= 0 && box.x + box.width <= width + 1, `${label} actions stay within the viewport`);
        assert.ok(box.y >= lastBottom, `${label} actions form a vertical stack`);
        lastBottom = box.y + box.height;
      }
    }
    const remove = workspace.getByRole("group", {name: "Project removal"}).getByRole("button", {name: "Delete project"});
    const [groupBox, removeBox] = await Promise.all([actions.boundingBox(), remove.boundingBox()]);
    assert.ok(removeBox.y >= groupBox.y + groupBox.height + 8, "Delete is separate from the routine actions");
    const bounds = selector => workspace.locator(selector).boundingBox();
    const materialCard = await bounds(".bomRow");
    const parts = await bounds("#printed-parts");
    const partsHeader = await bounds("#printed-parts .panelHead");
    const filters = await bounds("#printed-parts input");
    const wiringHeader = await bounds(".projectWiringSection .projectSectionHead");
    const wiringEmpty = await bounds(".projectWiringSection .projectAssetEmpty");
    assert.ok(parts.y - (materialCard.y + materialCard.height) >= 16, "Printed parts is separated from the BOM");
    assert.ok(filters.x - parts.x >= 16, "Printed parts fields are inset from the panel");
    assert.ok(filters.y - (partsHeader.y + partsHeader.height) >= 12, "Printed parts fields are separated from the heading");
    assert.ok(wiringEmpty.y - (wiringHeader.y + wiringHeader.height) >= 10, "Wiring controls are separated from the cards");
    for (const heading of ["Assigned inventory", "Files & assets", "Repositories", "Gallery"]) {
      assert.equal(await workspace.getByRole("heading", {name: heading, exact: true}).count(), 1);
    }
    assert.deepEqual(issues, []);
    await page.close();
    console.log(`Passed project template clone and BOM workflow at ${width}px`);
  }
} finally {
  await browser?.close();
  await server.close();
  await rm(cacheDir, {force: true, recursive: true});
}
