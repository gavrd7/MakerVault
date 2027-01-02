import test from "node:test";
import assert from "node:assert/strict";
import {buildEngineVersionOptions, chooseEngineVersionOption} from "../src/components/slicerEngineVersionOptions.js";

const release = (version, source="official", bundle_sha256=version) => ({version, source, bundle_sha256});

test("installed versions appear once, with their active and source information intact",()=>{
  const versions = [
    {version:"2.5.4"},
    {version:"2.5.3",active:true,source:"official"},
    {version:"2.5.0"},
    {version:"2.5.0"},
  ];
  const options = buildEngineVersionOptions(versions, ["2.5.4","2.5.3","2.5.0","2.4.2"].map(v=>release(v)), "2.5.3");
  assert.deepEqual(options.map(row=>[row.version,row.local,row.active]), [
    ["2.5.4",true,false], ["2.5.3",true,true], ["2.5.0",true,false], ["2.4.2",false,false],
  ]);
  assert.equal(options[1].source, "official");
  assert.equal(chooseEngineVersionOption(options, null, "2.5.3", true).id, "local:2.5.3");
});

test("a known installed version is not offered for download while inventory loads",()=>{
  assert.deepEqual(buildEngineVersionOptions([], [release("7.3.2"),release("7.3.3")], "7.3.2").map(row=>row.id),
    ["release:7.3.3:7.3.3","local:7.3.2"]);
});

test("selection follows the installed copy after an update without switching the active version",()=>{
  const oldVersion = {version:"2.5.3",active:true};
  const releases = [release("2.5.4"),release("2.5.3")];
  const pending = buildEngineVersionOptions([oldVersion], releases, "2.5.3")[0];
  const after = buildEngineVersionOptions([oldVersion,{version:"2.5.4"}], [], "2.5.3");
  const chosen = chooseEngineVersionOption(after, pending, "2.5.3", true);
  assert.equal(chosen.id, "local:2.5.4");
  assert.equal(chosen.active, false);
  assert.equal(after.find(row=>row.active).id, "local:2.5.3");
});

test("different sources stay available until their matching version is installed or is removed again",()=>{
  const version = "2.0.0.7";
  const official = release(version,"official-anycubic-apt","official-digest");
  const community = release(version,"community-anycubic-appimage","community-digest");
  const releases = [community,official,official,release("2.0.0.8")];
  const before = buildEngineVersionOptions([], releases);
  assert.deepEqual(before.map(row=>row.digest), ["2.0.0.8","official-digest","community-digest"]);
  const installed = buildEngineVersionOptions([{version,source:community.source}], releases);
  assert.deepEqual(installed.map(row=>row.id), ["release:2.0.0.8:2.0.0.8","local:"+version]);
  assert.equal(installed[1].source, community.source);
  assert.deepEqual(buildEngineVersionOptions([], releases), before);
});

test("withdrawn download does not hide an installed Bambu version or silently switch it",()=>{
  const installed = [{version:"02.08.02.61",active:true},{version:"02.09.01.70"}];
  const withdrawn = release("02.08.02.61");
  const latest = release("02.09.02.65");
  const before = buildEngineVersionOptions(installed,[withdrawn,latest],"02.08.02.61");
  const pending = before.find(row=>row.version===latest.version);
  const after = buildEngineVersionOptions(installed,[],"02.08.02.61");
  assert.deepEqual(after.map(row=>row.id),["local:02.09.01.70","local:02.08.02.61"]);
  assert.equal(chooseEngineVersionOption(after,pending,"02.08.02.61",true).id,"local:02.08.02.61");
});

test("pre-releases are explicitly selectable but stable remains the default",()=>{
  const beta = {...release("3.0.0-beta1"),prerelease:true};
  const numericBeta = {...release("02.10.00.01"),prerelease:true};
  const stable = release("2.9.8");
  const options = buildEngineVersionOptions([], [beta,numericBeta,stable]);
  assert.equal(chooseEngineVersionOption(options,null,null,false).version,stable.version);
  const selected = options.find(row=>row.version===beta.version);
  assert.equal(chooseEngineVersionOption(options,selected,null,false).id, selected.id);
  assert.equal(chooseEngineVersionOption(buildEngineVersionOptions([], [beta]),null,null,false),undefined);
  const installed = buildEngineVersionOptions([{version:beta.version,active:true}],[stable],beta.version);
  assert.equal(chooseEngineVersionOption(installed,null,beta.version,true).prerelease,true);
});

test("exact Creality download build identity is preserved separately from profile version",()=>{
  const options=buildEngineVersionOptions([], [{...release("8.0.0"),build:7764}]);
  assert.equal(options[0].version,"8.0.0");
  assert.equal(options[0].build,7764);
});
