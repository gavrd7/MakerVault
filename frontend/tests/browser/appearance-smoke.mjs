// Optional check against a disposable, local MakerVault instance with built assets.
// Give it a test account's session with Original saved. Do not use staging/production.
import assert from "node:assert/strict";
import { assertMobileFormScroll, launchFormBrowser } from "./mobile-form-dialog.mjs";

const origin = new URL(process.env.MAKERVAULT_TEST_ORIGIN || "http://127.0.0.1:8876").origin;
assert.equal(new URL(origin).hostname, "127.0.0.1");
const session = process.env.MAKERVAULT_TEST_SESSION;
assert.ok(session, "A disposable account's session is required.");
const playwright = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const browser = await launchFormBrowser(playwright);

try {
  for (const width of [1440, 390]) {
    const context = await browser.newContext({ viewport: {width, height: 850}, hasTouch: width < 500 });
    const page = await context.newPage();
    await page.context().addCookies([{name: "sessionid", value: session, url: origin}]);
    await page.route("**/*", route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    const open = async () => {
      await page.getByRole("navigation", {name: "Main navigation"}).getByRole("button", {name: "Settings", exact: true}).click();
      await page.getByRole("tab", {name: /Appearance/}).click();
    };
    const applied = () => page.locator("html").getAttribute("data-mv-palette");
    const colour = el => el.evaluate(e => getComputedStyle(e).backgroundColor);
    const sidebar = page.locator(".shell > aside");
    const select = page.getByLabel("Colour palette", {exact: true});
    await page.goto(origin);
    await open();
    assert.equal(await applied(), "original");
    const sidebarWidth = (await sidebar.boundingBox()).width;
    const body = page.locator("body");
    const pageHeading = page.locator(".shell > main > header h1");
    const eyebrow = page.locator(".settingsHero .settingsEyebrow");
    const activeNav = sidebar.locator("nav button.active");
    const textColour = el => el.evaluate(e => getComputedStyle(e).color);
    const originalBackground = await colour(body);
    const originalTitle = await textColour(pageHeading);
    const originalEyebrow = await textColour(eyebrow);

    await select.selectOption("midnight");
    assert.equal(await applied(), "midnight");
    await page.waitForFunction(() => getComputedStyle(document.querySelector(".shell > aside")).backgroundColor === "rgb(21, 25, 43)", null, {timeout: 4000});
    assert.equal((await sidebar.boundingBox()).width, sidebarWidth);
    assert.notEqual(await colour(body), originalBackground);
    assert.notEqual(await textColour(pageHeading), originalTitle);
    assert.notEqual(await textColour(eyebrow), originalEyebrow);
    assert.match(await activeNav.evaluate(e => getComputedStyle(e).boxShadow), /0px 0px 0px 1px inset/);
    await page.getByRole("button", {name: "Cancel preview"}).click();
    assert.equal(await applied(), "original");

    assert.equal(await colour(body), originalBackground);
    assert.equal(await textColour(pageHeading), originalTitle);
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
    await page.getByRole("navigation", {name: "Main navigation"}).getByRole("button", {name: "3D Printing", exact: true}).click();
    assert.equal(await colour(page.locator(".printingSection").first()), "rgb(19, 37, 27)");
    const printingEyebrow = page.locator(".printingHero .settingsEyebrow").first();
    assert.equal(await textColour(printingEyebrow), "rgb(156, 233, 179)");
    await page.getByRole("navigation", {name: "Main navigation"}).getByRole("button", {name: "Board Catalogue", exact: true}).click();
    const grid = page.locator(".ag-root-wrapper");
    assert.equal(await colour(grid), "rgb(19, 37, 27)");
    const importBoard = page.getByRole("button", {name: "Add from URL", exact: true});
    assert.equal(await importBoard.count(), 1);
    assert.equal(await page.locator(".cataloguePanel").getByRole("button", {name: "Add from URL", exact: true}).count(), 1);
    await importBoard.click();
    const modal = page.getByRole("dialog", {name: "Import board from URL"});
    assert.equal(await colour(modal), "rgb(19, 37, 27)");
    if (width < 500) assert.equal(await colour(modal.locator(".modalHead")), await colour(modal));
    assert.notEqual(await colour(modal.locator("input").first()), "rgb(12, 18, 25)");
    await modal.getByRole("button", {name: "Close", exact: true}).click();

    const nav = page.getByRole("navigation", {name: "Main navigation"});
    for (const [route, selector] of [
      ["Projects", ".projectPanel"], ["Inventory", ".cataloguePanel"], ["Files", ".filesBrowser"],
    ]) {
      await nav.getByRole("button", {name: route, exact: true}).click();
      assert.equal(await colour(page.locator(selector).first()), "rgb(19, 37, 27)", route);
    }
    await open();
    await page.getByRole("tab", {name: /User Account/}).click();
    assert.equal(await colour(page.locator(".settingsPanel").first()), "rgb(19, 37, 27)");
    assert.notEqual(await colour(page.locator(".settingsTabs")), "rgb(13, 19, 26)");
    assert.notEqual(await colour(page.locator(".globalSearchInputWrap")), "rgb(12, 18, 25)");
    const account = page.frameLocator('iframe[title="Account preferences"]');
    await account.locator('html[data-mv-palette="forest"]').waitFor({state: "attached"});
    assert.equal(await colour(account.getByRole("button", {name: "Add Email", exact: false}).last()), "rgb(35, 95, 66)");
    const separate = await page.context().newPage();
    await separate.goto(new URL("/accounts/email/", origin).href);
    assert.equal(await separate.locator("html").getAttribute("data-mv-palette"), null);
    await separate.close();
    await page.getByRole("tab", {name: /Appearance/}).click();
    assert.equal(await select.inputValue(), "forest");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole("button", {name: "Reset to default"}).click();
    await page.getByRole("status").filter({hasText: "Default appearance restored."}).waitFor();
    assert.equal(await applied(), "original");
    await page.reload();
    assert.equal(await applied(), "original");
    await open();
    const mode = page.getByLabel("Colour mode", {exact: true});
    const resolved = expected => page.locator(`html[data-mv-resolved="${expected}"]`).waitFor({state: "attached"});
    const lightEnough = el => el.evaluate(node => {
      const ctx = document.createElement("canvas").getContext("2d");
      ctx.fillStyle = getComputedStyle(node).backgroundColor;
      ctx.fillRect(0, 0, 1, 1);
      const [r,g,b] = ctx.getImageData(0, 0, 1, 1).data;
      return Math.min(r,g,b) >= 210;
    });
    await page.emulateMedia({colorScheme: "dark"});
    await resolved("dark");
    await mode.selectOption("light");
    await resolved("light");
    assert.ok(await lightEnough(body));
    assert.ok(await lightEnough(page.locator(".appearancePreview")));
    await page.getByRole("button", {name: "Cancel preview"}).click();
    await resolved("dark");
    await select.selectOption("ocean");
    await mode.selectOption("light");
    await page.getByRole("button", {name: "Save appearance"}).click();
    await page.getByRole("status").filter({hasText: "Appearance saved."}).waitFor();
    await page.reload();
    await resolved("light");
    assert.equal(await applied(), "ocean");
    await nav.getByRole("button", {name: "Board Catalogue", exact: true}).click();
    assert.ok(await lightEnough(grid));
    assert.ok(await lightEnough(page.locator(".cataloguePanel > .panelHead")));
    await page.route("**/api/import/board/preview/", route => route.fulfill({
      json: {preview: {name: "Test board", description: "Board specifications. ".repeat(35), wifi: true}},
    }));
    assert.equal(await importBoard.count(), 1);
    assert.equal(await page.locator(".cataloguePanel").getByRole("button", {name: "Add from URL", exact: true}).count(), 1);
    await importBoard.click();
    assert.ok(await lightEnough(modal));
    assert.ok(await lightEnough(modal.locator("input").first()));
    await modal.locator('input[type="url"]').fill("https://www.espboards.dev/esp32/test/");
    await modal.getByRole("button", {name: "Preview", exact: true}).click();
    const importAction = modal.getByRole("button", {name: "Import into catalogue"});
    await importAction.waitFor();
    assert.ok(await lightEnough(modal.locator(".badge-accent")));
    await assertMobileFormScroll(page, "Import board from URL");
    await importAction.scrollIntoViewIfNeeded();
    assert.ok(await importAction.isVisible());
    await modal.getByRole("button", {name: "Close", exact: true}).click();
    await page.unroute("**/api/import/board/preview/");
    await open();
    await mode.selectOption("system");
    await resolved("dark");
    await page.getByRole("button", {name: "Save appearance"}).click();
    await page.getByRole("status").filter({hasText: "Appearance saved."}).waitFor();
    await page.getByRole("tab", {name: /User Account/}).click();
    await account.locator('html[data-mv-resolved="dark"]').waitFor({state: "attached"});
    await page.emulateMedia({colorScheme: "light"});
    await resolved("light");
    await account.locator('html[data-mv-resolved="light"]').waitFor({state: "attached"});
    assert.ok(await lightEnough(account.getByRole("textbox").last()));
    await page.reload();
    await resolved("light");
    await page.emulateMedia({colorScheme: "dark"});
    await resolved("dark");
    await open();
    assert.equal(await mode.inputValue(), "system");
    assert.equal(await select.inputValue(), "ocean");
    await page.getByRole("button", {name: "Reset to default"}).click();
    await page.getByRole("status").filter({hasText: "Default appearance restored."}).waitFor();
    await page.emulateMedia({colorScheme: "light"});
    assert.equal(await page.locator("html").getAttribute("data-mv-mode"), "dark");
    await resolved("dark");
    console.log(`${width}px: palettes, Light/Dark/device mode, preview, persistence, modal/grid and account isolation passed`);
    await context.close();
  }
} finally {
  await browser.close();
}
