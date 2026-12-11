// Local Chromium witness for the Inventory entry point, with isolated API fixtures.
import assert from "node:assert/strict";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {createServer} from "vite";

import {assertMobileFormScroll, launchFormBrowser} from "./mobile-form-dialog.mjs";

const playwright = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const root = fileURLToPath(new URL("../../", import.meta.url));
const cacheDir = await mkdtemp(join(tmpdir(), "mv-incoming-ui-"));
const server = await createServer({root, cacheDir, configLoader: "runner", server: {host: "127.0.0.1", port: 0}});
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  const base = "/api/inventory/orders/";
  browser = await launchFormBrowser(playwright);
  for (const width of [1440, 390, 320]) {
    const page = await browser.newPage({viewport: {width, height: 850}, hasTouch: width < 500, isMobile: width < 500});
    const browserErrors = [];
    page.on("pageerror", error => browserErrors.push(error.message));
    let order, receiptAttempts = 0, confirmed, returned;
    const guided = [];
    await page.route("**/*", route => {
      const path = new URL(route.request().url());
      if (path.origin !== origin) return route.abort();
      const method = route.request().method();
      if (path.pathname === base && method === "GET") return route.fulfill({json: {rows: [], has_next: false, tracking_couriers: ["Royal Mail"]}});
      if (path.pathname === base && method === "POST") {
        const body = route.request().postDataJSON();
        assert.equal(body.lines[0].item_type, "other");
        assert.equal(body.lines[0].quantity, "3");
        assert.equal(body.tracking_courier, "Royal Mail");
        assert.equal(body.tracking_number, "AB012345678GB");
        order = {...body, id: "order", state: "ordered", tracking_url: "https://www.royalmail.com/track-your-item", total: "3.7500", incoming_quantity: 6,
          received_quantity: 0, returned_quantity: 0, movements: [],
          lines: body.lines.map((line, i) => ({...line, id: 7 + i, incoming_quantity: Number(line.quantity), quantity: Number(line.quantity)}))};
        return route.fulfill({json: {order}});
      }
      if (path.pathname === `${base}order/` && method === "GET") return route.fulfill({json: {order}});
      if (path.pathname === `${base}order/invoice/`) {
        if (method === "POST") {
          assert.match(route.request().headers()["content-type"], /^multipart\/form-data/);
          assert.match(route.request().postData(), /filename="invoice.pdf"/);
          order = {...order, invoice: {id: "invoice", name: "invoice.pdf", url: "/media/private/test.blob", project_id: null}};
          return route.fulfill({json: {order}});
        }
        assert.equal(method, "DELETE");
        order = {...order, invoice: null};
        return route.fulfill({json: {order}});
      }
      if (path.pathname === `${base}order/cancel/` && method === "POST") {
        assert.deepEqual(route.request().postDataJSON(), {line_id: 7});
        order = {...order, incoming_quantity: 3, cancelled_quantity: 2,
          lines: order.lines.map(line => line.id === 7 ? {...line, incoming_quantity: 0, cancelled_quantity: 2} : line)};
        return route.fulfill({json: {order}});
      }
      if (path.pathname === `${base}order/move/`) {
        const body = route.request().postDataJSON();
        if (body.action === "receive" && body.line_id !== 7) {
          const line = order.lines.find(row => row.id === body.line_id);
          assert.equal(body.quantity, line.incoming_quantity);
          assert.equal(body.location, "Bench drawer");
          guided.push(body.line_id);
          const movement = {id: 2 + guided.length, request_id: body.request_id, action: "receive",
            quantity: body.quantity, line_id: body.line_id, occurred_on: body.date, inventory: []};
          const remaining = order.incoming_quantity - body.quantity;
          order = {...order, incoming_quantity: remaining, received_quantity: order.received_quantity + body.quantity,
            state: remaining ? "partially_received" : "cancelled",
            lines: order.lines.map(row => row.id === line.id ? {...row, incoming_quantity: 0, received_quantity: body.quantity} : row),
            movements: [...order.movements, movement]};
          return route.fulfill({json: {order, movement}});
        }
        if (body.action === "receive") {
          receiptAttempts++;
          assert.equal(body.quantity, 1);
          assert.equal(body.location, "");
          assert.match(body.request_id, /^[0-9a-f-]{36}$/);
          if (receiptAttempts === 1) {
            confirmed = body.request_id;
            return route.fulfill({status: 503, json: {error: "Connection interrupted"}});
          }
          assert.equal(body.request_id, confirmed, "unmodified retry reuses its receipt request ID");
          const movement = {id: 1, request_id: body.request_id, action: "receive", quantity: 1, line_id: 7,
            occurred_on: body.date, inventory: [{id: 101, inventory_id: "stock1", quantity: 1, label: "OTH-0001"}]};
          order = {...order, state: "partially_received", incoming_quantity: 5, received_quantity: 1,
            lines: [{...order.lines[0], incoming_quantity: 2, received_quantity: 1}, ...order.lines.slice(1)], movements: [movement]};
          return route.fulfill({json: {order, movement}});
        }
        assert.equal(body.action, "return");
        assert.equal(body.receipt_delta_id, 101);
        assert.notEqual(body.request_id, confirmed);
        returned = true;
        const movement = {id: 2, request_id: body.request_id, action: "return", quantity: 1, line_id: 7, occurred_on: body.date,
          inventory: [{id: 102, inventory_id: "stock1", quantity: 1, label: "OTH-0001", receipt_delta_id: 101}]};
        order = {...order, returned_quantity: 1, movements: [...order.movements, movement]};
        return route.fulfill({json: {order, movement}});
      }
      if (path.pathname === "/api/inventory/") return route.fulfill({json: {rows: [{
        id: "stock1", inventory_id: "OTH-0001", name: "A workshop part", item_type: "other", status: returned ? "retired" : "available",
        quantity: returned ? 0 : 1, available_quantity: returned ? 0 : 1,
      }]}});
      return route.continue();
    });
    await page.goto(origin + "/tests/browser/incoming-orders.html");
    await page.getByRole("button", {name: "Incoming stock", exact: true}).click();
    await page.getByRole("button", {name: "New stock order"}).click();
    await assertMobileFormScroll(page, "New stock order");
    await page.getByLabel("Supplier", {exact: true}).fill("Workshop supplier");
    await page.getByLabel("Courier (optional)", {exact: true}).fill("Royal Mail");
    await page.getByLabel("Tracking number (optional)", {exact: true}).fill("AB012345678GB");
    await page.getByRole("combobox", {name: "Item type", exact: true}).selectOption("other");
    await page.getByLabel("Item name", {exact: true}).fill("A workshop part");
    await page.getByLabel("Quantity", {exact: true}).fill("3");
    await page.getByLabel("Unit price", {exact: true}).fill("1.2500");
    for (const [index, name, count] of [[1, "Washers", "2"], [2, "Clips", "1"]]) {
      await page.getByRole("button", {name: "Add order line"}).click();
      await page.getByRole("combobox", {name: "Item type", exact: true}).nth(index).selectOption("other");
      await page.getByLabel("Item name", {exact: true}).nth(index).fill(name);
      await page.getByLabel("Quantity", {exact: true}).nth(index).fill(count);
    }
    await page.getByRole("button", {name: "Save stock order"}).click();
    await page.getByText("6 incoming · 0 received · 0 returned").waitFor();
    const tracking = page.getByRole("link", {name: "Open courier tracking"});
    assert.equal(await tracking.getAttribute("href"), "https://www.royalmail.com/track-your-item");
    assert.equal(await tracking.getAttribute("target"), "_blank");
    assert.ok(await tracking.evaluate(el => el.classList.contains("buttonLink")));
    assert.ok((await tracking.boundingBox()).height >= 44);
    await page.getByText("Tracking: Royal Mail AB012345678GB").waitFor();
    await page.getByRole("button", {name: "Mark as received: A workshop part"}).click();
    await assertMobileFormScroll(page, "Receive stock");
    assert.equal(await page.getByLabel("Receive into").locator("option:checked").textContent(), "Inventory");
    assert.equal(await page.getByLabel("Storage location (optional)", {exact: true}).inputValue(), "");
    await page.getByRole("button", {name: "Confirm receipt"}).click();
    await page.getByRole("alert").filter({hasText: "Connection interrupted"}).waitFor();
    await page.getByRole("button", {name: "Back to orders"}).click();
    const card = page.locator(".incomingOrderRows .incomingOrderLine").first();
    const actions = card.getByRole("button");
    assert.deepEqual(await actions.allTextContents(), ["Review", "Receive", "Cancel"]);
    const boxes = await Promise.all((await actions.all()).map(button => button.boundingBox()));
    const bounds = await card.boundingBox();
    assert.ok(boxes.every(box => Math.abs(box.y - boxes[0].y) <= 1 &&
      box.x >= bounds.x && box.x + box.width <= bounds.x + bounds.width), "order shortcuts fit side by side");
    if (width < 700) assert.ok(boxes.every(box => box.height >= 44 && box.width >= 44), "shortcuts remain easy to tap");
    await page.getByRole("button", {name: "Receive order: Workshop supplier"}).click();
    await page.getByRole("button", {name: "Retry same movement"}).click();
    await page.getByText("5 incoming · 1 received · 0 returned").waitFor();
    await page.getByRole("button", {name: "Return from OTH-0001"}).click();
    await page.getByRole("button", {name: "Confirm return"}).click();
    await page.getByText("5 incoming · 1 received · 1 returned").waitFor();
    assert.equal(receiptAttempts, 2);
    assert.equal(returned, true);
    const first = await page.locator(".incomingOrderLine").nth(0).boundingBox();
    const second = await page.locator(".incomingOrderLine").nth(1).boundingBox();
    assert.ok(second.y - (first.y + first.height) >= 8);
    await page.getByRole("button", {name: "Mark order as cancelled"}).waitFor();
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", {name: "Mark as cancelled: A workshop part"}).click();
    await page.getByText("3 incoming · 1 received · 1 returned · 2 cancelled").waitFor();
    assert.equal(await page.getByRole("button", {name: "Mark as received: A workshop part"}).count(), 0);
    await page.getByRole("button", {name: "Mark order as received", exact: true}).waitFor();
    await page.getByRole("button", {name: "Back", exact: true}).click();
    page.once("dialog", dialog => dialog.dismiss());
    await page.getByRole("button", {name: "Cancel order: Workshop supplier"}).click();
    await page.getByRole("button", {name: "Receive order: Workshop supplier"}).click();
    for (const [name, quantity] of [["Washers", "2"], ["Clips", "1"]]) {
      await page.getByText(new RegExp(name + " · .*still incoming")).waitFor();
      assert.equal(await page.getByLabel("Quantity", {exact: true}).inputValue(), quantity);
      await page.getByLabel("Storage location (optional)", {exact: true}).fill("Bench drawer");
      await page.getByRole("button", {name: "Confirm receipt"}).click();
    }
    assert.deepEqual(guided, [8, 9]);
    await page.getByText("0 incoming · 4 received · 1 returned · 2 cancelled").waitFor();
    await page.getByLabel("Invoice file").setInputFiles({
      name: "invoice.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4"),
    });
    await page.getByRole("button", {name: "Upload invoice"}).click();
    assert.equal(await page.getByRole("link", {name: "invoice.pdf"}).getAttribute("href"), "/media/private/test.blob");
    const unlink = page.getByRole("button", {name: "Unlink invoice"});
    const replace = page.getByRole("button", {name: "Replace invoice link"});
    await replace.waitFor();
    const [unlinkBox, replaceBox] = await Promise.all([unlink.boundingBox(), replace.boundingBox()]);
    assert.ok(Math.abs(unlinkBox.y - replaceBox.y) <= 1, "invoice actions align on one row");
    assert.ok(unlinkBox.x + unlinkBox.width < replaceBox.x);
    assert.ok(unlinkBox.height >= 44 && replaceBox.height >= 44, "invoice actions retain touch targets");
    await unlink.click();
    await page.getByText("No invoice attached.", {exact: true}).waitFor();
    const dialog = await page.getByRole("dialog", {name: "Stock order"}).boundingBox();
    assert.ok(dialog.x >= 0 && dialog.x + dialog.width <= width);
    assert.deepEqual(browserErrors, []);
    await page.close();
    console.log(`Passed order creation, idempotent receipt retry and return at ${width}px`);
  }
} finally {
  await browser?.close();
  await server.close();
  await rm(cacheDir, {force: true, recursive: true});
}
