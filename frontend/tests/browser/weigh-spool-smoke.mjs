// Run against the Vite dev server and an installed Playwright browser, never against production.
import assert from "node:assert/strict";
import { launchFormBrowser } from "./mobile-form-dialog.mjs";

const origin = new URL(process.env.MAKERVAULT_TEST_ORIGIN || "http://127.0.0.1:5173").origin;
assert.equal(new URL(origin).hostname, "127.0.0.1");
const playwright = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const browser = await launchFormBrowser(playwright);
try {
  for (const width of [320, 1440]) {
    const page = await browser.newPage({ viewport: {width, height: 760}, hasTouch: width < 500 });
    let item, outcome = "pending", actionCalls = [];
    await page.route("**/api/account/connected-devices/", route => route.fulfill({json: {rows: [
      {id: "offline", name: "Other station", device_type: "filament_scale", online: false},
      {id: "nearby", name: "Desk station", device_type: "filament_scale", online: true, scopes: ["spools:weight"], capabilities: ["weigh_requests"]},
    ]}}));
    await page.route("**/api/account/weigh-requests/**", route => {
      const request = route.request();
      if (request.method() === "POST") {
        const body = request.postDataJSON();
        if (body.action) {
          actionCalls.push(body);
          outcome = body.action === "confirm" ? "confirmed" : "cancelled";
        } else {
          assert.equal(body.device_id, "nearby");
          assert.equal(body.spool_id, "test-spool");
          assert.match(body.request_id, /^[0-9a-f-]{36}$/);
          item = {id: body.request_id, device_id: "nearby", expires_at: new Date(Date.now() + 60000).toISOString()};
          outcome = "pending";
        }
      }
      const measurement = { gross_weight_g: "784", net_weight_g: "560", tare_weight_g: "224", previous_spool_weight_g: "620" };
      return route.fulfill({json:{request:{
        ...item, status: outcome,
        preview_id: outcome === "ready" ? "fixture-preview" : null,
        preview: outcome === "ready" ? measurement : null,
        measurement: outcome === "confirmed" ? measurement : null,
      }}});
    });
    await page.goto(origin + "/tests/browser/weigh-spool.html");
    const openButton = page.getByRole("button", {name: "Weigh spool", exact: true});
    const modal = page.getByRole("dialog", {name: /Weigh spool/});
    await openButton.click();
    await modal.getByRole("button", {name: "Send weighing request"}).click();
    await modal.getByText(/waiting for the station/i).waitFor();
    assert.equal(await modal.getByRole("button", {name: "Confirm weight update"}).count(), 0);
    outcome = "accepted";
    await modal.getByText(/place this spool/i).waitFor();
    await modal.getByRole("button", {name: "Close", exact: true}).click();
    await openButton.click();
    outcome = "ready";
    await modal.getByText("560 g", {exact: true}).waitFor();
    assert.equal(await page.getByText("Updates: 0").count(), 1);
    assert.equal(await modal.evaluate(el => el.scrollWidth <= el.clientWidth + 1), true);
    await modal.getByRole("button", {name: "Confirm weight update"}).click();
    await modal.getByText(/measurement saved/i).waitFor();
    assert.deepEqual(actionCalls[0], {action: "confirm", preview_id: "fixture-preview"});
    await page.getByText("Updates: 1").waitFor();
    await modal.getByRole("button", {name: "Close", exact: true}).first().click();
    await openButton.click();
    await modal.getByRole("button", {name: "Send weighing request"}).click();
    await modal.getByRole("button", {name: "Cancel weighing"}).click();
    await modal.getByText(/request cancelled/i).waitFor();
    assert.deepEqual(actionCalls[1], {action: "cancel"});
    await page.close();
  }
} finally {
  await browser.close();
}
