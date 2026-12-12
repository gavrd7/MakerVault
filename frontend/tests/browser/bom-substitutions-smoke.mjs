/** Local browser fixture: no device, service, or deployed instance is contacted. */
import assert from "node:assert/strict";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {createServer} from "vite";

import {assertMobileFormScroll, launchFormBrowser} from "./mobile-form-dialog.mjs";

const playwright = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const root = fileURLToPath(new URL("../../", import.meta.url));
const cacheDir = await mkdtemp(join(tmpdir(), "mv-substitutions-vite-"));
const server = await createServer({root, cacheDir, configLoader: "runner", server: {host: "127.0.0.1", port: 0}});
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await launchFormBrowser(playwright);
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 850}, hasTouch: width < 500, isMobile: width < 500});
    const writes = [], issues = [];
    page.on("pageerror", error => issues.push(error.message));
    let allocated = true;
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (url.pathname !== "/api/projects/build/bom/8/substitutions/") return route.continue();
      if (route.request().method() === "POST") {
        writes.push(route.request().postDataJSON());
        return route.fulfill({json: {}});
      }
      return route.fulfill({json: {candidate_count: 1, has_allocations: allocated, history: [],
        candidates: [{inventory_item_id: "stock", inventory_id: "CMP-2", name: "Spare resistor", location: "Drawer 2",
          available: allocated ? "2.500" : "2.000", covers_requirement: false, classification: "review",
          matched_fields: ["package"], unverified_fields: ["voltage rating"], confirmation: "trusted-preview"}],
      }});
    });
    await page.goto(origin + "/tests/browser/bom-substitutions.html");
    await page.getByRole("button", {name: "Find alternatives"}).click();
    await page.getByText("Needs review").waitFor();
    await page.getByText(/2\.5 available · Drawer 2/).waitFor();
    assert.equal(await page.getByRole("button", {name: "Review replacement"}).isDisabled(), true);
    await page.getByRole("button", {name: "Close", exact: true}).click();
    allocated = false;
    await page.getByRole("button", {name: "Find alternatives"}).click();
    await page.getByText("CMP-2 · 2 available · Drawer 2", {exact: false}).waitFor();
    await assertMobileFormScroll(page, "Find stock alternatives");
    const review = page.getByRole("button", {name: "Review replacement"});
    const buttonBox = await review.boundingBox();
    assert.ok(buttonBox.height >= 44, "Review replacement has a larger target");
    if (width >= 700) {
      const card = await review.locator("../..").boundingBox();
      assert.ok(Math.abs((buttonBox.y + buttonBox.height / 2) - (card.y + card.height / 2)) <= 1,
        "Review replacement is vertically centred in its card");
    }
    await review.click();
    await page.getByText(/^2 available at Drawer 2/).waitFor();
    await assertMobileFormScroll(page, "Find stock alternatives");
    const replace = page.getByRole("button", {name: "Replace requirement"});
    assert.equal(await replace.isDisabled(), true);
    assert.equal(writes.length, 0);
    const checkbox = page.getByRole("checkbox", {name: /I reviewed the unverified specifications/});
    const tickBox = await checkbox.boundingBox();
    const tickLabel = await page.getByText("I reviewed the unverified specifications: voltage rating.").boundingBox();
    assert.ok(tickLabel.x >= tickBox.x + tickBox.width + 6, "checkbox sits beside its label");
    assert.ok(Math.abs((tickBox.y + tickBox.height / 2) - (tickLabel.y + tickLabel.height / 2)) <= 1,
      "checkbox and label are aligned");
    await checkbox.check();
    await replace.click();
    await page.waitForFunction(() => document.title === "BOM refreshed");
    assert.deepEqual(writes, [{confirmation: "trusted-preview", confirmed: true, reviewed: true}]);
    assert.deepEqual(issues, []);
    await page.close();
    console.log(`Passed stock alternative review and confirmation at ${width}px`);
  }
} finally {
  await browser?.close();
  await server.close();
  await rm(cacheDir, {force: true, recursive: true});
}
