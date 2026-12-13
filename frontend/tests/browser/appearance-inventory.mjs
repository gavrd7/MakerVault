// Read-only colour inventory against an isolated MakerVault with built assets.
// The output deliberately contains CSS classes and counts, not record text.
// See docs/development/appearance-colour-audit.md for how to triage it.
import assert from "node:assert/strict";
import { launchFormBrowser } from "./mobile-form-dialog.mjs";

const origin = new URL(process.env.MAKERVAULT_TEST_ORIGIN || "http://127.0.0.1:8876").origin;
assert.equal(new URL(origin).hostname, "127.0.0.1");
const session = process.env.MAKERVAULT_TEST_SESSION;
assert.ok(session, "A disposable account's session is required");
const playwright = await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE || "playwright-core");
const browser = await launchFormBrowser(playwright);
const report = [];
const probes = ["ocean", "plum", "forest", "ember", "graphite", "midnight"];

async function record(page, width, view) {
  const frames = page.frames().filter(frame => {
    try { return new URL(frame.url()).origin === origin; } catch { return false; }
  });
  for (const [index, frame] of frames.entries()) {
    const result = await frame.evaluate(({ probes, inner }) => {
      const root = document.documentElement;
      const previous = root.getAttribute("data-mv-palette");
      if (inner && !root.classList.contains("maker-embedded-account")) return null;
      const nodes = [root, ...document.querySelectorAll(inner ? ".account-main, .account-main *" : ".shell, .shell *, .modalBackdrop, .modalBackdrop *, .ag-popup, .ag-popup *")]
        .filter(el => el.getClientRects().length && getComputedStyle(el).visibility === "visible");
      const kinds = ["", "::before", "::after"];
      const transparent = value => !value || value === "transparent" || value === "rgba(0, 0, 0, 0)" || value === "none";
      const borders = ["Top", "Right", "Bottom", "Left"];
      const sample = (el, pseudo) => {
        const cs = getComputedStyle(el, pseudo || null);
        if (pseudo && /^(none|normal)$/.test(cs.content)) return {};
        const row = {};
        if (pseudo || el.matches("input, select, textarea, button, option, svg") || [...el.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim())) {
          row.ink = cs.color;
        }
        if (!transparent(cs.backgroundColor)) row.background = cs.backgroundColor;
        if (!transparent(cs.backgroundImage)) row.backgroundImage = cs.backgroundImage;
        for (const side of borders) {
          if (parseFloat(cs[`border${side}Width`]) > 0 && !transparent(cs[`border${side}Color`])) row[`border${side}`] = cs[`border${side}Color`];
        }
        if (parseFloat(cs.outlineWidth) > 0 && cs.outlineStyle !== "none") row.outline = cs.outlineColor;
        if (!transparent(cs.boxShadow)) row.shadow = cs.boxShadow;
        if (el.matches("input[type=range], input[type=checkbox], input[type=radio], progress")) row.accent = cs.accentColor;
        if (el instanceof SVGElement && !pseudo) {
          if (!transparent(cs.fill)) row.fill = cs.fill;
          if (!transparent(cs.stroke)) row.stroke = cs.stroke;
        }
        return row;
      };
      const snapshots = [];
      try {
        for (const palette of ["original", ...probes]) {
          root.setAttribute("data-mv-palette", palette);
          snapshots.push(nodes.map(el => kinds.map(pseudo => sample(el, pseudo))));
        }
      } finally {
        if (previous === null) root.removeAttribute("data-mv-palette");
        else root.setAttribute("data-mv-palette", previous);
      }
      const findings = new Map();
      let changed = 0;
      let unchanged = 0;
      for (const [i, el] of nodes.entries()) {
        const classNames = [...el.classList].filter(name => !/^ag-(?:theme-|l-d)/.test(name)).slice(0, 3);
        const selector = el.tagName.toLowerCase() + classNames.map(name => "." + name).join("");
        for (const [j, pseudo] of kinds.entries()) {
          const variants = snapshots.map(snapshot => snapshot[i][j]);
          const properties = new Set(variants.flatMap(snapshot => Object.keys(snapshot)));
          for (const property of properties) {
            const value = variants[0][property];
            if (variants.slice(1).some(snapshot => snapshot[property] !== value)) changed++;
            else {
              unchanged++;
              // Do not include embedded images, paths, request URLs or text.
              const reference = property === "backgroundImage" ? "[image or gradient]" : value;
              const row = [selector + pseudo, property, reference];
              const key = JSON.stringify(row);
              if (findings.has(key)) findings.get(key).instances++;
              else findings.set(key, { selector: row[0], property, original: reference, instances: 1 });
            }
          }
        }
      }
      return { nodes: nodes.length, changed, unchanged, findings: [...findings.values()] };
    }, { probes, inner: index > 0 });
    if (result) report.push({ width, view, document: index > 0 ? "embedded account" : "workspace", ...result });
  }
}

try {
  for (const width of [1440, 390]) {
    const context = await browser.newContext({ viewport: { width, height: 850 }, hasTouch: width < 500 });
    await context.addCookies([{ name: "sessionid", value: session, url: origin }]);
    await context.route("**/*", route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    const page = await context.newPage();
    await page.goto(origin);
    const nav = page.getByRole("navigation", { name: "Main navigation" });
    await nav.getByRole("button", { name: "Settings", exact: true }).waitFor();
    for (const section of ["Dashboard", "Search", "Board Catalogue", "Components", "Projects", "Inventory", "3D Printing", "MakerVault Slicer", "Model Library", "Files", "Interactive Wiring", "MakerTags", "Settings", "About"]) {
      const tab = nav.getByRole("button", { name: section, exact: true });
      if (await tab.isDisabled()) {
        report.push({ width, view: section, skipped: "Unavailable on this instance" });
        continue;
      }
      await tab.click();
      await page.getByRole("heading", { name: section, exact: true, level: 1 }).waitFor();
      if (section === "Settings") {
        const settingsTabs = page.locator(".settingsTabs [role=tab]");
        await settingsTabs.first().waitFor();
        for (const item of await settingsTabs.all()) {
          if (await item.isDisabled()) continue;
          const label = await item.locator("strong").textContent();
          await item.click();
          if (label === "User Account" || label === "Security") {
            const frame = page.locator("iframe.settingsAccountFrame");
            if (await frame.count()) await frame.first().contentFrame().locator(".maker-embedded-account .account-card").waitFor();
          }
          await record(page, width, `Settings: ${label}`);
        }
      } else {
        await record(page, width, section);
        const dialogAction = {
          "Board Catalogue": "Add from URL", Files: "Upload file",
          Projects: "Add project", Inventory: "Incoming stock",
        }[section];
        if (dialogAction) {
          const action = page.getByRole("button", { name: dialogAction, exact: true }).first();
          if (await action.count() && await action.isEnabled()) {
            await action.click();
            const modal = page.getByRole("dialog");
            await modal.waitFor();
            await record(page, width, `${section}: dialog`);
            await modal.getByRole("button", { name: "Close", exact: true }).click();
          }
        }
      }
    }
    const bell = page.getByRole("button", { name: /^Notifications, / });
    if (await bell.count()) {
      await bell.first().click();
      const dialog = page.getByRole("dialog", { name: "Notifications" });
      await dialog.waitFor();
      await record(page, width, "Notifications: dialog");
      await dialog.getByRole("button", { name: "Close", exact: true }).click();
    }
    await context.close();
  }
  console.log(JSON.stringify({ palettes: probes, report }, null, 2));
} finally {
  await browser.close();
}
