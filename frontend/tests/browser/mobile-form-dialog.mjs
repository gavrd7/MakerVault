import assert from "node:assert/strict";

// A short phone viewport forces the real form to overflow. Check that a user
// scroll moves the form rather than the page or the dialog's close button.
export async function assertMobileFormScroll(page, name) {
  const viewport = page.viewportSize();
  if (viewport.width > 620) return;
  await page.setViewportSize({...viewport, height: 360});
  const dialog = page.getByRole("dialog", {name, exact: true});
  await dialog.waitFor();
  const body = dialog.locator(".modalBody");
  const head = dialog.locator(".modalHead");
  const backdrop = dialog.locator("..");
  const header = await head.boundingBox();
  const scrollArea = await body.boundingBox();
  const originalPageScroll = await page.evaluate(() => window.scrollY);
  assert.ok(header.y >= 0 && header.y < 25, `${name}: opens near the top`);
  assert.ok(scrollArea.y + scrollArea.height <= 360, `${name}: body fits in the viewport`);
  await body.evaluate(el => { el.scrollTop = 0; });
  assert.ok(await body.evaluate(el => el.scrollHeight > el.clientHeight), `${name}: fixture overflows`);
  const x = Math.round(scrollArea.x + scrollArea.width / 2);
  if (process.env.MAKERVAULT_BROWSER === "webkit") {
    // Playwright mobile WebKit exposes no synthetic swipe or wheel input.
    await body.evaluate(el => el.scrollBy(0, 320));
  } else {
    const touch = await page.context().newCDPSession(page);
    try {
      const start = Math.round(scrollArea.y + scrollArea.height - 12);
      const distance = Math.min(180, Math.round(scrollArea.height - 24));
      await touch.send("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x, y: start}]});
      for (let step = 1; step <= 8; step++) {
        await touch.send("Input.dispatchTouchEvent", {
          type: "touchMove", touchPoints: [{x, y: Math.round(start - distance * step / 8)}],
        });
      }
      await touch.send("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
    } finally {
      await touch.detach();
    }
  }
  await page.waitForFunction(label => [...document.querySelectorAll('[role="dialog"]')]
    .some(el => el.getAttribute("aria-label") === label && el.querySelector(".modalBody").scrollTop > 0), name);
  assert.equal((await head.boundingBox()).y, header.y);
  assert.equal(await backdrop.evaluate(el => el.scrollTop), 0);
  assert.equal(await page.evaluate(() => window.scrollY), originalPageScroll);
  await page.setViewportSize(viewport);
  await body.evaluate(el => { el.scrollTop = 0; });
}

export async function launchFormBrowser(playwright) {
  return process.env.MAKERVAULT_BROWSER === "webkit"
    ? playwright.webkit.launch({headless: true})
    : playwright.chromium.launch({headless: true, executablePath: process.env.MAKERVAULT_CHROMIUM, args: ["--no-sandbox"]});
}
