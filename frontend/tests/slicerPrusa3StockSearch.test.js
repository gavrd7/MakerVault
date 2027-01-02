import test from "node:test";
import assert from "node:assert/strict";
import {isPrusa3Stock, stockSearchParams,stockSearchNeedsPrinter} from "../src/components/slicerPrusa3StockSearch.js";
const base = {version:"3.0.0-beta1",vendor:"stock", model:"Prusa MK4S MMU3 0.4"};
test("only the reviewed beta uses exact stock reference browsing",()=>{
  assert.equal(isPrusa3Stock("prusaslicer","3.0.0-beta1"),true);
  assert.equal(isPrusa3Stock("prusaslicer","2.9.8"),false);
  assert.equal(isPrusa3Stock("prusaslicer","3.0.0-beta2"),false);
  assert.equal(isPrusa3Stock("orcaslicer","3.0.0-beta1"),false);
});
test("process and filament requests require the native printer name, independent of keyword",()=>{
  for(const kind of ["process","filament"]){
    assert.equal(stockSearchNeedsPrinter(kind),true);
    assert.throws(()=>stockSearchParams({...base,kind,model:"",query:"PLA"}),/Choose the stock printer/);
    const p=stockSearchParams({...base,kind,query:" PLA "});
    assert.equal(p.get("model"),base.model);
    assert.equal(p.get("q"),"PLA");
    assert.equal(p.has("unified_filaments"),false);
    assert.equal(p.has("brand"),false);
  }
});
test("printer search can browse every stock model without a filter",()=>{
  const p=stockSearchParams({...base,kind:"printer",model:"",query:""});
  assert.equal(p.has("model"),false);
  assert.equal(p.get("q"),"");
  assert.throws(()=>stockSearchParams({...base,kind:"printer",query:"x".repeat(81)}),/80 characters/);
});

test("stock beta permits unchanged centred model and blocks unsupported drafts before slicing", async()=>{
  const {stockSliceBlock,stockProfileMatchesPrinter}=await import("../src/components/slicerPrusa3StockSearch.js");
  const row={asset_id:"a",x_mm:0,y_mm:0,z_mm:0,rotation_deg:0,scale_percent:100};
  assert.equal(stockSliceBlock({objects:[row],plates:[{}],processOverrides:{wall_loops:3}}),"");
  for(const extra of [{objects:[{...row,x_mm:10}]},{objects:[{...row,material_slot:{}}]},
    {objects:[{...row,colour_paint:{regions:[]}}]},{objects:[row,row]},
    {plates:[{},{}]},{processOverrides:{outer_wall_speed:20}},{primeTower:{x_mm:10}}])
    assert.notEqual(stockSliceBlock({objects:[row],...extra}),"");
  assert.equal(stockProfileMatchesPrinter({kind:"process",source_scope:"printer1"},{source_scope:"printer1"}),true);
  assert.equal(stockProfileMatchesPrinter({kind:"process",source_scope:"printer2"},{source_scope:"printer1"}),false);
  assert.equal(stockProfileMatchesPrinter({kind:"printer",source_scope:"printer2"},{source_scope:"printer1"}),true);
});
