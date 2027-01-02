import { supportRiskConfirmation, supportSetting } from "./slicerPrintability.js";
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "../api";
import {engineRequest, engineStatusUrl} from "../slicerEngineRequests";
import { useSlicerJobPolling } from "./useSlicerJobPolling.js";
import { sliceJobNativePercent, sliceJobProgressLabel } from "./slicerJobProgress.js";
import { Modal } from "./Common";
import { printFileAccept } from "./printFilePicker";
import { FileModelViewerModal, ModelThumbnail } from "./ModelViewer";
import PrinterStartGcodeModal from "./PrinterStartGcodeModal";
import GcodeViewerModal from "./GcodeViewerModal";
import SlicerPlateEditor from "./SlicerPlateEditor";
import SlicerExternalProjectReview from "./SlicerExternalProjectReview";
import SlicerPrepareWorkspace from "./SlicerPrepareWorkspace";
import {crealityExpandedPlainPlate} from "./slicerCrealityPlate.js";
import {curaCataloguePrinterImage} from "./slicerPrinterCatalogueImage.js";
import {movePrintablesPreservingVolumes} from "./slicerPlateVolumeTransfers.js";
import {canonicalPlate, hydratePlateObjects, updateCanonicalPlate} from "./slicerPlateVolumes.js";
import {anycubicIndependentLayerSchedules} from "./slicerAnycubicLayers.js";
import SlicerEngineChoices from "./SlicerEngineChoices";
import SlicerEngineManager from "./SlicerEngineManager";
import SlicerGcodePreview from "./SlicerGcodePreview";
import SlicerBedTypePicker from "./SlicerBedTypePicker";
import {separatePaintedPlates, restorePaintedPlates} from "./slicerPaintAssets.js";
import {CURA_COLOUR_SWATCHES, curaPaintedSwatches, curaSwatchKey} from "./slicerCuraColour.js";
import {captureCuraProjectRecipe, restoreCuraProjectOptions} from "./slicerCuraProject.js";
import {MAX_CURA_NOZZLE_MODELS, checkedCuraNozzleOptions, curaNozzleFields, curaNozzleLabel, curaNozzleOptionsPath, curaNozzleRequest, sameCuraNozzle, curaExteriorPatterns, CURA_EXTERIOR_SURFACES, curaPlateProcess, CURA_PLATE_PROCESS} from "./slicerCuraNozzle.js";
import {signedCuraSelection} from "./slicerCuraOfficialSelection.js";
import {restoreCuraDraftOptions, resumeCuraDraftRecipe} from "./slicerCuraDraft.js";
import {ORCA_PLATE_TYPES, bedSliceBlock, hasNativePlateOptions, plateOptions, workbenchPlate} from "./slicerPlateOptions";
import { engineCompatibilityIssues } from "./slicerEngineCompatibility";
import { slicerSpoolHex, recolorUnmodifiedPlate } from "./slicerSpoolColour";
import SlicerSpoolPicker from "./SlicerSpoolPicker";
import { isPrusa3Stock, stockSearchNeedsPrinter, stockSearchParams, stockSliceBlock, stockProfileMatchesPrinter } from "./slicerPrusa3StockSearch.js";
import { spoolMaterial, chooseSuggestedProfile, defaultOfficialSearch, suggestOfficialVendor, suggestOfficialModel, defaultOfficialModelFilter } from "./slicerProfileSuggestions";
import { availableSlicerPrintConnections, preferredSlicerPrintConnection } from "./slicerPrintRouting";
import { profilesForEngineVersion, isInternalNativeProfile, readableNativeProfile } from "./slicerSavedProfileFilter";

import {curaToolStandby} from "./slicerCuraStandby.js";

const isOfflineCuraJob = job => job.engine === "cura" || !!job.settings?.cura_offline;
const isCuraSubmissionBlocked = job => isOfflineCuraJob(job) && !job.output_asset?.cura_submission_available;

const expandedCrealityDispatchEligible = job => job.engine === "crealityprint" &&
  job.settings?.multi_material_test === true && job.settings?.plate_objects?.length > 2 &&
  job.output_asset?.creality_expanded_supervised === true &&
  Number(job.output_asset.size_bytes) > 0 && Number(job.output_asset.size_bytes) <= 8 * 1024 * 1024;
const isExpandedCrealityOffline = job => job.engine === "crealityprint" &&
  job.settings?.multi_material_test === true && job.settings?.plate_objects?.length > 2 &&
  !expandedCrealityDispatchEligible(job);
const isPrusa3Offline = job => isPrusa3Stock(job.engine, job.engine_version);
const isSlicerSubmissionBlocked = job => isCuraSubmissionBlocked(job) || isExpandedCrealityOffline(job) || isPrusa3Offline(job);

function SlicerJobThumbnail({ job }) {
  const [unavailable, setUnavailable] = useState(false);
  const objects = job.settings?.plate_objects;
  const singleModel = Array.isArray(objects) && objects.length === 1;
  const painted = singleModel && (
    (objects[0]?.colour_paint?.regions?.length || 0) > 0 ||
    (objects[0]?.support_paint?.regions?.length || 0) > 0 ||
    !!job.settings?.cura_offline?.brush ||
    job.settings?.multi_material_test === true
  );
  // The source STL renderer creates a shaded 3D preview, unlike the printer's
  // simplified extrusion-path fallback. Do not use one source STL as a
  // misleading preview for painted or multi-object finished plates.
  const model = job.input_asset;
  const showModel = singleModel && !painted && Boolean(model?.url) &&
    /\.stl(?:$|\?)/i.test(String(model?.filename || model?.name || ""));
  if (showModel) return <div className="slicerSavedJobModelPreview"
    aria-label={"3D source model preview for " + (model?.name || "saved slice")}>
    <ModelThumbnail file={model} className="slicerSavedJobModelThumb"/>
  </div>;
  const hasOutput = job.status === "completed" && Boolean(job.output_asset_id);
  const style = {
    width: 96, height: 96, minWidth: 96, borderRadius: 10,
    objectFit: "contain", background: "rgba(102, 132, 164, 0.09)",
    border: "1px solid rgba(147, 168, 187, 0.23)",
  };
  if (!hasOutput || unavailable) return (
    <div aria-hidden="true" style={{
      ...style, display: "flex", alignItems: "center",
      justifyContent: "center", fontSize: 30, opacity: 0.65,
    }}> {hasOutput ? "▤" : "▧"} </div>
  );
  return <img key={job.output_asset_id} alt={"Sliced G-code preview for " +
    (job.input_asset?.name || "saved slicing result")}
    loading="lazy" style={style}
    src={"/api/printing/slicer/jobs/" + encodeURIComponent(job.id) + "/thumbnail/"}
    onError={() => setUnavailable(true)}/>;
}

