/** Local browser fixture: no device, service, or deployed instance is contacted. */
import assert from "node:assert/strict";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {createServer} from "vite";

const {chromium} = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const root = fileURLToPath(new URL("../../", import.meta.url));
const cacheDir = await mkdtemp(join(tmpdir(), "mv-substitutions-vite-"));
const server = await createServer({root, cacheDir, configLoader: "runner", server: {host: "127.0.0.1", port: 0}});
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({headless: true, executablePath: process.env.MAKERVAULT_CHROMIUM, args: ["--no-sandbox"]});
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 850}, hasTouch: width < 500});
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
          available: "2.000", covers_requirement: false, classification: "review",
          matched_fields: ["package"], unverified_fields: ["voltage rating"], confirmation: "trusted-preview"}],
      }});
    });
    await page.goto(origin + "/tests/browser/bom-substitutions.html");
    await page.getByRole("button", {name: "Find alternatives"}).click();
    await page.getByText("Needs review").waitFor();
    await page.getByText(/2.000 available · Drawer 2/).waitFor();
    assert.equal(await page.getByRole("button", {name: "Review replacement"}).isDisabled(), true);
    await page.getByRole("button", {name: "Close", exact: true}).click();
    allocated = false;
    await page.getByRole("button", {name: "Find alternatives"}).click();
    await page.getByRole("button", {name: "Review replacement"}).click();
    const replace = page.getByRole("button", {name: "Replace requirement"});
    assert.equal(await replace.isDisabled(), true);
    assert.equal(writes.length, 0);
    await page.getByRole("checkbox", {name: /I reviewed the unverified specifications/}).check();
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
