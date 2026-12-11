/** Test only: use production plate renderer and proxy only its signed artwork GET. */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {build, preview} from "vite";

const {chromium} = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const live = JSON.parse(readFileSync(0, "utf8"));
assert.match(live.origin, /^http:\/\/127\.0\.0\.1:[1-9]\d*$/);
const root = fileURLToPath(new URL("../../", import.meta.url));
const cacheDir = await mkdtemp(join(tmpdir(), "mv-cura-artwork-vite-"));
const path = "/api/printing/slicer/official-cura-artwork/";
let browser, server;
try {
  // Build the isolated fixture first; the dev optimizer may otherwise
  // invalidate module URLs while Chromium is loading the plate renderer.
  const buildOptions = {outDir: join(cacheDir, "dist"),
    rollupOptions: {input: join(root, "tests/browser/cura-artwork.html")}};
  await build({root, build: buildOptions, logLevel: "warn"});
  server = await preview({root, build: buildOptions,
    preview: {host: "127.0.0.1", port: 0, proxy: {[path]: live.origin}}, logLevel: "warn"});
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  for (const [machine, valid, dimensions] of [
    ["ultimaker_s5", true, [3300, 256]],
    ["ankermake_m5c", true, [945, 1017]],
    ["creality_ender3", false, null],
  ]) {
    browser = await chromium.launch({
      executablePath: process.env.MAKERVAULT_CHROMIUM,
      args: ["--no-sandbox", "--disable-dev-shm-usage", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
    });
    const context = await browser.newContext({viewport: {width: 1100, height: 900}, serviceWorkers: "block"});
    await context.addCookies([{name: live.cookie[0], value: live.cookie[1], url: origin, httpOnly: true}]);
    // Observe the real canvas draw operations, not just the fallback status text.
    await context.addInitScript(() => {
      const witness = window.artworkWitness = {native: [], procedural: []};
      const proto = CanvasRenderingContext2D.prototype;
      const draw = proto.drawImage;
      proto.drawImage = function (image, ...args) {
        const result = draw.call(this, image, ...args);
        if (this.canvas.width === 2048 && image instanceof HTMLImageElement && image.src.startsWith("blob:"))
          witness.native.push([image.naturalWidth, image.naturalHeight]);
        return result;
      };
      const text = proto.fillText;
      proto.fillText = function (label, ...args) {
        const result = text.call(this, label, ...args);
        if (this.canvas.width === 2048 && ["Maker", "Vault"].includes(label)) witness.procedural.push(label);
        return result;
      };
    });
    const page = await context.newPage();
    page.setDefaultTimeout(25_000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/*", async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== origin || request.method() !== "GET" ||
          (url.pathname.startsWith("/api/") && url.pathname !== path)) return route.abort();
      return route.continue();
    });
    console.log(`Checking signed Cura artwork for ${machine}`);
    const result = page.waitForResponse(r => {
      const u = new URL(r.url());
      return u.pathname === path && u.searchParams.get("machine") === machine;
    });
    await page.goto(origin + "/tests/browser/cura-artwork.html?machine=" + machine, {waitUntil: "domcontentloaded"});
    const response = await result;
    assert.equal(response.status(), valid ? 200 : 404);
    if (valid) {
      assert.match(response.headers()["cache-control"], /^private,/);
      assert.equal(response.headers()["content-type"], "image/png");
      await page.getByText(/Native artwork: Official signed Cura 5\.14\.0/).waitFor();
      const draws = await page.evaluate(() => window.artworkWitness.native);
      assert.ok(draws.some(([width, height]) => width === dimensions[0] && height === dimensions[1]));
    } else {
      await page.getByText("Official artwork is unavailable; displaying the MakerVault plate.").waitFor();
      await page.waitForFunction(() => ["Maker", "Vault"].every(part => window.artworkWitness.procedural.includes(part)));
      assert.deepEqual(await page.evaluate(() => window.artworkWitness.native), []);
    }
    assert.deepEqual(errors, []);
    console.log(`Signed Cura ${machine}: ${valid ? "native canvas pixels" : "procedural MakerVault canvas"} rendered`);
    await context.close();
    await browser.close();
    browser = undefined;
  }
} finally {
  await browser?.close();
  await server?.close();
  await rm(cacheDir, {recursive: true, force: true});
}
