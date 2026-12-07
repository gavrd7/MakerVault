import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { recommendedSlicerEngines } from "../src/components/slicerEngineRecommendations.js";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("recommends the native vendor engine for known registered printers", () => {
  const examples = [
    [{ manufacturer: "Creality", model: "K2", name: "Workshop K2" }, "crealityprint"],
    [{ manufacturer: "Creality", model: "K1" }, "crealityprint"],
    [{ manufacturer: "Snapmaker", model: "U1" }, "snapmakerorca"],
    [{ manufacturer: "Anycubic", model: "Kobra X" }, "anycubicslicernext"],
    [{ manufacturer: "Anycubic", model: "Kobra S1" }, "anycubicslicernext"],
    [{ name: "Anycubic Kobra 3" }, "anycubicslicernext"],
    [{ manufacturer: "Elegoo", model: "Centauri Carbon 2" }, "elegooslicer"],
    [{ brand: "Prusa", model: "XL" }, "prusaslicer"],
    [{ manufacturer: "Bambu Lab", model: "P1S" }, "bambustudio"],
    [{ name: "Snapmaker U1" }, "snapmakerorca"],
    [{ name: "Elegoo Centauri Carbon 2" }, "elegooslicer"],
  ];
  for (const [printer, engine] of examples) {
    assert.deepEqual(recommendedSlicerEngines(printer), [engine],
      JSON.stringify(printer));
  }
});

test("does not invent recommendations from unknown or contradictory identities", () => {
  for (const printer of [null, {}, { name: "Workshop Printer" },
    { model: "U1" }, { model: "K2" },
    { manufacturer: "Creality", model: "U1" },
    { manufacturer: "Snapmaker", model: "K2" },
    { manufacturer: "Anycubic", model: "K2" },
    { manufacturer: "Creality", model: "Kobra X" }]) {
    assert.deepEqual(recommendedSlicerEngines(printer), []);
  }
  assert.deepEqual(
    recommendedSlicerEngines({ manufacturer: "Elegoo", model: "Neptune 4" }),
    ["elegooslicer"]
  );
});

test("recommendation is an unobtrusive advisory on existing engine cards", () => {
  const widget = fs.readFileSync(path.join(frontend, "src/components/SlicerEngineChoices.jsx"), "utf8");
  const workbench = fs.readFileSync(path.join(frontend, "src/components/SlicerWorkbench.jsx"), "utf8");
  const css = fs.readFileSync(path.join(frontend, "src/styles.css"), "utf8");
  assert.match(widget, /recommendedSlicerEngines\(printer\)/);
  assert.match(widget, /slicerEngineRecommended/);
  assert.match(widget, /Recommended for your printer/);
  assert.match(css, /\.slicerEngineChoiceText \.slicerEngineRecommended\{[^}]*font-style:italic/);
  assert.match(workbench, /printer=\{selectedPrinter \|\|/);
  assert.match(widget, /onChange=\{\(\) => onSelect\?\.\(engine\.key\)\}/);
});
