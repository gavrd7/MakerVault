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
