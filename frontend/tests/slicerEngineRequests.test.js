import test from "node:test";
import assert from "node:assert/strict";
import {engineRequest, engineOperationsUrl, engineStatusUrl} from "../src/slicerEngineRequests.js";

test("a slow release check does not block the status request", async t=>{
  let finishRelease;
  t.mock.method(globalThis,"fetch",async path=>{
    if (path === engineStatusUrl) return Response.json({installed_versions:{orcaslicer:[]},operations:[]});
    return new Promise(resolve=>{finishRelease=resolve;});
  });
  const release = engineRequest(engineOperationsUrl + "?view=releases");
  const status = await engineRequest(engineStatusUrl);
  assert.deepEqual(status.installed_versions,{orcaslicer:[]});
  finishRelease(Response.json({approved_releases:[]}));
  assert.deepEqual(await release,{approved_releases:[]});
});

test("a timed-out write is not retried", async t=>{
  Object.defineProperty(globalThis,"document",{value:{cookie:""},configurable:true});
  t.after(()=>delete globalThis.document);
  const fetch = t.mock.method(globalThis,"fetch",async (_path, {signal})=>
    new Promise((_,reject)=>signal.addEventListener("abort",()=>reject(signal.reason),{once:true})));
  await assert.rejects(engineRequest(engineOperationsUrl,{method:"POST",timeout:10,body:{}}),/took too long/);
  assert.equal(fetch.mock.callCount(),1);
});
