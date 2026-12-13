// Optional check against a disposable, local MakerVault instance with built assets.
// Give it a test account's session with Original saved. Do not use staging/production.
import assert from "node:assert/strict";
import { launchFormBrowser } from "./mobile-form-dialog.mjs";

const origin = new URL(process.env.MAKERVAULT_TEST_ORIGIN || "http://127.0.0.1:8876").origin;
assert.equal(new URL(origin).hostname, "127.0.0.1");
const session = process.env.MAKERVAULT_TEST_SESSION;
assert.ok(session, "A disposable account's session is required.");
const playwright = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const browser = await launchFormBrowser(playwright);

try {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({ viewport: {width, height: 850}, hasTouch: width < 500 });
    await page.context().addCookies([{name: "sessionid", value: session, url: origin}]);
    await page.route("**/*", route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    const open = async () => {
      await page.getByRole("navigation", {name: "Main navigation"}).getByRole("button", {name: "Settings", exact: true}).click();
      await page.getByRole("tab", {name: /Appearance/}).click();
    };
    const applied = () => page.locator("html").getAttribute("data-mv-palette");
    const colour = el => el.evaluate(e => getComputedStyle(e).backgroundColor);
    const sidebar = page.locator(".shell > aside");
    const select = page.getByLabel("Accent palette", {exact: true});
    await page.goto(origin);
    await open();
    assert.equal(await applied(), "original");
    const sidebarWidth = (await sidebar.boundingBox()).width;

    await select.selectOption("midnight");
    assert.equal(await applied(), "midnight");
    assert.equal(await colour(sidebar), "rgb(21, 25, 43)");
    assert.equal((await sidebar.boundingBox()).width, sidebarWidth);
    await page.getByRole("button", {name: "Cancel preview"}).click();
    assert.equal(await applied(), "original");

    await select.selectOption("ocean");
    await page.getByRole("tab", {name: /User Account/}).click();
    assert.equal(await applied(), "original");
    await page.getByRole("tab", {name: /Appearance/}).click();
    await select.selectOption("ember");
    await page.getByRole("navigation", {name: "Main navigation"}).getByRole("button", {name: "Dashboard", exact: true}).click();
    assert.equal(await applied(), "original");
    await open();

    await select.selectOption("forest");
    const save = page.getByRole("button", {name: "Save appearance"});
    const failure = route => route.fulfill({status: 503, json: {error: "Test save could not reach the server."}});
    await page.route("**/api/account/appearance/", failure);
    await save.click();
    await page.getByRole("alert").filter({hasText: "Test save could not reach the server."}).waitFor();
    assert.equal(await applied(), "forest");
    assert.equal(await save.isEnabled(), true);
    await page.unroute("**/api/account/appearance/", failure);

    await save.click();
    await page.getByRole("status").filter({hasText: "Appearance saved."}).waitFor();
    await page.reload();
    assert.equal(await applied(), "forest");
    await open();
    assert.equal(await select.inputValue(), "forest");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole("button", {name: "Reset to default"}).click();
    await page.getByRole("status").filter({hasText: "Original palette restored."}).waitFor();
    assert.equal(await applied(), "original");
    await page.reload();
    assert.equal(await applied(), "original");
    console.log(`${width}px: preview, both navigation exits, cancel, failed save, save, reload and reset passed`);
    await page.close();
  }
} finally {
  await browser.close();
}
