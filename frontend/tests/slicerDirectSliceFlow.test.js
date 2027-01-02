import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const source = fs.readFileSync(path.join(root, "src/components/SlicerWorkbench.jsx"), "utf8");

test("main workbench directly submits approved slicing jobs after draft creation", () => {
  assert.match(source, /onClick=\{\(\) => saveDraft\("quick"\)\}/);
  assert.match(source, /Quick slice/);
  assert.match(source, /const sliceNow = !\["draft","project","export-project","native-material"\]\.includes\(mode\)/);
  assert.match(source, /apiFetch\("\/api\/printing\/slicer\/jobs\/" \+ job\.id \+ "\/start\/"/);
  assert.match(source, /workerConfigured && engines\.some/);
});

test("a failed worker queue leaves a visible, retrievable saved draft", () => {
  assert.match(source, /Draft saved, but slicing could not start:/);
  assert.match(source, /if \(savedJob\) setShowDrafts\(true\)/);
  assert.match(source, /Generated G-code will remain private unless you add it to the library/);
});

test("visual build plate is the only model selector for slicing", () => {
  assert.doesNotMatch(source, /<label className="full">Model STL/);
  assert.match(source, /input_asset_id: compactObjects\[0\]\?\.asset_id/);
  assert.match(source, /\(sliceNow&&mode!=="all"\)\?plateObjects\.length:projectPlates\.some/);
  assert.match(source, /!plateObjects\.length \|\| !printers\.length/);
});

test("slicer profile actions are consolidated in the saved profiles modal", () => {
  assert.doesNotMatch(source, /profileModal === "manage"/);
  assert.doesNotMatch(source, />Manage profiles<\/button>/);
  assert.match(source, /setManagingSavedProfiles\(current => !current\)/);
  assert.match(source, /Saved profiles \(/);
  assert.match(source, /<ProfileActionIcon name="bookmark"/);
  assert.match(source, /<ProfileActionIcon name="upload"/);
});

test("profile selectors replace duplicate editable preset labels", () => {
  assert.match(source, /\["printer", "filament", "process"\]\.map\(kind/);
  assert.doesNotMatch(source, /Engine printer preset \(draft label\)/);
  assert.doesNotMatch(source, /Engine filament preset \(draft label\)/);
  assert.doesNotMatch(source, /Engine process preset \(draft label\)/);
  assert.match(source, /id="slicer-configuration-form"/);
  assert.match(source, /footer=\{<>/);
});

test("profile import screens provide back navigation and local success feedback", () => {
  assert.match(source, /Back to selected profiles/);
  assert.match(source, /Back to official profiles/);
  assert.match(source, /View saved profiles/);
  assert.match(source, /officialImportNotice && <p role="status"/);
  assert.match(source, /setOfficialImportNotice\(imported\.name/);
});

test("official profile search lists catalogue models and scopes fuzzy results", () => {
  assert.match(source, /models: "1"/);
  assert.match(source, /Printer model/);
  assert.match(source, /officialModels\.map\(model/);
  assert.match(source, /All models \/ generic profiles/);
  assert.match(source, /params\.set\("model", officialModel\)/);
  assert.match(source, /name-based, not verified compatibility/);
});

test("printer model catalogue failures are shown to the user", () => {
  assert.match(source, /Could not load printer models from the official catalogue/);
  assert.match(source, /setOfficialError\(/);
});

test("manual model search overrides dropdown without requiring a model selection", () => {
  assert.match(source, /Manual printer\/model search \(optional\)/);
  assert.match(source, /const q = \[officialManualModel\.trim\(\), officialQuery\.trim\(\)\]/);
  assert.match(source, /!officialManualModel\.trim\(\) && officialModel/);
  assert.match(source, /Typing here overrides the printer-model dropdown/);
});

test("plate actions call the shared workflow directly and show local errors", () => {
  assert.match(source, /onClick=\{\(\) => saveDraft\("draft"\)\}/);
  assert.match(source, /onClick=\{\(\) => saveDraft\("quick"\)\}/);
  assert.match(source, /className="slicerPlateActionFeedback"/);
  assert.match(source, /role="alert">\{error\}/);
  assert.match(source, /Choose an engine version, printer and valid nozzle diameter/);
});

test("saved drafts can be deleted without touching model files", () => {
  assert.match(source, /can_delete === true/);
  assert.match(source, /\["draft", "failed", "cancelled", "stale"\]\.includes\(job\.status\)/);
  assert.match(source, /method: "DELETE"/);
  assert.match(source, /Delete draft/);
  assert.match(source, /Separately saved files were preserved/);
});

test("three distinct plate actions control draft creation, quick slice and interactive editing", () => {
  assert.match(source, /onClick=\{\(\) => saveDraft\("draft"\)\}/);
  assert.match(source, /onClick=\{\(\) => saveDraft\("quick"\)\}/);
  assert.match(source, /Open Interactive Slicer/);
  assert.match(source, /const saveOutput = mode === "save-and-slice"/);
  assert.match(source, /save_gcode_to_library: saveOutput, workflow/);
  assert.doesNotMatch(source, /All three native profiles require administrator verification/);
});

test("temporary models are supported without adding STL to the files library", () => {
  assert.match(source, /A temporary STL has not finished uploading/);
  assert.doesNotMatch(source, /first import those STL files with/);
});

test("failed jobs expose a delete action while active jobs remain protected", () => {
  assert.match(source, /mayDeleteDraft && \["draft", "failed", "cancelled", "stale", "completed"\]\.includes\(job\.status\)/);
  assert.match(source, /job\.status === "draft" \? "Delete draft" : "Delete"/);
});

test("multi-plate projects preserve every plate but slice only the active plate",()=>{
  assert.match(source,/const \[projectPlates,setProjectPlates\]/);
  assert.match(source,/const \[activePlateId,setActivePlateId\]/);
  assert.match(source,/plates:compactPlates\.map/);
  assert.match(source,/active_plate_id:activePlateId/);
  assert.match(source,/plate_objects: compactObjects/);
  assert.match(source,/setProjectPlates\(restored\)/);
});

test("explicit slice-all creates independent queued jobs, while default Slice is unchanged",()=>{
  assert.match(source,/if\(mode==="all"\)/);
  assert.match(source,/for\(const target of targets\)/);
  assert.match(source,/active_plate_id:target\.id/);
  assert.match(source,/plate_objects:target\.objects/);
  assert.match(source,/onSliceAll=\{curaRecipe \? \(\) => submitCuraPlates\(\{start: true\}\) : \(\) => saveDraft\("all"\)\}/);
  assert.match(source,/onSlice=\{curaRecipe \? slicePreparedCura : \(\) => saveDraft\("slice"\)\}/);
});
test("3mf project export uses owner-scoped server endpoint",()=>{
  assert.match(source,/export-project\//);
  assert.match(source,/link\.download=mode==="native-material"\?/);
});

test("retrying a slice revalidates its current plate without leaving interactive slicer", () => {
  const prepare = fs.readFileSync(path.join(root, "src/components/SlicerPrepareWorkspace.jsx"), "utf8");
  const editor = fs.readFileSync(path.join(root, "src/components/SlicerPlateEditor.jsx"), "utf8");
  assert.match(source, /const \[plateValidationEpoch, refreshPlateValidation\] = useState\(0\)/);
  assert.match(source, /setPlateValidation\(null\);\s*refreshPlateValidation\(value => value \+ 1\)/);
  assert.match(source, /validationRefreshKey=\{`\$\{plateValidationEpoch\}:\$\{busy \|\| loading\}`\}/);
  assert.match(prepare, /validationRefreshKey=\{validationRefreshKey\}/);
  assert.match(editor, /\[issueSignature, issueKey, supportKey, onPlateIssuesChange, validationRefreshKey\]/);
  assert.match(editor, /onPlateIssuesChange\?\.\(\{ signature: issueSignature, issues: plateIssues, advisories:supportAdvisories \}\)/);
  assert.match(prepare, /plateIssues\.signature !== JSON\.stringify\(objects\)/);
});

test("new slicer project resets plate state without wiping the current setup", () => {
  const reset = source.slice(source.indexOf("const resetSlicerWorkspace ="), source.indexOf("const update ="));
  assert.match(source, /New project \/ Reset slicer/);
  assert.match(reset, /setProjectPlates\(\[\{id:"plate-1",name:"Plate 1",objects:\[\],volumes:\[\]\}\]\)/);
  assert.match(reset, /setForm\(current => \(\{ \.\.\.current, input_asset_id: "" \}\)\)/);
  assert.match(reset, /setProcessOverrides\(\{\}\)/);
  assert.match(reset, /setFlushSettings\(null\)/);
  assert.match(reset, /setSlotFilamentProfiles\(\[\]\)/);
  assert.match(reset, /setWorkspaceEpoch\(epoch => epoch \+ 1\)/);
  assert.doesNotMatch(reset, /setEditorOpen|setNativePlate|setMaterialProfileMatches|setCuraRecipe|manuallyChosenProfiles/);
  assert.match(source, /SlicerPrepareWorkspace key=\{workspaceEpoch\}/);
  assert.match(reset, /The selected engine, printer and profiles will stay the same/);
});

test("six slicer workspace actions render as a flat grid with no nested project-action columns", () => {
  const styles = fs.readFileSync(path.join(root, "src/styles.css"), "utf8");
  assert.match(source, /className="printingHeroActions slicerHeroActions"/);
  assert.doesNotMatch(source, /className="slicerHeroProjectNavigation"/);
  assert.doesNotMatch(source, /className="slicerHeroProjectFileActions"/);
  assert.match(source, /Save project \(\.3mf\)/);
  assert.match(source, /Open project \(\.3mf\)/);
  assert.match(source, /New project \/ Reset slicer/);
  assert.match(styles, /\.slicerWorkbenchRoot\.slicerEditorOpen \.slicerHeroActions > button/);
});

test("the Cura preview branch uses the active prepared plate without creating a SliceJob", () => {
  const prepare = fs.readFileSync(path.join(root, "src/components/SlicerPrepareWorkspace.jsx"), "utf8");
  const scoped = source.slice(source.indexOf("function curaPlateAdmission"), source.indexOf("async function saveDraft"));
  assert.match(scoped, /"\/api\/printing\/slicer\/cura-preview\/"/);
  assert.match(scoped, /plate_objects: printableModels/);
  assert.match(scoped, /activePlate\?\.volumes/);
  assert.match(scoped, /negative_volumes: negativeVolumes/);
  assert.match(scoped, /infill_volume: infillVolume/);
  assert.match(scoped, /negative_cutter_limit/);
  assert.doesNotMatch(scoped.slice(scoped.indexOf('const result = await apiFetch("/api/printing/slicer/cura-preview/"')), /onOpenGcode|output_asset/);
  assert.match(source, /const displayedPlate = curaRecipe \? \{\s*\.\.\.curaRecipe\.bed/);
  assert.match(prepare, /onSlice\?\.\(\); \}\}>Slice</);
  assert.match(prepare, /const hasSliceMenu = !curaProjectPending && \(!curaPreviewMode \|\| curaPreviewMode\.batchAvailable\)/);
});

test("Cura keeps shared Workbench action names and describes preview-only slices separately", () => {
  const prepare = fs.readFileSync(path.join(root, "src/components/SlicerPrepareWorkspace.jsx"), "utf8");
  assert.match(prepare, /<SlicerUiIcon name="others" \/> Change profiles/);
  assert.match(prepare, /onClick=\{onSaveDraft\}[^>]*>Save draft</);
  assert.match(prepare, /Save all plates as drafts/);
  assert.match(prepare, /curaPreviewMode.queueAvailable\s*\? " Slices are saved to your private G-code Library\."\s*:\s*" Slice opens a temporary preview without saving G-code\."/);
  assert.doesNotMatch(prepare, /Change Cura profiles|Save active Cura draft|Slice Cura preview/);
});

test("Cura requires an explicit tool for each model and both tools for a prime tower or standby", () => {
  const prepare = fs.readFileSync(path.join(root, "src/components/SlicerPrepareWorkspace.jsx"), "utf8");
  const scoped = source.slice(source.indexOf("async function prepareCuraPlate"), source.indexOf("async function saveDraft"));
  assert.match(scoped, /instance_id: item.instance_id, tool: curaModelTools\[item.instance_id\]/);
  assert.match(scoped, /tool_assignments: draft.tool_assignments/);
  assert.match(scoped, /"\/api\/printing\/slicer\/cura-preview\/"/);
  assert.doesNotMatch(scoped.slice(scoped.indexOf('const result = await apiFetch("/api/printing/slicer/cura-preview/"')), /output_asset/);
  assert.match(prepare, /Cura tool for model /);
  assert.match(prepare, /objects.length >= 1 && objects.length <= 12/);
  assert.match(prepare, /!\(curaPreviewMode.towerEnabled \|\| curaPreviewMode.standby\) \|\| curaBothToolsUsed/);
  assert.match(scoped, /Use both Cura tools or turn off the prime tower/);
  assert.match(prepare, /objects.every\(item => \[0, 1\].includes/);
  assert.match(scoped, /assignments.some\(row => row.tool !== 0 && row.tool !== 1\)/);
  assert.match(prepare, /!curaToolsReady/);
});

test("the Cura workspace shows the signed quality and opens Workbench Profile management", () => {
  const prepare = fs.readFileSync(path.join(root, "src/components/SlicerPrepareWorkspace.jsx"), "utf8");
  assert.match(prepare, /const settingsPanel = curaPreviewMode \? \(/);
  assert.match(prepare, /curaPreviewMode.qualityLabel/);
  assert.match(source, /onChangeProfiles=\{\(\) => setProfileModal\("change"\)\}/);
  assert.match(source, /applyImportedCuraProfiles/);
  assert.match(source, /if \(!unchangedPrinter\) \{\s*const restored = restoreCuraDraftOptions\(openedCuraDraft\.current, recipe, plateObjects\)/);
});

test("Cura can reuse the signed T0 material profile without losing T1", () => {
  const selection = fs.readFileSync(path.join(root, "src/components/slicerCuraOfficialSelection.js"), "utf8");
  assert.match(source, /Second filament profile/);
  assert.match(selection, /material_2:second.cura_source.path/);
  assert.doesNotMatch(selection, /second.id !== filament.id/);
});

test("qualified Cura brush preview stores masks and keeps automatic supports local", () => {
  const prepare = fs.readFileSync(path.join(root, "src/components/SlicerPrepareWorkspace.jsx"), "utf8");
  const scoped = source.slice(source.indexOf("async function prepareCuraPlate"), source.indexOf("async function saveDraft"));
  assert.match(scoped, /brushModes.every\(mode => curaRecipe.bed.brush_modes\?\.includes\(mode\)\)/);
  assert.match(scoped, /const brushMode = colourSupport \? "colour\+support" : brushModes.join\("\+"\)/);
  assert.match(scoped, /separatePaintedPlates\(\[\{objects: models\}\], \{force: true\}\)/);
  assert.match(scoped, /const models = volumes.length \? plateObjects.map\(\(\{modifier_volumes, \.\.\.model\}\) => model\)/);
  assert.match(source, /const nozzleSeamAuto = !!curaRecipe\?\.nozzle && nozzleBrush && seamOnly && !curaVolumes.length/);
  assert.match(scoped, /auto_supports: \(nozzleSeamAuto \|\| brushModes.includes\("support"\)\) && !!curaAutoSupports\[plate.id\]/);
  assert.match(prepare, /Generate automatic supports as well/);
  assert.doesNotMatch(scoped.slice(scoped.indexOf('const result = await apiFetch("/api/printing/slicer/cura-preview/"')), /output_asset/);
});


test("Cura exposes separate seam or support paint with one qualified infill modifier", () => {
  const scoped = source.slice(source.indexOf("const curaBrushInfill"), source.indexOf("async function saveDraft"));
  assert.match(scoped, /curaVolumesFitScope && curaVolumes.length === 1 && !!curaInfillVolume/);
  assert.match(scoped, /activeCuraSingleBrushes.length === 1/);
  assert.match(scoped, /activeCuraSingleBrushes\[0\] === "seam" && curaRecipe\?\.bed.seam_infill === true/);
  assert.match(scoped, /activeCuraSingleBrushes\[0\] === "support" && curaRecipe\?\.bed.support_infill === true/);
  assert.match(scoped, /activeCuraSingleBrushes.length === 2 && curaRecipe\?\.bed.seam_support_infill === true/);
  assert.match(scoped, /!curaVolumes.length \|\| curaBrushInfill/);
  assert.match(scoped, /!colourBrush && \(curaBrushInfill \|\| curaSeamCutters \|\| curaManualSupportCutter \|\| curaAutomaticSupportCutter\)/);
  assert.match(scoped, /plate_volumes: volumes/);
  assert.match(scoped, /infill_volume: infillVolume/);
});

test("Cura admits rounded cutters with infill only under the signed mixed capability", () => {
  assert.match(source, /: !!curaInfillVolume && curaRecipe\?\.bed.rounded_cutters_infill !== true/);
  assert.match(source, /\? curaRecipe\?\.bed.rounded_seam_cutters_infill : curaRecipe\?\.bed.rounded_seam_cutters/);
  assert.match(source, /\? !seamOnly \|\| roundedSeam !== true/);
  assert.match(source, /curaNegativeVolumes.every\(volume => cutterShapes.includes\(volume.shape\)\)/);
});

test("Cura exposes negative cutters only with qualified seam-only painting", () => {
  const scoped = source.slice(source.indexOf("const curaSeamCutters"), source.indexOf("async function saveDraft"));
  assert.match(scoped, /curaVolumesFitScope && curaNegativeVolumes.length > 0/);
  assert.match(scoped, /curaInfillVolume \? curaRecipe\?\.bed.seam_cutters_infill === true : curaRecipe\?\.bed.seam_cutters === true/);
  assert.match(scoped, /activeCuraSingleBrushes.length === 1 && activeCuraSingleBrushes\[0\] === "seam"/);
  assert.match(scoped, /negative_volumes: negativeVolumes/);
});

test("Cura explains unsupported regional wall loops and selective fuzzy painting", () => {
  const scoped = source.slice(source.indexOf("async function prepareCuraPlate"), source.indexOf("async function saveDraft"));
  assert.match(scoped, /Cura does not support regional wall loops.*Remove the wall override/);
  assert.match(source, /fuzzy_skin_paint: \{status: "unsupported", reason: "Cura cannot texture only the painted surface/);
});


test("qualified private Cura uses the standard job/start and preview handoff", () => {
  const scoped = source.slice(source.indexOf("const curaQueuedSlice"), source.indexOf("async function saveDraft"));
  assert.match(scoped, /offline_queue_available/);
  assert.match(scoped, /if \(curaQueuedSlice\)/);
  assert.match(scoped, /engine: "cura", printer_id: form.printer_id/);
  assert.match(scoped, /offline_queue_available && !nozzleBlocked && !adaptiveBlocked && !spiralBlocked &&\s*curaVolumesFitScope/);
  assert.match(scoped, /volumes\.length \? \{plate_volumes: volumes\}/);
  assert.match(scoped, /curaQueuedBrush \|\| curaMultiModelBrush \|\| curaQueuedColour \|\| plateObjects\.every/);
  assert.match(scoped, /plate_volumes: volumes[\s\S]*?brush \? \{brush\}/);
  assert.match(scoped, /negative_volumes: negativeVolumes/);
  assert.match(scoped, /infill_volume: infillVolume/);
  assert.match(scoped, /dual && !colourBrush \? \{tool_assignments: assignments\}/);
  assert.match(source, /curaRecipe\.material === curaRecipe\.material_2 &&\s*\(!curaTower\?\.enabled \|\| curaRecipe\.bed\.colour_support_tower\)/);
  assert.match(scoped, /awaitingSlicePreviewRef.current = job.id/);
  assert.match(scoped, /Cura slice queued\. It will save to the private G-code Library/);
  assert.match(source, /isOfflineCuraJob\(job\) && !job\.output_asset\?\.cura_submission_available/);
});

test("Cura validates and prepares every plate for one batch request", () => {
  const batch = source.slice(source.indexOf("async function submitCuraPlates"), source.indexOf("async function slicePreparedCura"));
  assert.match(batch, /projectPlates.filter\(plate => plate.objects.length \|\| plate.volumes\?\.length\)/);
  assert.match(batch, /for \(const plate of plates\)[\s\S]*prepareCuraPlate\(plate, hydratePlateObjects\(plate\), \{queueRequired: true\}\)[\s\S]*apiFetch/);
  assert.match(batch, /body: \{\.\.\.curaBatchIdentity\(\), plates: prepared, start\}/);
  assert.doesNotMatch(batch, /saveDraft\(/);
  assert.match(batch, /did not accept every plate/);
});

test("Cura explains and explicitly clears inherited directional flushing rather than translating it", () => {
  assert.match(source, /if \(flushSettings\) \{\s*throw new Error\("Clear directional flushing/);
  const workspace = fs.readFileSync(new URL("../src/components/SlicerPrepareWorkspace.jsx", import.meta.url), "utf8");
  assert.match(workspace, /curaPreviewMode && flushSettings/);
  assert.match(workspace, /onFlushSettingsChange\?\.\(null\)\}>Clear directional flushing</);
  assert.match(workspace, /activeEngine === "cura" \? <p>Cura uses native per-tool purge minimum/);
});

test("Cura admits only a separately qualified manual enforcer with one negative box or cylinder", () => {
  assert.match(source, /const curaManualSupportCutter = curaVolumesFitScope && curaRecipe\?\.nozzle\?\.plain_only !== true &&\s*curaRecipe\?\.bed\.manual_support_cutter === true && !curaAutoSupports\[plateId\] &&\s*curaVolumes\.length === 1 && baseCutterShapes\.includes\(curaNegativeVolumes\[0\]\?\.shape\)/);
  assert.match(source, /\bcuraSeamCutters \|\| curaManualSupportCutter\b/);
});

test("Cura automatic support with a cutter requires a qualified single-polarity mask and warns about cavity support", () => {
  const workspace = fs.readFileSync(new URL("../src/components/SlicerPrepareWorkspace.jsx", import.meta.url), "utf8");
  assert.match(source, /curaRecipe\?\.bed\.auto_blocker_cutter === true && !!curaAutoSupports\[plateId\]/);
  assert.match(source, /supportRegions\.every\(region => region\.slot === 1\)/);
  assert.match(source, /curaRecipe\?\.bed\.auto_enforcer_cutter === true && !!curaAutoSupports\[plateId\]/);
  assert.match(source, /supportRegions\.every\(region => region\.slot === 0\)/);
  assert.match(workspace, /Automatic support may fill a new cavity made by the cutter/);
});
