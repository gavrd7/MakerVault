import test from "node:test";
import assert from "node:assert/strict";
import {curaCataloguePrinterImage} from "../src/components/slicerPrinterCatalogueImage.js";

const cover = (id, manufacturer, name, image = "/" + id + ".png") =>
  ({id, manufacturer, name, display_name: manufacturer + " " + name, image});
const ender = cover("ender", "Creality", "Ender-3");
const v2 = cover("v2", "Creality", "Ender-3 V2");
const max = cover("max", "Creality", "K1 Max");
const s5 = cover("s5", "UltiMaker", "S5");
const kobra = cover("kobra", "Anycubic", "Kobra");
const resources = [v2, max, s5, ender, kobra];

test("signed models reuse exact shared printer covers across manufacturers", () => {
  for (const [machine, row] of [["creality_ender3",ender], ["ultimaker_s5",s5], ["anycubic_kobra",kobra]]) {
    assert.deepEqual(curaCataloguePrinterImage({machine}, resources), {url:row.image, alt:row.display_name});
  }
});

test("selects a matching owned variant for an official shared definition", () => {
  const recipe = {machine:"creality_ender3", printerLabel:"Creality Ender-3 / Ender-3 V2"};
  assert.equal(curaCataloguePrinterImage(recipe, resources, v2).url, v2.image);
  assert.equal(curaCataloguePrinterImage(recipe, resources, max).url, ender.image);
});

test("no neighbouring SKU, ambiguous cover, or image from an unrelated owned printer", () => {
  assert.equal(curaCataloguePrinterImage({machine:"creality_k1", printerLabel:"Creality K1"}, resources, max), null);
  assert.equal(curaCataloguePrinterImage({machine:"creality_ender3"}, [ender, {...ender,id:"duplicate"}]), null);
  assert.equal(curaCataloguePrinterImage({machine:"ultimaker_s5"}, [{...s5,image:""}]), null);
});