function ProfileActionIcon({ name }) {
  return <svg viewBox="0 0 24 24" width="18" height="18" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"
    aria-hidden="true">
    {name === "search" && <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 5 5" /></>}
    {name === "upload" && <><path d="M12 16V3m-5 5 5-5 5 5" /><path d="M4 16v4h16v-4" /></>}
    {name === "bookmark" && <path d="M6 3h12v18l-6-4-6 4V3Z" />}
    {name === "settings" && <><circle cx="12" cy="12" r="3" /><path d="M12 2v3m0 14v3M2 12h3m14 0h3M4.93 4.93l2.12 2.12m9.9 9.9 2.12 2.12m0-14.14-2.12 2.12m-9.9 9.9-2.12 2.12" /></>}
  </svg>;
}

// Profile search facets are derived from the registered native preset's
// identity/provenance. These are navigation hints, not slicer compatibility
// declarations, and require no changes to native profile files.
const PROFILE_MATERIALS = ["PETG", "PCTG", "PLA", "ABS", "ASA", "TPU", "PC", "PA", "PET", "PVA", "HIPS", "PS", "PEEK"];
const PROFILE_VENDORS = [
  "Creality", "Bambu Lab", "Prusa", "Elegoo", "Anycubic", "Flashforge",
  "Qidi", "Sovol", "Snapmaker", "Voron", "UltiMaker", "eSUN", "SUNLU",
];
function profileFacets(profile) {
  const label = String(profile.name || "");
  const provenance = String(profile.provenance || "");
  const pathVendor = provenance.match(/(?:@[^/]+\/|profiles\/)([^/]+)\/(?:machine|filament|process)\//i)?.[1];
  const libraryBrand = provenance.match(/\/OrcaFilamentLibrary\/filament\/([^/]+)\//i)?.[1];
  const vendor = profile.cura_source?.vendor || (libraryBrand && libraryBrand !== "base" ? libraryBrand : null) ||
    pathVendor || PROFILE_VENDORS.find(name =>
    label.toLowerCase().startsWith(name.toLowerCase() + " ") ||
    label.toLowerCase().startsWith(name.toLowerCase() + "@")
  ) || "Other / custom";
  const material = PROFILE_MATERIALS.find(name =>
    new RegExp("(^|[^A-Z])" + name + "([^A-Z]|$)").test(label.toUpperCase())
  ) || "Not specified";
  const printerModel = label.match(/(?:^|[\s@-])((?:K[12](?:\s*(?:Max|Plus|SE|Combo))?|X1(?:C|E)?|P1[SP]?|A1(?:\s*Mini)?|MK[234](?:S)?|CORE\s*ONE|SV\d+))\b/i);
  const qualified = label.match(/@\s*([^@]+)$/);
  const model = isInternalNativeProfile(profile) ? "Internal parent" :
    /@\s*System\s*$/i.test(label) ? "All printers" :
    printerModel?.[1]?.toUpperCase().replace(/\s+/g, " ") ||
    (qualified ? qualified[1].replace(/\b(?:all|\d+(?:\.\d+)?\s*(?:mm\s*)?nozzle)\b/gi, "").replace(/[-\s]+$/g, "").trim() : "") ||
    "Not specified";
  return { vendor, model, material };
}
const profileFilterValues = (items, key) =>
  [...new Set(items.map(item => profileFacets(item)[key]))]
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));



const initialForm = {
  engine: "orcaslicer", engine_version: "", input_asset_id: "", printer_id: "",
  spool_id: "", printer_preset: "", filament_preset: "", process_preset: "",
  nozzle_mm: "0.40", plate: "default",
  printer_profile_id: "", filament_profile_id: "", process_profile_id: "",
};

/**
 * Safe preparation-only entry point. A verified slicing worker, real engine-native
 * profile IDs and isolated execution are required before enabling a Slice action.
 */
export default function SlicerWorkbench({ files = [], printers = [], printerCatalogueModels = [], spools = [], canPrepare = false, canPrint = false, onBack, onOpenGcode, onFilesUploaded, onOpenDevice = null, initialDraftId = null }) {
  const [form, setForm] = useState(initialForm);
  const [engines, setEngines] = useState([]);
  const curaEngine = engines.find(engine => engine.key === "cura");
  const curaInstalled = curaEngine?.cura_installed_versions?.length > 0;
  const [jobs, setJobs] = useState([]);
  const [profiles, setProfiles] = useState([]);
  const [prusaProfileTopology, setPrusaProfileTopology] = useState(null);
  useEffect(() => {
    let cancelled = false;
    setPrusaProfileTopology(null);
    if (form.engine !== "prusaslicer" || !form.printer_profile_id) return;
    apiFetch("/api/printing/slicer/profiles/?prusa_printer_topology_id=" +
      encodeURIComponent(form.printer_profile_id))
      .then(response => {
        if (!cancelled && String(response.printer_profile_id) === String(form.printer_profile_id))
          setPrusaProfileTopology(response.topology || null);
      })
      .catch(() => { if (!cancelled) setPrusaProfileTopology(null); });
    return () => { cancelled = true; };
  }, [form.engine, form.printer_profile_id]);
  const [profileModal, setProfileModal] = useState("");
  const [engineLifecyclePending, setEngineLifecyclePending] = useState(false);
  const [managingSavedProfiles, setManagingSavedProfiles] = useState(false);
  const [profileRemoveError, setProfileRemoveError] = useState("");
  const [profileRemoveNotice, setProfileRemoveNotice] = useState("");
  const [showProfileDependencies, setShowProfileDependencies] = useState(false);
  const [savedProfileKind, setSavedProfileKind] = useState("all");
  const [savedProfileVendor, setSavedProfileVendor] = useState("all");
  const [savedProfileModel, setSavedProfileModel] = useState("all");
  const [savedProfileMaterial, setSavedProfileMaterial] = useState("all");
  const [savedProfileSearch, setSavedProfileSearch] = useState("");
  const [changeProfileSearch, setChangeProfileSearch] = useState({printer: "", filament: "", process: ""});
  const [editingProfile, setEditingProfile] = useState(null);
  const [editProfileName, setEditProfileName] = useState("");
  const [editProfileSchema, setEditProfileSchema] = useState({});
  const [editProfileValues, setEditProfileValues] = useState({});
  const [editProfileBusy, setEditProfileBusy] = useState(false);
  const [editProfileError, setEditProfileError] = useState("");
  const [showDrafts, setShowDrafts] = useState(false);
  const [visibleDraftCount, setVisibleDraftCount] = useState(15);
  const [savedJobFilter, setSavedJobFilter] = useState("all");
  const [selectSavedJobs, setSelectSavedJobs] = useState(false);
  const [selectedSavedJobIds, setSelectedSavedJobIds] = useState([]);

  const [mobileActionsOpen, setMobileActionsOpen] = useState(false);
  const [previewJobId, setPreviewJobId] = useState(null);
  const [curaPreview, setCuraPreview] = useState(null);
  const [curaSecondFilament, setCuraSecondFilament] = useState("");
  const [curaProfileError, setCuraProfileError] = useState("");
  const [curaProfileBusy, setCuraProfileBusy] = useState(false);
  const [curaNozzleChoice, setCuraNozzleChoice] = useState(null);
  const [curaNozzleLookup, setCuraNozzleLookup] = useState(null);
  const [curaRecipe, setCuraRecipe] = useState(null);
  const [curaModelTools, setCuraModelTools] = useState({});
  const [curaTowers, setCuraTowers] = useState({});
  const [curaStandby, setCuraStandby] = useState({});
  const [curaAutoSupports, setCuraAutoSupports] = useState({});
  const [curaAdaptiveLayers, setCuraAdaptiveLayers] = useState({});
  const [curaSpiralVase, setCuraSpiralVase] = useState({});
  const [curaSupportStructure, setCuraSupportStructure] = useState({});
  const [curaSupportPlacement, setCuraSupportPlacement] = useState({});
  const [curaIroning, setCuraIroning] = useState({});
  const [curaSeamPosition, setCuraSeamPosition] = useState({});
  const [curaSparseInfillPattern, setCuraSparseInfillPattern] = useState({});
  const [curaExterior, setCuraExterior] = useState({});
  const [curaProcess, setCuraProcess] = useState({});
  const [curaAdhesion, setCuraAdhesion] = useState({});
  const openedCuraDraft = useRef(null);
  const [openedCuraProject, setOpenedCuraProject] = useState(null);
  const [curaSwatchAssignments, setCuraSwatchAssignments] = useState({});
  const awaitingSlicePreviewRef = useRef(null);
  const [customBed, setCustomBed] = useState({ enabled: false, x: "220", y: "220" });
  const [flushSettings, setFlushSettings] = useState(null);
  const [slotFilamentProfiles,setSlotFilamentProfiles] = useState([]);
  const [prusaNativeTools,setPrusaNativeTools] = useState(null);
  const [profileLineages, setProfileLineages] = useState({});
  const [workerConfigured, setWorkerConfigured] = useState(false);
  const [workerDeploymentEnabled, setWorkerDeploymentEnabled] = useState(false);
  const [canVerifyProfiles, setCanVerifyProfiles] = useState(false);
  const [verifyingProfiles, setVerifyingProfiles] = useState(false);
  const [mayCancel, setMayCancel] = useState(false);
  const [mayDeleteDraft, setMayDeleteDraft] = useState(false);
  const [printSelection, setPrintSelection] = useState(null);
  const [pendingPrintStart, setPendingPrintStart] = useState(null);
  const [previewFile, setPreviewFile] = useState(null);
  const projectFileRef=useRef(null);
  const [externalPreview, setExternalPreview] = useState(null);
  const [externalReport, setExternalReport] = useState(null);
  const [externalReviewOpen, setExternalReviewOpen] = useState(false);
  const [externalError, setExternalError] = useState("");
  const [projectName,setProjectName]=useState("MakerVault project");
  const [projectNameAction,setProjectNameAction]=useState(null);
  const [projectNameInput,setProjectNameInput]=useState("");
  const openProjectNameDialog=mode=>{
    setProjectNameInput(projectName||"MakerVault project");
    setProjectNameAction(mode);
  };
  const projectFilename=name=>{
    const safe=String(name||"MakerVault project").trim()
      .replace(/[\\/:*?"<>|\x00-\x1f\x7f]/g,"-").replace(/\.+$/g,"").slice(0,80).trim();
    return (safe||"MakerVault project")+".3mf";
  };
  // Multi-plate project; existing code reads only the active plate.
  const [projectPlates,setProjectPlates] = useState([{id:"plate-1",name:"Plate 1",objects:[],volumes:[]}]);
  const [activePlateId,setActivePlateId] = useState("plate-1");
  const activePlate=projectPlates.find(item=>item.id===activePlateId)||projectPlates[0];
  const plateObjects=useMemo(()=>hydratePlateObjects(activePlate),[activePlate]);
  const plateLabel=activePlate?.name??"Plate 1";
  const primeTower=activePlate?.prime_tower||null;
  const curaTower = curaTowers[activePlateId];
  const curaTowerWidth = curaRecipe?.bed?.tower_width_mm;
  function setCuraStandbyTool(tool, target) {
    setCuraStandby(current => {
      const next = [...(current[activePlateId] || [null, null])];
      next[tool] = target;
      return {...current, [activePlateId]: curaToolStandby(next)};
    });
  }
  const setCuraTowerPosition = useCallback(position => {
    setCuraTowers(current => current[activePlateId]?.enabled ? ({
      ...current, [activePlateId]: {enabled: true, position: {
        x: position.x, y: position.y,
        ...(current[activePlateId].position?.tools ? {tools: current[activePlateId].position.tools} : {}),
      }},
    }) : current);
  }, [activePlateId]);
  const setCuraTowerTool = useCallback((tool, key, value) => {
    setCuraTowers(current => {
      const tower = current[activePlateId];
      if (!tower?.enabled || !tower.position) return current;
      const tools = [0, 1].map(index => ({...tower.position.tools?.[index]}));
      if (value == null) delete tools[tool][key];
      else tools[tool][key] = value;
      const {x, y} = tower.position;
      const position = Object.keys(tools[0]).length || Object.keys(tools[1]).length ? {x, y, tools} : {x, y};
      return {...current, [activePlateId]: {...tower, position}};
    });
  }, [activePlateId]);
  const toggleCuraTower = useCallback(enabled => {
    setCuraTowers(current => ({...current, [activePlateId]: {
      enabled, position: current[activePlateId]?.position || null,
    }}));
  }, [activePlateId]);
  const setPrimeTower=useCallback(position=>{
    setProjectPlates(current=>current.map(plate=>plate.id===activePlateId
      ?{...plate,...(position?{prime_tower:position}:{prime_tower:undefined})}:plate));
  },[activePlateId]);
  const setPlateObjects=useCallback((updater, options = {})=>{
    setProjectPlates(current=>current.map(item=>item.id===activePlateId
      ?updateCanonicalPlate(item,typeof updater==="function"?updater(hydratePlateObjects(item)):updater,options):item));
  },[activePlateId]);
  const setPlateLabel=useCallback(value=>{
    setProjectPlates(current=>current.map(item=>item.id===activePlateId
      ?{...item,name:typeof value==="function"?value(item.name):value}:item));
  },[activePlateId]);
  const addProjectPlate=()=>{
    if(projectPlates.length>=8)return;
    const id="plate-"+(typeof crypto!=="undefined"&&crypto.randomUUID
      ?crypto.randomUUID():Math.random().toString(36).slice(2));
    const used=new Set(projectPlates.map(item=>item.name));
    let number=projectPlates.length+1;
    while(used.has("Plate "+number))number++;
    setProjectPlates(current=>[...current,{id,name:"Plate "+number,objects:[],volumes:[]}]);
    setActivePlateId(id);setPlateValidation(null);
  };
  const removeProjectPlate=id=>{
    if(projectPlates.length<=1)return;
    const target=projectPlates.find(item=>item.id===id);
    if((target?.objects.length||target?.volumes?.length)&&!window.confirm("Remove "+target.name+" and its "+
      target.objects.length+" model(s) and "+(target.volumes?.length||0)+" volume(s) from this project?"))return;
    const remaining=projectPlates.filter(item=>item.id!==id);
    setProjectPlates(remaining);
    if(activePlateId===id)setActivePlateId(remaining[0].id);
    setPlateValidation(null);
  };
  const chooseProjectPlate=id=>{
    if(!projectPlates.some(item=>item.id===id))return;
    setActivePlateId(id);setPlateValidation(null);
  };
  const moveProjectModels=(instanceIds,destinationId)=>{
    if(destinationId===activePlateId || !projectPlates.some(p=>p.id===destinationId))return;
    const destination=projectPlates.find(item=>item.id===destinationId);
    let transfer;
    try {
      transfer=movePrintablesPreservingVolumes(plateObjects,instanceIds);
    } catch (err) {
      setError(err.message||"Could not preserve independent volumes on the original plate.");
      return;
    }
    if(!transfer.moving.length)return;
    if(destination.objects.length+transfer.moving.length>200){
      setError("Destination plate cannot contain more than 200 objects.");return;
    }
    setProjectPlates(current=>current.map(plate=>plate.id===activePlateId
      ?canonicalPlate({...plate,objects:transfer.remaining})
      :plate.id===destinationId?canonicalPlate({...plate,objects:[...hydratePlateObjects(plate),...transfer.moving]}):plate));
    setPlateValidation(null);
    setNotice("Moved "+transfer.moving.length+" model(s) to "+destination.name+
      ". Independent modifier and negative volumes remain on their original plate.");
  };
  const importProjectFile=async file=>{
    if(!file||busy||loading||!canPrepare)return;
    if(!/\.3mf$/i.test(file.name)){setError("Choose a 3MF project file.");return;}
    if(projectPlates.some(plate=>plate.objects.length)&&
       !window.confirm("Replace the current unsaved multi-plate workspace with this project?"))return;
    setBusy(true);setError("");setNotice("");
    try{
      const data=new FormData();data.append("file",file);
      const result=await apiFetch("/api/printing/slicer/projects/import/",{
        method:"POST",body:data,
      });
      if (result.external_import_token) {
        setExternalError("");
        setExternalPreview({file, report: result.external_project, token: result.external_import_token});
        return;
      }
      setExternalReport(null);
      // Imported project volumes are canonical plate-level records, not STL
      // children. Migrate legacy inline world regions without losing them.
      setProjectPlates(result.plates.map(canonicalPlate));
      setActivePlateId(result.active_plate_id);
      setPlateValidation(null);
      setPlateLocalAssets(current=>[...current,...result.files]);
      manuallyColouredModels.current=new Set(result.plates.flatMap(plate=>
        plate.objects.map(item=>item.instance_id)));
      const config=result.configuration||{};
      setProjectName(config.project_name||"MakerVault project");
      openedCuraDraft.current = null;
      setOpenedCuraProject(null);
      setCuraRecipe(null);
      setCuraModelTools({});
      setCuraAutoSupports({});
      setCuraAdaptiveLayers({});
      setCuraSpiralVase({});
      setCuraSupportStructure({});
      setCuraSupportPlacement({});
      setCuraIroning({});
      setCuraSeamPosition({});
      setCuraSparseInfillPattern({});
      setCuraExterior({});
      setCuraProcess({});
      setCuraAdhesion({});
      setCuraSwatchAssignments({});
      setCuraTowers({});
      setCuraStandby({});
      setFlushSettings(null);
      setSlotFilamentProfiles([]);
      setPrusaNativeTools(null);
      if (config.engine === "cura") {
        // Keep an already chosen local Library printer, never one from the file.
        setForm(current => ({...initialForm, engine: "cura", engine_version: config.cura_project?.selection.version || "",
          printer_id: printers.some(printer => String(printer.id) === String(current.printer_id)) ? current.printer_id : ""}));
        setProcessOverrides({});
        setOpenedCuraProject({recipe: config.cura_project, size: config.build_volume_mm});
        setEditorOpen(true);
        const selection = config.cura_project?.selection;
        setNotice("Cura project opened with " + result.plates.length + " plates. " +
          (selection ? "Saved source: Cura " + selection.version + " · " + selection.machine + ". " : "") +
          "Choose signed Cura profiles before slicing. No jobs were queued.");
        return;
      }
      const allProfiles=[...profiles];
      const profileAvailable=(id,kind)=>allProfiles.some(profile=>
        String(profile.id)===String(id)&&profile.kind===kind);
      // Only restore native identities still present on this installation.
      // Missing/foreign profiles must be chosen explicitly before slicing.
      setForm(current=>({
        ...current,
        ...(config.engine?{engine:config.engine}:{}),
        ...(config.engine_version?{engine_version:config.engine_version}:{}),
        ...(config.nozzle_mm?{nozzle_mm:String(config.nozzle_mm)}:{}),
        plate: "default",
        printer_profile_id:profileAvailable(config.printer?.profile_id,"printer")
          ?config.printer.profile_id:"",
        filament_profile_id:profileAvailable(config.filament?.profile_id,"filament")
          ?config.filament.profile_id:"",
        process_profile_id:profileAvailable(config.process?.profile_id,"process")
          ?config.process.profile_id:"",
        printer_preset:config.printer?.preset||current.printer_preset,
        filament_preset:config.filament?.preset||current.filament_preset,
        process_preset:config.process?.preset||current.process_preset,
        spool_id:spools.some(spool=>String(spool.id)===String(config.filament?.spool_id))
          ?config.filament.spool_id:"",
        printer_id:printers.some(printer=>String(printer.id)===String(config.printer?.id))
          ?config.printer.id:"",
      }));
      setProcessOverrides(config.process?.overrides||{});
      setEditorOpen(true);
      setNotice("Project restored with "+result.plates.length+
        " plates. Review native profiles before slicing.");
    }catch(err){setError(err.message||"Could not import project 3MF.");}
    finally{setBusy(false);}
  };
  async function commitExternalProject() {
    if (!externalPreview || busy || !canPrepare) return;
    const {file, token} = externalPreview;
    setBusy(true); setExternalError("");
    try {
      const data = new FormData();
      data.append("file", file);
      data.append("external_import_token", token);
      const result = await apiFetch("/api/printing/slicer/projects/import/", {method: "POST", body: data});
      setProjectPlates(result.plates.map(canonicalPlate));
      setActivePlateId(result.active_plate_id);
      setPlateValidation(null);
      refreshPlateValidation(epoch => epoch + 1);
      setPlateLocalAssets(current => [...current, ...result.files]);
      manuallyColouredModels.current = new Set(result.plates.flatMap(plate => plate.objects.map(row => row.instance_id)));
      setForm(current => ({...current, input_asset_id: result.plates[0].objects[0].asset_id}));
      setProjectName(result.external_project.project_name);
      setProcessOverrides({});
      setFlushSettings(null);
      setSlotFilamentProfiles([]);
      setPrusaNativeTools(null);
      openedCuraDraft.current = null;
      setOpenedCuraProject(null);
      setCuraModelTools({}); setCuraSwatchAssignments({});
      setCuraAutoSupports({}); setCuraAdaptiveLayers({}); setCuraSpiralVase({});
      setCuraSupportStructure({}); setCuraSupportPlacement({});
      setCuraIroning({}); setCuraSeamPosition({}); setCuraSparseInfillPattern({});
      setCuraExterior({}); setCuraProcess({}); setCuraAdhesion({});
      setCuraTowers({}); setCuraStandby({});
      setExternalReport(result.external_project);
      setExternalPreview(null);
      setEditorOpen(true);
      setError("");
      setNotice("3MF imported. Review the imported settings and match the printer and filaments before slicing.");
    } catch (err) {
      setExternalError(err.message || "Could not import project 3MF.");
    } finally {
      setBusy(false);
    }
  }

  function assignExternalMaterialSlots(selections) {
    if (!externalReport || busy || !canPrepare || !selectedPrinter) return;
    setExternalError("");
    const slotById = new Map((selectedPrinter.slots || []).filter(slot =>
      slot.is_loaded && Number.isInteger(Number(slot.slot_index)) && slot.slot_index != null &&
      Number(slot.slot_index) >= 0 && Number(slot.slot_index) <= 63
    ).map(slot => [String(slot.id), slot]));
    const assignment = new Map();
    const selected = Object.values(selections).filter(Boolean);
    if (new Set(selected).size !== selected.length || selected.some(id => !slotById.has(id))) {
      setExternalError("Choose a different currently loaded slot for each source filament.");
      return;
    }
    for (const plate of externalReport.plates) for (const row of plate.objects) {
      const slot = slotById.get(selections[row.material]);
      if (slot && row.instance_id) assignment.set(row.instance_id, {
        printer_id: String(selectedPrinter.id), slot_id: String(slot.id), slot_index: Number(slot.slot_index),
      });
    }
    const count = projectPlates.flatMap(plate => plate.objects).filter(row => assignment.has(row.instance_id)).length;
    if (!count) {
      setExternalError("No matching imported models remain on the plates.");
      return;
    }
    setProjectPlates(current => current.map(plate => ({...plate, objects: plate.objects.map(row =>
      assignment.has(row.instance_id) ? {...row, material_slot: assignment.get(row.instance_id)} : row)})));
    setPlateValidation(null);
    refreshPlateValidation(epoch => epoch + 1);
    setExternalReviewOpen(false);
    setNotice("Mapped " + count + " imported models to loaded slots. Review filament profiles before slicing.");
  }

  async function applyExternalProcessSettings() {
    if (!externalReport || busy || !canPrepare) return;
    setExternalError("");
    setBusy(true);
    try {
      const proposed = externalReport.controls;
      if (form.engine === "cura") {
        if (!curaRecipe?.nozzle || curaRecipe.nozzle.plain_only || !curaRecipe.bed?.object_walls ||
            (curaRecipe.bed.tools ?? 1) !== 1 || flushSettings || projectPlates.some(plate =>
              !curaPlateAdmission(hydratePlateObjects(plate), plate.volumes || [], curaTowers[plate.id], plate.id).adaptiveAvailable))
          throw new Error("Choose compatible signed Cura profiles and a nozzle for the imported plates before applying settings.");
        const compatible = curaPlateProcess(proposed);
        if (!Object.keys(compatible).length) throw new Error("None of the source settings fit the selected Cura controls.");
        setCuraProcess(current => ({...current, ...Object.fromEntries(projectPlates.map(plate =>
          [plate.id, {...current[plate.id], ...compatible}]))}));
        setNotice(Object.keys(compatible).length + " imported Cura print settings applied to the project plates.");
      } else {
        if (!form.process_profile_id || !forKind("process").some(row => row.id === form.process_profile_id))
          throw new Error("Choose an installed process profile for the current engine first.");
        const profileId = form.process_profile_id;
        const native = await apiFetch("/api/printing/slicer/profiles/" + profileId + "/settings/");
        if (native.profile_id !== profileId || native.engine !== form.engine)
          throw new Error("The selected process profile changed. Check it and try again.");
        const compatible = Object.fromEntries(Object.entries(proposed).filter(([key, value]) => {
          const field = native.fields?.[key];
          return field && Number.isFinite(value) && value >= field.minimum && value <= field.maximum && (!field.integer || Number.isInteger(value));
        }));
        if (!Object.keys(compatible).length) throw new Error("None of the source settings are supported by this profile.");
        if (["crealityprint", "bambustudio"].includes(form.engine)) {
          // These engine paths use native profiles, not session overrides.
          // Derive a new candidate from the selected native preset, never
          // from printer/material commands embedded in the imported archive.
          const name = externalReport.project_name + " · 3MF print settings " + new Date().toISOString().slice(11, 23).replaceAll(":", "-");
          const saved = await apiFetch("/api/printing/slicer/profiles/" + profileId + "/save-process/", {
            method: "POST", body: {name, settings: compatible},
          });
          setProfiles(current => [saved.profile, ...current]);
          manuallyChosenProfiles.current.add("process");
          setForm(current => ({...current, process_profile_id: saved.profile.id, process_preset: saved.profile.name}));
          setProcessOverrides({});
        } else {
          setProcessOverrides(current => ({...current, ...compatible}));
        }
        setNotice(Object.keys(compatible).length + " compatible print settings applied." +
          (Object.keys(compatible).length < Object.keys(proposed).length ? " Other source settings were not applied." : ""));
      }
      setExternalReviewOpen(false);
    } catch (err) {
      setExternalError(err.message || "Could not apply the imported print settings.");
    } finally {
      setBusy(false);
    }
  }

  const [processOverrides, setProcessOverrides] = useState({});
  // Keep temporary STL filenames and preview URLs when switching between
  // the setup plate and the interactive editor.
  const [plateLocalAssets, setPlateLocalAssets] = useState([]);
  const localAssetsRef = useRef([]);
  localAssetsRef.current = plateLocalAssets;
  useEffect(() => () => {
    localAssetsRef.current.forEach(asset => {
      if (asset.url?.startsWith("blob:")) URL.revokeObjectURL(asset.url);
    });
  }, []);
  const [editorOpen, setEditorOpen] = useState(false);
  const [plateValidation, setPlateValidation] = useState(null);
  // A reopened failed/draft job can reuse the mounted editor and identical
  // geometry. Explicitly request fresh validation after clearing its snapshot.
  const [plateValidationEpoch, refreshPlateValidation] = useState(0);
  const unresolvedPlateIssues = !plateValidation ||
    plateValidation.signature !== JSON.stringify(plateObjects) ||
    plateValidation.issues.length > 0;
  const slicerPageRef = useRef(null);
  const openedDraftRef = useRef(null);
  const manuallyColouredModels = useRef(new Set());
  const manuallyChosenProfiles = useRef(new Set());
  const [profileSuggestions, setProfileSuggestions] = useState({});
  const [nativePlate, setNativePlate] = useState(null);
  const [importFile, setImportFile] = useState(null);
  const [importKind, setImportKind] = useState("printer");
  const [officialQuery, setOfficialQuery] = useState("");
  const [officialVendor, setOfficialVendor] = useState("");
  const [officialProfileVersion, setOfficialProfileVersion] = useState("2.5.0");
  const [officialProfileVersions, setOfficialProfileVersions] = useState([]);
  const [officialBrand, setOfficialBrand] = useState("");
  const [officialBrands, setOfficialBrands] = useState([]);
  const [officialVendors, setOfficialVendors] = useState([]);
  const [officialSourceInfo, setOfficialSourceInfo] = useState(null);
  const [officialResults, setOfficialResults] = useState(null);
  const [officialSearchParams, setOfficialSearchParams] = useState("");
  const [materialProfileMatches, setMaterialProfileMatches] = useState(null);
  const [officialBusy, setOfficialBusy] = useState(false);
  const [officialError, setOfficialError] = useState("");
  const [officialImportNotice, setOfficialImportNotice] = useState("");
  const [officialImportTarget, setOfficialImportTarget] = useState("");
  const [officialModels, setOfficialModels] = useState([]);
  const [officialModel, setOfficialModel] = useState("");
  const [officialManualModel, setOfficialManualModel] = useState("");
  const [officialModelsBusy, setOfficialModelsBusy] = useState(false);
  const [importName, setImportName] = useState("");
  const [importSource, setImportSource] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    if (!pendingPrintStart) return undefined;
    let active = true;
    let reading = false;
    let checks = 0;
    const {printerId, connectionId, requestId} = pendingPrintStart;
    const check = async () => {
      if (!active || reading) return;
      if (++checks > 48) {
        setPendingPrintStart(null);
        setNotice("Print-start confirmation is still unavailable. Check the printer's live job. " +
          "Request ID: " + requestId + ". The start command was not resent.");
        return;
      }
      reading = true;
      try {
        // Read only the existing journal; the backend will poll printer
        // telemetry at a bounded rate. Never issue another print command.
        const response = await apiFetch("/api/printing/printers/" +
          encodeURIComponent(printerId) + "/connections/" +
          encodeURIComponent(connectionId) + "/gcode/submissions/" +
          encodeURIComponent(requestId) + "/");
        if (!active) return;
        const receipt = response?.submission;
        if (!receipt || String(receipt.request_id) !== String(requestId)) return;
        if (receipt.status === "started" &&
            !/awaiting .*verif|without acknowledgement|awaiting live job|commands dispatched|not acknowledge|unknown outcome/i.test(receipt.message || "")) {
          setPendingPrintStart(null);
          setNotice("Print start verified against the printer's live job for " +
            (receipt.remote_path || "the submitted file") + ".");
        } else if (receipt.status === "rejected" || receipt.status === "failed") {
          setPendingPrintStart(null);
          setError(receipt.message || "Printer did not confirm the print start.");
        }
      } catch (_error) {
        // Transient telemetry/HTTP failures are neither acceptance nor proof
        // that a print failed. Retain the existing request for later checks.
      } finally {
        reading = false;
      }
    };
    void check();
    const timer = window.setInterval(check, 2500);
    return () => { active = false; window.clearInterval(timer); };
  }, [pendingPrintStart]);


  const stlFiles = useMemo(() => {
    const visible = files.filter(file => file.category === "mesh" && /\.stl$/i.test(file.filename || file.name || ""));
    const hidden = jobs.flatMap(job => job.temporary_inputs || []);
    return [...visible, ...hidden.filter(file => !visible.some(item => String(item.id) === String(file.id)))
      .filter((file, index, all) => all.findIndex(item => String(item.id) === String(file.id)) === index)];
  }, [files, jobs]);

  const [workspaceEpoch, setWorkspaceEpoch] = useState(0);
  const resetSlicerWorkspace = () => {
    if (busy || loading || !canPrepare) return;
    // Start a clean plate without changing the current slicer setup or view.
    // Keep the exact engine/version and profile IDs together: the catalogue
    // and cached native bed information are scoped to those selections.
    const hasWork = projectPlates.some(plate =>
      plate.objects.length || (plate.volumes || []).length) ||
      Object.keys(processOverrides).length > 0 || flushSettings !== null ||
      slotFilamentProfiles.length > 0 || prusaNativeTools !== null;
    if (hasWork && !window.confirm(
      "Start a new empty slicer project? Unsaved models, volumes and plate edits will be discarded. The selected engine, printer and profiles will stay the same. Saved drafts and files are not deleted.")) return;
    plateLocalAssets.forEach(asset => {
      if (asset.url?.startsWith("blob:")) URL.revokeObjectURL(asset.url);
    });
    setPlateLocalAssets([]);
    setProjectPlates([{id:"plate-1",name:"Plate 1",objects:[],volumes:[]}]);
    setActivePlateId("plate-1");
    setProjectName("MakerVault project");
    setExternalReport(null);
    setForm(current => ({ ...current, input_asset_id: "" }));
    setProcessOverrides({});
    setFlushSettings(null);
    setSlotFilamentProfiles([]);
    setPrusaNativeTools(null);
    setCustomBed({enabled:false,x:"220",y:"220"});
    setPlateValidation(null);
    setWorkspaceEpoch(epoch => epoch + 1);
    refreshPlateValidation(epoch => epoch + 1);
    manuallyColouredModels.current.clear();
    setProfileModal("");
    setShowDrafts(false);
    openedCuraDraft.current = null;
    setOpenedCuraProject(null);
    setCuraTowers({});
    setCuraStandby({});
    setCuraModelTools({});
    setCuraSwatchAssignments({});
    setCuraAutoSupports({});
    setCuraAdaptiveLayers({});
    setCuraSpiralVase({});
    setCuraSupportStructure({});
    setCuraSupportPlacement({});
    setCuraIroning({});
    setCuraSeamPosition({});
    setCuraSparseInfillPattern({});
    setCuraExterior({});
    setCuraProcess({});
    setCuraAdhesion({});
    setPreviewJobId(null);
    awaitingSlicePreviewRef.current = null;
    setError("");
    setNotice("New empty slicer project. Your engine, printer and profiles are unchanged.");
  };

  const update = (name, value) => {
    if (["engine", "engine_version", "process_preset", "process_profile_id"].includes(name))
      setProcessOverrides({});
    setForm(current => {
    if (name === "engine" || name === "engine_version") return {
      ...current, [name]: value,
      plate: value !== current[name] ? "default" : current.plate,
      printer_profile_id: "", filament_profile_id: "", process_profile_id: "",
    };
    if (name.endsWith("_preset")) return {
      ...current, [name]: value,
      [name.replace("_preset", "_profile_id")]: "",
    };
    return { ...current, [name]: value };
    });
  };
  // Saved profiles belong to the selected engine AND its exact installed
  // version. Keeping older versions in the database is useful for returning
  // to an older engine, but showing them here makes them look selectable.
  const visibleSavedProfiles = useMemo(() => profilesForEngineVersion(
    profiles, form.engine, form.engine_version,
    { managing: managingSavedProfiles, showDependencies: showProfileDependencies }
  ), [profiles, form.engine, form.engine_version, managingSavedProfiles, showProfileDependencies]);
  const kindSavedProfiles = visibleSavedProfiles.filter(profile =>
    savedProfileKind === "all" || profile.kind === savedProfileKind);
  const vendorSavedProfiles = kindSavedProfiles.filter(profile =>
    savedProfileVendor === "all" || profileFacets(profile).vendor === savedProfileVendor);
  const modelSavedProfiles = vendorSavedProfiles.filter(profile =>
    savedProfileModel === "all" || profileFacets(profile).model === savedProfileModel);
  const filteredSavedProfiles = modelSavedProfiles.filter(profile => {
    if (savedProfileMaterial !== "all" && profileFacets(profile).material !== savedProfileMaterial) return false;
    const term = savedProfileSearch.trim().toLowerCase();
    if (!term) return true;
    const facets = profileFacets(profile);
    return [profile.name, profile.provenance, profile.kind, facets.vendor, facets.model, facets.material]
      .some(value => String(value || "").toLowerCase().includes(term));
  });
  const stockPrinterProfile = isPrusa3Stock(form.engine,form.engine_version) ?
    profiles.find(row=>row.id===form.printer_profile_id && row.engine===form.engine &&
      row.engine_version===form.engine_version && row.kind==="printer") : null;
  const forKind = kind => profiles.filter(profile =>
    profile.engine === form.engine && profile.engine_version === form.engine_version &&
    profile.kind === kind && !isInternalNativeProfile(profile) && stockProfileMatchesPrinter(profile,stockPrinterProfile)
  );
  const profileChoiceLabel = (profile, choices, fallback = readableNativeProfile(profile).name) => profile.engine === "cura" && profile.cura_source?.path &&
    choices.some(other => other.id !== profile.id && other.name === profile.name)
    ? profile.name + " · " + profile.cura_source.path.split("/").pop()
    : fallback;
  const selectedCuraPrinter = form.engine === "cura" ? forKind("printer").find(p => p.id === form.printer_profile_id) : null;
  let importedCuraSelection = null;
  let importedCuraError = "";
  if (selectedCuraPrinter) {
    try {
      importedCuraSelection = signedCuraSelection(form.engine_version, selectedCuraPrinter,
        forKind("filament").find(p => p.id === form.filament_profile_id),
        forKind("process").find(p => p.id === form.process_profile_id),
        forKind("filament").find(p => p.id === curaSecondFilament));
    } catch (err) { importedCuraError = err.message; }
  }
  const importedCuraKey = importedCuraSelection ? JSON.stringify(importedCuraSelection) : "";
  const singleCuraTool = selectedCuraPrinter?.cura_source?.native_tools === 1;
  const nozzleLookupKey = profileModal === "change" && singleCuraTool ? importedCuraKey : "";
  useEffect(() => {
    if (!nozzleLookupKey) return undefined;
    const controller = new AbortController();
    const {selection, receipt} = JSON.parse(nozzleLookupKey);
    setCuraNozzleLookup(null);
    apiFetch(curaNozzleOptionsPath, {
      method: "POST", signal: controller.signal, body: curaNozzleRequest(selection, receipt),
    }).then(reply => {
      if (controller.signal.aborted) return;
      const options = checkedCuraNozzleOptions(reply, selection, receipt);
      setCuraNozzleLookup({key: nozzleLookupKey, options, catalogue: reply.catalogue_nozzle_options || []});
    }).catch(err => {
      if (!controller.signal.aborted) {
        setCuraNozzleLookup({key: nozzleLookupKey, error: err.message || "Could not check nozzle sizes."});
      }
    });
    return () => controller.abort();
  }, [nozzleLookupKey]);
  useEffect(() => {
    setCuraNozzleChoice(null);
    setCuraProfileError("");
  }, [profileModal, importedCuraKey]);

  const nozzleLookup = nozzleLookupKey && curaNozzleLookup?.key === nozzleLookupKey ? curaNozzleLookup : null;
  const curaVariantOptions = nozzleLookup?.options || [];
  const curaCatalogueVariants = nozzleLookup?.catalogue || [];
  const appliedNozzle = importedCuraSelection && curaRecipe?.sourceReceipt === importedCuraSelection.receipt &&
    Object.entries(importedCuraSelection.selection).every(([key, value]) => curaRecipe[key] === value)
    ? curaRecipe.variant_path : "";
  const selectedNozzle = curaNozzleChoice?.key === nozzleLookupKey ? curaNozzleChoice.path : appliedNozzle;
  const curaVariant = curaVariantOptions.find(row => row.variant_path === selectedNozzle);
  const curaNozzleStatus = !importedCuraSelection
    ? "Select matching printer, filament and process profiles to check nozzle sizes."
    : !singleCuraTool ? "This printer uses the nozzle sizes set by its Cura profile."
    : !nozzleLookup ? "Checking nozzle sizes…"
    : nozzleLookup.error ? "Could not check nozzle sizes: " + nozzleLookup.error
    : !curaVariantOptions.length && curaCatalogueVariants.length
      ? "Cura lists these nozzle sizes, but MakerVault has not verified slicing with this profile combination."
      : !curaVariantOptions.length ? "No alternate nozzle sizes match the selected Cura printer, filament and process. The profile default is still available."
      : "";
  async function applyImportedCuraProfiles() {
    if (!importedCuraSelection || curaProfileBusy || !canPrepare) return;
    if (selectedNozzle && !curaVariant) {
      setCuraProfileError("Check the selected nozzle, or choose Profile default before applying these profiles.");
      return;
    }
    const {selection, receipt, labels} = importedCuraSelection;
    const exact = {...selection, ...(curaVariant ? curaNozzleFields(curaVariant) : {})};
    setCuraProfileBusy(true);
    setCuraProfileError("");
    try {
      const placement = await apiFetch("/api/printing/slicer/cura-preview/placement/", {
        method: "POST", body: {version:selection.version, machine:selection.machine},
      });
      const recipe = resumeCuraDraftRecipe({selection:exact, receipt, nozzle:curaVariant?.nozzle}, {
        ...placement, verifiedNozzleOptions: curaVariant ? [curaVariant] : [],
      }, {requireQueue: !!curaVariant});
      configureCuraPlate({...recipe, ...labels});
    } catch (err) {
      setCuraProfileError(err.message || "Could not apply the selected profiles.");
    } finally { setCuraProfileBusy(false); }
  }
  // A named printer-specific filament may also be referenced as a native
  // inheritance parent elsewhere. That does not make it unsuitable when
  // the operator deliberately imports it for a physical feeder slot.
  const slotFilamentChoices = useMemo(() => profiles.filter(profile =>
    profile.engine === form.engine && profile.engine_version === form.engine_version &&
    profile.kind === "filament" && !/@\s*.*\bbase\s*$/i.test(profile.name || "")),
    [profiles, form.engine, form.engine_version]);
  const engineVersions = [...new Set([
    ...engines.filter(item => item.key === form.engine).flatMap(item =>
      [item.installed_version, ...(Array.isArray(item.installed_versions) ? item.installed_versions : [])]),
    ...profiles.filter(item => item.engine === form.engine).map(item => item.engine_version),
    form.engine_version,
  ].filter(Boolean))].sort((a,b) => b.localeCompare(a,undefined,{numeric:true}));

  useEffect(() => {
    if (!stockPrinterProfile) return;
    const mismatched = ["process","filament"].filter(kind => {
      const record=profiles.find(row=>row.id===form[kind+"_profile_id"]);
      return record && !stockProfileMatchesPrinter(record,stockPrinterProfile);
    });
    if (!mismatched.length) return;
    setForm(current=>({...current,...Object.fromEntries(mismatched.flatMap(kind=>
      [[kind+"_profile_id",""],[kind+"_preset",""]]))}));
    if (mismatched.includes("process")) setProcessOverrides({});
  },[stockPrinterProfile,profiles,form.process_profile_id,form.filament_profile_id]);

  const selectNativeProfile = (kind, id) => {
    if (kind === "process") setProcessOverrides({});
    // Flushing depends on the exact verified machine, filament and process
    // presets. Never silently reuse an old printer’s directional matrix.
    setFlushSettings(null);
    // Per-slot filament presets are independent of the selected default native
    // profile. Do not discard their session bindings on profile changes.
    manuallyChosenProfiles.current.add(kind);
    const profile = profiles.find(item => item.id === id);
    setForm(current => ({
      ...current,
      [kind + "_profile_id"]: id,
      ...(kind === "printer" && id !== current.printer_profile_id ? {plate: "default"} : {}),
      ...(profile ? { [kind + "_preset"]: profile.name } : {}),
    }));
  };
  const changeSessionPrinter = printerId => {
    const printer = printers.find(item => String(item.id) === String(printerId));
    // A changed physical printer must never silently reuse the previous
    // machine's verified native presets or nozzle geometry.
    manuallyChosenProfiles.current.clear();
    setProfileSuggestions({});
    setFlushSettings(null);
    setSlotFilamentProfiles([]);
    // Physical CFS/AMS slot IDs belong to the previously registered printer.
    // Preserve every model and visual colour, but clear invalid physical
    // bindings on *all* plates before using another printer.
    setProjectPlates(current => current.map(plate => ({
      ...plate, objects: plate.objects.map(({ material_slot: oldSlot, ...object }) => ({
        ...object,
        // Preserve painted previews while dropping advisory bindings to the
        // previous printer. Logical palette indices are not physical slots.
        ...(object.colour_paint ? {colour_paint:{
          ...object.colour_paint,
          palette:(object.colour_paint.palette || []).map(({printer_id,slot_id,slot_index,...swatch}) => swatch),
        }} : {}),
      })),
    })));
    setForm(current => ({
      ...current,
      printer_id: String(printerId),
      plate: "default",
      spool_id: "",
      nozzle_mm: String(printer?.nozzle_mm || "0.40"),
      printer_profile_id: "", filament_profile_id: "", process_profile_id: "",
      printer_preset: "", filament_preset: "", process_preset: "",
    }));
    setError("");
    setNotice("Printer selection changed. Choose compatible native profiles for the new printer before saving or slicing.");
  };
  const selectedPrinter = printers.find(item => String(item.id) === form.printer_id);
  const curaPrinterCover = useMemo(
    () => curaCataloguePrinterImage(curaRecipe, printerCatalogueModels, selectedPrinter?.catalogue),
    [curaRecipe?.machine, curaRecipe?.printerLabel, printerCatalogueModels, selectedPrinter?.catalogue],
  );
  const selectedSpool = spools.find(item => String(item.id) === String(form.spool_id));
  const selectedSpoolHex = slicerSpoolHex(selectedSpool);
  const materialHint = spoolMaterial(selectedSpool);

  // Reconcile only selections the user has not explicitly changed. Defaults
  // are scoped to the exact worker engine/version; printer suggestions must
  // match the selected machine and filament must match the physical material.
  useEffect(() => {
    if (loading || !profiles.length || !form.engine_version) return;
    const next = {};
    const reasons = {};
    for (const kind of ["printer", "filament", "process"]) {
      if (manuallyChosenProfiles.current.has(kind)) continue;
      const suggestion = chooseSuggestedProfile(profiles.filter(profile => !isInternalNativeProfile(profile) &&
        stockProfileMatchesPrinter(profile,stockPrinterProfile)), jobs, {
        engine: form.engine, version: form.engine_version, kind,
        printer: selectedPrinter, nozzle: form.nozzle_mm,
        material: kind === "filament" ? materialHint : "",
      });
      if (suggestion) {
        next[kind] = suggestion.profile;
        reasons[kind] = suggestion.reason;
      }
    }
    setProfileSuggestions(reasons);
    if (!Object.keys(next).length) return;
    setForm(current => {
      let changed = false;
      const updated = { ...current };
      for (const [kind, profile] of Object.entries(next)) {
        if (current[kind + "_profile_id"] !== profile.id ||
            current[kind + "_preset"] !== profile.name) {
          if (kind === "printer" && current.printer_profile_id !== profile.id) updated.plate = "default";
          updated[kind + "_profile_id"] = profile.id;
          updated[kind + "_preset"] = profile.name;
          changed = true;
        }
      }
      return changed ? updated : current;
    });
  }, [loading, profiles, jobs, form.engine, form.engine_version, form.printer_id,
      form.nozzle_mm, form.spool_id, materialHint, selectedPrinter?.id]);


  useEffect(() => {
    if (!materialHint || !["orcaslicer", "crealityprint", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"].includes(form.engine)) {
      setMaterialProfileMatches(null);
      return undefined;
    }
    let active = true;
    setMaterialProfileMatches({ material: materialHint, loading: true });
    const params = new URLSearchParams({
      engine: form.engine, kind: "filament",
      vendor: form.engine === "orcaslicer" ? "OrcaFilamentLibrary" : form.engine === "bambustudio" ? "BBL" : form.engine === "snapmakerorca" ? "Snapmaker" : form.engine === "elegooslicer" ? "Elegoo" : form.engine === "anycubicslicernext" ? "Anycubic" : "Creality",
      version: form.engine_version, q: materialHint,
    });
    apiFetch("/api/printing/slicer/official-profiles/?" + params)
      .then(result => {
        if (active) setMaterialProfileMatches({ material: materialHint, results: result });
      })
      .catch(() => {
        if (active) setMaterialProfileMatches({ material: materialHint, unavailable: true });
      });
    return () => { active = false; };
  }, [form.engine, form.engine_version, materialHint]);

  function chooseSpool(id) {
    const spool = spools.find(item => String(item.id) === String(id));
    const hex = slicerSpoolHex(spool);
    const materialChanged = spoolMaterial(selectedSpool) !== spoolMaterial(spool);
    if (materialChanged) manuallyChosenProfiles.current.delete("filament");
    setForm(current => ({
      ...current, spool_id: id,
      ...(materialChanged ? { filament_profile_id: "", filament_preset: "" } : {}),
    }));
    // Never overwrite per-object colours explicitly edited by the user.
    if (hex) setPlateObjects(current => recolorUnmodifiedPlate(current, hex, manuallyColouredModels.current));
  }

  useEffect(() => {
    const id = hasNativePlateOptions(form.engine) || form.engine === "prusaslicer" ? form.printer_profile_id : "";
    if (!id) {
      setNativePlate(null);
      return undefined;
    }
    let active = true;
    setNativePlate({ id, loading: true });
    apiFetch("/api/printing/slicer/profiles/" + id + "/plate/")
      .then(result => {
        if (active) setNativePlate({ id, plate: result.plate });
      })
      .catch(() => {
        if (active) setNativePlate({ id, error: "Native build volume could not be inspected." });
      });
    return () => { active = false; };
  }, [form.engine, form.printer_profile_id]);
  const currentNativePlate = nativePlate?.id === form.printer_profile_id ? nativePlate?.plate : null;
  const bedTypes = currentNativePlate?.bed_types;
  const printerBedX = Number(selectedPrinter?.build_volume?.x);
  const printerBedY = Number(selectedPrinter?.build_volume?.y);
  const displayedPlate = curaRecipe ? {
    ...curaRecipe.bed,
    artwork_url: "/api/printing/slicer/official-cura-artwork/?version=" +
      encodeURIComponent(curaRecipe.version) + "&machine=" + encodeURIComponent(curaRecipe.machine),
    artwork_source: "Official signed Cura " + curaRecipe.version,
  }
    : openedCuraProject && form.engine === "cura" ? {size_mm: openedCuraProject.size}
    : customBed.enabled ? {size_mm: [Number(customBed.x), Number(customBed.y)]}
    : ["available", "partial"].includes(currentNativePlate?.status) ? currentNativePlate
    : printerBedX > 0 && printerBedY > 0 ? {...currentNativePlate, size_mm: [printerBedX, printerBedY]}
    : currentNativePlate;
  const availablePlateOptions = plateOptions(form.engine, bedTypes);
  const selectedPlateType = workbenchPlate(form.engine, bedTypes,
    form.printer_profile_id ? form.plate : "default");
  const stockBedBlock = isPrusa3Stock(form.engine,form.engine_version) && form.printer_profile_id
    ? customBed.enabled ? "Prusa 3 requires the native stock bed; disable the custom bed override."
      : currentNativePlate?.status !== "available" ? "Checking the exact Prusa 3 stock build volume…"
      : Number(form.nozzle_mm) !== .4 ? "Prusa 3 beta is qualified only for the selected stock 0.4 mm nozzle."
      : ""
    : "";
  const bedBlockReason = stockBedBlock || bedSliceBlock({
    engine: form.engine, bedTypes, selectedPlate: selectedPlateType,
    hasPrinterProfile: !!form.printer_profile_id,
    inspecting: nativePlate?.id !== form.printer_profile_id || nativePlate?.loading === true,
  });
  const choosePlate = key => update("plate", key);

  async function refresh() {
    setLoading(true);
    setError("");
    try {
      // Publish independent results when they arrive. A slow drafts or
      // profile response must not keep the verified engine list blank.
      const catalogueRequest = apiFetch("/api/printing/slicer/engines/").then(catalogue => {
        setEngines(catalogue.engines || []);
        setCanVerifyProfiles(catalogue.can_verify_profiles === true);
        setWorkerConfigured(catalogue.worker_configured === true);
        setWorkerDeploymentEnabled(catalogue.deployment_enabled === true);
        return catalogue;
      });
      const jobsRequest = apiFetch("/api/printing/slicer/jobs/").then(existing => {
        setJobs(existing.jobs || []);
        setMayCancel(existing.can_cancel === true);
        setMayDeleteDraft(existing.can_delete === true);
        setForm(current => {
          if (current.printer_id || !printers.length) return current;
          const last = (existing.jobs || []).find(job => printers.some(p => String(p.id) === String(job.printer?.id)));
          const found = printers.find(p => String(p.id) === String(last?.printer?.id))
            || (printers.filter(p => p.is_active !== false).length === 1 ? printers.find(p => p.is_active !== false) : null);
          if (!found) return current;
          return { ...current, printer_id: String(found.id), nozzle_mm: String(found.nozzle_mm || "0.4") };
        });
      });
      const profilesRequest = apiFetch("/api/printing/slicer/profiles/").then(native => {
        setProfiles(native.profiles || []);
        return native;
      });
      const [catalogueResult, nativeResult, jobsResult] = await Promise.allSettled([
        catalogueRequest, profilesRequest, jobsRequest,
      ]);
      // Do not fall back to a profile version unless worker availability
      // was actually checked.
      if (catalogueResult.status === "rejected") throw catalogueResult.reason;
      const catalogue = catalogueResult.value;
      const native = nativeResult.status === "fulfilled" ? nativeResult.value : {};
      setForm(current => {
        if (current.engine_version) return current;
        const engine = (catalogue.engines || []).find(item => item.key === current.engine);
        const installedVersion = engine?.installed_version;
        const availableProfile = (native.profiles || []).find(item => item.engine === current.engine && item.is_default)
          || (native.profiles || []).find(item => item.engine === current.engine);
        const version = installedVersion || availableProfile?.engine_version;
        return version ? { ...current, engine_version: version } : current;
      });
      if (nativeResult.status === "rejected") throw nativeResult.reason;
      if (jobsResult.status === "rejected") throw jobsResult.reason;
    } catch (err) {
      setError(err.message || "Could not load slicing drafts.");
    } finally {
      setLoading(false);
    }
  }

  // Engine lifecycle completion changes both the active native version and
  // the version-specific profile/capability set. Refresh them together without
  // reloading drafts or resetting user-authored geometry.
  const refreshEngineInstallation = useCallback(async () => {
    try {
      const [catalogue, native, lifecycle] = await Promise.all([
        apiFetch("/api/printing/slicer/engines/"),
        apiFetch("/api/printing/slicer/profiles/"),
        engineRequest(engineStatusUrl).catch(() => null),
      ]);
      if (lifecycle) setEngineLifecyclePending(
        (lifecycle.operations || []).some(operation =>
          ["queued", "downloading", "verifying", "staged", "activating"].includes(operation.status)));
      const nextEngines = catalogue.engines || [];
      setEngines(nextEngines);
      setCanVerifyProfiles(catalogue.can_verify_profiles === true);
      setWorkerConfigured(catalogue.worker_configured === true);
      setWorkerDeploymentEnabled(catalogue.deployment_enabled === true);
      setProfiles(native.profiles || []);
      setForm(current => {
        // Cura recipes keep their exact signed version. Engine Manager's
        // selection is a default for a new recipe, not a rebind.
        if (current.engine === "cura") return current;
        const record = nextEngines.find(row => row.key === current.engine);
        const active = record?.available ? record.installed_version || "" : "";
        if (active === current.engine_version) return current;
        return {...current, engine_version: active, plate: "default",
          printer_profile_id: "", filament_profile_id: "", process_profile_id: "",
          printer_preset: "", filament_preset: "", process_preset: ""};
      });
    } catch (err) {
      setError(err.message || "Could not refresh slicer capabilities and native profiles.");
    }
  }, []);

  // Continue observing an in-flight engine operation if the manager modal
  // closes, then reconcile the installed version/capabilities on completion.
  useEffect(() => {
    if (!engineLifecyclePending || profileModal === "engines") return undefined;
    const controller = new AbortController();
    let timer;
    const poll = async () => {
      try {
        const report = await engineRequest(engineStatusUrl,{signal:controller.signal});
        if (controller.signal.aborted) return;
        if (report.host_updater_connected && !(report.operations || []).some(operation =>
          ["queued", "downloading", "verifying", "staged", "activating"].includes(operation.status))) {
          setEngineLifecyclePending(false);
          refreshEngineInstallation();
          return;
        }
      } catch {
        // Do not suggest retrying a mutation if a status read temporarily fails.
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll,2500);
    };
    timer = window.setTimeout(poll,2500);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [engineLifecyclePending, profileModal, refreshEngineInstallation]);

  function configureCuraPlate(recipe) {
    const unchangedPrinter = curaRecipe?.machine === recipe.machine &&
      curaRecipe?.version === recipe.version && curaRecipe?.sourceReceipt === recipe.sourceReceipt &&
      curaRecipe?.bed.tools === recipe.bed.tools && curaRecipe?.variant_path === recipe.variant_path &&
      curaRecipe?.variant_quality_path === recipe.variant_quality_path;
    setCuraRecipe(recipe);
    if (unchangedPrinter && (curaRecipe.material !== recipe.material ||
        curaRecipe.material_2 !== recipe.material_2 || curaRecipe.quality !== recipe.quality)) setCuraStandby({});
    const pending = openedCuraProject?.recipe;
    let projectMatched = false;
    if (openedCuraProject) {
      const saved = restoreCuraProjectOptions(pending, recipe, projectPlates);
      projectMatched = saved.matched;
      setCuraModelTools(saved.tools);
      setCuraAutoSupports(saved.supports);
      setCuraAdaptiveLayers(saved.adaptive || {});
      setCuraSpiralVase(saved.spiral || {});
      setCuraSupportStructure(saved.supportStructure || {});
      setCuraSupportPlacement(saved.supportPlacement || {});
      setCuraIroning(saved.ironing || {});
      setCuraSeamPosition(saved.seamPosition || {});
      setCuraSparseInfillPattern(saved.sparseInfillPattern || {});
      setCuraExterior(saved.exterior || {});
      setCuraProcess(saved.process || {});
      setCuraAdhesion(saved.adhesion || {});
      setCuraSwatchAssignments(saved.swatches);
      setCuraTowers(saved.towers);
      setCuraStandby(saved.standby || {});
      setOpenedCuraProject(null);
    } else if (!unchangedPrinter) {
      const restored = restoreCuraDraftOptions(openedCuraDraft.current, recipe, plateObjects);
      setCuraModelTools(restored.tools);
      setCuraAutoSupports(restored.autoSupports ? {[activePlateId]: true} : {});
      setCuraAdaptiveLayers(restored.adaptiveLayers ? {[activePlateId]: true} : {});
      setCuraSpiralVase(restored.spiralVase ? {[activePlateId]: true} : {});
      setCuraSupportStructure(restored.supportStructure ? {[activePlateId]: restored.supportStructure} : {});
      setCuraSupportPlacement(restored.supportPlacement ? {[activePlateId]: restored.supportPlacement} : {});
      setCuraIroning(restored.ironingType ? {[activePlateId]: restored.ironingType} : {});
      setCuraSeamPosition(restored.seamPosition ? {[activePlateId]: restored.seamPosition} : {});
      setCuraSparseInfillPattern(restored.sparseInfillPattern ? {[activePlateId]: restored.sparseInfillPattern} : {});
      setCuraExterior(restored.exterior ? {[activePlateId]: restored.exterior} : {});
      setCuraProcess(restored.process ? {[activePlateId]: restored.process} : {});
      setCuraAdhesion(restored.adhesion ? {[activePlateId]: restored.adhesion} : {});
      setCuraSwatchAssignments(restored.swatches);
      setCuraStandby(restored.standby ? {[activePlateId]: restored.standby} : {});
      setCuraTowers(restored.tower ? {[activePlateId]: {enabled: true, position: restored.tower}} : {});
    }
    const changedReceipt = openedCuraDraft.current?.receipt &&
      openedCuraDraft.current.receipt !== recipe.sourceReceipt;
    openedCuraDraft.current = null;
    setError("");
    setNotice(pending && !projectMatched
      ? "The saved project recipe did not match. Models and edits are intact, but review Cura tools, support options and tower positions."
      : changedReceipt
      ? "This is a different signed Cura source. Review tool assignments, paint options and tower placement before slicing."
      : "");
    setProfileModal("");
    setEditorOpen(true);
  }

  async function resumeSignedCuraDraft() {
    const saved = openedCuraDraft.current;
    if (!saved || busy || !canPrepare || curaRecipe || form.engine !== "cura") return;
    const {version, machine} = saved.selection;
    setError("");
    setBusy(true);
    try {
      const result = await apiFetch("/api/printing/slicer/cura-preview/placement/", {
        method: "POST", body: {version, machine},
      });
      let verifiedNozzleOptions;
      if (saved.selection.variant_path || saved.selection.variant_quality_path) {
        if (result.source_receipt !== saved.receipt) throw new Error("The signed source changed.");
        const options = await apiFetch(curaNozzleOptionsPath, {
          method: "POST", body: curaNozzleRequest(saved.selection, saved.receipt),
        });
        verifiedNozzleOptions = checkedCuraNozzleOptions(options, saved.selection, saved.receipt);
      }
      if (openedCuraDraft.current !== saved) return;
      configureCuraPlate(resumeCuraDraftRecipe(saved, {...result, verifiedNozzleOptions}));
      setNotice("Saved signed Cura profiles restored. Review the plate before slicing.");
    } catch {
      if (openedCuraDraft.current === saved) {
        setError("The exact signed Cura profiles for this draft are not available. Your edits are intact. Choose signed Cura profiles to continue.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function loadSavedDraft(job) {
    setExternalReport(null);
    if (!job) return;
    setShowDrafts(false);
    if (!["draft", "failed", "cancelled", "stale"].includes(job.status)) {
      setShowDrafts(true);
      setNotice("This slicing job is " + job.status + ". It cannot be edited while active or completed.");
      return;
    }
    const savedObjects = job.settings?.plate_objects || [];
    const savedPlates=job.settings?.plates;
    let restored=Array.isArray(savedPlates)&&savedPlates.length
      ?savedPlates.map(item=>canonicalPlate({id:item.id,name:item.name,objects:item.objects||[],volumes:item.volumes||[],...(item.prime_tower?{prime_tower:item.prime_tower}:{})}))
      :[{id:"plate-1",name:job.settings?.plate_label||"Plate 1",objects:savedObjects,volumes:job.settings?.plate_volumes||[]}].map(canonicalPlate);
    try {
      restored=await restorePaintedPlates(restored);
    } catch (err) {
      setError("Could not reopen the saved private painting: "+(err.message||"Missing mask asset."));
      return;
    }
    manuallyColouredModels.current = new Set(restored.flatMap(item=>
      item.objects.map(model=>model.instance_id)));
    manuallyChosenProfiles.current = new Set(["printer", "filament", "process"]);
    setProjectPlates(restored);
    setProjectName(job.settings?.project_name||"MakerVault project");
    setActivePlateId(restored.some(p=>p.id===job.settings?.active_plate_id)
      ?job.settings.active_plate_id:restored[0].id);
    setPlateValidation(null);
    refreshPlateValidation(value => value + 1);
    setProcessOverrides(job.settings?.process_overrides || {});
    setFlushSettings(job.settings?.flush_settings || null);
    setSlotFilamentProfiles(job.settings?.slot_filament_profiles || []);
    setPrusaNativeTools(job.settings?.prusa_native_tools || null);
    setEditorOpen(true);
    setForm(current => ({
      ...current,
      engine: job.engine, engine_version: job.engine_version,
      input_asset_id: job.input_asset?.id || "",
      printer_id: job.printer?.id || "",
      spool_id: job.spool?.id || "",
      printer_preset: job.printer_preset,
      filament_preset: job.filament_preset,
      process_preset: job.process_preset,
      printer_profile_id: job.printer_profile_id || "",
      filament_profile_id: job.filament_profile_id || "",
      process_profile_id: job.process_profile_id || "",
      nozzle_mm: job.nozzle_mm,
      plate: job.plate || "default",
    }));
    // A recipe in the current editor may belong to a different plate or
    // runtime. Keep the loaded volumes; do not silently reuse that recipe.
    setCuraRecipe(null);
    setCuraAutoSupports({});
    setCuraAdaptiveLayers({});
    setCuraSpiralVase({});
    setCuraSupportStructure({});
    setCuraSupportPlacement({});
    setCuraIroning({});
    setCuraSeamPosition({});
    setCuraSparseInfillPattern({});
    setCuraExterior({});
    setCuraProcess({});
    setCuraAdhesion({});
    setOpenedCuraProject(null);
    const savedCura = job.settings?.cura_offline;
    setCuraModelTools({});
    setCuraSwatchAssignments({});
    setCuraTowers({});
    setCuraStandby({});
    openedCuraDraft.current = job.engine === "cura" && savedCura?.selection ? {
      ...savedCura, instances: savedObjects.map(item => item.instance_id),
    } : null;
    setNotice(job.engine === "cura"
      ? "Cura plate loaded. Reuse its saved signed profiles or choose different ones. The original draft is unchanged."
      : job.status === "draft"
      ? "Saved slicing draft loaded. Saving edits creates a new draft, preserving the original."
      : "Failed or interrupted job loaded for repair. Change profiles or settings, then create a new draft. The original is preserved.");
    // The editor-open effect restores the start of the slicer. Do not scroll
    // straight to model controls: that hides the interactive build plate.
  }

  useEffect(() => {
    if (loading || !initialDraftId || openedDraftRef.current === initialDraftId) return;
    const job = jobs.find(item => item.id === initialDraftId);
    openedDraftRef.current = initialDraftId;
    if (job) loadSavedDraft(job);
    else setError("That saved slicing draft is not available to this account.");
  }, [loading, initialDraftId, jobs]);

  useEffect(() => { refresh(); }, []);

  const deletableJobStatuses = ["draft", "failed", "cancelled", "stale", "completed"];
  const isRemovedGcodeHistory = job => job.removed_gcode_history === true;
  const filteredSavedJobs = jobs.filter(job =>
    savedJobFilter === "drafts" ? job.status === "draft" :
    savedJobFilter === "slices" ? job.status === "completed" :
    savedJobFilter === "failed" ? job.status === "failed" :
    savedJobFilter === "removed_gcode_history" ? isRemovedGcodeHistory(job) :
    savedJobFilter === "other" ? !["draft", "completed"].includes(job.status) : true);
  const filteredSelectableJobs = filteredSavedJobs.filter(job => deletableJobStatuses.includes(job.status));
  const selectedSavedJobCount = selectedSavedJobIds.filter(id =>
    filteredSelectableJobs.some(job => job.id === id)).length;
  const previewJob = jobs.find(job => job.id === previewJobId && job.status === "completed" && job.output_asset?.id);
  const activeSliceJobs = jobs.filter(job => job.status === "queued" || job.status === "running");
  const running = activeSliceJobs.length > 0;
  useEffect(() => {
    const pendingId = awaitingSlicePreviewRef.current;
    if (!pendingId || !showDrafts) return;
    const result = jobs.find(job => job.id === pendingId);
    if (result?.status === "completed" && result.output_asset?.id) {
      awaitingSlicePreviewRef.current = null;
      setPreviewJobId(result.id);
      setNotice(result.engine === "cura"
        ? "Cura slice saved to the private Library."
        : "Slicing completed. Review the generated G-code before printing.");
    } else if (result && ["failed", "cancelled", "stale"].includes(result.status)) {
      awaitingSlicePreviewRef.current = null;
    }
  }, [jobs, showDrafts]);
  useSlicerJobPolling(busy ? [] : jobs, setJobs, result => {
    setWorkerConfigured(result.worker_configured === true);
    setMayCancel(result.can_cancel === true);
    setMayDeleteDraft(result.can_delete === true);
  });

  async function deleteSavedDraft(job) {
    if (!["draft", "failed", "cancelled", "stale", "completed"].includes(job.status) || !mayDeleteDraft || busy) return;
    const label = job.status === "draft" ? "saved slicing draft" : job.status === "completed" ? "completed slicing result" : "inactive slicing job";
    if (!window.confirm("Delete this " + label + " for " +
      (job.input_asset?.name || "this model") +
      "? This removes its job history and configuration, but preserves files saved separately to MakerVault.")) return;
    setError(""); setNotice(""); setBusy(true);
    try {
      await apiFetch("/api/printing/slicer/jobs/" + job.id + "/", { method: "DELETE" });
      setJobs(current => current.filter(item => item.id !== job.id));
      setNotice("Slicing entry deleted. Separately saved files were preserved.");
    } catch (err) {
      setError(err.message || "Could not delete this slicing entry.");
    } finally {
      setBusy(false);
    }
  }

  async function bulkRemoveSavedJobs(mode) {
    if (!mayDeleteDraft || busy) return;
    const ids = mode === "selected"
      ? selectedSavedJobIds.filter(id => jobs.some(job =>
          job.id === id && deletableJobStatuses.includes(job.status)))
      : null;
    if (mode === "selected" && !ids.length) {
      setError("Select at least one inactive draft or completed slice to delete.");
      return;
    }
    const target = mode === "drafts" ? "ALL saved, unsliced drafts (including older entries)" :
      mode === "slices" ? "ALL completed slicing entries (including older entries)" :
      mode === "failed" ? "ALL failed slicing entries (including older entries)" :
      mode === "removed_gcode_history" ? "ALL history entries left by removing unsaved G-code (including older entries)" :
      ids.length + " selected slicing entries";
    if (!window.confirm("Permanently remove " + target +
        "? Original models, G-code already added to the library, and private generated G-code files will be preserved. This cannot be undone.")) return;
    setError(""); setNotice(""); setBusy(true);
    try {
      const result = await apiFetch("/api/printing/slicer/jobs/bulk-delete/", {
        method: "POST", body: {mode, ids},
      });
      if (!Number.isInteger(result?.deleted) || !Array.isArray(result.deleted_ids)
          || result.deleted_ids.length !== result.deleted || result.files_preserved !== true)
        throw new Error("The server did not confirm bulk deletion.");
      const removed = new Set(result.deleted_ids);
      setJobs(current => current.filter(job => !removed.has(job.id)));
      setSelectedSavedJobIds([]);
      const emptyLabels = {drafts: "draft entries", slices: "completed entries", failed: "failed entries",
        removed_gcode_history: "removed G-code history entries"};
      setNotice(result.deleted === 0 && emptyLabels[mode]
        ? "No " + emptyLabels[mode] + " matched in your full slicing history. Other entries were not removed."
        : result.deleted + " slicing entr" + (result.deleted === 1 ? "y" : "ies") +
          " removed. Separately stored files were preserved.");
      try {
        const next = await apiFetch("/api/printing/slicer/jobs/", {cache: "no-store"});
        setJobs((next.jobs || []).filter(job => !removed.has(job.id)));
        setMayDeleteDraft(next.can_delete === true);
        setMayCancel(next.can_cancel === true);
      } catch {
        setError("Deletion was confirmed, but the list could not refresh. Use Refresh entries to update it.");
      }
    } catch (err) {
      setError(err.message || "Bulk slicing entry removal failed.");
    } finally {
      setBusy(false);
    }
  }

  async function removeAllUnsavedGcode() {
    if (!mayDeleteDraft || busy) return;
    if (!window.confirm("Remove ALL private slicer-generated G-code that has NOT been added to the G-code library? " +
        "Completed jobs will remain as history without a G-code preview. Library G-code and source models are preserved. This cannot be undone.")) return;
    setError(""); setNotice(""); setBusy(true);
    try {
      const result = await apiFetch("/api/printing/slicer/jobs/remove-unsaved-gcode/", {
        method: "POST", body: {},
      });
      if (!Number.isInteger(result?.removed) || result.saved_library_preserved !== true)
        throw new Error("The server did not confirm private G-code cleanup.");
      const next = await apiFetch("/api/printing/slicer/jobs/");
      setJobs(next.jobs || []);
      setMayDeleteDraft(next.can_delete === true);
      setMayCancel(next.can_cancel === true);
      setSelectedSavedJobIds([]);
      setNotice(result.removed + " unsaved private G-code file" +
        (result.removed === 1 ? "" : "s") + " removed. Library G-code and models were preserved.");
    } catch (err) {
      setError(err.message || "Could not remove unsaved private G-code.");
    } finally {
      setBusy(false);
    }
  }

  async function cancelPending(job) {
    if (!["draft", "queued"].includes(job.status)) return;
    setError(""); setNotice(""); setBusy(true);
    try {
      const result = await apiFetch("/api/printing/slicer/jobs/" + job.id + "/cancel/", {
        method: "POST", body: {},
      });
      setJobs(current => current.map(item => item.id === job.id ? result.job : item));
      setNotice("Slicing cancelled before execution. No printer or inventory changes were made.");
    } catch (err) {
      setError(err.message || "Could not cancel the pending slice.");
    } finally {
      setBusy(false);
    }
  }

  async function saveOutputToLibrary(job) {
    if (job.status !== "completed" || !job.output_asset_id || job.gcode_in_library) return;
    setBusy(true); setError("");
    try {
      const result = await apiFetch("/api/printing/slicer/jobs/" + job.id + "/save-gcode/", {
        method: "POST", body: {},
      });
      if (!result.job?.gcode_in_library) {
        throw new Error("The G-code library has not confirmed that the sliced file was saved.");
      }
      setJobs(current => current.map(item => item.id === job.id ? result.job : item));
      // Once the server confirms the file was saved, return to the slicer
      // workspace rather than leaving the preview and draft modals stacked.
      setPrintSelection(null);
      setPreviewJobId(null);
      setShowDrafts(false);
      setNotice("Generated G-code added to your MakerVault G-code library.");
    } catch (err) {
      setError(err.message || "Could not add G-code to the library.");
    } finally {
      setBusy(false);
    }
  }

  async function startSlice(job) {
    setError(""); setNotice(""); setBusy(true);
    try {
      const result = await apiFetch("/api/printing/slicer/jobs/" + job.id + "/start/", {
        method: "POST", body: {},
      });
      setJobs(current => current.map(item => item.id === job.id ? result.job : item));
      awaitingSlicePreviewRef.current = job.id;
      setNotice("Slicing requested. This does not upload files to a printer or deduct filament inventory.");
    } catch (err) {
      setError(err.message || "Could not queue slicing.");
    } finally {
      setBusy(false);
    }
  }


  function requestPrint(job, action = "print") {
    if (job.status !== "completed" || !job.output_asset?.id) return;
    if (isSlicerSubmissionBlocked(job)) {
      setError(isPrusa3Offline(job) ? "Prusa 3 beta slices are offline only until physical printer compatibility is qualified." : isExpandedCrealityOffline(job)
        ? "This expanded Creality output is preview-only. Re-slice with a supported stock K2 or K2 Plus profile to check print eligibility."
        : "This Cura slice does not match a verified submission target.");
      return;
    }
    const printer = printers.find(item => String(item.id) === String(job.printer?.id));
    if (!printer) {
      setError("The printer used for this slice is no longer available.");
      return;
    }
    const connections = availableSlicerPrintConnections(printer);
    if (!connections.length) {
      setError("Set up an enabled printer connection before printing from the slicer.");
      return;
    }
    setError("");
    setPrintSelection({
      job,
      printer,
      connectionId: String(preferredSlicerPrintConnection(printer).id),
      choosing: connections.length > 1,
      action,
    });
  }

  function openPrinterReview() {
    setPrintSelection(current => current ? { ...current, choosing: false } : null);
  }

  // Keep a single Slice action. Physical CFS/AMS slots are still only
  // advisory; the server resolves real native presets and tool identity.
  // This changes which *offline slicer* runs, never printer permissions.
  function plateNeedsMultiMaterial(objects) {
    const baseSlots = objects.map(item => item.material_slot?.slot_id).filter(Boolean);
    const painted = objects.some(item =>
      Object.keys(item.colour_paint?.faces || {}).length > 0 ||
      (item.colour_paint?.regions || []).length > 0);
    return painted || new Set(baseSlots).size > 1;
  }

  const hasCuraAnnotation = (item, key) => !!(item[key]?.regions?.length ||
    Object.keys(item[key]?.faces || {}).length || item[key]?.bands?.length);

  function curaPlateAdmission(plateObjects, curaVolumes, curaTower, plateId = activePlateId) {
    const curaNegativeVolumes = curaVolumes.filter(volume => volume.kind === "negative");
    const curaPositiveVolumes = curaVolumes.filter(volume => volume.kind === "modifier");
    const curaInfillVolume = curaPositiveVolumes.length === 1 ? curaPositiveVolumes[0] : null;
    const baseCutterShapes = ["box", "cylinder"];
    const hasBrush = plateObjects.some(item => item.paint_asset_id ||
      ["seam_paint", "support_paint", "colour_paint", "fuzzy_skin_paint"]
        .some(key => hasCuraAnnotation(item, key)));
    const seamOnly = plateObjects.some(item => hasCuraAnnotation(item, "seam_paint")) &&
      !plateObjects.some(item => ["support_paint", "colour_paint", "fuzzy_skin_paint"]
        .some(key => hasCuraAnnotation(item, key)));
    const roundedSeam = curaInfillVolume
      ? curaRecipe?.bed.rounded_seam_cutters_infill : curaRecipe?.bed.rounded_seam_cutters;
    const baseShapesOnly = hasBrush
      ? !seamOnly || roundedSeam !== true
      : !!curaInfillVolume && curaRecipe?.bed.rounded_cutters_infill !== true;
    const cutterShapes = baseShapesOnly
      ? baseCutterShapes : curaRecipe?.bed.negative_cutter_shapes || baseCutterShapes;
    const curaVolumesFitScope = !curaVolumes.length || (
      plateObjects.length === 1 && (curaRecipe?.bed.tools ?? 1) === 1 && !curaTower?.enabled &&
      curaNegativeVolumes.length + (curaInfillVolume ? 1 : 0) === curaVolumes.length &&
      (!curaNegativeVolumes.length || (curaNegativeVolumes.length <= (curaRecipe?.bed.negative_cutter_limit || 0) &&
        curaNegativeVolumes.every(volume => cutterShapes.includes(volume.shape)))) &&
      (!curaInfillVolume || (curaRecipe?.bed.infill_modifier &&
        (curaRecipe.bed.infill_modifier_shapes ?? ["box"]).includes(curaInfillVolume.shape) &&
        Object.keys(curaInfillVolume.settings || {}).join() === "sparse_infill_density"))
    );

    const otherCuraAnnotations = ["colour_paint", "fuzzy_skin_paint", "variable_layer_profile"];
    const activeCuraSingleBrushes = ["seam", "support"].filter(mode =>
      plateObjects.some(item => hasCuraAnnotation(item, mode + "_paint")));
    const curaBrushInfill = curaVolumesFitScope && curaVolumes.length === 1 && !!curaInfillVolume &&
      ((activeCuraSingleBrushes.length === 1 &&
        ((activeCuraSingleBrushes[0] === "seam" && curaRecipe?.bed.seam_infill === true) ||
         (activeCuraSingleBrushes[0] === "support" && curaRecipe?.bed.support_infill === true))) ||
       (activeCuraSingleBrushes.length === 2 && curaRecipe?.bed.seam_support_infill === true));
    const curaSeamCutters = curaVolumesFitScope && curaNegativeVolumes.length > 0 &&
      (curaInfillVolume ? curaRecipe?.bed.seam_cutters_infill === true : curaRecipe?.bed.seam_cutters === true) &&
      activeCuraSingleBrushes.length === 1 && activeCuraSingleBrushes[0] === "seam";
    const curaManualSupportCutter = curaVolumesFitScope && curaRecipe?.nozzle?.plain_only !== true &&
      curaRecipe?.bed.manual_support_cutter === true && !curaAutoSupports[plateId] &&
      curaVolumes.length === 1 && baseCutterShapes.includes(curaNegativeVolumes[0]?.shape) &&
      activeCuraSingleBrushes.length === 1 && activeCuraSingleBrushes[0] === "support";
    const supportRegions = plateObjects[0]?.support_paint?.regions || [];
    const curaAutoBlockerCutter = curaVolumesFitScope && curaRecipe?.nozzle?.plain_only !== true &&
      curaRecipe?.bed.auto_blocker_cutter === true && !!curaAutoSupports[plateId] &&
      curaVolumes.length === 1 && baseCutterShapes.includes(curaNegativeVolumes[0]?.shape) &&
      activeCuraSingleBrushes.length === 1 && activeCuraSingleBrushes[0] === "support" &&
      supportRegions.length > 0 && supportRegions.every(region => region.slot === 1);
    const curaAutoEnforcerCutter = curaVolumesFitScope && curaRecipe?.nozzle?.plain_only !== true &&
      curaRecipe?.bed.auto_enforcer_cutter === true && !!curaAutoSupports[plateId] &&
      curaVolumes.length === 1 && baseCutterShapes.includes(curaNegativeVolumes[0]?.shape) &&
      activeCuraSingleBrushes.length === 1 && activeCuraSingleBrushes[0] === "support" &&
      supportRegions.length > 0 && supportRegions.every(region => region.slot === 0);
    const curaAutomaticSupportCutter = curaAutoBlockerCutter || curaAutoEnforcerCutter;
    const curaQueuedBrush = activeCuraSingleBrushes.length > 0 && plateObjects.length === 1 &&
      (curaRecipe?.bed.tools ?? 1) === 1 && (!curaVolumes.length || curaBrushInfill || curaSeamCutters || curaManualSupportCutter || curaAutomaticSupportCutter) && !curaTower?.enabled &&
      !otherCuraAnnotations.some(key => hasCuraAnnotation(plateObjects[0], key)) &&
      activeCuraSingleBrushes.every(mode => curaRecipe?.bed.brush_modes?.includes(mode) &&
        plateObjects[0][mode + "_paint"]?.regions?.length);

    const brushLimit = curaRecipe?.bed.multi_model_brush_limit ||
      (curaRecipe?.bed.two_model_brush ? 2 : 0);
    const curaMultiModelBrush = (plateObjects.length >= 2 && plateObjects.length <= brushLimit &&
      !curaVolumes.length && !curaTower?.enabled && activeCuraSingleBrushes.length > 0 &&
      plateObjects.every(item => {
        const seam = hasCuraAnnotation(item, "seam_paint");
        const support = hasCuraAnnotation(item, "support_paint");
        return (!seam || !!item.seam_paint?.regions?.length) &&
          (!support || !!item.support_paint?.regions?.length) &&
          (curaRecipe?.bed.multi_model_brush_limit || seam !== support) &&
          !otherCuraAnnotations.some(key => hasCuraAnnotation(item, key));
      }));
    const colourBrushObject = plateObjects.length === 1 ? plateObjects[0] : null;
    const colourWithSupport = colourBrushObject && hasCuraAnnotation(colourBrushObject, "support_paint");
    const colourLimit = curaRecipe?.bed.multi_model_colour_limit || (curaRecipe?.bed.colour_pair ? 2 : 0);
    const colourSupportLimit = curaRecipe?.bed.multi_model_colour_support_limit || (curaRecipe?.bed.colour_pair_support ? 2 : 0);
    const multiColourSupport = plateObjects.some(item => hasCuraAnnotation(item, "support_paint"));
    const curaMultiModelColour = !!(plateObjects.length >= 2 && plateObjects.length <= colourLimit &&
      curaRecipe.material === curaRecipe.material_2 && !curaVolumes.length &&
      (!curaTower?.enabled || curaRecipe.bed.colour_pair_tower) &&
      (!multiColourSupport || (plateObjects.length <= colourSupportLimit &&
        (!curaTower?.enabled || curaRecipe.bed.colour_pair_support_tower) &&
        plateObjects.every(item => item.support_paint?.regions?.length ||
          (curaRecipe.bed.mixed_model_colour_support && !hasCuraAnnotation(item, "support_paint"))))) &&
      plateObjects.some(item => item.colour_paint?.regions?.length) &&
      plateObjects.every(item => (item.colour_paint?.regions?.length ||
        (!hasCuraAnnotation(item, "colour_paint") &&
          (curaRecipe.bed.colour_support_companions && item.support_paint?.regions?.length ||
           curaRecipe.bed.colour_plain_companions && !item.paint_asset_id && !hasCuraAnnotation(item, "support_paint")))) &&
        !["seam_paint", "fuzzy_skin_paint", "variable_layer_profile"]
          .some(key => hasCuraAnnotation(item, key))));
    const curaQueuedColour = curaMultiModelColour || !!(curaRecipe?.bed.tools === 2 && curaRecipe.bed.colour_brush &&
      colourBrushObject?.colour_paint?.regions?.length && !curaVolumes.length &&
      !["seam_paint", "fuzzy_skin_paint", "variable_layer_profile"].some(key => hasCuraAnnotation(colourBrushObject, key)) &&
      (!curaTower?.enabled || curaRecipe.bed.colour_tower) &&
      (!colourWithSupport || (colourBrushObject.support_paint?.regions?.length && curaRecipe.bed.colour_support &&
        curaRecipe.material === curaRecipe.material_2 &&
        (!curaTower?.enabled || curaRecipe.bed.colour_support_tower))));

    const nozzleBrush = curaQueuedBrush && curaRecipe?.nozzle?.plain_only !== true;
    const nozzleSeamAuto = !!curaRecipe?.nozzle && nozzleBrush && seamOnly && !curaVolumes.length;
    const nozzleSupport = nozzleBrush && (nozzleSeamAuto || activeCuraSingleBrushes.includes("support"));
    const plainNozzleControls = !!curaRecipe?.nozzle && !curaRecipe.nozzle.plain_only && plateObjects.length > 0 &&
      plateObjects.length <= MAX_CURA_NOZZLE_MODELS && !curaVolumes.length && !curaTower?.enabled &&
      !activeCuraSingleBrushes.length && plateObjects.every(item => !item.paint_asset_id &&
        !otherCuraAnnotations.some(key => hasCuraAnnotation(item, key)));
    const nozzlePaintAdhesion = !!curaRecipe?.nozzle && nozzleBrush && !curaVolumes.length;
    const nozzleAdhesionAvailable = plainNozzleControls || nozzlePaintAdhesion;
    const adhesion = curaAdhesion[plateId] || "skirt";
    const autoSupports = !!curaAutoSupports[plateId];
    const adaptiveLayers = !!curaAdaptiveLayers[plateId];
    const adaptiveAvailable = plainNozzleControls && curaRecipe?.bed.object_walls === true &&
      (curaRecipe.bed.tools ?? 1) === 1 && !flushSettings;
    const supportStructure = curaSupportStructure[plateId] || "normal";
    const treeSupports = supportStructure === "tree";
    const manualSupportPaint = nozzlePaintAdhesion && !autoSupports &&
      activeCuraSingleBrushes.length === 1 && activeCuraSingleBrushes[0] === "support" &&
      supportRegions.length > 0 && supportRegions.every(region => region.slot === 0);
    const manualTreeAvailable = manualSupportPaint && adhesion === "none";
    const manualTree = treeSupports && manualTreeAvailable;
    const manualRaftAvailable = manualSupportPaint && !treeSupports && curaRecipe?.bed.object_walls === true;
    const manualRaft = adhesion === "raft" && manualRaftAvailable;
    const raftAvailable = adaptiveAvailable || manualRaftAvailable;
    const treeSupportAvailable = adaptiveAvailable || manualTreeAvailable;
    const treeSupportBlocked = treeSupports && !treeSupportAvailable;
    const buildplateSupports = curaSupportPlacement[plateId] === "buildplate";
    const supportPlacementBlocked = buildplateSupports && !adaptiveAvailable;
    const ironingType = curaIroning[plateId] || "no ironing";
    const ironing = ironingType !== "no ironing";
    const ironingBlocked = ironing && !adaptiveAvailable;
    const seamPosition = curaSeamPosition[plateId] || "";
    const seamPositionBlocked = !!seamPosition && !adaptiveAvailable;
    const process = curaPlateProcess(curaProcess[plateId]);
    const customProcess = Object.keys(process).length > 0;
    const processBlocked = customProcess && !adaptiveAvailable;
    const exterior = curaExteriorPatterns(curaExterior[plateId]);
    const customExterior = Object.keys(exterior).length > 0;
    const exteriorBlocked = customExterior && !adaptiveAvailable;
    const sparseInfillPattern = curaSparseInfillPattern[plateId] || "";
    const sparseInfillPatternBlocked = !!sparseInfillPattern && !adaptiveAvailable;
    const spiralVase = !!curaSpiralVase[plateId];
    const spiralAvailable = adaptiveAvailable && plateObjects.length === 1 && !autoSupports &&
      adhesion === "skirt" && !adaptiveLayers && !treeSupports && !buildplateSupports && !ironing &&
      !seamPosition && !sparseInfillPattern && !customExterior && !customProcess &&
      !Object.keys(plateObjects[0].process_overrides || {}).length;
    const spiralBlocked = spiralVase && !spiralAvailable;
    const plateControls = spiralVase && spiralAvailable ? {adhesion: "skirt", auto_supports: false, spiral_vase: true} :
      manualTree ? {adhesion: "none", auto_supports: false, support_structure: "tree"} :
      manualRaft ? {adhesion: "raft", auto_supports: false} :
      plainNozzleControls && (autoSupports || adhesion !== "skirt" ||
      ((adaptiveLayers || treeSupports || buildplateSupports || ironing || seamPosition || sparseInfillPattern || customExterior || customProcess) && adaptiveAvailable)) ?
      {adhesion, auto_supports: autoSupports, ...(adaptiveLayers && adaptiveAvailable ? {adaptive_layers: true} : {}),
        ...(treeSupports && adaptiveAvailable ? {support_structure: "tree"} : {}),
        ...(buildplateSupports && adaptiveAvailable ? {support_placement: "buildplate"} : {}),
        ...(ironing && adaptiveAvailable ? {ironing_type: ironingType} : {}),
        ...(seamPosition && adaptiveAvailable ? {seam_position: seamPosition} : {}),
        ...(adaptiveAvailable ? {...exterior, ...process} : {}),
        ...(sparseInfillPattern && adaptiveAvailable ? {sparse_infill_pattern: sparseInfillPattern} : {})} : null;
    const modelAdhesion = !manualTree && !manualRaft && nozzlePaintAdhesion && ["brim", "none"].includes(adhesion) ? adhesion : null;
    const objectSupportAvailable = plainNozzleControls && curaRecipe?.bed.object_walls === true &&
      (curaRecipe.bed.tools ?? 1) === 1 && !flushSettings;
    const objectWallAvailable = curaRecipe?.bed.object_walls === true && (curaRecipe.bed.tools ?? 1) === 1 &&
      !curaRecipe.nozzle?.plain_only && !curaVolumes.length && !curaTower?.enabled &&
      !flushSettings &&
      plateObjects.every(item => !item.paint_asset_id &&
        ![...otherCuraAnnotations, "support_paint", "seam_paint"].some(key => hasCuraAnnotation(item, key)));
    const objectInfillAvailable = objectWallAvailable && !!curaRecipe?.nozzle;
    const objectOverridesBlocked = plateObjects.some(item => Object.entries(item.process_overrides || {})
      .some(([key, value]) => {
        if (key === "fuzzy_skin") return !objectSupportAvailable || !["external", "disabled_fuzzy"].includes(value);
        if (key === "enable_support") return !objectSupportAvailable || !["0", "1"].includes(value);
        if (key === "wall_loops") return !objectWallAvailable || !Number.isInteger(value) || value < 1 || value > 12;
        if (["top_shell_layers", "bottom_shell_layers"].includes(key)) {
          return !objectInfillAvailable || !Number.isInteger(value) || value < 0 || value > 20;
        }
        if (key === "sparse_infill_density") {
          return !objectInfillAvailable || !Number.isFinite(value) || (value !== 0 && (value < 1 || value > 100));
        }
        return true;
      }));
    const nozzleBlocked = !!curaRecipe?.nozzle && (!plateObjects.length || plateObjects.length > MAX_CURA_NOZZLE_MODELS || (curaVolumes.length > 0 && !(curaManualSupportCutter || curaAutomaticSupportCutter)) ||
      !!curaTower?.enabled || (autoSupports && !nozzleSupport && !plainNozzleControls) ||
      (adhesion !== "skirt" && !nozzleAdhesionAvailable) || (adhesion === "raft" && !raftAvailable) || plateObjects.some(item =>
        (!nozzleBrush && (item.paint_asset_id || hasCuraAnnotation(item, "seam_paint") || hasCuraAnnotation(item, "support_paint"))) ||
        item.modifier_volumes?.length || objectOverridesBlocked || Number(item.z_mm || 0) !== 0 ||
        ["colour_paint", "fuzzy_skin_paint", "variable_layer_profile"]
          .some(key => hasCuraAnnotation(item, key))));
    const adaptiveBlocked = adaptiveLayers && !adaptiveAvailable;
    const curaQueuedSlice = !!curaRecipe?.bed.offline_queue_available && !nozzleBlocked && !adaptiveBlocked && !spiralBlocked &&
      curaVolumesFitScope && !objectOverridesBlocked && !treeSupportBlocked && !supportPlacementBlocked && !ironingBlocked && !seamPositionBlocked && !sparseInfillPatternBlocked && !exteriorBlocked && !processBlocked && (!curaTower?.enabled || curaRecipe.bed.tools === 2) &&
      (curaQueuedBrush || curaMultiModelBrush || curaQueuedColour || plateObjects.every(item => !item.paint_asset_id &&
        ![...otherCuraAnnotations, "support_paint", "seam_paint"].some(key => hasCuraAnnotation(item, key))));

    return {curaVolumesFitScope, curaNegativeVolumes, curaInfillVolume,
      curaBrushInfill, curaSeamCutters, curaManualSupportCutter, curaAutomaticSupportCutter, curaMultiModelBrush, curaMultiModelColour, curaQueuedSlice, nozzleBlocked, plateControls, spiralVase, spiralAvailable, spiralBlocked, plainNozzleControls, nozzleAdhesionAvailable, raftAvailable, modelAdhesion, nozzleSeamAuto, objectWallAvailable, objectInfillAvailable, objectSupportAvailable, adaptiveAvailable, adaptiveBlocked, treeSupportAvailable, treeSupportBlocked, supportPlacementBlocked, ironingBlocked, seamPositionBlocked, sparseInfillPatternBlocked, exteriorBlocked, processBlocked, objectOverridesBlocked};
  }

  const {curaQueuedSlice, curaAutomaticSupportCutter, nozzleBlocked, spiralVase, spiralAvailable, spiralBlocked, plainNozzleControls, nozzleAdhesionAvailable, raftAvailable, nozzleSeamAuto, objectWallAvailable, objectInfillAvailable, objectSupportAvailable, adaptiveAvailable, adaptiveBlocked, treeSupportAvailable, treeSupportBlocked, supportPlacementBlocked, ironingBlocked, seamPositionBlocked, sparseInfillPatternBlocked, exteriorBlocked, processBlocked, objectOverridesBlocked} = curaPlateAdmission(plateObjects, activePlate?.volumes || [], curaTower);

  async function prepareCuraPlate(plate, plateObjects, {queueRequired = false} = {}) {
    const volumes = plate.volumes || [];
    const curaTower = curaTowers[plate.id];
    const {curaVolumesFitScope, curaNegativeVolumes: negativeVolumes, curaInfillVolume: infillVolume,
      curaBrushInfill, curaSeamCutters, curaManualSupportCutter, curaAutomaticSupportCutter, curaMultiModelBrush, curaMultiModelColour, curaQueuedSlice, nozzleBlocked, spiralBlocked, plateControls, modelAdhesion, nozzleSeamAuto, objectOverridesBlocked, adaptiveBlocked, treeSupportBlocked, supportPlacementBlocked, ironingBlocked, seamPositionBlocked, sparseInfillPatternBlocked, exteriorBlocked, processBlocked} = curaPlateAdmission(plateObjects, volumes, curaTower, plate.id);
    if (objectOverridesBlocked) {
      throw new Error("Reset unsupported object settings or return to a qualifying plain single-tool Cura plate.");
    }
    if (processBlocked) {
      throw new Error("Clear the custom Cura plate process values or use a qualifying plain single-tool plate.");
    }
    if (exteriorBlocked) {
      throw new Error("Choose Profile default for the exterior surface patterns to slice this Cura configuration.");
    }
    if (sparseInfillPatternBlocked) {
      throw new Error("Choose Profile default for sparse infill pattern to slice this Cura configuration.");
    }
    if (seamPositionBlocked) {
      throw new Error("Choose Profile default for seam position to slice this Cura configuration.");
    }
    if (ironingBlocked) {
      throw new Error("Turn off ironing to slice this Cura configuration.");
    }
    if (supportPlacementBlocked) {
      throw new Error("Choose Everywhere support placement to slice this Cura configuration.");
    }
    if (treeSupportBlocked) {
      throw new Error("Choose Normal support structure to slice this Cura configuration.");
    }
    if (spiralBlocked) {
      throw new Error("Spiral vase needs one plain model, default skirt, and no other Cura plate or object overrides.");
    }
    if (adaptiveBlocked) {
      throw new Error("Turn off automatic adaptive layers to slice this Cura configuration.");
    }
    if (nozzleBlocked) {
      throw new Error(curaRecipe?.nozzle?.plain_only
        ? "This signed Cura nozzle is qualified for up to two plain models with default adhesion. Your other edits are unchanged."
        : "This signed Cura nozzle is qualified for two plain models or one with seam paint, support paint or both. A qualified manual support plate can also use one disjoint negative box or cylinder. Return adhesion to Skirt and disable automatic supports if they are blocking another edit.");
    }
    if (!plateObjects.length || plateObjects.length > 12) {
      throw new Error("Cura preview supports one to twelve saved STL models on the active plate.");
    }
    if (curaRecipe.bed.tools === 2 && infillVolume &&
        plateObjects.some(item => hasCuraAnnotation(item, "colour_paint"))) {
      throw new Error("Regional infill is not qualified with Cura colour paint. Remove the infill modifier or use another slicer.");
    }
    if (queueRequired && !curaQueuedSlice) {
      throw new Error("This Cura plate is not qualified for a private draft.");
    }
    if (volumes.some(volume => Object.hasOwn(volume.settings || {}, "wall_loops"))) {
      throw new Error("Cura does not support regional wall loops. Its volume roles add interior walls instead. Remove the wall override to slice this plate in Cura.");
    }
    if (!curaVolumesFitScope) {
      throw new Error("Use one model and up to two negative cutters qualified for the selected Cura profiles. Rounded cutters with infill need a signed profile that qualifies the combination. Rounded cutters with seam paint, with or without infill, need separate signed qualification.");
    }
    const brushModes = ["seam", "support", "colour"].filter(mode =>
      plateObjects.some(item => hasCuraAnnotation(item, mode + "_paint")));
    const colourBrush = brushModes.includes("colour");
    const colourSupport = colourBrush && brushModes.includes("support") && brushModes.length === 2;
    const brushMode = colourSupport ? "colour+support" : brushModes.join("+");
    const qualifiedBrush = colourBrush
      ? curaRecipe.bed.colour_brush && (brushMode === "colour" || (colourSupport && curaRecipe.bed.colour_support))
      : brushModes.every(mode => curaRecipe.bed.brush_modes?.includes(mode));
    if (colourBrush && plateObjects.length > 1 && curaRecipe.bed.colour_pair && !curaMultiModelColour) {
      throw new Error("Use the same signed material on both tools and no modifiers. Adding support paint requires a qualified plate, whose support masks must match the signed profile. Towers also require the signed combination.");
    }
    if (brushMode && !curaMultiModelBrush && !curaMultiModelColour && (plateObjects.length !== 1 || (volumes.length && !(!colourBrush && (curaBrushInfill || curaSeamCutters || curaManualSupportCutter || curaAutomaticSupportCutter))) || !qualifiedBrush ||
        !brushModes.every(mode => plateObjects[0][mode + "_paint"]?.regions?.length))) {
      throw new Error("This Cura combination isn't qualified for the selected printer. Use a qualified seam or support plate, with the models separated. Qualified seam and support paint can share one infill modifier; qualified support paint can use one negative box or cylinder away from the painted surface. Use enforcers with automatic supports off, or blockers with automatic supports on.");
    }
    if (colourSupport && curaRecipe.material !== curaRecipe.material_2) {
      throw new Error("To combine Cura colour and support paint, choose the same signed material profile for both tools.");
    }
    if (colourSupport && curaTower?.enabled && !(plateObjects.length > 1
      ? curaRecipe.bed.colour_pair_support_tower : curaRecipe.bed.colour_support_tower)) {
      throw new Error("This Cura profile does not qualify for colour, support paint and a prime tower together.");
    }
    const swatchRows = colourBrush ? plateObjects.map(model => ({
      instance_id: model.instance_id, swatches: curaPaintedSwatches(model, curaSwatchAssignments),
    })) : [];
    if (swatchRows.some(({swatches}, i) => {
      if (curaMultiModelColour && curaRecipe.bed.colour_plain_companions &&
          !hasCuraAnnotation(plateObjects[i], "colour_paint")) return swatches.length !== 0;
      return swatches.some(entry => entry.tool !== 0 && entry.tool !== 1) ||
        !swatches.some(entry => entry.tool === 1);
    })) {
      throw new Error("Assign each painted swatch to T0 or T1, with a T1 region on each painted model. T0 prints the base.");
    }
    const swatches = curaMultiModelColour ? swatchRows : swatchRows[0]?.swatches || [];
    if (colourBrush && curaTower?.enabled && !curaRecipe.bed.colour_tower) {
      throw new Error("Turn off the prime tower to preview Cura colour paint. That combination isn't qualified yet.");
    }
    if (flushSettings) {
      throw new Error("Clear directional flushing before slicing. Native prime-tower controls are separate.");
    }
    if (plateObjects.some(item => Number(item.z_mm || 0) !== 0 || item.paint_asset_id ||
          item.modifier_volumes?.some(volume => volume.coordinate_space !== "world" ||
            !volumes.some(region => region.id === volume.id)) ||
          ["fuzzy_skin_paint", "variable_layer_profile"].some(key => hasCuraAnnotation(item, key)))) {
      throw new Error("Cura preview does not support fuzzy paint, per-model layer bands, local modifiers, or elevated models.");
    } else if (brushMode && String(plateObjects[0].asset_id).startsWith("local:")) {
      throw new Error("Save the source model to Files before previewing Cura brush paint.");
    }
    const dual = curaRecipe.bed.tools === 2;
    const assignments = plateObjects.map(item => ({instance_id: item.instance_id, tool: curaModelTools[item.instance_id]}));
    if (dual && !colourBrush && assignments.some(row => row.tool !== 0 && row.tool !== 1)) {
      throw new Error("Assign every Cura model to T0 or T1.");
    }
    const bothTools = assignments.some(row => row.tool === 0) && assignments.some(row => row.tool === 1);
    const standby = curaToolStandby(curaStandby[plate.id]);
    if (standby && (!dual || curaRecipe.bed.tool_standby !== true || (!colourBrush && !bothTools))) {
      throw new Error("Cura standby needs both signed tools in use. Clear both standby fields or assign both tools.");
    }
    if (curaTower?.enabled && !colourBrush && !bothTools) {
      throw new Error("Use both Cura tools or turn off the prime tower.");
    }
    if (curaTower?.enabled && (!dual || !curaTowerWidth || !curaTower.position)) {
      throw new Error("Place the Cura prime tower on a clear area of the build plate.");
    }
    if (!dual && new Set(plateObjects.map(item => item.material_slot?.slot_id).filter(Boolean)).size > 1) {
      throw new Error("Choose one material for all models before using Cura preview.");
    }
    const brush = brushMode ? {mode: brushMode,
      auto_supports: (nozzleSeamAuto || brushModes.includes("support")) && !!curaAutoSupports[plate.id],
      ...(colourBrush ? {swatches} : {})} : null;
    const models = volumes.length ? plateObjects.map(({modifier_volumes, ...model}) => model) : plateObjects;
    const printableModels = brushMode
      ? (await separatePaintedPlates([{objects: models}], {force: true}))[0].objects
      : models;
    const draft = {plate_label: plate.name.trim() || "Plate 1",
      plate_objects: printableModels, ...(volumes.length ? {plate_volumes: volumes} : {}),
      ...(brush ? {brush} : {}),
      ...(plateControls ? {plate_controls: plateControls} : {}),
      ...(modelAdhesion ? {model_adhesion: modelAdhesion} : {}),
      ...(dual && !colourBrush ? {tool_assignments: assignments} : {}),
      ...(curaTower?.enabled ? {prime_tower: curaTower.position} : {}),
      ...(standby ? {tool_standby: standby} : {})};
    return {draft, negativeVolumes, infillVolume, dual, colourBrush};
  }

  function curaBatchIdentity() {
    const {version, machine, quality, material, material_2, sourceReceipt} = curaRecipe;
    return {engine: "cura", printer_id: form.printer_id, source_receipt: sourceReceipt,
      cura_selection: {version, machine, quality, material, ...(material_2 ? {material_2} : {}),
        ...curaNozzleFields(curaRecipe)}};
  }

  function isCuraJobReply(job) {
    return job?.engine === "cura" && job.engine_version === curaRecipe.version
      && typeof job.id === "string" && job.id.length > 0;
  }

  function unconfirmedCuraSave() {
    setShowDrafts(true);
    return new Error("MakerVault could not confirm the Cura draft save. Refresh Saved drafts before retrying.");
  }

  function confirmSupportRisk() {
    const message=supportRiskConfirmation(plateValidation,plateObjects);
    return !message||window.confirm(message);
  }

  async function submitCuraPlates({start}) {
    if (!curaRecipe?.bed.offline_queue_available || !canPrepare || busy) return;
    const plates = projectPlates.filter(plate => plate.objects.length || plate.volumes?.length);
    if (!plates.length || !form.printer_id) {
      setError("Choose an owned printer and add at least one saved model to slice with Cura.");
      return;
    }
    if(start&&!confirmSupportRisk())return;
    setError("");
    setNotice("Checking every Cura plate before saving…");
    setBusy(true);
    try {
      const prepared = [];
      for (const plate of plates) {
        try {
          const {draft} = await prepareCuraPlate(plate, hydratePlateObjects(plate), {queueRequired: true});
          prepared.push(draft);
        } catch (error) {
          throw new Error(plate.name + ": " + error.message);
        }
      }
      const result = await apiFetch("/api/printing/slicer/jobs/", {
        method: "POST", body: {...curaBatchIdentity(), plates: prepared, start},
      });
      if (!Array.isArray(result?.jobs) || result.jobs.length !== prepared.length ||
          !result.jobs.every(isCuraJobReply) || new Set(result.jobs.map(job => job.id)).size !== prepared.length ||
          result.slicing_requested !== start || !Number.isInteger(result.dispatched) ||
          result.dispatched < 0 || result.dispatched > prepared.length || (!start && result.dispatched !== 0)) {
        throw unconfirmedCuraSave();
      }
      setJobs(current => [...result.jobs, ...current]);
      awaitingSlicePreviewRef.current = null;
      setPreviewJobId(null);
      setShowDrafts(true);
      const count = result.jobs.length;
      setNotice(!start ? count + " Cura plates saved as separate private drafts. Nothing was sliced."
        : result.dispatched === count ? count + " Cura plates queued to the private G-code Library."
        : "The worker queue did not accept every plate. Check the saved entries before retrying any draft.");
    } catch (error) {
      setNotice("");
      setError(error.message || "Could not prepare the Cura plates.");
    } finally {
      setBusy(false);
    }
  }

  async function slicePreparedCura({draftOnly = false} = {}) {
    if (!curaRecipe || !canPrepare || busy) return;
    if(!draftOnly&&!confirmSupportRisk())return;
    setError("");
    setNotice(draftOnly ? "Saving the active Cura plate…" :
      curaQueuedSlice ? "Preparing the active plate for slicing…" : "Preparing the active plate for Cura preview…");
    setBusy(true);
    try {
      const {draft, negativeVolumes, infillVolume, dual, colourBrush} =
        await prepareCuraPlate(activePlate, plateObjects, {queueRequired: draftOnly});
      if (curaQueuedSlice) {
        if (!form.printer_id) throw new Error("Choose an owned printer for the private Cura Library record.");
        const saved = await apiFetch("/api/printing/slicer/jobs/", {
          method: "POST", body: {...curaBatchIdentity(), ...draft},
        });
        const job = saved?.job;
        if (!isCuraJobReply(job) || job.status !== "draft") throw unconfirmedCuraSave();
        setJobs(current => [job, ...current]);
        if (draftOnly) {
          setShowDrafts(true);
          setNotice("Active Cura plate saved as a private draft. No slicing or printer command was run.");
          return;
        }
        try {
          const queued = await apiFetch("/api/printing/slicer/jobs/" + job.id + "/start/", {method: "POST", body: {}});
          if (queued?.queued !== true || !isCuraJobReply(queued.job) || queued.job.id !== job.id) {
            throw new Error("Refresh Saved drafts to check its status before retrying.");
          }
          setJobs(current => current.map(entry => entry.id === job.id ? queued.job : entry));
          awaitingSlicePreviewRef.current = job.id;
          setPreviewJobId(null);
          setNotice("Cura slice queued. It will save to the private G-code Library.");
        } catch (err) {
          throw new Error("Cura draft saved, but slicing was not confirmed: " + (err.message || "Queue unavailable."));
        } finally {
          setShowDrafts(true);
        }
        return;
      }
      const result = await apiFetch("/api/printing/slicer/cura-preview/", {
        method: "POST", body: {...curaBatchIdentity().cura_selection, plate_objects: draft.plate_objects,
          ...(curaRecipe.nozzle || draft.tool_standby ? {source_receipt: curaRecipe.sourceReceipt} : {}),
          ...(draft.tool_standby ? {tool_standby: draft.tool_standby} : {}),
          ...(negativeVolumes.length ? {negative_volumes: negativeVolumes} : {}),
          ...(infillVolume ? {infill_volume: infillVolume} : {}),
          ...(draft.brush ? {brush: draft.brush} : {}),
          ...(draft.plate_controls ? {plate_controls: draft.plate_controls} : {}),
          ...(draft.model_adhesion ? {model_adhesion: draft.model_adhesion} : {}),
          ...(dual && !colourBrush ? {tool_assignments: draft.tool_assignments} : {}),
          ...(draft.prime_tower ? {prime_tower: draft.prime_tower} : {})},
      });
      if (result.preview_only !== true || result.engine !== "cura" || !Array.isArray(result.preview?.segments)) {
        throw new Error("Unexpected Cura plate preview result.");
      }
      setNotice("");
      if (curaRecipe.nozzle && (result.source_receipt !== curaRecipe.sourceReceipt ||
          !sameCuraNozzle(result.preview.cura_nozzle, curaRecipe.nozzle))) {
        throw new Error("The Cura preview did not retain the selected signed nozzle.");
      }
      if (draft.plate_controls && (result.preview.cura_plate_controls?.adhesion !== draft.plate_controls.adhesion ||
          result.preview.cura_plate_controls?.auto_supports !== draft.plate_controls.auto_supports ||
          result.preview.cura_plate_controls?.adaptive_layers !== draft.plate_controls.adaptive_layers ||
          result.preview.cura_plate_controls?.spiral_vase !== draft.plate_controls.spiral_vase ||
          result.preview.cura_plate_controls?.support_structure !== draft.plate_controls.support_structure ||
          result.preview.cura_plate_controls?.support_placement !== draft.plate_controls.support_placement ||
          result.preview.cura_plate_controls?.ironing_type !== draft.plate_controls.ironing_type ||
          result.preview.cura_plate_controls?.seam_position !== draft.plate_controls.seam_position ||
          result.preview.cura_plate_controls?.sparse_infill_pattern !== draft.plate_controls.sparse_infill_pattern ||
          [...Object.keys(CURA_EXTERIOR_SURFACES), ...Object.keys(CURA_PLATE_PROCESS)]
            .some(key => result.preview.cura_plate_controls?.[key] !== draft.plate_controls[key]))) {
        throw new Error("The Cura preview did not retain the selected plate settings.");
      }
      if (draft.tool_standby && (result.source_receipt !== curaRecipe.sourceReceipt ||
          JSON.stringify(result.preview.cura_tool_standby) !== JSON.stringify(draft.tool_standby))) {
        throw new Error("The Cura preview did not confirm the selected standby temperatures.");
      }
      if (draft.model_adhesion && result.preview.cura_model_adhesion !== draft.model_adhesion) {
        throw new Error("The Cura preview did not retain the selected model adhesion.");
      }
      setCuraPreview(result.preview);
      setProfileModal("cura-preview");
    } catch (err) {
      setNotice("");
      setError(err.message || "Could not slice the prepared Cura plate.");
    } finally {
      setBusy(false);
    }
  }

  async function exportCuraProject(name) {
    setBusy(true); setError(""); setNotice("");
    try {
      const plates = await separatePaintedPlates(projectPlates.map(plate => ({
        id: plate.id, name: plate.name, objects: plate.objects, volumes: plate.volumes || [],
      })));
      const recipe = captureCuraProjectRecipe(projectPlates, curaRecipe,
        {tools: curaModelTools, swatches: curaSwatchAssignments, supports: curaAutoSupports, supportStructure: curaSupportStructure, supportPlacement: curaSupportPlacement, ironing: curaIroning, seamPosition: curaSeamPosition, sparseInfillPattern: curaSparseInfillPattern, exterior: curaExterior, process: curaProcess, adaptive: curaAdaptiveLayers, spiral: curaSpiralVase, towers: curaTowers, adhesion: curaAdhesion, standby: curaStandby},
        openedCuraProject?.recipe);
      const archive = await apiFetch("/api/printing/slicer/projects/export-cura/", {
        method: "POST", responseType: "blob", compressJson: true,
        body: {project_name: name, active_plate_id: activePlateId, plates,
          build_volume_mm: curaRecipe?.bed.size_mm || openedCuraProject?.size || displayedPlate?.size_mm || [220, 220],
          cura_project: recipe},
      });
      const filename = projectFilename(name);
      const url = URL.createObjectURL(archive);
      try {
        const link = document.createElement("a");
        link.href = url; link.download = filename;
        document.body.appendChild(link); link.click(); link.remove();
      } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); }
      setProjectName(name);
      setNotice("Downloaded " + filename + " with all Cura plates. No jobs were queued.");
    } catch (error) {
      setError(error.message || "Could not export the Cura project.");
    } finally {
      setBusy(false);
    }
  }

  async function saveDraft(mode = "draft", namedProject = null) {
    if (busy || loading || !canPrepare) return;
    if (curaRecipe || form.engine === "cura") {
      if (mode === "project" || mode === "export-project") {
        await exportCuraProject(namedProject || projectName);
        return;
      }
      setError("Choose the signed engine version and profiles, then use Save draft or Slice.");
      return;
    }
    const exportingProject=mode==="project"||mode==="export-project";
    const sliceNow = !["draft","project","export-project","native-material"].includes(mode);
    if (isPrusa3Stock(form.engine,form.engine_version) && mode!=="draft") {
      const reason = ["project","export-project","native-material","all"].includes(mode)
        ? "Prusa 3 beta supports one stock slice only; project export and batch slicing are not yet qualified."
        : stockSliceBlock({objects:plateObjects,plates:projectPlates,plateVolumes:activePlate?.volumes||[],
            primeTower,flushSettings,slotFilamentProfiles,prusaNativeTools,processOverrides});
      if (reason) {setError(reason);return;}
    }
    if (sliceNow && bedBlockReason) {
      setError(bedBlockReason);
      return;
    }
    const prusaNativeOffline = form.engine==="prusaslicer" && prusaNativeTools !== null;
    const offlineMultiMaterial = sliceNow && mode !== "all" &&
      (plateNeedsMultiMaterial(plateObjects) || prusaNativeOffline);
    if(prusaNativeOffline && mode==="all"){
      setError("Slice the selected Prusa native-tool plate first. Each plate needs separate explicit tool assignments.");
      return;
    }
    const crealityMaterialTest = offlineMultiMaterial && form.engine==="crealityprint";
    if (crealityMaterialTest) {
      const singlePainted = plateObjects.length === 1 &&
        plateObjects[0].colour_paint?.regions?.length > 0;
      const plain = plateObjects.every(item => !(item.colour_paint?.regions || []).length &&
        !Object.keys(item.colour_paint?.faces || {}).length);
      const expanded = crealityExpandedPlainPlate(plateObjects);
      if (!singlePainted && !(plateObjects.length === 2 && plain) && !expanded) {
        setError("Use two assigned parts, one colour-painted model, or a qualified plain plate using 3–16 loaded CFS filaments.");
        return;
      }
      if (expanded && flushSettings) {
        setError("Expanded Creality slicing uses the native prime tower and flushing. Reset custom flushing before slicing.");
        return;
      }
    }
    const saveOutput = mode === "save-and-slice";
    const workflow = mode === "quick" ? "quick" : mode === "draft" && !editorOpen ? "setup" : "interactive";
    setError(""); setNotice("");
    if (!((sliceNow&&mode!=="all")?plateObjects.length:projectPlates.some(item=>item.objects.length))) {
      setError(sliceNow?"Add at least one STL to the active plate before slicing.":
        "Add at least one STL to any plate before saving.");
      return;
    }
    // Shared desktop/mobile submission guard. The backend still checks the
    // effective native preset, including inherited settings.
    if (sliceNow && offlineMultiMaterial && form.engine==="elegooslicer" &&
        processOverrides.enable_prime_tower==="1" &&
        (mode==="all"?projectPlates.map(plate=>plate.objects):[plateObjects]).some(objects=>
          objects.some(item=>item.colour_paint?.palette?.length===3 &&
            item.variable_layer_profile?.bands?.length))) {
      setError("Elegoo four-colour variable layers require Prime tower to be disabled in Process settings.");
      return;
    }
    // Mirror the worker's explicit-off qualification for two painted Kobra X
    // models with independent variable-layer schedules. This is guidance,
    // never an automatic mutation of the selected user's process preset.
    if (sliceNow && offlineMultiMaterial && form.engine==="anycubicslicernext" &&
        (mode==="all" ? projectPlates.map(plate=>plate.objects) : [plateObjects]).some(models =>
          models.length===2 && models.every(model=>model.colour_paint?.regions?.length) &&
          anycubicIndependentLayerSchedules(models)) &&
        String(processOverrides.enable_prime_tower ?? "")!=="0") {
      setError("Anycubic independently painted models with different layer heights require Enable prime tower = Off in Process settings before slicing.");
      return;
    }
    const elegooCombinedSupport = offlineMultiMaterial &&
      form.engine==="elegooslicer" &&
      plateObjects.length===1 && (() => {
        const item=plateObjects[0];
        return item.colour_paint?.version===2 &&
          [1,3].includes(item.colour_paint?.palette?.length) &&
          item.colour_paint?.regions?.length>0 &&
          item.colour_paint.regions.every(region=>
            Number.isInteger(region.slot) &&
            region.slot>=0 && region.slot<item.colour_paint.palette.length) &&
          new Set(item.colour_paint.regions.map(region=>region.slot)).size===
            item.colour_paint.palette.length &&
          !Object.keys(item.colour_paint?.faces||{}).length &&
          item.support_paint?.version===2 &&
          item.support_paint?.regions?.length>0 &&
          item.support_paint.regions.every(region=>region.slot===0) &&
          !Object.keys(item.support_paint?.faces||{}).length &&
          !item.seam_paint?.regions?.length &&
          !item.fuzzy_skin_paint?.regions?.length &&
          !item.variable_layer_profile?.bands?.length &&
          !item.modifier_volumes?.length &&
          !Object.keys(item.process_overrides||{}).length;
      })();
    const elegooMultiSupport = sliceNow && !offlineMultiMaterial &&
      form.engine==="elegooslicer" &&
      plateObjects.length===2 && plateObjects.every(item =>
        item.support_paint?.version===2 &&
        item.support_paint?.regions?.length>0 &&
        item.support_paint.regions.every(region=>region.slot===0) &&
        !Object.keys(item.support_paint?.faces||{}).length &&
        !(item.colour_paint?.regions||[]).length &&
        !Object.keys(item.colour_paint?.faces||{}).length &&
        !(item.seam_paint?.regions||[]).length &&
        !(item.fuzzy_skin_paint?.regions||[]).length &&
        !(item.variable_layer_profile?.bands||[]).length &&
        !(item.modifier_volumes||[]).length &&
        !Object.keys(item.process_overrides||{}).length &&
        Math.abs(Number(item.rotation_deg||0))<0.000001 &&
        Math.abs(Number(item.z_mm||0))<0.000001 &&
        Math.abs(Number(item.scale_percent??100)-100)<0.000001 &&
        (item.scale_xyz_percent||[100,100,100]).every(v=>Math.abs(Number(v)-100)<0.000001) &&
        (item.rotation_xyz_deg||[0,0]).every(v=>Math.abs(Number(v))<0.000001)
      );
    const elegooMultiSemantic = sliceNow && !offlineMultiMaterial &&
      form.engine==="elegooslicer" &&
      [2,3].includes(plateObjects.length) && (() => {
        const channels=plateObjects.map(item=>["support_paint","seam_paint","fuzzy_skin_paint"]
          .filter(key=>item[key]?.regions?.length));
        const permitted=[
          "seam_paint,seam_paint", "fuzzy_skin_paint,fuzzy_skin_paint",
          "support_paint,seam_paint", "seam_paint,support_paint",
          "seam_paint,support_paint,fuzzy_skin_paint"];
        return permitted.includes(channels.map(group=>group.join(",")).join(",")) &&
          plateObjects.every((item,i)=>
            item[channels[i][0]]?.version===2 &&
            item[channels[i][0]].regions.every(region=>region.slot===0) &&
            !Object.keys(item[channels[i][0]]?.faces||{}).length &&
            !(item.colour_paint?.regions||[]).length &&
            !Object.keys(item.colour_paint?.faces||{}).length &&
            !(item.variable_layer_profile?.bands||[]).length &&
            !(item.modifier_volumes||[]).length &&
            !Object.keys(item.process_overrides||{}).length &&
            Math.abs(Number(item.rotation_deg||0))<0.000001 &&
            Math.abs(Number(item.z_mm||0))<0.000001 &&
            Math.abs(Number(item.scale_percent??100)-100)<0.000001 &&
            (item.scale_xyz_percent||[100,100,100]).every(v=>Math.abs(Number(v)-100)<0.000001) &&
            (item.rotation_xyz_deg||[0,0]).every(v=>Math.abs(Number(v))<0.000001));
      })();
    const anycubicIndependentSupport = engines.some(entry => entry.key==="anycubicslicernext" &&
        entry.installed_version===form.engine_version && entry.native_independent_support_reviewed===true) &&
      offlineMultiMaterial && (mode==="all"?projectPlates.map(p=>p.objects):[plateObjects])
        .filter(models=>models.some(m=>m.support_paint?.regions?.length))
        .every(models=>models.length===2 && models.every(item=>
          item.colour_paint?.version===2 && item.colour_paint?.regions?.length &&
          (!item.support_paint?.regions?.length || (item.support_paint.version===2 && item.support_paint.regions.length===1 &&
            item.support_paint.regions.every(region=>region.slot===0))) &&
          !item.seam_paint?.regions?.length && !item.fuzzy_skin_paint?.regions?.length &&
          !item.variable_layer_profile?.bands?.length && !item.modifier_volumes?.length &&
          !item.negative_volumes?.length && !Object.keys(item.process_overrides||{}).length &&
          Math.abs(Number(item.rotation_deg||0))<0.000001 &&
          Math.abs(Number(item.z_mm||0))<0.000001 &&
          Math.abs(Number(item.scale_percent??100)-100)<0.000001 &&
          (item.scale_xyz_percent||[100,100,100]).every(v=>Math.abs(Number(v)-100)<0.000001) &&
          (item.rotation_xyz_deg||[0,0]).every(v=>Math.abs(Number(v))<0.000001)));
    if (sliceNow && projectPlates.some(plate=>plate.objects.some(item=>item.support_paint?.regions?.length)) &&
        !((form.engine==="orcaslicer") ||
          (form.engine==="anycubicslicernext" &&
            (form.engine_version==="2.0.0.7" || engines.some(entry =>
              entry.key==="anycubicslicernext" &&
              entry.installed_version===form.engine_version &&
              entry.native_3mf_reviewed===true)) &&
            (plateObjects.length===1 || anycubicIndependentSupport)) ||
          (form.engine==="elegooslicer" &&
            (elegooMultiSupport || elegooMultiSemantic || (plateObjects.length===1 &&
              (!offlineMultiMaterial || elegooCombinedSupport)))) ||
          (form.engine==="crealityprint" &&
           crealityMaterialTest && plateObjects.length===1 &&
           (plateObjects[0].colour_paint?.regions || []).length>0) ||
          (form.engine==="prusaslicer" && prusaNativeOffline))) {
      setError("Native painted-support slicing requires a qualified engine and supported material configuration. Reviewed Anycubic versions currently support one painted source model, including qualified colour/variable-layer combinations; Exact reviewed Anycubic versions with independent support evidence additionally permits two upright, independently two-colour models with disjoint logical tools and manual enforcer patches only. Elegoo Slicer 1.5.3.5 supports its qualified single- and multi-model CANVAS combinations. Other mixed configurations remain unqualified.");
      return;
    }
    if (sliceNow && !offlineMultiMaterial && projectPlates.some(plate=>plate.objects.some(item=>
      (Object.keys(item.colour_paint?.faces || {}).length || item.colour_paint?.regions?.length)))) {
      setError("A colour-painted project requires native multi-material slicing with individually assigned filament slots.");
      return;
    }
    if (sliceNow && mode!=="all" && unresolvedPlateIssues) {
      setError("Slicing is blocked: resolve overlapping or out-of-bounds models on the build plate first. You can still save a draft.");
      return;
    }
    if (projectPlates.some(plate=>plate.objects.some(item=>String(item.asset_id).startsWith("local:")))) {
      setError("A temporary STL has not finished uploading to the private slicing workspace. Import it again.");
      return;
    }
    if (!form.engine_version.trim() || !form.printer_id || !Number.isFinite(Number(form.nozzle_mm)) ||
        Number(form.nozzle_mm) < 0.1 || Number(form.nozzle_mm) > 2) {
      setError("Choose an engine version, printer and valid nozzle diameter before saving or slicing.");
      return;
    }
    if (["printer", "filament", "process"].some(kind => !form[kind + "_profile_id"])) {
      setError("Select a native printer, filament and process profile before saving or slicing.");
      return;
    }
    if(sliceNow&&!confirmSupportRisk())return;
    // Keep mesh and paint separate: large brush masks are uploaded as private
    // versioned assets first, and every job sends only compact references.
    setBusy(true);
    let compactPlates;
    try {
      compactPlates=await separatePaintedPlates(projectPlates.map(plate=>({...plate,objects:hydratePlateObjects(plate)})));
    } catch (err) {
      setBusy(false);
      setError("Could not store private model painting: "+(err.message||"Unknown error"));
      return;
    }
    const compactObjects=compactPlates.find(plate=>plate.id===activePlateId)?.objects||[];
    if(mode==="all"){
      const targets=compactPlates.filter(plate=>plate.objects.length);
      setBusy(true);
      const queuedJobs=[];
      try{
        for(const target of targets){
          const payload={
            ...form, plate: selectedPlateType, input_asset_id:target.objects[0].asset_id,
            spool_id:form.spool_id||null,
            settings:{
              plate_objects:target.objects,plate_volumes:canonicalPlate(target).volumes,
              plate_label:target.name.trim()||"Untitled plate",
              plates:compactPlates.map(plate=>({
                id:plate.id,name:plate.name.trim()||"Untitled plate",
                objects:canonicalPlate(plate).objects,volumes:canonicalPlate(plate).volumes,
                ...(plate.prime_tower?{prime_tower:plate.prime_tower}:{}),
              })),
              ...(target.prime_tower?{prime_tower:target.prime_tower}:{}),
              active_plate_id:target.id,workflow:"interactive",
              save_gcode_to_library:false,
              ...(flushSettings ? {flush_settings:flushSettings} : {}),
              ...(slotFilamentProfiles.length ? {slot_filament_profiles:slotFilamentProfiles} : {}),
              ...(prusaNativeOffline ? {prusa_native_tools:prusaNativeTools,multi_material_test:true} : {}),
              ...(["orcaslicer","prusaslicer","snapmakerorca","elegooslicer","anycubicslicernext"].includes(form.engine)?{process_overrides:processOverrides}:{}),
            },
          };
          // Each plate is independently checked and admitted by the server.
          const {job}=await apiFetch("/api/printing/slicer/jobs/",{
            method:"POST",body:payload,compressJson:true,
          });
          setJobs(current=>[job,...current]);
          const queued=await apiFetch("/api/printing/slicer/jobs/"+job.id+"/start/",{
            method:"POST",body:{},
          });
          queuedJobs.push(queued.job);
          setJobs(current=>current.map(entry=>entry.id===job.id?queued.job:entry));
        }
        setNotice("Queued "+queuedJobs.length+" plate"+(queuedJobs.length===1?"":"s")+
          " for independent slicing. Each plate produces its own G-code job.");
        setShowDrafts(true);
      }catch(err){
        setError("Queued "+queuedJobs.length+" of "+targets.length+
          " plates. Further slicing stopped: "+(err.message||"Cannot queue plate.")+
          " Review the saved drafts before retrying to avoid duplicate jobs.");
        setShowDrafts(true);
      }finally{setBusy(false);}
      return;
    }
    setBusy(true);
    let savedJob = null;
    try {
      const { job } = await apiFetch("/api/printing/slicer/jobs/", {
        method: "POST", compressJson:true,
        body: {
          ...form,
          plate: selectedPlateType,
          input_asset_id: compactObjects[0]?.asset_id ||
            compactPlates.find(item=>item.objects.length)?.objects[0]?.asset_id,
          spool_id: form.spool_id || null,
          settings: { ...(compactObjects.length ? { plate_objects: compactObjects } : {}),
            plate_volumes:canonicalPlate(compactPlates.find(plate=>plate.id===activePlateId)).volumes,
            plate_label: plateLabel.trim() || "Plate 1",
            ...(namedProject?{project_name:namedProject}:{}),
            plates:compactPlates.map(plate=>({
              id:plate.id,name:plate.name.trim()||"Untitled plate",
              objects:canonicalPlate(plate).objects,volumes:canonicalPlate(plate).volumes,
              ...(plate.prime_tower?{prime_tower:plate.prime_tower}:{}),
            })),active_plate_id:activePlateId,
            ...(primeTower?{prime_tower:primeTower}:{}),
            save_gcode_to_library: saveOutput, workflow,
            ...(offlineMultiMaterial ? {multi_material_test:true} : {}),
            ...(prusaNativeOffline && !offlineMultiMaterial ? {multi_material_test:true} : {}),
            ...(flushSettings ? { flush_settings: flushSettings } : {}),
            ...(slotFilamentProfiles.length && !prusaNativeOffline ? {slot_filament_profiles:slotFilamentProfiles} : {}),
            ...(prusaNativeOffline ? {prusa_native_tools:prusaNativeTools} : {}),
            ...(["orcaslicer", "prusaslicer", "snapmakerorca", "elegooslicer", "anycubicslicernext"].includes(form.engine) ? { process_overrides: processOverrides } : {}) },
        },
      });
      savedJob = job;
      setJobs(current => [job, ...current]);
      if (!sliceNow) {
        if(exportingProject || mode==="native-material"){
          const response=await fetch("/api/printing/slicer/jobs/"+job.id+
            (mode==="native-material"?"/export-native-materials/":"/export-project/"),{credentials:"same-origin"});
          if(!response.ok){
            const failure=await response.json().catch(()=>({}));
            throw new Error(failure.error||"3MF project export was rejected.");
          }
          const blob=await response.blob();
          const url=URL.createObjectURL(blob);
          try{
            const link=document.createElement("a");
            link.href=url;link.download=mode==="native-material"?"MakerVault-native-material-test.3mf":projectFilename(namedProject||projectName);
            document.body.appendChild(link);link.click();link.remove();
          }finally{setTimeout(()=>URL.revokeObjectURL(url),1000);}
          if(exportingProject)setProjectName(namedProject||projectName);
          setNotice(mode==="native-material"?"Exported Orca-compatible multi-material 3MF for offline review. Physical printer tool changes are NOT verified or enabled.":"Downloaded complete project "+projectFilename(namedProject||projectName)+".");
        }else{
          setNotice("Slicing configuration saved as a private draft. No slicer or printer command was run.");
          setShowDrafts(true);
        }
      } else {
        const queued = await apiFetch("/api/printing/slicer/jobs/" + job.id + "/start/", {
          method: "POST", body: {},
        });
        setJobs(current => current.map(item => item.id === job.id ? queued.job : item));
        awaitingSlicePreviewRef.current = job.id;
        setPreviewJobId(null);
        setNotice(offlineMultiMaterial
          ? "Multi-colour slice queued automatically. Native tool deposition will be checked before the G-code is available. Any printer upload or start still requires a supported connection and separate confirmation; physical material changes remain unverified."
          : saveOutput
            ? "Slicing queued. Generated G-code will be saved to your G-code library after completion."
            : "Slicing queued. Generated G-code will remain private unless you add it to the library.");
        setShowDrafts(true);
      }
    } catch (err) {
      setError((savedJob ? "Draft saved, but slicing could not start: " : "") +
        (err.message || "Could not prepare this slicing job."));
      if (savedJob) setShowDrafts(true);
    } finally {
      setBusy(false);
    }
  }

  async function inspectProfile(profile) {
    if (!["orcaslicer", "anycubicslicernext"].includes(profile.engine)) return;
    setError("");
    setProfileLineages(current => ({ ...current, [profile.id]: { checking: true } }));
    try {
      const result = await apiFetch("/api/printing/slicer/profiles/" + profile.id + "/dependencies/");
      setProfileLineages(current => ({ ...current, [profile.id]: result.lineage }));
    } catch (err) {
      setProfileLineages(current => ({
        ...current,
        [profile.id]: { status: "invalid", error: err.message || "Profile inspection failed." },
      }));
    }
  }

  const prusa3StockSearch = isPrusa3Stock(form.engine, officialProfileVersion);
  const prusa3StockSelected = isPrusa3Stock(form.engine, form.engine_version);

  // Catalogue models come from the pinned upstream index, never a guessed
  // printer list. Changing manufacturer or engine invalidates old results.
  useEffect(() => {
    if (profileModal !== "search" || !officialProfileVersion || !officialVendor || (importKind === "filament" && !prusa3StockSearch))
      return undefined;
    let active = true;
    setOfficialModelsBusy(true);
    setOfficialModels([]);
    setOfficialModel("");
    apiFetch("/api/printing/slicer/official-profiles/?" + new URLSearchParams({
      engine: form.engine, vendor: officialVendor, version: officialProfileVersion, models: "1",
    }).toString()).then(result => {
      if (!active) return;
      const models = result.models || [];
      setOfficialModels(models);
      // The known physical printer is a suggestion only. Match against
      // actual upstream catalogue entries rather than constructing a name.
      // Operators can still choose All models or any other real model.
      const nativeModel = form.engine === "cura" || prusa3StockSearch ? profiles.find(p => p.id === form.printer_profile_id && (!prusa3StockSearch || (p.engine === form.engine && p.engine_version === officialProfileVersion)))?.name : "";
      setOfficialModel(models.includes(nativeModel) ? nativeModel : suggestOfficialModel(selectedPrinter, models));
    }).catch(err => {
      if (active) {
        setOfficialModels([]);
        setOfficialError("Could not load printer models from the official catalogue: " +
          (err.message || "Please try another manufacturer or reload the catalogue."));
      }
    }).finally(() => { if (active) setOfficialModelsBusy(false); });
    return () => { active = false; };
  }, [profileModal, officialVendor, officialProfileVersion, form.engine, importKind,
      selectedPrinter?.id, selectedPrinter?.model, selectedPrinter?.name, form.printer_profile_id, prusa3StockSearch]);
  useEffect(() => {
    if (profileModal !== "search" || !officialProfileVersion || importKind !== "filament" || prusa3StockSearch) {
      setOfficialBrands([]);setOfficialBrand("");return undefined;
    }
    let active = true;
    apiFetch("/api/printing/slicer/official-profiles/?" + new URLSearchParams({
      engine:form.engine,version:officialProfileVersion,brands:"1",unified_filaments:"1",
    })).then(result=>{if(active)setOfficialBrands(result.brands||[]);})
      .catch(err=>{if(active)setOfficialError(err.message||"Could not load filament manufacturers.");});
    return ()=>{active=false;};
  },[profileModal,form.engine,officialVendor,officialProfileVersion,importKind,prusa3StockSearch]);

  const officialSearchRequest = useRef(null);
  useEffect(() => () => {
    officialSearchRequest.current?.abort();
    officialSearchRequest.current = null;
  }, [profileModal, form.engine, officialProfileVersion]);

  async function searchOfficialProfiles(event) {
    event.preventDefault();
    officialSearchRequest.current?.abort();
    const controller = new AbortController();
    officialSearchRequest.current = controller;
    setOfficialError(""); setOfficialResults(null); setOfficialBusy(true);
    try {
      // A typed model search bypasses the catalogue model selection and
      // matches tokens anywhere in native preset names, in any order.
      if (!form.engine_version || officialProfileVersion !== form.engine_version)
        throw new Error("Selected slicer engine release changed; reopen official search to load its matching catalogue.");
      let params;
      if (prusa3StockSearch) {
        params = stockSearchParams({kind:importKind,vendor:officialVendor,version:officialProfileVersion,
          model:officialModel,query:officialQuery});
      } else {
        const q = [officialManualModel.trim(), officialQuery.trim()].filter(Boolean).join(" ").trim();
        if (q.length > 80) throw new Error("Search terms must not exceed 80 characters.");
        params = new URLSearchParams({q, kind:importKind,vendor:officialVendor,
          engine:form.engine,version:officialProfileVersion});
        if (importKind==="filament") {
          params.set("unified_filaments","1");
          if (officialBrand) params.set("brand",officialBrand);
        }
        if (importKind!=="filament" && !officialManualModel.trim() && officialModel)
          params.set("model", officialModel);
      }
      const result = await apiFetch("/api/printing/slicer/official-profiles/?" + params.toString(), {signal: controller.signal});
      if (controller.signal.aborted) return;
      if (!Array.isArray(result?.profiles)) throw new Error("The official profile catalogue returned an unreadable response. Try the search again.");
      setOfficialResults(result);
      setOfficialSearchParams(params.toString());
    } catch (err) {
      if (!controller.signal.aborted) setOfficialError(err.message || "Official profile search is unavailable.");
    } finally {
      if (officialSearchRequest.current === controller || !officialSearchRequest.current) setOfficialBusy(false);
    }
  }

  async function navigateOfficialProfiles(page) {
    if (!officialResults || !officialSearchParams || officialBusy ||
        page < 1 || page > officialResults.total_pages || page === officialResults.page) return;
    setOfficialBusy(true);
    setOfficialError("");
    try {
      // Keep every search filter exactly as submitted, regardless of changes
      // to the form since the last search. Only the server-side page changes.
      const params = new URLSearchParams(officialSearchParams);
      params.set("page", String(page));
      const result = await apiFetch("/api/printing/slicer/official-profiles/?" + params.toString());
      if (!Array.isArray(result?.profiles)) throw new Error("The official profile catalogue returned an unreadable response. Try the search again.");
      setOfficialResults(result);
    } catch (err) {
      setOfficialError(err.message || "Could not load that page of official presets.");
    } finally {
      setOfficialBusy(false);
    }
  }

  async function cacheImportedPrinterArtwork(profile) {
    if (!profile || profile.kind !== "printer") return;
    // Trigger the authenticated local cache after a user imports a verified
    // upstream candidate. Missing or unavailable assets never fail import.
    try {
      const payload = await apiFetch("/api/printing/slicer/profiles/" + profile.id + "/plate/");
      const url = payload.plate?.artwork_url;
      if (/^\/api\/printing\/slicer\/profiles\/[0-9a-f-]{36}\/artwork\/$/i.test(String(url || "")))
        await fetch(url, { credentials: "same-origin" });
    } catch {
      // The procedural MakerVault bed is always an acceptable offline fallback.
    }
  }

  async function importOfficialProfile(candidate, asDefault = false) {
    setOfficialError(""); setOfficialBusy(true);
    setOfficialImportTarget(candidate.sub_path + "::" + candidate.name);
    try {
      if (!form.engine_version || officialProfileVersion !== form.engine_version)
        throw new Error("Selected slicer release changed; reopen official search before importing a native profile.");
      const result = await apiFetch("/api/printing/slicer/official-profiles/", {
        method: "POST",
        body: {
          kind: importKind, vendor: candidate.vendor || officialVendor, engine: form.engine,
          engine_version: form.engine_version,
          name: candidate.name, sub_path: candidate.sub_path,
          ...(form.engine === "cura" ? {source_receipt: candidate.source_receipt} : {}),
        },
      });
      let imported = result.profile;
      if (asDefault) {
        try {
          const preference = await apiFetch("/api/printing/slicer/profiles/" + imported.id + "/default/", {
            method: "POST", body: { default: true },
          });
          imported = preference.profile;
        } catch (err) {
          setOfficialError("Profile imported, but setting its default failed: " + (err.message || "Please use Manage profiles."));
        }
      }
      manuallyChosenProfiles.current.add(imported.kind);
      // Official imports now include a complete dependency chain. Reload the
      // catalogue rather than hiding those newly imported parent presets.
      const loaded = await apiFetch("/api/printing/slicer/profiles/");
      setProfiles(loaded.profiles || []);
      if (imported.engine !== "cura" && !prusa3StockSearch) void cacheImportedPrinterArtwork(imported);
      setForm(current => ({
        ...current, engine: imported.engine, engine_version: result.engine_version,
        ...(imported.kind === "printer" && imported.id !== current.printer_profile_id ? {plate: "default"} : {}),
        [imported.kind + "_profile_id"]: imported.id,
        [imported.kind + "_preset"]: imported.name,
      }));
      if (prusa3StockSearch && result.execution_available === false)
        setOfficialImportNotice(imported.name + " imported as a stock candidate. Execution is not yet qualified.");
      else setOfficialImportNotice(imported.name + " imported as a " + imported.kind + " profile for " + imported.engine_version + ". You can select another profile type or return to your selected profiles.");
      setNotice(prusa3StockSearch && result.execution_available === false ? "Stock profile imported. Slicing qualification is pending." : "Official " + ({ crealityprint: "Creality Print", bambustudio: "Bambu Studio", prusaslicer: "PrusaSlicer", snapmakerorca: "Snapmaker Orca", elegooslicer: "Elegoo Slicer", anycubicslicernext: "Anycubic Slicer Next", orcaslicer: "OrcaSlicer" }[imported.engine] || imported.engine) +
        " profile imported" + (imported.is_default ? " and saved as your default" : "") +
        ". " + Math.max(0, (result.parent_chain_length || 1) - 1) +
        " required parent preset(s) were included. The isolated worker will validate the profiles when slicing.");
    } catch (err) {
      setOfficialError(err.message || "Could not import the selected official native profile.");
    } finally {
      setOfficialBusy(false);
    }
  }

  async function openProfileEditor(profile) {
    setEditingProfile(profile);
    setEditProfileName(profile.name + " - Custom");
    setEditProfileSchema({});
    setEditProfileValues({});
    setEditProfileError("");
    setEditProfileBusy(true);
    setProfileModal("edit");
    try {
      const result = await apiFetch("/api/printing/slicer/profiles/" + profile.id + "/customise/");
      setEditProfileSchema(result.settings || {});
      setEditProfileValues(Object.fromEntries(Object.entries(result.settings || {}).map(
        ([key, spec]) => [key, spec.current == null ? "" : String(spec.current)]
      )));
    } catch (err) {
      setEditProfileError(err.message || "Cannot load the original preset for editing.");
    } finally {
      setEditProfileBusy(false);
    }
  }

  async function saveInteractiveProcessProfile(name) {
    if (!canPrepare || busy || loading || !["orcaslicer", "crealityprint", "bambustudio", "prusaslicer", "snapmakerorca", "elegooslicer", "anycubicslicernext"].includes(form.engine) ||
        !form.process_profile_id || !Object.keys(processOverrides).length) {
      throw new Error("Choose an installed engine process profile and change a supported setting first.");
    }
    const trimmed = String(name || "").trim();
    if (!trimmed || trimmed.length > 200) throw new Error("Enter a custom profile name (1–200 characters).");
    setBusy(true);
    setError("");
    try {
      const result = await apiFetch(
        "/api/printing/slicer/profiles/" + form.process_profile_id + "/save-process/", {
          method: "POST", body: { name: trimmed, settings: processOverrides },
        },
      );
      const saved = result.profile;
      setProfiles(current => [saved, ...current]);
      manuallyChosenProfiles.current.add("process");
      setForm(current => ({
        ...current, process_profile_id: saved.id, process_preset: saved.name,
      }));
      // These values now live inside the custom native process profile, so
      // reapplying them as temporary overrides would be redundant.
      setProcessOverrides({});
      setNotice('Custom process profile "' + saved.name +
        '" saved and selected. Its contents and parent profiles will be checked automatically when slicing.');
      return saved;
    } catch (err) {
      throw new Error(err?.message || "Could not save the custom process profile.");
    } finally {
      setBusy(false);
    }
  }

  async function saveCustomProfile(event) {
    event.preventDefault();
    if (!editingProfile || editProfileBusy) return;
    const settings = Object.fromEntries(
      Object.entries(editProfileValues)
        .filter(([, raw]) => String(raw).trim() !== "")
        .map(([key, raw]) => [key, Number(raw)])
    );
    if (!Object.keys(settings).length) {
      setEditProfileError("Enter at least one supported native setting.");
      return;
    }
    setEditProfileError("");
    setEditProfileBusy(true);
    try {
      const result = await apiFetch("/api/printing/slicer/profiles/" + editingProfile.id + "/customise/", {
        method: "POST", body: { name: editProfileName.trim(), settings },
      });
      setProfiles(current => [result.profile, ...current]);
      setProfileModal("saved");
      setNotice("Custom " + editingProfile.kind + " preset saved. The original was preserved.");
      setEditingProfile(null);
    } catch (err) {
      setEditProfileError(err.message || "Could not save the custom profile.");
    } finally {
      setEditProfileBusy(false);
    }
  }

  async function verifySelectedProfiles() {
    if (!canVerifyProfiles || !workerConfigured || verifyingProfiles) return;
    const ids = {
      printer: form.printer_profile_id,
      filament: form.filament_profile_id,
      process: form.process_profile_id,
    };
    if (Object.values(ids).some(value => !value)) {
      setError("Select a native printer, filament and process profile to run a verification slice.");
      return;
    }
    if (!window.confirm("Run a real isolated test slice with these three profiles? No printer is started and no filament is deducted. Verification can take up to 95 seconds.")) return;
    setError("");
    setNotice("");
    setVerifyingProfiles(true);
    try {
      const result = await apiFetch("/api/printing/slicer/profiles/approve/", {
        method: "POST",
        body: { engine: form.engine, engine_version: form.engine_version, profiles: ids },
      });
      setProfiles(current => current.map(profile =>
        Object.values(ids).includes(profile.id) ? { ...profile, status: "verified" } : profile
      ));
      setNotice("Real worker fixture passed for the selected profile trio. Receipt: " + result.receipt_sha256.slice(0, 12) + "… You may now prepare a draft for slicing.");
      await refresh();
    } catch (err) {
      setError("Fixture verification failed: " + (err.message || "The worker rejected the profile trio.") +
        " No profiles were approved.");
    } finally {
      setVerifyingProfiles(false);
    }
  }

  async function toggleProfileDefault(profile) {
    setError("");
    setBusy(true);
    try {
      const newDefault = !profile.is_default;
      await apiFetch("/api/printing/slicer/profiles/" + profile.id + "/default/", {
        method: "POST", body: { default: newDefault },
      });
      setProfiles(current => current.map(item => ({
        ...item,
        is_default: item.id === profile.id ? newDefault :
          newDefault && item.engine === profile.engine &&
          item.engine_version === profile.engine_version && item.kind === profile.kind
          ? false : item.is_default,
      })));
      setNotice((newDefault ? "Default saved: " : "Default cleared: ") + profile.name);
    } catch (err) {
      setError(err.message || "Could not update the default profile.");
    } finally {
      setBusy(false);
    }
  }

  const officialRequestRef = useRef(0);

  async function loadOfficialVendors(version = officialProfileVersion, kind = importKind) {
    const request = ++officialRequestRef.current;
    try {
      const params = new URLSearchParams({engine:form.engine,version,catalogues:"1"});
      const response = await apiFetch("/api/printing/slicer/official-profiles/?" + params.toString());
      if (request !== officialRequestRef.current) return;
      const vendors = response.vendors || [];
      setOfficialSourceInfo(response);
      setOfficialVendors(vendors);
      setOfficialProfileVersions(response.versions || []);
      setOfficialVendor(form.engine==="orcaslicer" && kind==="filament" &&
        vendors.some(row=>row.id==="OrcaFilamentLibrary")
        ? "OrcaFilamentLibrary" : suggestOfficialVendor(selectedPrinter,vendors));
    } catch (err) {
      if (request !== officialRequestRef.current) return;
      setOfficialVendors([]);
      setOfficialSourceInfo(null);
      setOfficialError(err.message || (isPrusa3Stock(form.engine, version) ? "Could not load the installed stock catalogue." : "Could not load official catalogues. Manual import remains available."));
    }
  }

  async function openOfficialSearch(kind = materialHint ? "filament" : form.printer_id ? "printer" : "process", projectHint = "") {
    // All Prusa native printer, filament and process presets are discoverable.
    // Preserve the requested type instead of silently reopening printer search.
    setImportKind(kind);
    setOfficialManualModel(projectHint ? "" : defaultOfficialModelFilter(kind, form.engine === "cura" ? null : selectedPrinter));
    setOfficialQuery(projectHint.slice(0, 80));
    setOfficialVendor("");
    // Open immediately: network catalogue/status discovery must never make the
    // profile-search button appear inert on a slow or unreachable installer.
    setOfficialProfileVersion("");
    setOfficialSourceInfo(null);
    setOfficialVendors([]);
    setOfficialResults(null);
    setOfficialError("");
    setProfileModal("search");
    // The catalogue must always follow the exact selected slicer release.
    // Never replace an unsupported installed version with a nearby preset.
    // The engine catalogue is already loaded and kept current by lifecycle
    // notifications. Avoid a second installer-status round trip on every click.
    // Only query the installer if no verified active version is cached.
    let targetVersion = form.engine === "cura"
      ? ((curaEngine?.cura_installed_versions || []).includes(form.engine_version) ? form.engine_version
        : curaEngine?.cura_selected_version || curaEngine?.cura_installed_versions?.[0])
      : engines.find(row => row.key === form.engine && row.available)?.installed_version;
    if (!targetVersion) {
      try {
        const inventory = await engineRequest(engineStatusUrl);
        const active = inventory.installed_versions?.[form.engine]?.find(row => row.active === true);
        if (inventory.host_updater_connected && active?.version) targetVersion = active.version;
        else {
          const catalogue = await apiFetch("/api/printing/slicer/engines/");
          setEngines(catalogue.engines || []);
          const row = catalogue.engines?.find(row => row.key === form.engine);
          targetVersion = form.engine === "cura" ? row?.cura_selected_version || row?.cura_installed_versions?.[0]
            : row?.available ? row.installed_version : "";
        }
        if (!targetVersion) throw new Error("No active installed version. Install or switch this engine first.");
      } catch (err) {
        ++officialRequestRef.current;
        setOfficialProfileVersion(""); setOfficialVendors([]); setOfficialSourceInfo(null);
        setOfficialResults(null); setOfficialError(err.message || "Unable to determine the active engine release.");
        return;
      }
    }
    if (targetVersion !== form.engine_version) {
      manuallyChosenProfiles.current.clear();
      setFlushSettings(null); setSlotFilamentProfiles([]);
      update("engine_version", targetVersion);
      setNotice("Profiles now follow the active installed engine " + targetVersion + ". Saved drafts and profiles are unchanged.");
    }
    setOfficialProfileVersion(targetVersion);
    setOfficialProfileVersions([]);setOfficialBrand("");setOfficialBrands([]);
    setOfficialModel("");
    setOfficialModels([]);
    setOfficialVendors([]);
    setOfficialSourceInfo(null);
    setOfficialError("");
    loadOfficialVendors(targetVersion, kind);
    setOfficialQuery(projectHint.slice(0, 80));
    setOfficialResults(null); // Never carry results into another engine/vendor catalogue.
    setOfficialImportNotice("");
    setOfficialImportTarget("");
    setOfficialError("");
    setProfileModal("search");
  }

  async function removeProfile(profile) {
    if (!window.confirm("Remove saved " + profile.kind + " profile \"" + profile.name + "\"? Existing source files remain in MakerVault Files. Profiles referenced by slicing jobs cannot be removed.")) return;
    setProfileRemoveError(""); setProfileRemoveNotice("");
    setError(""); setBusy(true);
    try {
      const result = await apiFetch("/api/printing/slicer/profiles/" + profile.id + "/", { method: "DELETE" });
      if (result?.removed !== true || String(result.profile_id) !== String(profile.id))
        throw new Error("The server did not confirm profile removal. Reload the profile list before retrying.");
      setProfiles(current => current.filter(item => item.id !== profile.id));
      setForm(current => current[profile.kind + "_profile_id"] === profile.id
        ? { ...current, [profile.kind + "_profile_id"]: "" } : current);
      setProfileRemoveNotice("Removed \"" + profile.name + "\". The original source file was preserved.");
      setNotice("Profile registration removed. Its source file was preserved.");
    } catch (err) {
      const message = err.message || "Could not remove this profile.";
      setProfileRemoveError("Unable to remove \"" + profile.name + "\": " + message);
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  async function importProfile(event) {
    event.preventDefault();
    setError(""); setNotice(""); setBusy(true);
    let uploaded = false;
    try {
      if (!importFile) throw new Error("Choose an exported native profile file.");
      const expected = form.engine === "prusaslicer" ? ".ini" : ".json";
      if (!importFile.name.toLowerCase().endsWith(expected)) {
        throw new Error("This engine requires a native " + expected + " preset file.");
      }
      if (!form.engine_version.trim()) throw new Error("Enter the exact engine version before importing profiles.");
      const body = new FormData();
      body.append("file", importFile);
      body.append("category", "source");
      body.append("name", importName.trim() || importFile.name);
      const fileResult = await apiFetch("/api/files/", { method: "POST", body });
      uploaded = true;
      const { profile } = await apiFetch("/api/printing/slicer/profiles/", {
        method: "POST",
        body: {
          file_asset_id: fileResult.file.id,
          engine: form.engine,
          engine_version: form.engine_version,
          kind: importKind,
          name: importName.trim() || importFile.name.replace(/\\.[^.]+$/, ""),
          provenance: importSource.trim(),
        },
      });
      setProfiles(current => [profile, ...current]);
      void cacheImportedPrinterArtwork(profile);
      setImportFile(null);
      setImportName("");
      setNotice("Native profile imported. MakerVault will check its integrity and dependencies when slicing.");
    } catch (err) {
      setError((err.message || "Profile import failed.") + (uploaded ? " The uploaded file remains in Files for review." : ""));
    } finally {
      setBusy(false);
    }
  }

  // Switching Setup -> Prepare replaces a tall form with a differently sized
  // editor. Browsers can restore the old scroll offset or re-anchor the viewport
  // after the first frame when the Three.js canvas settles. Reset synchronously
  // before paint, repeat through two layout frames and one short late-layout
  // check. Stop immediately if the user interacts with the new editor.
  useLayoutEffect(() => {
    if (!editorOpen) return undefined;
    let cancelled = false;
    const frames = [];
    const restoreTop = () => {
      if (cancelled || !slicerPageRef.current) return;
      let node = slicerPageRef.current.parentElement;
      while (node) {
        if (node.scrollTop > 0) node.scrollTop = 0;
        node = node.parentElement;
      }
      window.scrollTo({ top: 0, left: 0, behavior: "instant" });
      document.scrollingElement?.scrollTo?.({ top: 0, left: 0, behavior: "instant" });
    };
    const stopOnInteraction = () => { cancelled = true; };
    const events = ["wheel", "touchstart", "pointerdown", "keydown"];
    for (const name of events) window.addEventListener(name, stopOnInteraction, { passive: true });
    restoreTop();
    frames.push(requestAnimationFrame(() => {
      restoreTop();
      frames.push(requestAnimationFrame(restoreTop));
    }));
    const timeout = window.setTimeout(restoreTop, 180);
    return () => {
      cancelled = true;
      frames.forEach(cancelAnimationFrame);
      clearTimeout(timeout);
      for (const name of events) window.removeEventListener(name, stopOnInteraction);
    };
  }, [editorOpen]);

  return <div className={"printingStack slicerWorkbenchRoot" + (editorOpen ? " slicerEditorOpen" : "")} ref={slicerPageRef}>
    <section className="panel printingHero">
      <div>
        <span className="settingsEyebrow">3D Printing · MakerVault Slicer</span>
        <h2>Prepare a slice</h2>
        <p>Choose a model, printer and filament, then configure the native slicing profiles. Prepare the build plate, save drafts, and slice when the selected engine is available.</p>
      </div>
      <div className="printingHeroActions slicerHeroActions">
        {editorOpen && <button type="button" className="slicerHeroBack"
          onClick={() => setEditorOpen(false)}>← Slicer setup</button>}
        {editorOpen && <button type="button"
          disabled={busy||loading||!canPrepare||!projectPlates.some(plate=>plate.objects.length)}
          onClick={()=>openProjectNameDialog("project")}>Save project (.3mf)</button>}
        <button type="button" disabled={busy||loading||!canPrepare}
          onClick={()=>projectFileRef.current?.click()}>Open project (.3mf)</button>
        {externalReport && <button type="button" disabled={busy||loading}
          onClick={() => {setExternalError(""); setExternalReviewOpen(true);}}>Imported 3MF settings</button>}
        <input ref={projectFileRef} className="slicerProjectHiddenInput" type="file" accept={printFileAccept(".3mf")}
          aria-label="Choose project 3MF" onChange={event=>{
            const file=event.target.files?.[0];event.target.value="";
            if(file)importProjectFile(file);
          }}/>
        <button type="button" disabled={busy||loading||!canPrepare}
          onClick={resetSlicerWorkspace}>New project / Reset slicer</button>
        <button type="button" onClick={onBack}>← Printing overview</button>
        <button type="button" onClick={() => setShowDrafts(true)}>Saved drafts ({jobs.length})</button>
        {!editorOpen && <button type="button" className="primary slicerHeroInteractive"
          onClick={() => { setError(""); setNotice(""); window.scrollTo({ top: 0, left: 0, behavior: "instant" }); setEditorOpen(true); }}
          disabled={!canPrepare || busy || loading}>
          <span aria-hidden="true">✦</span> Open Interactive Slicer
        </button>}
      </div>
    </section>

    {editorOpen ? <SlicerPrepareWorkspace key={workspaceEpoch}
      plateLabel={plateLabel} onPlateLabelChange={setPlateLabel}
      plates={projectPlates} activePlateId={activePlateId}
      primeTower={curaRecipe ? (curaTower?.enabled ? curaTower.position : null) : primeTower}
      onPrimeTowerChange={curaRecipe ? setCuraTowerPosition : setPrimeTower}
      onChoosePlate={chooseProjectPlate} onAddPlate={addProjectPlate} onRemovePlate={removeProjectPlate}
       onMoveModelsToPlate={moveProjectModels}
      objects={plateObjects} plateVolumes={activePlate?.volumes || []}
      onRemovePlateVolumes={ids=>setPlateObjects(plateObjects,{removedVolumeIds:ids})}
      onChange={setPlateObjects} files={stlFiles}
      plateIssues={plateValidation} onPlateIssuesChange={setPlateValidation} validationRefreshKey={`${plateValidationEpoch}:${busy || loading}`}
      localAssets={plateLocalAssets} onLocalAssetsChange={setPlateLocalAssets}
      onPrimaryChange={id => update("input_asset_id", String(id))}
      onFilesUploaded={onFilesUploaded} defaultColor={selectedSpoolHex}
      onManualColorChange={instanceId => manuallyColouredModels.current.add(instanceId)}
      plateType={selectedPlateType} allowBundledArtwork={!customBed.enabled && !curaRecipe && !openedCuraProject}
      plate={displayedPlate}
      canEdit={canPrepare} busy={busy || loading} error={error} notice={notice}
      engine={curaRecipe ? "cura " + curaRecipe.version : form.engine + " " + form.engine_version}
      printer={curaRecipe?.printerLabel || selectedPrinter?.name}
      printerCatalogueImage={curaPrinterCover}
      printerDetails={curaRecipe ? null : selectedPrinter} nozzleMm={curaRecipe ? (curaRecipe.nozzle?.diameter_mm ?? "0.40") : form.nozzle_mm}
      printerId={form.printer_id}
      nativeToolTopology={nativePlate?.id === form.printer_profile_id ? nativePlate?.plate?.native_tool_topology : null}
      onOpenDevice={onOpenDevice}
      processProfiles={forKind("process")}
      onSelectProcessProfile={id => {
        if (id === form.process_profile_id) return;
        if (Object.keys(processOverrides).length &&
            !window.confirm("Discard unsaved print settings and switch to another process profile?")) return;
        selectNativeProfile("process", id);
      }}
      onResetProcessSettings={() => setProcessOverrides({})}
      selectedProfiles={{ printer: form.printer_preset, process: form.process_preset, filament: form.filament_preset,
        printer_id: form.printer_profile_id, process_id: form.process_profile_id, filament_id: form.filament_profile_id }}
      onChangeProfiles={() => setProfileModal("change")}
      bedBlockReason={bedBlockReason}
      selectedPlateType={ORCA_PLATE_TYPES.find(([id]) => id === selectedPlateType)?.[1] || "Native / profile default"}
      workerConfigured={workerConfigured && engines.some(engine => engine.key === form.engine && engine.available)}
      engineCapabilities={curaRecipe
        ? {
            ...Object.fromEntries((curaRecipe.bed.brush_modes || (curaRecipe.bed.colour_support ? ["support"] : [])).map(mode =>
              [mode + "_paint", {status: curaRecipe.bed.offline_queue_available ? "verified" : "test_only",
                reason: "Available for supported Cura plate combinations."}])),
            ...(curaRecipe.bed.colour_brush ? {colour_paint: {status: curaRecipe.bed.offline_queue_available ? "verified" : "test_only",
              reason: "Available for supported Cura T0/T1 plate combinations."}} : {}),
            fuzzy_skin_paint: {status: "unsupported", reason: "Cura cannot texture only the painted surface without changing other walls."},
            variable_layer_profile: {status: "unsupported", reason: "Cura uses one layer schedule for the plate and cannot follow per-model layer bands."},
          }
        : (engines.find(item => item.key === form.engine)?.feature_capabilities?.[form.engine_version] ||
           engines.find(item => item.key === form.engine)?.feature_capabilities?.default || {})}
      anycubicTowerFlushQualified={engines.some(item =>
        item.key==="anycubicslicernext" && item.installed_version===form.engine_version &&
        item.native_tower_flush_reviewed===true)}
      anycubicNativeTowerQualified={engines.some(item =>
        item.key==="anycubicslicernext" &&
        item.installed_version===form.engine_version &&
        item.native_prime_tower_reviewed===true)}
      anycubicIndependentSupportQualified={engines.some(item =>
        item.key==="anycubicslicernext" &&
        item.installed_version===form.engine_version &&
        item.native_independent_support_reviewed===true)}
      anycubicExpandedMaterialsQualified={engines.some(item =>
        item.key==="anycubicslicernext" &&
        item.installed_version===form.engine_version &&
        item.native_expanded_materials_reviewed===true)}
      anycubicFullMaterialsQualified={engines.some(item =>
        item.key==="anycubicslicernext" &&
        item.installed_version===form.engine_version &&
        item.native_full_materials_reviewed===true)}
      anycubicNative3mfQualified={engines.some(item =>
        item.key==="anycubicslicernext" &&
        item.installed_version===form.engine_version &&
        item.native_3mf_reviewed===true)}
      processOverrides={processOverrides} onProcessOverridesChange={setProcessOverrides}
      flushSettings={flushSettings} onFlushSettingsChange={setFlushSettings}
      slotFilamentProfiles={slotFilamentProfiles} onSlotFilamentProfilesChange={setSlotFilamentProfiles}
      prusaNativeTools={prusaNativeTools} onPrusaNativeToolsChange={setPrusaNativeTools}
      onUsePrusaSingleMaterial={profileId => {
        selectNativeProfile("filament", profileId);
        setPrusaNativeTools(null);
        setPrimeTower(null);
      }}
      prusaProfileTopology={prusaProfileTopology}
      filamentProfiles={slotFilamentChoices} spools={spools}
      onRememberedProfiles={remembered => {
        setProfiles(current => {
          const byId = new Map((current||[]).map(row=>[String(row.id),row]));
          for (const row of remembered||[]) {
            if(row?.id && row.kind==="filament")byId.set(String(row.id),row);
          }
          return [...byId.values()];
        });
      }}
      onFilamentProfilesReload={async imported => {
        // The server returns the exact saved preset. Keep it visible even
        // when the general profile listing is capped or a refresh fails.
        manuallyChosenProfiles.current.add("filament");
        if (imported?.id) setProfiles(current => [
          ...(current || []).filter(row => String(row.id) !== String(imported.id)), imported,
        ]);
        try {
          const loaded = await apiFetch("/api/printing/slicer/profiles/");
          setProfiles(current => {
            // Preserve profiles explicitly imported/recovered this session
            // even when the server's general listing is capped.
            const indexed = new Map((current || []).map(row => [String(row.id), row]));
            for(const row of loaded.profiles || [])indexed.set(String(row.id),row);
            if (imported?.id) indexed.set(String(imported.id), imported);
            return [...indexed.values()];
          });
          return loaded.profiles || [];
        } catch (error) {
          if (!imported?.id) throw error;
          return [imported];
        }
      }}
      onSaveCustomProcessProfile={isPrusa3Stock(form.engine,form.engine_version) ? undefined : saveInteractiveProcessProfile}
      curaProjectPending={!curaRecipe && form.engine === "cura"}
      onResumeCuraDraft={!curaRecipe && form.engine === "cura" && openedCuraDraft.current ? resumeSignedCuraDraft : undefined}
      curaPreviewMode={curaRecipe ? {version: curaRecipe.version, printer: curaRecipe.printerLabel,
        tools: curaRecipe.bed.tools ?? 1, material: curaRecipe.material, material2: curaRecipe.material_2,
        standbyAvailable: curaRecipe.bed.tool_standby === true, standby: curaStandby[activePlateId],
        towerWidth: curaTowerWidth, towerEnabled: !!curaTower?.enabled, towerPosition: curaTower?.position,
        nozzle: curaRecipe.nozzle, nozzleBlocked, objectWallAvailable, objectInfillAvailable, objectSupportAvailable, objectOverridesBlocked, plainNozzleControls, nozzleAdhesionAvailable, nozzleSeamAuto, raftAvailable, adhesion: curaAdhesion[activePlateId] || "skirt",
        queueAvailable: curaQueuedSlice, batchAvailable: curaRecipe.bed.offline_queue_available, qualityLabel: curaRecipe.qualityLabel, materialLabel: curaRecipe.materialLabel,
        material2Label: curaRecipe.material2Label, brushModes: curaRecipe.bed.brush_modes || (curaRecipe.bed.colour_support ? ["support"] : []),
        spiralVase, spiralAvailable, spiralBlocked, automaticSupportCutter: curaAutomaticSupportCutter,
        autoSupports: !!curaAutoSupports[activePlateId], adaptiveLayers: !!curaAdaptiveLayers[activePlateId],
        adaptiveAvailable, adaptiveBlocked, treeSupportAvailable, treeSupportBlocked, supportPlacementBlocked, ironingBlocked, seamPositionBlocked, sparseInfillPatternBlocked, exteriorBlocked, processBlocked,
        exterior: curaExterior[activePlateId] || {}, processDefaults: curaRecipe.processDefaults, process: curaProcess[activePlateId] || {},
        sparseInfillPattern: curaSparseInfillPattern[activePlateId] || "", seamPosition: curaSeamPosition[activePlateId] || "", ironingType: curaIroning[activePlateId] || "no ironing", supportPlacement: curaSupportPlacement[activePlateId] || "everywhere", supportStructure: curaSupportStructure[activePlateId] || "normal", colourBrush: !!curaRecipe.bed.colour_brush,
        colourTower: !!curaRecipe.bed.colour_tower, multiModelColourLimit: curaRecipe.bed.multi_model_colour_limit || (curaRecipe.bed.colour_pair ? 2 : 0),
        multiModelColourTower: !!curaRecipe.bed.colour_pair_tower,
        mixedModelColourSupport: !!curaRecipe.bed.mixed_model_colour_support,
        colourPlainCompanions: !!curaRecipe.bed.colour_plain_companions,
        colourSupportCompanions: !!curaRecipe.bed.colour_support_companions,
        multiModelColourSupportLimit: curaRecipe.bed.multi_model_colour_support_limit || (curaRecipe.bed.colour_pair_support ? 2 : 0),
        colourSupportTower: !!curaRecipe.bed.colour_support_tower,
        colourPairSupportTower: !!curaRecipe.bed.colour_pair_support_tower,
        multiModelBrushLimit: curaRecipe.bed.multi_model_brush_limit || 0, twoModelBrush: !!curaRecipe.bed.two_model_brush} : null}
      curaSwatchAssignments={curaSwatchAssignments}
      onCuraSwatchAssignment={(model, slot, tool) => {
        const key = curaSwatchKey(model, slot);
        if (key) setCuraSwatchAssignments(current => ({...current, [key]: tool}));
      }}
      onCuraAutoSupports={enabled => setCuraAutoSupports(current => ({...current, [activePlateId]: enabled}))}
      onCuraSupportStructure={structure => setCuraSupportStructure(current => ({...current, [activePlateId]: structure}))}
      onCuraSupportPlacement={placement => setCuraSupportPlacement(current => ({...current, [activePlateId]: placement}))}
      onCuraProcess={(key, value) => setCuraProcess(current => ({...current,
        [activePlateId]: {...current[activePlateId], [key]: value}}))}
      onCuraExterior={(surface, pattern) => setCuraExterior(current => ({...current,
        [activePlateId]: {...current[activePlateId], [surface]: pattern}}))}
      onCuraSparseInfillPattern={pattern => setCuraSparseInfillPattern(current => ({...current, [activePlateId]: pattern}))}
      onCuraSeamPosition={seam => setCuraSeamPosition(current => ({...current, [activePlateId]: seam}))}
      onCuraIroning={ironing => setCuraIroning(current => ({...current, [activePlateId]: ironing}))}
      onCuraSpiralVase={enabled => setCuraSpiralVase(current => ({...current, [activePlateId]: enabled}))}
      onCuraAdaptiveLayers={enabled => setCuraAdaptiveLayers(current => ({...current, [activePlateId]: enabled}))}
      onCuraAdhesion={adhesion => setCuraAdhesion(current => ({...current, [activePlateId]: adhesion}))}
      onCuraStandbyTool={setCuraStandbyTool}
      onCuraTowerToggle={toggleCuraTower} onCuraTowerTool={setCuraTowerTool}
      curaModelTools={curaModelTools}
      onCuraModelTool={(id, tool) => setCuraModelTools(current => ({...current, [id]: tool}))}
      onExitCuraPreview={() => {setCuraRecipe(null); setError(""); setNotice("");}}
      onBackToSetup={() => {setCuraRecipe(null); setEditorOpen(false);}}
      onSaveDraft={curaRecipe ? () => slicePreparedCura({draftOnly: true}) : () => saveDraft("draft")}
      onSaveProject={()=>openProjectNameDialog("project")} onExportProject={()=>openProjectNameDialog("export-project")} onSliceAll={curaRecipe ? () => submitCuraPlates({start: true}) : () => saveDraft("all")}
      onSaveCuraPlates={() => submitCuraPlates({start: false})}
       onImportProject={importProjectFile}
      onSlice={curaRecipe ? slicePreparedCura : () => saveDraft("slice")}
    /> : <>
    <div className="slicerWorkbenchTop">
    <section className="panel printingSection" aria-labelledby="slicer-preparation-heading">
      <div className="slicerSetupHeading"><h3 id="slicer-preparation-heading">Slicer setup</h3></div>
      {error && <p className="integrationError" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {running && <div className="printingStack" role="status" aria-label="Active slicing jobs">
        {activeSliceJobs.slice(0, 3).map(job => <small key={job.id}>
          {job.input_asset?.name || "Model"}: {sliceJobProgressLabel(job)}
        </small>)}
        {activeSliceJobs.length > 3 && <small>{activeSliceJobs.length - 3} more active jobs in saved slices.</small>}
      </div>}
      <form id="slicer-configuration-form" className="formGrid" onSubmit={event => { event.preventDefault(); saveDraft("draft"); }}>
        <div className="full slicerEngineSelection">
          <strong className="slicerEngineSelectionLabel">Slicing engine</strong>
          <SlicerEngineChoices engines={engines.length ? engines :
            [{ key: "orcaslicer", label: "OrcaSlicer", available: false },
             { key: "crealityprint", label: "Creality Print", available: false }]}
            selected={form.engine} printer={selectedPrinter || (printers.length === 1 ? printers[0] : null)} disabled={!canPrepare || busy || loading}
            onSelect={key => {
              const selectedEngine = engines.find(item => item.key === key);
              const targetVersion = selectedEngine?.cura_selected_version || selectedEngine?.installed_version ||
                profiles.find(profile => profile.engine === key)?.engine_version || "";
              const issues = engineCompatibilityIssues(selectedEngine,targetVersion,projectPlates);
              if (key !== form.engine && issues.length && !window.confirm(
                "This project contains native edits with unverified or limited support in " +
                (selectedEngine?.label || key) + " " + (targetVersion || "") + ":\n\n" +
                issues.map(item => "• " + item.label + " (" + item.status.replaceAll("_"," ") + ")").join("\n") +
                "\n\nYour edits will be preserved. Switch engines anyway?"
              )) return;
              if (key !== form.engine) {
                setCuraRecipe(null);
                setCuraSecondFilament("");
              }
              manuallyChosenProfiles.current.clear();
              setFlushSettings(null);
              setSlotFilamentProfiles([]);
              setPrusaNativeTools(null);
              setForm(current => ({
                ...current, engine: key,
                plate: key !== current.engine || targetVersion !== current.engine_version ? "default" : current.plate,
                engine_version: targetVersion,
                printer_profile_id: "", filament_profile_id: "", process_profile_id: "",
              }));
             }} />
           <button type="button" className="slicerEngineManageLink"
            onClick={() => setProfileModal("engines")}>View engine installations</button>

        </div>
        <p className="full slicerEngineStatus" role="status">
          {form.engine === "cura" && curaInstalled
            ? "Cura is installed. Choose signed printer, quality and material profiles for the plate."
            : form.engine === "cura" && curaEngine?.cura_inventory_unavailable
              ? "Could not check the signed Cura installation. Reopen Engine Installations to refresh it."
            : engines.find(engine => engine.key === form.engine)?.available
            ? "Engine installed and ready. Select matching native printer, filament and process profiles."
            : !workerDeploymentEnabled
              ? "Slicing execution is disabled in this deployment. The isolated slicer-worker Compose overlay must be included and execution enabled before slicing; native profiles alone do not enable an engine."
              : !workerConfigured
                ? "Slicing execution is enabled, but no pinned worker engine passed health, image digest and binary-version checks. Inspect the slicer-worker container and configured engine hashes."
                : "The selected engine/version is not among the verified worker engines. Choose an installed matching engine or restore its verified configuration."}
        </p>
        {form.engine !== "cura" && <label>Engine version
          <select required disabled={!canPrepare || busy || !engineVersions.length}
            value={form.engine_version} onChange={e => {
              const version = e.target.value;
              const engineRecord = engines.find(item => item.key === form.engine);
              const issues = engineCompatibilityIssues(engineRecord,version,projectPlates);
              if (version !== form.engine_version && issues.length && !window.confirm(
                "This version has unverified or limited support for these saved edits: " +
                issues.map(item => item.label).join(", ") +
                ". Your edits will be preserved. Change version anyway?"
              )) return;
              setFlushSettings(null);setSlotFilamentProfiles([]);setPrusaNativeTools(null);
              update("engine_version",version);
            }}>
            <option value="">Choose a slicer version</option>
            {engineVersions.map(version => {
              const installed = engines.some(item => item.key === form.engine &&
                (item.installed_version === version || item.installed_versions?.includes(version)));
              return <option key={version} value={version}>
                {version}{installed ? " · Installed" : " · Profiles only"}
              </option>;
            })}
          </select>
        </label>}
        <label>Printer
          <select required disabled={!canPrepare || busy} value={form.printer_id}
            onChange={e => changeSessionPrinter(e.target.value)}>
            <option value="">Choose an owned printer</option>
            {printers.filter(item => item.is_active !== false).map(printer => <option key={printer.id} value={printer.id}>{printer.name}</option>)}
          </select>
        </label>
        <label>Nozzle diameter (mm)
          <input required type="number" step="0.01" min="0.1" max="2" disabled={!canPrepare || busy} value={form.nozzle_mm} onChange={e => update("nozzle_mm", e.target.value)} />
        </label>
        <div className="full slicerSpoolField">
          <span className="slicerSpoolFieldLabel">Physical filament spool (optional; does not replace the slicer's filament preset)</span>
          <SlicerSpoolPicker spools={spools} value={form.spool_id}
            onChange={chooseSpool} disabled={!canPrepare || busy} />
          {selectedSpoolHex && <span className="slicerSpoolColour">
            <span className="slicerSpoolSwatch" style={{ backgroundColor: selectedSpoolHex }} aria-hidden="true" />
            Selected spool colour: {selectedSpoolHex} · A uniform build-plate colour is written into single-material Orca G-code; multicolour painting is not yet mapped
          </span>}
        </div>
        <div className="full" style={{minWidth:0}}>
          <strong>Build plate</strong>
          <SlicerBedTypePicker value={selectedPlateType} onChange={choosePlate}
            disabled={!canPrepare||busy} options={availablePlateOptions} compact/>
          {bedTypes?.default && <small>Printer's native default: {ORCA_PLATE_TYPES.find(([key])=>key===bedTypes.default)?.[1]||bedTypes.default}.</small>}
          {bedBlockReason && <p id="slicer-setup-bed-status" className="slicerActionStatus" role="status">{bedBlockReason}</p>}
        </div>
      {["orcaslicer", "crealityprint", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"].includes(form.engine) && nativePlate?.id === form.printer_profile_id &&
        <div className="slicerNativeVolume" aria-label="Native slicer build volume">
          <strong>Build volume</strong>
          <span>{nativePlate.loading ? "Loading…" :
            ["available", "partial"].includes(nativePlate.plate?.status) && Array.isArray(nativePlate.plate?.size_mm)
              ? nativePlate.plate.size_mm.join(" × ") + " mm"
              : "Not available from this profile"}</span>
        </div>}
      </form>
    </section>
    <aside className="panel printingSection slicerProfileSidebar" aria-label="Profile management">
      <h3>Profile management</h3>
      <p>Choose engine-native profiles. Manage imported profiles through Saved profiles.</p>
      <div className="slicerProfileActions">
        <button type="button" onClick={() => openOfficialSearch()}><ProfileActionIcon name="search" />Search official profiles</button>
        {form.engine !== "cura" && !prusa3StockSelected && <button type="button" onClick={() => setProfileModal("import")}><ProfileActionIcon name="upload" />Import profile</button>}
        <button type="button" onClick={() => { setManagingSavedProfiles(false); setProfileModal("saved"); }}><ProfileActionIcon name="bookmark" />Saved profiles ({profiles.filter(item => item.engine === form.engine && !isInternalNativeProfile(item)).length})</button>
      </div>
      {materialHint && <div className="slicerMaterialMatch">
        <strong>Filament match: {materialHint}</strong>
        <p>The selected spool is {materialHint}. Matching native filament presets are preferred; other materials won't be auto-selected.</p>
        {materialProfileMatches?.results && <p>
          {materialProfileMatches.results.total_matches} official {materialHint} candidates found for {form.engine === "crealityprint" ? "Creality Print" : form.engine === "snapmakerorca" ? "Snapmaker Orca" : form.engine === "elegooslicer" ? "Elegoo Slicer" : form.engine === "anycubicslicernext" ? "Anycubic Slicer Next" : "OrcaSlicer"}.
        </p>}
        <button type="button" disabled={materialProfileMatches?.loading}
          onClick={() => openOfficialSearch("filament")}>
          {materialProfileMatches?.loading ? "Finding matching profiles…" : "Review matching filament profiles"}
        </button>
      </div>}
      <h4>Selected profiles</h4>
      <div className="slicerSelectedProfiles">
        {["printer", "filament", "process"].map(kind => <label key={kind}>
          {kind.charAt(0).toUpperCase() + kind.slice(1)} profile
          <select disabled={!canPrepare || busy} value={form[kind + "_profile_id"]}
            onChange={event => selectNativeProfile(kind, event.target.value)}>
            <option value="">Select {kind} profile</option>
            {forKind(kind).map(profile => <option key={profile.id} value={profile.id}>
              {profileChoiceLabel(profile, forKind(kind))}{profile.is_default ? " · default" : ""}
            </option>)}
          </select>
        </label>)}
      </div>
      {Object.keys(profileSuggestions).length > 0 && <p className="slicerProfileHint">
        Suggested from {Object.values(profileSuggestions).join(", ")}.
      </p>}
      {form.engine === "cura" && <button type="button" onClick={() => setProfileModal("change")}>Change profiles</button>}
      <h4>Build plate</h4>
      <label className="checkRow"><input type="checkbox" checked={customBed.enabled} onChange={e => setCustomBed(current => ({ ...current, enabled: e.target.checked }))} /><span>Custom preview bed size</span></label>
      {customBed.enabled && <div className="formGrid">
        <label>Width (mm)<input type="number" min="1" max="1000" step="1" value={customBed.x} onChange={e => setCustomBed(current => ({ ...current, x: e.target.value }))} /></label>
        <label>Depth (mm)<input type="number" min="1" max="1000" step="1" value={customBed.y} onChange={e => setCustomBed(current => ({ ...current, y: e.target.value }))} /></label>
        <p className="full">Preview-only override; does not modify or certify the engine's native printer profile.</p>
      </div>}
      <div className="slicerProfileRecommendationActions">
        <button type="button" onClick={() => {
          manuallyChosenProfiles.current.clear();
          setForm(current => ({
            ...current, printer_profile_id: "", filament_profile_id: "",
            process_profile_id: "", printer_preset: "", filament_preset: "", process_preset: "",
          }));
        }}>Restore suggested profiles</button>
      </div>
    </aside>
    </div>


    <SlicerPlateEditor key={workspaceEpoch} plateType={selectedPlateType} allowBundledArtwork={!customBed.enabled}
      printerLabel={form.printer_preset || selectedPrinter?.model || selectedPrinter?.name || ""}
      plateLabel={plateLabel} onPlateLabelChange={setPlateLabel}
      files={stlFiles}
      localAssets={plateLocalAssets} onLocalAssetsChange={setPlateLocalAssets}
      objects={plateObjects}
      onChange={setPlateObjects}
      onPlateIssuesChange={setPlateValidation}
      supportSettingState={supportSetting(processOverrides.enable_support)}
      defaultColor={selectedSpoolHex}
      onManualColorChange={instanceId => manuallyColouredModels.current.add(instanceId)}
      onPrimaryChange={id => update("input_asset_id", String(id))}
      plate={displayedPlate}
      canEdit={canPrepare}
      onFilesUploaded={onFilesUploaded}
      footer={<>
        <div className="slicerPlateActionFeedback" aria-live="polite">
          {error && <p className="integrationError" role="alert">{error}</p>}
          {notice && <p role="status">{notice}</p>}
          {!error && !notice && !plateObjects.length &&
            <p className="slicerPlateActionHint">Add an STL to the plate before saving or slicing.</p>}
        </div>
        <div className="slicerDraftActions settingsActions">
          <button type="button" onClick={() => saveDraft("draft")}
            disabled={!canPrepare || busy || loading || !plateObjects.length || !printers.length}>
            {busy ? "Saving…" : "Save draft"}
          </button>
          <button type="button" onClick={() => saveDraft("quick")}
            aria-describedby={bedBlockReason ? "slicer-setup-bed-status" : undefined}
            disabled={!canPrepare || busy || loading || !workerConfigured || !!bedBlockReason ||
              !engines.some(engine => engine.key === form.engine && engine.available) ||
              !plateObjects.length || !printers.length || unresolvedPlateIssues}>
            {busy ? "Preparing…" : "Quick slice"}
          </button>
          <button type="button" className="primary slicerHeroInteractive" onClick={() => { setError(""); setNotice(""); window.scrollTo({ top: 0, left: 0, behavior: "instant" }); setEditorOpen(true); }}
            disabled={!canPrepare || busy || loading}>
            <span aria-hidden="true">✦</span> Open Interactive Slicer
          </button>
        </div>
      </>}
    />

    </>}
    {profileModal === "edit" && editingProfile && <Modal title={"Customise " + editingProfile.kind + " profile"} subtitle={editingProfile.engine + " · " + editingProfile.engine_version} onClose={() => setProfileModal("")} wide>
      <p>The original native preset remains unchanged. This creates a self-contained custom copy with resolved inherited settings. The copy still needs testing against the engine and physical printer.</p>
      {editProfileError && <p role="alert" className="integrationError">{editProfileError}</p>}
      <form className="formGrid" onSubmit={saveCustomProfile}>
        <label className="full">Custom profile name
          <input required maxLength="200" value={editProfileName} disabled={editProfileBusy} onChange={e => setEditProfileName(e.target.value)} />
        </label>
        {Object.entries(editProfileSchema).map(([key, spec]) => <label key={key}>
          {({
  nozzle_diameter: "Nozzle diameter (mm)",
  retract_length: "Retraction length (mm)",
  retraction_distances_when_cut: "Long retraction when cutting filament (mm)",
  nozzle_temperature: "Nozzle temperature (°C)",
  hot_plate_temp: "Smooth plate temperature (°C)",
  cool_plate_temp: "Cool plate temperature (°C)",
  textured_plate_temp: "Textured plate temperature (°C)",
  filament_flow_ratio: "Filament flow ratio",
  layer_height: "Layer height (mm)",
  initial_layer_print_height: "Initial layer height (mm)",
  sparse_infill_density: "Infill (%)",
  wall_loops: "Wall loops",
  outer_wall_speed: "Outer wall speed (mm/s)",
})[key] || key.replaceAll("_", " ")}
          <input type="number" min={spec.min} max={spec.max} step="any" value={editProfileValues[key] ?? ""}
            disabled={editProfileBusy || spec.outside_editor_bounds}
            onChange={e => setEditProfileValues(current => ({ ...current, [key]: e.target.value }))} />
          {spec.outside_editor_bounds && <small className="slicerSettingHelp">
            This native preset value is outside MakerVault's basic editor bounds.
            It is shown without modification; the selected slicer engine decides
            whether it is valid. MakerVault will not automatically clamp it.
          </small>}
        </label>)}
        {editingProfile.kind === "printer" && "retraction_distances_when_cut" in editProfileSchema &&
          <p className="full slicerSettingHelp">
            <strong>Retraction when cutting filament</strong> is separate from ordinary travel retraction.
            It affects some filament-change and cutting workflows, including multi-material systems.
            Official presets are preserved. A CLI version that rejects the manufacturer's
            value requires an engine compatibility fix, not a mandatory user adjustment.
            Changing this value can affect filament cutting and material changes.
          </p>}
        <div className="full settingsActions">
          <button type="button" disabled={editProfileBusy} onClick={() => setProfileModal("saved")}>Cancel</button>
          <button type="submit" className="primary" disabled={editProfileBusy || !Object.keys(editProfileSchema).length}>
            {editProfileBusy ? "Saving…" : "Save custom profile"}
          </button>
        </div>
      </form>
    </Modal>}
    {profileModal === "change" && <Modal title="Change slicing profiles"
      subtitle={"Engine: " + form.engine + " " + form.engine_version + " · Printer: " + (selectedPrinter?.name || "Not selected")}
      onClose={() => {if (!curaProfileBusy) setProfileModal("");}} wide>
      <p>Choose from installed native printer, filament and process profiles. These changes
        apply to this slicing session and will be recorded with the next saved draft or slice.</p>
      <div className="slicerChangeProfileGrid">
        <label>Printer
          <select value={form.printer_id} disabled={!canPrepare || busy || curaProfileBusy}
            onChange={e => changeSessionPrinter(e.target.value)}>
            <option value="">Choose an owned printer</option>
            {printers.filter(item => item.is_active !== false).map(printer =>
              <option key={printer.id} value={printer.id}>{printer.name}</option>)}
          </select>
        </label>
        {form.engine !== "cura" ? <><label>Nozzle diameter (mm)
          <input type="number" step="0.01" min="0.1" max="2"
            value={form.nozzle_mm} disabled={!canPrepare || busy || curaProfileBusy}
            onChange={e => update("nozzle_mm", e.target.value)} />
        </label>
        <div className="full" style={{minWidth:0}}>
          <strong>Build plate type</strong>
          <SlicerBedTypePicker value={selectedPlateType} onChange={choosePlate}
            options={availablePlateOptions} disabled={!canPrepare||busy} compact/>
          {bedTypes?.default && <small>Native printer default: {ORCA_PLATE_TYPES.find(([key])=>key===bedTypes.default)?.[1]||bedTypes.default}</small>}
          {bedBlockReason && <p className="slicerActionStatus" role="status">{bedBlockReason}</p>}
        </div>
        <p className="full slicerChangePrinterHint">The plate type selects the matching native filament bed-temperature settings when slicing. It does not detect or change the physical build plate.</p>
        <p className="full slicerChangePrinterHint">Changing the printer resets the session's native printer, process and filament profiles to prevent incompatible selections. Select matching presets below before saving or slicing.</p>
        </> : <label>Nozzle diameter (mm)
          <select aria-describedby="cura-nozzle-status" disabled={!canPrepare || busy || curaProfileBusy || (!curaVariantOptions.length && !selectedNozzle)}
            value={selectedNozzle || ""}
            onChange={e => setCuraNozzleChoice({key: nozzleLookupKey, path:e.target.value})}>
            <option value="">Profile default</option>
            {selectedNozzle && !curaVariant && <option value={selectedNozzle} disabled>Previously selected nozzle</option>}
            {curaVariantOptions.map(row => <option value={row.variant_path} key={row.variant_path}>{curaNozzleLabel(row, [...curaVariantOptions, ...curaCatalogueVariants])}</option>)}
            {curaCatalogueVariants.map(row =>
              <option key={row.variant_path} disabled>{curaNozzleLabel(row, [...curaVariantOptions, ...curaCatalogueVariants])} (catalogue only)</option>)}
          </select>
          <small id="cura-nozzle-status" role="status">{curaNozzleStatus}</small>
        </label>}
        {["printer", "filament", "process"].map(kind => {
          const installed = forKind(kind);
          const term = changeProfileSearch[kind].trim().toLocaleLowerCase();
          const matching = term ? installed.filter(profile =>
            [profile.name, profile.provenance, profile.kind].some(value =>
              String(value || "").toLocaleLowerCase().includes(term))) : installed;
          const selected = installed.find(profile => String(profile.id) === String(form[kind + "_profile_id"]));
          return <div key={kind} className="slicerChangeProfileChoice">
            <label>{kind.charAt(0).toUpperCase() + kind.slice(1)} profile
              <input type="search" value={changeProfileSearch[kind]}
                placeholder={"Search installed " + kind + " profiles…"}
                aria-label={"Search installed " + kind + " profiles"}
                onChange={e => setChangeProfileSearch(current => ({...current, [kind]: e.target.value}))} />
              <select value={form[kind + "_profile_id"]} disabled={!canPrepare || busy || curaProfileBusy}
                onChange={e => selectNativeProfile(kind, e.target.value)}>
                <option value="">Choose {kind} profile</option>
                {selected && !matching.some(profile => profile.id === selected.id) &&
                  <option value={selected.id}>{profileChoiceLabel(selected, installed, selected.name)} (selected)</option>}
                {matching.map(profile => <option key={profile.id} value={profile.id}>{profileChoiceLabel(profile, installed, profile.name)}</option>)}
              </select>
            </label>
            <small role="status">{matching.length} of {installed.length} installed {kind} profiles</small>
            {(installed.length === 0 || matching.length === 0) && <small>
              {installed.length === 0 ? "No installed profiles for this engine and version." : "No installed profiles match your search."}
            </small>}
            <button type="button" disabled={busy || curaProfileBusy}
              onClick={() => openOfficialSearch(kind)}>Search official {kind} profiles</button>
          </div>;
        })}
        {selectedCuraPrinter?.cura_source?.native_tools === 2 && <label>Second filament profile
          <select value={curaSecondFilament} disabled={curaProfileBusy}
            onChange={e => setCuraSecondFilament(e.target.value)}>
            <option value="">Choose filament profile</option>
            {forKind("filament").map(profile => <option key={profile.id} value={profile.id}>{profile.name}</option>)}
          </select>
        </label>}
      </div>
      {form.engine === "cura" && (curaProfileError || importedCuraError) &&
        <p role="alert" className="integrationError">{curaProfileError || importedCuraError}</p>}
      <p className="projectUploadHint">Material slot assignments are separate from native filament presets.
        Changing these profiles does not modify printer hardware or loaded CFS/AMS slots.</p>
      <div className="settingsActions slicerChangeProfileActions">
        <button type="button" disabled={curaProfileBusy}
          onClick={() => {
            if (form.engine !== "cura" || (!selectedCuraPrinter && curaRecipe)) setProfileModal("");
            else if (importedCuraSelection) applyImportedCuraProfiles();
            else setCuraProfileError(importedCuraError || "Select a printer, filament and process profile first.");
          }}>Done</button>
      </div>
    </Modal>}
    {profileModal === "engines" && <Modal title="Slicer engine installations"
      subtitle="Optional self-hosted engines" onClose={() => { setProfileModal(""); refreshEngineInstallation(); }} wide>
      <SlicerEngineManager engines={engines} onChanged={refreshEngineInstallation}
        onOperationQueued={() => setEngineLifecyclePending(true)} />
      <div style={{paddingTop:"0.75rem"}}>
        <a href="https://github.com/gavrd7/MakerVault/blob/main/docs/guide/3d-printing/slicer.md"
          target="_blank" rel="noopener noreferrer">
          MakerVault Slicer guidance ↗
        </a>
      </div>
    </Modal>}
    {profileModal === "cura-preview" && curaPreview && <Modal title="Cura toolpath preview"
      subtitle="Staging only. This toolpath cannot be saved or sent to a printer."
      onClose={() => {setCuraPreview(null); setProfileModal("");}} wide>
      {Array.isArray(curaPreview.cura_tool_evidence) && <p role="status">
        Verified model-wall deposition: {curaPreview.cura_tool_evidence.map((row, index) =>
          "Model " + (index + 1) + ": T" + row.tool + " (" + row.outer_wall_moves + " moves)").join(" · ")}.
        Use the Logical filament / tool view to inspect each tool’s paths.
      </p>}
      {curaPreview.cura_brush_modes?.length > 0 && <p role="status">
        Cura {curaPreview.cura_brush_modes.map(mode => mode === "extruder" ? "colour" : mode).join(" and ")} brush preview.
      </p>}
      {typeof curaPreview.cura_infill_modifier_density === "number" && <p role="status">
        Regional sparse infill: {curaPreview.cura_infill_modifier_density}%.
      </p>}
      {curaPreview.cura_negative_cutter_count > 0 && <p role="status">
        Negative cutters applied: {curaPreview.cura_negative_cutter_count}.
      </p>}
      {Array.isArray(curaPreview.cura_prime_tower_evidence) && <p role="status">
        Prime tower verified at the requested position for both tools.
      </p>}
      {Array.isArray(curaPreview.cura_painted_model_tool_wall_moves) && <p role="status">
        Verified painted model walls: {curaPreview.cura_painted_model_tool_wall_moves.map(([t0, t1], index) =>
          "Model " + (index + 1) + " · T0 " + t0 + ", T1 " + t1).join("; ")}.
      </p>}
      {!curaPreview.cura_painted_model_tool_wall_moves && Array.isArray(curaPreview.cura_painted_tool_walls) && <p role="status">
        Verified outer-wall moves: T0 {curaPreview.cura_painted_tool_walls[0]} · T1 {curaPreview.cura_painted_tool_walls[1]}.
      </p>}
      <SlicerGcodePreview preview={curaPreview}
        initialColourMode={curaPreview.cura_painted_tool_walls ? "filament" : "feature"}
        filamentColours={Object.fromEntries(CURA_COLOUR_SWATCHES.map((swatch, tool) => [tool, swatch.color]))} />
    </Modal>}
    {profileModal === "search" && <Modal title="Search official profiles" onClose={() => setProfileModal("")} wide>
      <div className="slicerProfileNavigation">
        <button type="button" onClick={() => setProfileModal(form.engine === "cura" ? "change" : "")} disabled={officialBusy}>
          ← Back to selected profiles
        </button>
        <button type="button" onClick={() => { setManagingSavedProfiles(false); setProfileModal("saved"); }} disabled={officialBusy}>
          View saved profiles
        </button>
      </div>
      <div className="printingActionGroup" aria-labelledby="slicer-official-profiles-heading">
        <h4 id="slicer-official-profiles-heading">Search official slicer profiles</h4>
        {!officialProfileVersion && !officialError && <p role="status">Checking the active slicer version and its matching profile catalogue…</p>}
        {prusa3StockSearch ? <p>Browse the installed Prusa 3 stock profiles. Choose an exact printer profile to find compatible process and filament presets. Imported stock references are candidates until slicing is qualified.</p> : <p>Browse all profiles in the selected engine's pinned official manufacturer catalogues, or optionally filter by manufacturer, printer model and search terms. Results are not restricted to your currently selected printer. Imported profiles remain engine-native and must be reviewed for printer compatibility before slicing.</p>}
        {officialSourceInfo?.source_engine_version &&
          officialSourceInfo.source_engine_version !== form.engine_version &&
          <p role="alert">Official profile release {officialSourceInfo.source_engine_version} does not match selected engine {form.engine_version}. Matching native release is required before importing; choose the supported engine version.</p>}
        {officialSourceInfo && !officialSourceInfo.official_search_available && <p role="status">{prusa3StockSearch ? "No compatible stock presets are available from this installed beta." : "This engine does not yet have a verified upstream catalogue browser in MakerVault. You can still import native " + officialSourceInfo.native_profile_format + " profiles for this engine; the installed slicing engine must be available to run."}</p>}
        <form className="formGrid" onSubmit={searchOfficialProfiles}>
          <label className="slicerOfficialSourceField">Official source
            <select value={form.engine} disabled>
              <option value={form.engine}>{engines.find(engine => engine.key === form.engine)?.label || form.engine}</option>
            </select>
          </label>
          <label className="slicerOfficialSourceField">Matching official profile release
            <input aria-label="Official profile engine version"
              value={officialProfileVersion || ""} readOnly />
          </label>
          <label>Profile type
            <select aria-label="Profile type" value={importKind} disabled={officialBusy} onChange={e => {
                const kind=e.target.value;
                setImportKind(kind);setOfficialResults(null);setOfficialImportNotice("");setOfficialBrand("");
                setOfficialQuery("");setOfficialModel("");setOfficialManualModel(defaultOfficialModelFilter(kind, form.engine === "cura" ? null : selectedPrinter));
                if(form.engine==="orcaslicer" && kind==="filament" &&
                    officialVendors.some(v=>v.id==="OrcaFilamentLibrary"))
                  setOfficialVendor("OrcaFilamentLibrary");
                else
                  setOfficialVendor(suggestOfficialVendor(selectedPrinter,officialVendors));
              }}>
              <option value="printer">Printer / machine</option>
              <option value="filament">Filament</option>
              <option value="process">Process</option>
            </select>
          </label>
          {!prusa3StockSearch && importKind === "filament" ? (
            <label>Filament manufacturer
              <select aria-label="Filament manufacturer" value={officialBrand}
                disabled={officialBusy || !officialVendors.length}
                onChange={e=>{setOfficialBrand(e.target.value);setOfficialResults(null);}}>
                <option value="">All manufacturers</option>
                <option value="Generic">Generic</option>
                {officialBrands.filter(brand=>brand!=="Generic").map(brand=>
                  <option key={brand} value={brand}>{brand}</option>)}
              </select>
              <small>Generic searches native presets labelled Generic across all available manufacturer catalogues.</small>
            </label>
          ) : (
            <>
              <label>Manufacturer / upstream catalogue
                <select value={officialVendor} disabled={officialBusy || !officialVendors.length} onChange={e => {
                  setOfficialVendor(e.target.value);setOfficialBrand("");setOfficialResults(null);
                }}>
                  {officialVendors.filter(vendor=>vendor.id!=="OrcaFilamentLibrary").map(vendor =>
                    <option key={vendor.id} value={vendor.id}>{vendor.label}</option>)}
                  {!officialVendors.length && <option value="">No catalogue loaded</option>}
                </select>
              </label>
              <label>Printer model
                <select value={officialModel} disabled={officialModelsBusy || officialBusy || !officialVendor}
                  onChange={e => { setOfficialModel(e.target.value); setOfficialResults(null); }}>
                  <option value="">{prusa3StockSearch && stockSearchNeedsPrinter(importKind) ? "Choose a printer profile" : "All models / generic profiles"}</option>
                  {officialModels.map(model => <option key={model} value={model}>{model}</option>)}
                </select>
              </label>
            </>
          )}
          {!prusa3StockSearch && <label className="full">{importKind==="filament"
            ? "Filter filament profiles by printer/model name (optional)"
            : "Manual printer/model search (optional)"}
            <input value={officialManualModel} maxLength="80"
              onChange={e => { setOfficialManualModel(e.target.value); setOfficialResults(null); }}
              placeholder={importKind==="filament" ? "e.g. K1, MK4 or U1" : "Type a model instead of selecting it above"} />
            <small>{importKind==="filament"
              ? "Defaults to your selected printer model. Edit or clear it to browse other printers or generic presets."
              : "Typing here overrides the printer-model dropdown. Search terms match anywhere in the official profile name."}</small>
          </label>}
          <label className="full">Search official presets (optional)
            <input value={officialQuery} maxLength="80" onChange={e => setOfficialQuery(e.target.value)} placeholder="e.g. PLA or 0.20mm Standard" />
          </label>
          <div className="full settingsActions">
            <button type="submit" disabled={officialBusy || !officialVendors.length ||
                (importKind==="filament" ? !officialSourceInfo : !officialVendor) ||
                (prusa3StockSearch && stockSearchNeedsPrinter(importKind) && !officialModel)}>
              {officialBusy ? "Searching…" : "Search official profiles"}
            </button>
          </div>
        </form>
        {form.engine !== "cura" && !prusa3StockSelected && <div className="full settingsActions slicerOfficialImportAlternative"><button type="button" onClick={() => { setProfileModal("import"); setOfficialError(""); }}>Import native profile file instead</button></div>}
        {officialError && <p className="integrationError" role="alert">{officialError}</p>}
        {officialImportNotice && <p role="status" className="slicerProfileImportNotice">{officialImportNotice}</p>}
        {importKind==="filament" && !prusa3StockSearch &&
          <p className="slicerPlateHint">Native filament presets from the available manufacturer catalogues are imported
            from the selected engine's native release. Preset dependencies are checked automatically.</p>}
        {officialResults && <div className="printingStack" role="region" aria-label="Official profile search results">
          {officialResults.partial_catalogues > 0 &&
            <p role="status">Some upstream manufacturer catalogues could not be retrieved. Results may be incomplete; retry the search later.</p>}
          <p>{officialResults.total_matches} matching official presets in {officialResults.vendor} · showing {officialResults.profiles.length ? (officialResults.page - 1) * officialResults.page_size + 1 : 0}–{(officialResults.page - 1) * officialResults.page_size + officialResults.profiles.length} · original upstream release {officialResults.ref}{officialResults.printer_model_filter ? " · filtered for " + officialResults.printer_model_filter + (prusa3StockSearch ? " (native compatible presets)" : " (name-based, not verified compatibility)") : ""}</p>
          {officialResults.total_pages > 1 && <nav className="slicerProfileNavigation" aria-label="Official profile pages">
            <button type="button" onClick={() => navigateOfficialProfiles(1)}
              disabled={officialBusy || officialResults.page <= 1} aria-label="First page">« First</button>
            <button type="button" onClick={() => navigateOfficialProfiles(officialResults.page - 1)}
              disabled={officialBusy || officialResults.page <= 1} aria-label="Previous page">‹ Previous</button>
            <span aria-live="polite">Page {officialResults.page} of {officialResults.total_pages}</span>
            <button type="button" onClick={() => navigateOfficialProfiles(officialResults.page + 1)}
              disabled={officialBusy || officialResults.page >= officialResults.total_pages} aria-label="Next page">Next ›</button>
            <button type="button" onClick={() => navigateOfficialProfiles(officialResults.total_pages)}
              disabled={officialBusy || officialResults.page >= officialResults.total_pages} aria-label="Last page">Last »</button>
          </nav>}
          {officialResults.profiles.map(candidate => <div className="cameraSourceRow slicerOfficialProfileRow" key={(candidate.vendor || officialVendor) + "::" + candidate.sub_path + "::" + candidate.name}>
            <div className="cameraSourceIdentity">
              <strong>{candidate.name}</strong>
              <small>{prusa3StockSearch ? "Installed stock preset" : <>{candidate.vendor && candidate.vendor + " · "}{candidate.sub_path}</>}</small>
              {candidate.unavailable_reason && <small role="status">{candidate.unavailable_reason}</small>}
            </div>
            <div className="cameraSourceActions">
              <button type="button" onClick={() => importOfficialProfile(candidate)} disabled={!canPrepare || officialBusy || !!candidate.unavailable_reason}>
                Import profile
              </button>
              <button type="button" onClick={() => importOfficialProfile(candidate, true)} disabled={!canPrepare || officialBusy || !!candidate.unavailable_reason}>
                Import &amp; set default
              </button>
            </div>
            {officialImportTarget === candidate.sub_path + "::" + candidate.name && officialError &&
              <p className="integrationError" role="alert">{officialError}</p>}
            {officialImportTarget === candidate.sub_path + "::" + candidate.name && !officialError && officialImportNotice &&
              <p role="status" className="slicerProfileImportNotice">{officialImportNotice}</p>}
          </div>)}
          {officialResults.total_pages > 1 && <nav className="slicerProfileNavigation" aria-label="Official profile pages">
            <button type="button" onClick={() => navigateOfficialProfiles(1)}
              disabled={officialBusy || officialResults.page <= 1} aria-label="First page">« First</button>
            <button type="button" onClick={() => navigateOfficialProfiles(officialResults.page - 1)}
              disabled={officialBusy || officialResults.page <= 1} aria-label="Previous page">‹ Previous</button>
            <span aria-live="polite">Page {officialResults.page} of {officialResults.total_pages}</span>
            <button type="button" onClick={() => navigateOfficialProfiles(officialResults.page + 1)}
              disabled={officialBusy || officialResults.page >= officialResults.total_pages} aria-label="Next page">Next ›</button>
            <button type="button" onClick={() => navigateOfficialProfiles(officialResults.total_pages)}
              disabled={officialBusy || officialResults.page >= officialResults.total_pages} aria-label="Last page">Last »</button>
          </nav>}
          {!officialResults.profiles.length && <p>No matching presets. Try fewer search terms, choose All manufacturers, or select another printer catalogue.</p>}
        </div>}
      </div>

    </Modal>}
    {profileModal === "import" && <Modal title="Import native profile" onClose={() => setProfileModal("")} wide>
      <div className="slicerProfileNavigation">
        <button type="button" onClick={() => setProfileModal("search")} disabled={busy}>
          ← Back to official profiles
        </button>
        <button type="button" onClick={() => setProfileModal("")} disabled={busy}>
          Back to selected profiles
        </button>
      </div>
      <p>Import an engine-native profile. Existing originals are preserved.</p>
      <h4>Import a local native profile file</h4>
      <form className="formGrid" onSubmit={importProfile}>
        <label>Profile type
          <select value={importKind} disabled={busy || !canPrepare} onChange={e => setImportKind(e.target.value)}>
            <option value="printer">Printer / machine</option>
            <option value="filament">Filament</option>
            <option value="process">Process</option>
          </select>
        </label>
        <label>Exported preset file
          <input required type="file" accept={form.engine === "prusaslicer" ? ".ini" : ".json"} disabled={busy || !canPrepare} onChange={e => setImportFile(e.target.files?.[0] || null)} />
        </label>
        <label>Preset name
          <input required maxLength="200" value={importName} disabled={busy || !canPrepare} onChange={e => setImportName(e.target.value)} placeholder="Native preset name" />
        </label>
        <label>Source / provenance
          <input maxLength="200" value={importSource} disabled={busy || !canPrepare} onChange={e => setImportSource(e.target.value)} placeholder="Exported from engine, vendor or original author" />
        </label>
        <div className="full settingsActions">
          <button type="submit" disabled={!canPrepare || busy || !form.engine_version.trim() || !importFile}>{busy ? "Importing…" : "Import profile for review"}</button>
        </div>
      </form>

    </Modal>}
    {profileModal === "saved" && <Modal title="Saved slicer profiles" onClose={() => setProfileModal("")} wide>
      {profileRemoveError && <p className="integrationError" role="alert">{profileRemoveError}</p>}
      {profileRemoveNotice && <p role="status">{profileRemoveNotice}</p>}
      <p>Showing profiles for <strong>{engines.find(engine => engine.key === form.engine)?.label || form.engine}</strong>
        {" · "}<strong>{form.engine_version || "No engine version selected"}</strong>.
        Profiles for other engines and versions are retained but hidden automatically.
        Internal base and inherited parent presets are hidden by default but retained for native inheritance.</p>
      <div className="settingsActions slicerSavedProfileToolbar">
        <button type="button" onClick={() => setManagingSavedProfiles(current => !current)}>
          <ProfileActionIcon name="settings" /><span>{managingSavedProfiles ? "Done managing" : "Manage"}</span>
        </button>
        {managingSavedProfiles && form.engine !== "cura" && !prusa3StockSelected && <button type="button" onClick={() => setProfileModal("import")}>
          <ProfileActionIcon name="upload" /><span>Import profile</span>
        </button>}
        {managingSavedProfiles && <label className="checkRow slicerDependencyToggle">
          <input type="checkbox" checked={showProfileDependencies}
            onChange={e => setShowProfileDependencies(e.target.checked)} />
          <span>Show internal parent presets (advanced)</span>
        </label>}
      </div>
      <div className="slicerSavedProfileFilters" role="group" aria-label="Filter saved profiles">
        <label>Profile type
          <select value={savedProfileKind} onChange={e => {
            setSavedProfileKind(e.target.value);
            setSavedProfileVendor("all"); setSavedProfileModel("all"); setSavedProfileMaterial("all");
          }}>
            <option value="all">All types</option>
            <option value="printer">Printer</option>
            <option value="filament">Filament</option>
            <option value="process">Process</option>
          </select>
        </label>
        <label>Manufacturer
          <select value={savedProfileVendor} onChange={e => {
            setSavedProfileVendor(e.target.value);
            setSavedProfileModel("all"); setSavedProfileMaterial("all");
          }}>
            <option value="all">All manufacturers</option>
            {profileFilterValues(kindSavedProfiles, "vendor").map(value =>
              <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <label>Printer model
          <select value={savedProfileModel} onChange={e => {
            setSavedProfileModel(e.target.value); setSavedProfileMaterial("all");
          }}>
            <option value="all">All models</option>
            {profileFilterValues(vendorSavedProfiles, "model").map(value =>
              <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <label>Material
          <select value={savedProfileMaterial} onChange={e => setSavedProfileMaterial(e.target.value)}>
            <option value="all">All materials</option>
            {profileFilterValues(modelSavedProfiles, "material").map(value =>
              <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <label className="slicerSavedProfileSearch">Search profiles
          <input type="search" value={savedProfileSearch} placeholder="Search name, model, source…"
            onChange={e => setSavedProfileSearch(e.target.value)} />
        </label>
      </div>
      <p className="slicerSavedProfileCount" role="status">
        Showing {filteredSavedProfiles.length} of {visibleSavedProfiles.length} saved profiles
        {savedProfileKind !== "all" ? " · " + savedProfileKind : ""}.
      </p>
      <div className="printingStack">
        {filteredSavedProfiles.map(profile =>
          <div className="cameraSourceRow" key={profile.id}>
            <div className="cameraSourceIdentity">
              <strong title={profile.name}>{readableNativeProfile(profile).name} · {profile.kind}{profile.is_default ? " · Default" : ""}</strong>
              <small>{readableNativeProfile(profile).type} · {profile.engine} {profile.engine_version}</small>
              {profile.engine === "crealityprint" &&
                profile.engine_version === "7.3.1" &&
                profile.source_scope?.startsWith("CrealityOfficial/CrealityPrint@v7.3.0/") &&
                <small role="alert">Legacy v7.3.0 manufacturer preset under a 7.3.1 engine label. The K2 purge macro differs; import and select the matching v7.3.1 official profile instead. This saved preset has not been changed.</small>}
              {managingSavedProfiles && <small title={profile.provenance || ""}>Native name: {profile.name} · {profile.provenance || "No source supplied"}</small>}
              {isInternalNativeProfile(profile) && <small role="note">Internal native parent — retained for inheritance, not selectable for slicing</small>}
              {profileLineages[profile.id] && <small role="status">
                {profileLineages[profile.id].checking ? "Checking native parent presets…" :
                  profileLineages[profile.id].status === "complete" ? "Parent presets available" :
                  profileLineages[profile.id].status === "missing" ? "Missing native parent: " + profileLineages[profile.id].missing :
                  profileLineages[profile.id].status === "cycle" ? "Circular native parent reference detected" :
                  profileLineages[profile.id].status === "too_deep" ? "Parent chain exceeds allowed depth" :
                  profileLineages[profile.id].error || "Native preset dependency inspection failed"}
              </small>}
              {profileLineages[profile.id]?.chain?.length > 1 && <small>
                Parent chain: {profileLineages[profile.id].chain.map(entry => entry.name).join(" → ")}
              </small>}
            </div>
            {managingSavedProfiles && <div className="cameraSourceActions">
              {["orcaslicer", "anycubicslicernext"].includes(profile.engine) && <button type="button" disabled={profileLineages[profile.id]?.checking} onClick={() => inspectProfile(profile)}>Check parent presets</button>}
              {!isInternalNativeProfile(profile) && ["orcaslicer", "crealityprint", "bambustudio"].includes(profile.engine) && <button type="button" disabled={busy} onClick={() => openProfileEditor(profile)}>Edit as custom</button>}
              {!isInternalNativeProfile(profile) && <button type="button" disabled={busy} onClick={() => toggleProfileDefault(profile)}>
                {profile.is_default ? "Clear default" : "Set as default"}
              </button>}
              {!isInternalNativeProfile(profile) && <button type="button" disabled={busy} onClick={() => removeProfile(profile)}>Remove profile</button>}
            </div>}
          </div>
        )}
        {filteredSavedProfiles.length === 0 && <p className="slicerSavedProfileEmpty">
          {visibleSavedProfiles.length === 0
            ? "No saved profiles for " + form.engine + " " + (form.engine_version || "(version not selected)") +
              ". Import the matching native printer, filament and process presets to use this engine version."
            : "No profiles match these filters. Try another type, manufacturer or search term."}
        </p>}
      </div>

    </Modal>}
    {showDrafts && <Modal className={previewJob ? "slicerPreviewModal" : ""} title={previewJob ? "Sliced G-code preview" : "Saved slicing drafts"}
      onClose={() => { setShowDrafts(false); setPreviewJobId(null); }} wide>
      {previewJob ? <>
        <div className="slicerMobileJobActions">
          <button type="button" className="slicerMobileActionsToggle" aria-expanded={mobileActionsOpen}
            onClick={() => setMobileActionsOpen(value => !value)}>
              {isSlicerSubmissionBlocked(previewJob) ? "File actions" : <>File &amp; printer actions</>}
            </button>
        <div className={"formActions slicerMobileActionContents" + (mobileActionsOpen ? " mobileOpen" : "")}
          style={{ justifyContent: "flex-start" }}>
          <button type="button" onClick={() => setPreviewJobId(null)}>← Back to slicing jobs</button>
          <a className="buttonLink slicerGcodeDownloadAction" href={`/api/files/${encodeURIComponent(previewJob.output_asset.id)}/gcode/source/?download=1`}>Download G-code</a>
          {previewJob.settings?.workflow !== "quick" && !previewJob.gcode_in_library && <button type="button" disabled={busy}
            onClick={() => saveOutputToLibrary(previewJob)}>Add G-code to library</button>}
          {previewJob.settings?.workflow !== "quick" && previewJob.gcode_in_library && <button type="button" onClick={onOpenGcode}>Open G-code library</button>}
          {canPrint && !isSlicerSubmissionBlocked(previewJob) && previewJob.settings?.workflow !== "quick" && <>
            <button type="button"
              onClick={() => requestPrint(previewJob, "upload")}>Upload to printer</button>
            <button type="button" className="primary"
              onClick={() => requestPrint(previewJob, "print")}>Upload and start print</button>
          </>}
        </div>
        </div>
        {error && <p className="integrationError" role="alert">{error}</p>}
        {notice && <p role="status">{notice}</p>}
        <GcodeViewerModal key={previewJob.output_asset.id} embedded
          file={previewJob.output_asset} canEdit={canPrepare} onSaved={refresh}
          objectSettings={previewJob.settings?.plate_objects}
          globalProcessOverrides={previewJob.settings?.process_overrides}
          bedSize={(() => {
            const printer = printers.find(item => String(item.id) === String(previewJob.printer?.id));
            const x = Number(printer?.build_volume?.x);
            const y = Number(printer?.build_volume?.y);
            return x >= 50 && x <= 1000 && y >= 50 && y <= 1000 ? [x, y] : null;
          })()}
          onClose={() => setPreviewJobId(null)} />
      </> : <>
      {error && <p className="integrationError" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <div className="settingsActions slicerSavedJobToolbar">
        <button type="button" disabled={loading || busy} onClick={refresh}>Refresh entries</button>

        {mayDeleteDraft && <>
          <button type="button" disabled={busy} onClick={() => {
            setSelectSavedJobs(value => !value); setSelectedSavedJobIds([]);
          }}>{selectSavedJobs ? "Cancel selection" : "Select entries"}</button>
          <button type="button" disabled={busy} onClick={() => bulkRemoveSavedJobs("drafts")}>Remove drafts</button>
          <button type="button" disabled={busy} onClick={() => bulkRemoveSavedJobs("slices")}>Remove completed slices</button>
          <button type="button" disabled={busy} onClick={() => bulkRemoveSavedJobs("failed")}>Remove failed slices</button>
          <button type="button" disabled={busy} onClick={removeAllUnsavedGcode}>Remove unsaved G-code</button>
          <button type="button" disabled={busy} onClick={() => bulkRemoveSavedJobs("removed_gcode_history")}>Clear removed G-code history</button>
        </>}
      </div>
      {selectSavedJobs && mayDeleteDraft && <div className="slicerSavedJobSelectionBar" role="group" aria-label="Select saved slicing entries">
        <button type="button" disabled={busy || !filteredSelectableJobs.length}
          onClick={() => setSelectedSavedJobIds(current => [...new Set([
            ...current, ...filteredSelectableJobs.map(job => job.id),
          ])])}>Select all filtered</button>
        <button type="button" disabled={busy || !selectedSavedJobIds.length}
          onClick={() => setSelectedSavedJobIds([])}>Clear selection</button>
        <button type="button" disabled={busy || !selectedSavedJobCount}
          onClick={() => bulkRemoveSavedJobs("selected")}>Delete selected ({selectedSavedJobCount})</button>
        <small className="slicerSavedJobSelectionHelp">Only inactive jobs can be selected. Selection covers the loaded list. Bulk cleanup includes older entries.</small>
      </div>}
      <h3>Saved slicing drafts and slices</h3>
      <div className="slicerSavedJobFilterRow">
        <p role="status">Showing {filteredSavedJobs.length} of {jobs.length} loaded entries.</p>
        <label>Show
          <select aria-label="Filter saved drafts and slices" value={savedJobFilter}
            onChange={e => { setSavedJobFilter(e.target.value); setVisibleDraftCount(15); setSelectedSavedJobIds([]); }}>
            <option value="all">All entries</option>
            <option value="drafts">Drafts (not sliced)</option>
            <option value="slices">Completed slices</option>
            <option value="failed">Failed slices</option>
            <option value="removed_gcode_history">Removed G-code history</option>
            <option value="other">Failed / inactive / active</option>
          </select>
        </label>
      </div>
      {filteredSavedJobs.length ? <div className="printingStack">{filteredSavedJobs.slice(0, visibleDraftCount).map(job =>
        <div key={job.id} className="cameraSourceRow slicerSavedJobRow">
          {selectSavedJobs && mayDeleteDraft && <label className="slicerSavedJobCheckbox" aria-label={"Select slicing entry " + (job.input_asset?.name || job.id)}>
            <input type="checkbox" checked={selectedSavedJobIds.includes(job.id)}
              disabled={busy || !deletableJobStatuses.includes(job.status)}
              onChange={e => setSelectedSavedJobIds(current => e.target.checked
                ? [...new Set([...current, job.id])]
                : current.filter(id => id !== job.id))}/>
          </label>}
          <SlicerJobThumbnail key={job.id + ":" + (job.output_asset_id || "none")} job={job}/>
          <div className="cameraSourceIdentity">
            <strong>{job.input_asset?.name || "Model"} · {job.printer?.name || "Printer"}</strong>
            <small>{job.engine} {job.engine_version} · {job.status} · {job.process_preset}</small>
            {job.settings?.plate_objects?.length > 0 && <small>
              {job.settings.plate_label || "Plate 1"}: {job.settings.plate_objects.length} model instance{job.settings.plate_objects.length === 1 ? "" : "s"} · preparation-only
            </small>}
            <small>{job.spool?.name ? "Spool " + job.spool.name + " · " : ""}
              {job.status === "completed" ? (isExpandedCrealityOffline(job)
                ? "G-code saved privately for offline preview; this output is not eligible for printer submission."
                : expandedCrealityDispatchEligible(job) ? "G-code ready for CFS print review."
                : isCuraSubmissionBlocked(job) ? "G-code saved privately. Printer submission requires a matching single-tool profile."
                : "G-code saved privately; inspect before printing") :
                job.status === "draft" ? "Configuration saved; not sliced" :
                (sliceJobProgressLabel(job) || job.message || "Waiting for job update")}</small>
            {job.status === "failed" && <details className="slicerSlicingHelp">
              <summary>Understand this slicing failure and how to fix it</summary>
              {job.engine === "crealityprint" && (/\[creality-cli-validation-error\]|CLI_VALIDATE_ERROR\s*\(-51\)|exit code 205|exit 205/i.test(job.message || "")) ? <>
                <p><strong>Confirmed:</strong> Creality Print returned native CLI_VALIDATE_ERROR (-51, Linux exit 205) while validating MakerVault's generated 3MF.</p>
                <p><strong>Next step:</strong> Investigate the embedded project settings and Creality's validation output. This code does not identify which parameter failed. Your model positions and CFS assignments are saved; do not reimport the official presets or reposition the models to troubleshoot this adapter failure.</p>
              </> : job.engine === "crealityprint" && (job.message || "").includes("[creality-project-version-unsupported]") ? <>
                <p><strong>Confirmed:</strong> Creality Print rejected the native project's generator/file version (-24, Linux exit 232).</p>
                <p><strong>Next step:</strong> The MakerVault 3MF adapter must emit a generator version accepted by the installed engine. Reimporting filament profiles will not correct it.</p>
              </> : job.engine === "crealityprint" && (job.message || "").includes("[creality-native-project-invalid]") ? <>
                <p><strong>Confirmed:</strong> Creality Print rejected the generated 3MF project's embedded native settings.</p>
                <p><strong>Next step:</strong> Correct the self-contained project configuration in MakerVault's Creality adapter; the prepared model layout should remain untouched.</p>
              </> : job.engine === "crealityprint" && (job.message || "").includes("[creality-cli-parameters-invalid]") ? <>
                <p><strong>Confirmed:</strong> Creality Print 7.3.1 returned its invalid CLI parameters code (-2, displayed as 254 on Linux).</p>
                <p><strong>Next step:</strong> Review the adapter's CLI flags and argument values. Changing the saved K2 profiles is not justified by this error alone.</p>
              </> : job.engine === "crealityprint" && (job.message || "").includes("[creality-cli-exited]") ? <>
                <p><strong>Confirmed:</strong> Creality Print started but exited before finishing the slice. The worker has not identified which CLI option, runtime dependency or native preset caused the exit.</p>
                <p><strong>Next step:</strong> Check the slicer-worker log for the Creality Print exit status and any classified runtime or preset error. This is an engine integration failure, not proof that your imported profiles are wrong. No printer job was started.</p>
              </> : job.engine === "crealityprint" && (job.message || "").includes("[creality-cli-option-invalid]") ? <>
                <p><strong>Confirmed:</strong> Creality Print rejected a CLI option passed by MakerVault.</p>
                <p><strong>Next step:</strong> The Creality Print adapter needs correcting; changing printer or filament profiles will not fix an unsupported CLI flag.</p>
              </> : job.engine === "crealityprint" && ["creality-qt-platform-failed", "creality-runtime-library-missing", "creality-launch-failed"].some(reason => (job.message || "").includes("[" + reason + "]")) ? <>
                <p><strong>Confirmed:</strong> Creality Print could not initialise the required runtime inside the worker.</p>
                <p><strong>Next step:</strong> Check the worker image and headless runtime dependencies. Re-importing native profiles is unlikely to help.</p>
              </> : job.engine === "crealityprint" && ["creality-native-preset-invalid", "creality-profile-parent-unresolved", "creality-profile-json-invalid"].some(reason => (job.message || "").includes("[" + reason + "]")) ? <>
                <p><strong>Confirmed:</strong> The worker or CLI could not load a required native preset.</p>
                <p><strong>Next step:</strong> Review the corresponding printer, filament and process profiles and import their parent dependencies if necessary.</p>
              </> : job.engine === "crealityprint" && ["creality-no-output-directory", "creality-missing-gcode", "creality-unexpected-output-layout"].some(reason => (job.message || "").includes("[" + reason + "]")) ? <>
                <p><strong>Confirmed:</strong> The CLI did not produce G-code in the format or location expected by MakerVault.</p>
                <p><strong>Next step:</strong> Check the Creality Print CLI output contract in the worker adapter. Do not assume the STL or profiles are invalid.</p>
              </> : /238|native-project-settings-invalid|out.of.range/i.test(job.message || "") ? <>
                <p>OrcaSlicer rejected a native setting. Even official presets can contain values that the installed command-line engine does not accept.</p>
                {/Rejected native setting\(s\):/i.test(job.message || "") ? (
                  <p><strong>Identified settings:</strong> The names of the rejected settings are shown in the failure message above. MakerVault preserves your official profiles. The engine must validate any replacement before slicing.</p>
                ) : (
                  <p><strong>Why no setting is shown:</strong> This saved failure contains only the error category, not OrcaSlicer's rejected setting names. Updating MakerVault cannot recover details that were never saved with the job. Open this configuration and start a new slice using the updated worker to capture any setting names OrcaSlicer reports. Do not change retraction values by guesswork.</p>
                )}
              </> : job.engine === "anycubicslicernext" && /has not passed native qualification/.test(job.message || "") ? <>
                <p><strong>Confirmed:</strong> MakerVault stopped this job before running Anycubic. The active executable or a requested project feature does not have matching native 3MF test evidence.</p>
                <p><strong>Next step:</strong> Check the active installation and its native 3MF qualification in Engine Manager. Re-importing the Kobra X presets won’t fix a missing engine qualification.</p>
              </> : /239|compatib|native machine identity/i.test(job.message || "") ? <>
                <p>The native printer and process identities may not match. The exit code alone cannot establish the exact cause.</p>
                <p><strong>Next steps:</strong> Select the matching official printer and process profiles, or a compatible self-contained custom printer profile with unchanged machine geometry and nozzle.</p>
              </> : /parent|missing native/i.test(job.message || "") ? <>
                <p>A native parent profile may be missing or unavailable. Official profile downloads include their parent chain automatically; download the selected official profile again to restore its dependencies. You do not need to identify individual parent presets.</p>
              </> : <>
                <p>Check matching printer, filament and process engine versions. An unchanged STL can help separate a profile problem from project geometry. Review the isolated worker logs if this still fails.</p>
              </>}
              <button type="button" disabled={busy} onClick={() => loadSavedDraft(job)}>
                Open setup to repair and retry
              </button>
            </details>}
            {(job.status === "queued" || job.status === "running") && <progress value={sliceJobNativePercent(job)} max="100" aria-label={sliceJobProgressLabel(job)} />}
          </div>
          <div className="cameraSourceActions">
            {["draft", "failed", "cancelled", "stale"].includes(job.status) &&
              <button type="button" disabled={busy} onClick={() => loadSavedDraft(job)}>
                {job.status === "draft" ? "Edit draft" : "Repair / retry setup"}
              </button>}
            {mayDeleteDraft && ["draft", "failed", "cancelled", "stale", "completed"].includes(job.status) &&
              <button type="button" disabled={busy} onClick={() => deleteSavedDraft(job)}>
                {job.status === "draft" ? "Delete draft" : "Delete"}
              </button>}
            {job.can_slice && canPrepare && <button type="button" disabled={busy} onClick={() => startSlice(job)}>Slice now</button>}
            {mayCancel && (job.status === "draft" || job.status === "queued") && <button type="button" disabled={busy} onClick={() => cancelPending(job)}>Cancel {job.status === "queued" ? "queued slice" : "draft"}</button>}
            {job.status==="completed"&&job.output_asset?.printability?.status==="warning"&&
              <p role="status" className="slicerPlateHint"><strong>Printability advisory:</strong> possible disconnected extrusion at Z {job.output_asset.printability.layers_mm.join(", ")} mm. Inspect these layers before printing.</p>}
            {job.status==="completed"&&job.output_asset?.printability?.status==="not_checked"&&
              <small>Floating-region analysis unavailable for this output. Inspect the sliced layers.</small>}
            {job.status === "completed" && job.output_asset?.id &&
              <button type="button" onClick={() => setPreviewJobId(job.id)}>Preview G-code</button>}
            {job.settings?.workflow !== "quick" && job.status === "completed" && job.output_asset?.id && canPrint && !isSlicerSubmissionBlocked(job) && <button type="button" className="primary" disabled={busy} onClick={() => requestPrint(job)}>Print from slicer</button>}
            {job.settings?.workflow !== "quick" && job.status === "completed" && job.output_asset_id && !job.gcode_in_library &&
              <button type="button" disabled={busy} onClick={() => saveOutputToLibrary(job)}>Add G-code to library</button>}
            {job.settings?.workflow !== "quick" && job.status === "completed" && job.output_asset_id && job.gcode_in_library &&
              <button type="button" onClick={onOpenGcode}>Open G-code library</button>}
          </div>
        </div>
      )}
      {filteredSavedJobs.length > visibleDraftCount && <button type="button"
        onClick={() => setVisibleDraftCount(count => count + 15)}>
        Show older entries ({filteredSavedJobs.length - visibleDraftCount} remaining)
      </button>}
      </div> : <p>No {savedJobFilter === "all" ? "slicing entries" : savedJobFilter === "removed_gcode_history" ? "removed G-code history entries" : savedJobFilter} found.</p>}
      </>}
    </Modal>}
    {(externalPreview || (externalReport && externalReviewOpen)) && <SlicerExternalProjectReview
      report={externalPreview?.report || externalReport} preview={!!externalPreview} busy={busy} error={externalError}
      replace={projectPlates.some(plate => plate.objects.length || plate.volumes?.length)}
      onClose={() => {setExternalPreview(null); setExternalReviewOpen(false); setExternalError("");}}
      onImport={commitExternalProject}
      onSearch={(kind, name) => {setExternalReviewOpen(false); void openOfficialSearch(kind, name);}}
      onApply={Object.keys(externalReport?.controls || {}).length ? applyExternalProcessSettings : null}
      materialSlots={(selectedPrinter?.slots || []).filter(slot => slot.is_loaded && slot.slot_index != null &&
        Number.isInteger(Number(slot.slot_index)) && Number(slot.slot_index) >= 0 && Number(slot.slot_index) <= 63)
        .map(slot => ({id: String(slot.id), label: "Slot " + (Number(slot.slot_index) + 1) + " · " +
          (slot.product_name || slot.material || "Loaded filament")}))}
      onAssign={assignExternalMaterialSlots}
      profileCopy={["crealityprint", "bambustudio"].includes(form.engine)}/>}
    {projectNameAction && <Modal title={projectNameAction==="project"?"Save project (.3mf)":"Export Project (.3mf)"}
      subtitle="Name your complete MakerVault project. All build plates and saved model settings will be included."
      onClose={()=>setProjectNameAction(null)}>
      <form className="formGrid" onSubmit={event=>{
        event.preventDefault();
        const name=projectNameInput.trim();
        if(!name||name.length>80||Array.from(name).some(char=>char.charCodeAt(0)<32||char.charCodeAt(0)===127))return;
        const mode=projectNameAction;
        setProjectNameAction(null);
        saveDraft(mode,name);
      }}>
        <label className="full">Project name
          <input type="text" required autoFocus maxLength={80} value={projectNameInput}
            onChange={event=>setProjectNameInput(event.target.value)}
            placeholder="e.g. Two-colour Benchy"/>
        </label>
        <small className="full">Downloads as {projectFilename(projectNameInput)}. The name is also saved inside the project archive.</small>
        <div className="full settingsActions">
          <button type="button" onClick={()=>setProjectNameAction(null)}>Cancel</button>
          <button type="submit" className="primary" disabled={!projectNameInput.trim()||busy}>
            {projectNameAction==="project"?"Save project":"Export project"}
          </button>
        </div>
      </form>
    </Modal>}
    {previewFile && <FileModelViewerModal file={previewFile} onClose={() => setPreviewFile(null)} />}
    {printSelection?.choosing && <Modal title="Choose printer connection" subtitle={(printSelection.action === "upload" ? "Send " : "Print ") + (printSelection.job.output_asset?.filename || "sliced G-code") + " on " + printSelection.printer.name} onClose={() => setPrintSelection(null)}>
      <p>This uses MakerVault's existing printer-submission checks and requires a separate confirmation before printing.</p>
      <div className="formGrid">
        <label className="full">Printer connection
          <select value={printSelection.connectionId} onChange={event => setPrintSelection(current => current ? { ...current, connectionId: event.target.value } : null)}>
            {availableSlicerPrintConnections(printSelection.printer).map(connection => <option key={connection.id} value={String(connection.id)}>{connection.adapter_label || connection.adapter || "Printer connection"}{connection.status ? " · " + connection.status : ""}</option>)}
          </select>
        </label>
        <div className="full settingsActions">
          <button type="button" onClick={() => setPrintSelection(null)}>Cancel</button>
          <button type="button" className="primary" onClick={openPrinterReview}>{printSelection.action === "upload" ? "Review upload" : "Review print"}</button>
        </div>
      </div>
    </Modal>}
    {printSelection && !printSelection.choosing && (() => {
      const connection = availableSlicerPrintConnections(printSelection.printer)
        .find(item => String(item.id) === printSelection.connectionId);
      return connection ? <PrinterStartGcodeModal
        key={printSelection.job.id + ":" + connection.id}
        printer={printSelection.printer}
        connection={connection}
        canEdit={canPrint}
        initialAsset={printSelection.job.output_asset}
        initialAction={printSelection.action === "upload" ? "upload" : "print"}
        onChanged={refresh}
        onSubmissionConfirmed={receipt => {
          // Close only the printer action dialog. Keep the completed slice
          // and its G-code preview available, regardless of slicer engine.
          setPrintSelection(null);
          setNotice(receipt.status === "uploaded"
            ? "Sliced G-code uploaded and confirmed on the printer."
            : "Print start confirmed by the printer.");
        }}
        onSubmissionDispatched={receipt => {
          // Creality's unacknowledged native start is a recorded dispatch,
          // NOT a verified print. Keep its status and request ID visible in
          // the preview; never retry a print-start automatically.
          setPrintSelection(null);
          setPendingPrintStart({
            requestId: receipt.request_id,
            printerId: printSelection.printer.id,
            connectionId: printSelection.connectionId,
          });
          setNotice("Print command sent; live start is not yet verified. " +
            "Check the printer display. Request ID: " + receipt.request_id +
            ". Do not resend unless its status is independently resolved.");
        }}
        onClose={() => setPrintSelection(null)}
      /> : null;
    })()}
  </div>;
}
