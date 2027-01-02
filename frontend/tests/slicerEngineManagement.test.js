import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const dir=path.dirname(fileURLToPath(import.meta.url));
const read=name=>fs.readFileSync(path.resolve(dir,"../src/components",name),"utf8");
const manager=read("SlicerEngineManager.jsx");
const workbench=read("SlicerWorkbench.jsx");

test("engine installer shows actual approved releases and worker status",()=>{
  assert.match(manager,/approved_releases/);
  assert.match(manager,/host_updater_connected/);
  assert.match(manager,/installed_version/);
  assert.match(manager,/Recent engine operations/);
  assert.match(manager,/Installation package not yet available/);
  assert.match(manager,/state\?\.can_manage === true/);
});

test("user-initiated engine installation uses a pinned release and confirmation",()=>{
  assert.match(manager,/window\.confirm/);
  assert.match(manager,/release_sha256:\s*curaSelect\s*\|\|\s*action==="uninstall"\s*\|\|\s*action==="activate"\s*\?\s*"0"\.repeat\(64\)\s*:\s*digest/);
  assert.match(manager,/method:"POST"/);
  assert.match(manager,/installation_available/);
  assert.match(manager,/!operation/);
  assert.doesNotMatch(manager,/eval\(|docker\s|window\.location\s*=/);
});

test("existing setup opens the integrated engine manager without altering slicing",()=>{
  assert.match(workbench,/import SlicerEngineManager/);
  assert.match(workbench,/<SlicerEngineManager engines=\{engines\}/);
  assert.doesNotMatch(workbench,/canManage=\{canVerifyProfiles\}/);
  assert.match(workbench,/View engine installations/);
});

test("installed OrcaSlicer never looks unavailable just because an update is absent",()=>{
  assert.match(manager,/engine\.available===true \|\| engine\.status==="validated"/);
  assert.match(manager,/installedVersions/);
  assert.match(manager,/available\.length>1/);
  assert.doesNotMatch(manager,/Already installed — no newer version available/);
  assert.doesNotMatch(manager,/No approved installation release is available yet/);
  assert.match(manager,/installed_versions/);
});

test("version selector supports per-engine downgrade and uninstall",()=>{
  assert.match(manager,/installed_versions/);
  assert.match(manager,/chosen\.local \? "activate"/);
  assert.match(manager,/"Switch"/);
  assert.match(manager,/Uninstall/);
  assert.match(manager,/version,"all"|engine\.key,"all"/);
  assert.match(manager,/window\.confirm\(\(prerelease \? "Experimental pre-release:[^"]+" : ""\) \+ question\)/);
  assert.doesNotMatch(manager,/Restore previous engine version/);
});

test("modal retains a guide link but drops outdated administrator deployment requirement",()=>{
  assert.match(workbench,/MakerVault Slicer guidance/);
  assert.doesNotMatch(workbench,/Adding the slicer service to an existing MakerVault installation/);
  assert.doesNotMatch(workbench,/You can save drafts without an installed engine\. Slicing requires/);
});

test("engine cards use a compact two-row version and action layout",()=>{
  assert.match(manager,/className="slicerEngineManagerRelease"/);
  assert.match(manager,/className="slicerEngineManagerActions"/);
  assert.match(manager,/gridTemplateColumns:installed\?"1fr 1fr":"1fr"/);
  assert.match(manager,/gap:"0\.5rem"/);
  assert.match(manager,/slicerEngineManagerActions"[\s\S]*?\{!current && chosen \? <button[\s\S]*?\{installed && <button/);
  assert.doesNotMatch(manager,/slicerEngineManagerRemove/);
  assert.doesNotMatch(manager,/CLI integration in testing/);
});

test("Cura uses the same version picker and operation controls as all other engines",()=>{
  assert.equal(manager.match(/<EngineReleasePicker\b/g)?.length, 1);
  assert.doesNotMatch(manager,/CuraPreviewDownload|Find official Cura releases|Download signed preview|Select preview/);
  assert.match(manager,/\?catalogue=cura-preview.*signal:controller.signal/);
  assert.match(manager,/source:"official-cura-signed"/);
  assert.match(manager,/removeVersion=\{cura \? version=>changeCuraRemoval\(version,"remove"\)/);
  assert.match(manager,/removalAvailable=\{!cura \|\| state\?\.cura_removal_enabled === true\}/);
  assert.doesNotMatch(manager,/CuraCandidateBrowser|Search official profiles/);
  assert.match(workbench,/aria-label="Profile management"[\s\S]*?openOfficialSearch\(\)[\s\S]*?Search official profiles/);
  assert.match(workbench,/profileModal === "search" && <Modal title="Search official profiles"/);
});


test("completed private slices can print without first joining G-code library",()=>{
  assert.match(workbench,/job\.settings\?\.workflow !== "quick" && job\.status === "completed" && job\.output_asset\?\.id && canPrint && !isSlicerSubmissionBlocked\(job\) && <button/);
  assert.doesNotMatch(workbench,/job\.output_asset\?\.id && job\.gcode_in_library && canPrint/);
  assert.match(workbench,/if \(job\.status !== "completed" \|\| !job\.output_asset\?\.id\) return;/);
  assert.match(workbench,/availableSlicerPrintConnections\(printer\)/);
  assert.match(workbench,/initialAsset=\{printSelection\.job\.output_asset\}/);
  assert.match(workbench,/onClick=\{\(\) => requestPrint\(job\)\}>Print from slicer/);
});
