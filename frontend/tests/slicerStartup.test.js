import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("../src/components/SlicerWorkbench.jsx", import.meta.url), "utf8");
const refreshSource = source.slice(source.indexOf("  async function refresh()"), source.indexOf("  // Engine lifecycle completion"));
const deferred = () => {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return {promise, resolve};
};

test("verified Workbench engines appear while drafts and profiles remain pending", async () => {
  const catalogue = deferred(), jobs = deferred(), profiles = deferred(), shown = deferred();
  const requests = new Map([
    ["/api/printing/slicer/engines/", catalogue.promise],
    ["/api/printing/slicer/jobs/", jobs.promise],
    ["/api/printing/slicer/profiles/", profiles.promise],
  ]);
  const noop = () => {};
  const setters = ["setLoading", "setError", "setCanVerifyProfiles", "setWorkerConfigured",
    "setWorkerDeploymentEnabled", "setJobs", "setMayCancel", "setMayDeleteDraft", "setForm", "setProfiles"];
  const createRefresh = new Function("apiFetch", "setEngines", ...setters, refreshSource + "\nreturn refresh;");
  const refresh = createRefresh(url => requests.get(url), shown.resolve, ...setters.map(() => noop));
  let finished = false;
  const result = refresh().then(() => { finished = true; });
  const engines = [{key: "orcaslicer", available: true, installed_version: "2.5.3"}];
  catalogue.resolve({engines, worker_configured: true});
  assert.deepEqual(await shown.promise, engines);
  assert.equal(finished, false);
  jobs.resolve({jobs: []});
  profiles.resolve({profiles: []});
  await result;
  assert.equal(finished, true);
});
