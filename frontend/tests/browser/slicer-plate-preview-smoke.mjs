import assert from "node:assert/strict";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {build, preview} from "vite";

const {chromium} = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const root = fileURLToPath(new URL("../../", import.meta.url));
const dir = await mkdtemp(join(tmpdir(), "mv-plate-preview-"));
const stl = "solid a\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 10 1\nendloop\nendfacet\nendsolid a\n";
let browser, server;
let resumeA;
const waitForA = new Promise(resolve => {resumeA = resolve;});
try {
  const config = {outDir: join(dir, "dist"),
    rollupOptions: {input: join(root, "tests/browser/slicer-plate-preview.html")}};
  await build({root, build: config, logLevel: "warn"});
  server = await preview({root, build: config, preview: {host: "127.0.0.1", port: 0}, logLevel: "silent"});
  browser = await chromium.launch({executablePath: process.env.MAKERVAULT_CHROMIUM,
    args: ["--no-sandbox", "--disable-dev-shm-usage", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"]});
  const page = await browser.newPage();
  const counts = {a: 0, b: 0};
  const errors = [];
  const workers = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("worker", worker => workers.push(worker.url()));
  await page.route("**/mesh/*.stl", async route => {
    const name = new URL(route.request().url()).pathname.split("/").at(-1)[0];
    counts[name]++;
    if (name === "a") await waitForA;
    await route.fulfill({contentType: "model/stl", body: stl});
  });
  await page.goto("http://127.0.0.1:" + server.httpServer.address().port + "/tests/browser/slicer-plate-preview.html");
  const chooser = page.getByLabel("Existing STL from Files");
  const add = page.getByRole("button", {name: "Add STL to plate", exact: true});
  await chooser.selectOption("a");
  await add.click();
  await page.waitForFunction(() => JSON.parse(document.querySelector("#fixture-state").textContent).count === 1);
  await add.click();
  await chooser.selectOption("b");
  await add.click();
  // B must complete while A is blocked, and A's second instance joins its load.
  await page.waitForFunction(() => {
    const state = JSON.parse(document.querySelector("#fixture-state").textContent);
    return state.count === 3 && state.issues?.filter(row => row.message.includes("loading")).length === 2;
  });
  resumeA();
  await page.waitForFunction(() => JSON.parse(document.querySelector("#fixture-state").textContent).issues?.length === 0);
  assert.deepEqual(counts, {a: 1, b: 1});
  assert.ok(workers.some(url => url.includes("slicerPlateMesh.worker")), workers);
  assert.deepEqual(errors, []);
  console.log("Plate preview: 3 instances, 2 source GETs, distinct worker decoding, all instances measured.");
} finally {
  resumeA();
  await browser?.close();
  await new Promise(resolve => server?.httpServer ? server.httpServer.close(resolve) : resolve());
  await rm(dir, {force: true, recursive: true});
}
