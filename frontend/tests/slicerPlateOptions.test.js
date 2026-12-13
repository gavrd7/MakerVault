import test from "node:test";
import assert from "node:assert/strict";
import {ORCA_PLATE_TYPES,plateOptions,workbenchPlate,bedSliceBlock} from "../src/components/slicerPlateOptions.js";

test("imported Orca profile controls available plate illustrations",()=>{
  const plates=plateOptions("orcaslicer",{
    default:"textured_pei",
    supported:["textured_pei","high_temp"],
  });
  assert.deepEqual(plates.map(([key])=>key),["high_temp","textured_pei"]);
  assert.equal(plates.find(([key])=>key==="textured_pei")[1],"Textured PEI Plate");
  assert.equal(ORCA_PLATE_TYPES.length,7);
});

test("unknown or unrelated engines do not claim support for every plate",()=>{
  assert.deepEqual(plateOptions("orcaslicer",null).map(([key])=>key),["default"]);
  assert.deepEqual(plateOptions("cura",{
    supported:["cool","textured_pei"],
  }).map(([key])=>key),["default"]);
  assert.deepEqual(plateOptions("orcaslicer",{
    supported:[],
  }).map(([key])=>key),["cool","engineering","high_temp","textured_pei","textured_cool","supertack"]);
});

test("Creality Print native profile offers bed surfaces from resolved capabilities",()=>{
  const plates=plateOptions("crealityprint",{
    default:null,
    supported:["engineering","textured_pei","supertack"],
  });
  assert.deepEqual(plates.map(([key])=>key),
    ["engineering","textured_pei","supertack"]);
  assert.deepEqual(plateOptions("crealityprint",null).map(([key])=>key),["default"]);
  assert.deepEqual(plateOptions("crealityprint",{supported:[]}).map(([key])=>key),["default"]);
});

test("Bambu Studio uses the same profile-scoped bed selector as Orca and Creality",()=>{
  const plates=plateOptions("bambustudio",{
    default:null, supported:["cool","high_temp","textured_pei"],
  });
  assert.deepEqual(plates.map(([key])=>key),["cool","high_temp","textured_pei"]);
  assert.deepEqual(plateOptions("bambustudio",null).map(([key])=>key),["default"]);
});

test("Anycubic native plate choices honor the imported machine without inventing surfaces",()=>{
  assert.deepEqual(plateOptions("anycubicslicernext",null).map(([key])=>key),["default"]);
  assert.deepEqual(plateOptions("anycubicslicernext",{
    default:"textured_pei",
    supported:["textured_pei","engineering"],
  }).map(([key])=>key),["engineering","textured_pei"]);
  assert.deepEqual(plateOptions("anycubicslicernext",{
    supported:[],
  }).map(([key])=>key),["cool","engineering","high_temp","textured_pei","textured_cool","supertack"]);
});


test("six named-bed engines choose the current profile default even when it is not textured PEI", () => {
  for (const engine of ["orcaslicer", "crealityprint", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"]) {
    const options = {default: "high_temp", supported: ["high_temp", "textured_pei"]};
    assert.equal(workbenchPlate(engine, options), "high_temp", engine);
    assert.equal(workbenchPlate(engine, options, "textured_pei"), "textured_pei", engine);
    assert.equal(workbenchPlate(engine, {...options, supported: ["high_temp"]}, "textured_pei"), "high_temp", engine);
    assert.equal(workbenchPlate(engine, {default: "textured_pei", supported: ["textured_pei"]}), "textured_pei", engine);
  }
});

test("unknown, unavailable and engine-owned beds do not guess a textured default", () => {
  const unknown = {supported: [], excluded: ["cool"], default: null};
  assert.equal(workbenchPlate("snapmakerorca", unknown), "default");
  assert.equal(workbenchPlate("snapmakerorca", unknown, "cool"), "default");
  assert.equal(workbenchPlate("snapmakerorca", unknown, "textured_pei"), "textured_pei");
  assert.equal(workbenchPlate("anycubicslicernext", {...unknown, default_source: "unavailable"}, "textured_pei"), "default");
  for (const engine of ["cura", "prusaslicer"]) {
    assert.equal(workbenchPlate(engine, {default:"textured_pei", supported:["textured_pei"]}, "textured_pei"), "default");
  }
});

test("slicing waits for a declared or explicitly chosen fitted bed on named-bed engines", () => {
  for (const engine of ["orcaslicer", "crealityprint", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"]) {
    const values = {engine, hasPrinterProfile: true, selectedPlate: "default",
      bedTypes: {default: null, supported:["high_temp","textured_pei"]}};
    assert.match(bedSliceBlock({...values, inspecting:true}), /Checking/);
    assert.match(bedSliceBlock(values), /Choose the fitted build plate/);
    assert.match(bedSliceBlock({...values, bedTypes: null}), /could not be verified/);
    assert.equal(bedSliceBlock({...values, selectedPlate:"high_temp"}), "");
    assert.match(bedSliceBlock({...values, selectedPlate:"cool"}), /Choose the fitted build plate/);
    assert.equal(bedSliceBlock({...values, hasPrinterProfile: false}), "");
  }
  assert.equal(bedSliceBlock({engine:"cura", hasPrinterProfile:true}), "");
  assert.equal(bedSliceBlock({engine:"prusaslicer", hasPrinterProfile:true}), "");
});
