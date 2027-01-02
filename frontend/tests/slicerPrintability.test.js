import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "three";
import { inspectSupportRisk, supportSetting, printabilityAdvisories, supportRiskConfirmation } from "../src/components/slicerPrintability.js";

function box(w,h,d,x=0,y=0,z=0){
  const geometry=new THREE.BoxGeometry(w,h,d).toNonIndexed();
  geometry.translate(x,y,z+d/2);
  const result=geometry.getAttribute("position").array.slice();
  geometry.dispose();
  return result;
}
function combine(...arrays){
  return Float32Array.from(arrays.flatMap(a=>Array.from(a)));
}
const model={instance_id:"one",rotation_xyz_deg:[0,0],rotation_deg:0,scale_xyz_percent:[100,100,100],z_mm:0};

test("bed-contact cube does not warn; actual elevated surface does",()=>{
  const cube=box(10,10,10);
  assert.equal(inspectSupportRisk(cube,model).areaMm2,0);
  const raised=inspectSupportRisk(cube,{...model,z_mm:2});
  assert.equal(raised.raised,true);
  assert.equal(raised.areaMm2,100);
  const cantilever=combine(box(4,4,10),box(10,4,2,3,0,10));
  const risk=inspectSupportRisk(cantilever,model);
  assert.equal(risk.checked,true);
  assert.ok(risk.areaMm2>=40);
  assert.ok(risk.faces.length);
});

test("transformed and scaled mesh uses placed normals and excludes bed-contact",()=>{
  const shape=combine(box(4,4,10),box(10,4,2,3,0,10));
  const tilted=inspectSupportRisk(shape,{...model,rotation_xyz_deg:[90,0]});
  assert.ok(tilted.checked);
  assert.equal(tilted.areaMm2,0);
  const scaled=inspectSupportRisk(shape,{...model,scale_xyz_percent:[200,100,100]});
  assert.equal(scaled.areaMm2,80);
});

test("advisory asks only when supports aren't explicitly enabled; never a placement error",()=>{
  const rows=[{id:"one",label:"Test model",areaMm2:30,raised:false}];
  const disabled=printabilityAdvisories(rows,[model],supportSetting("0"));
  const enabled=printabilityAdvisories(rows,[model],supportSetting("1"));
  const signature=JSON.stringify([model]);
  assert.match(supportRiskConfirmation({signature,advisories:disabled},[model]),/Slice anyway/);
  assert.equal(supportRiskConfirmation({signature,advisories:enabled},[model]),"");
  assert.equal(supportRiskConfirmation({signature,advisories:disabled},[{...model,z_mm:3}]),"");
  assert.equal(printabilityAdvisories(rows,[{...model,process_overrides:{enable_support:"1"}}],"disabled")[0].confirm,false);
  assert.equal(inspectSupportRisk(new Float32Array(9*200001),model).checked,false);
});

test("normal Quick/Prepare/Cura paths use advisory separately from existing hard placement validation",async()=>{
  const fs=await import("node:fs");
  const src=name=>fs.readFileSync(new URL("../src/components/"+name,import.meta.url),"utf8");
  const workbench=src("SlicerWorkbench.jsx");
  assert.match(workbench,/if\(sliceNow&&!confirmSupportRisk\(\)\)return/);
  assert.match(workbench,/if\(start&&!confirmSupportRisk\(\)\)return/);
  assert.match(workbench,/if\(!draftOnly&&!confirmSupportRisk\(\)\)return/);
  assert.match(workbench,/if \(sliceNow && mode!=="all" && unresolvedPlateIssues\)/);
  const review=src("PrinterStartGcodeModal.jsx");
  assert.match(review,/data\.printability/);
  assert.match(review,/PRINTABILITY ADVISORY: Possible disconnected extrusion/);
  assert.match(review,/Continue\?/);
});
