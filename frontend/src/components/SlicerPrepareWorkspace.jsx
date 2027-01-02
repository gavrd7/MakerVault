import { supportSetting } from "./slicerPrintability.js";
import { isPrusa3Stock, stockSliceBlock } from "./slicerPrusa3StockSearch.js";
import {curaPlateProcess, CURA_PLATE_PROCESS, CURA_EXTERIOR_SURFACES, CURA_SPARSE_INFILL_PATTERNS} from "./slicerCuraNozzle.js";
import {CURA_COLOUR_SWATCHES, curaPaintedSwatches} from "./slicerCuraColour.js";
import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import SlicerPlateEditor from "./SlicerPlateEditor";
import {crealityExpandedPlainPlate} from "./slicerCrealityPlate.js";
import {addVariableLayerBand} from "./slicerVariableLayers.js";
import {anycubicIndependentLayerSchedules} from "./slicerAnycubicLayers.js";
import SlicerUiIcon from "./SlicerUiIcon";
import SlicerPatternChoice, {isSlicerPatternField} from "./SlicerPatternChoice";
import {BedIllustration} from "./SlicerBedTypePicker";
import {NATIVE_TOOL_FEATURES, FEATURE_NAMES, usedNativeFeatures} from "./slicerEngineCompatibility";
import SlicerFlushVolumes from "./SlicerFlushVolumes";
import PrusaNativeToolEditor from "./PrusaNativeToolEditor";
import { apiFetch } from "../api";
import { matchLoadedSlotProfiles, slotProfileSearchTerm, resolveSlotLibrarySpool } from "./slicerSlotProfileMatching.js";

/**
 * Interactive Prepare shell. All slicing still goes through the existing
 * engine-specific, isolated queue. Disabled tools are intentionally visible:
 * none are represented as supported until their model transformation and
 * native format round-trip have been implemented and tested.
 */
const curaPatternOptions = (options, available) => [
  {value:"", label:"Profile default"},
  ...Object.entries(options).map(([value, label]) => ({value, label, disabled:!available})),
];

const TOOLS = [
  { name: "Add model", target: "import", icon: "add", group: "create" },
  { name: "Add plate", target: "add_plate", icon: "add-plate", group: "create" },
  { name: "Duplicate", target: "duplicate", icon: "duplicate", group: "create" },
  { name: "Remove", target: "remove", icon: "remove", group: "create" },
  { name: "Move", target: "x_mm", icon: "move", group: "transform" },
  { name: "Rotate", target: "rotation_deg", icon: "rotate", group: "transform" },
  { name: "Scale", target: "scale_percent", icon: "scale", group: "transform" },
  { name: "Centre selected", target: "center", icon: "center", group: "arrange" },
  { name: "Auto-arrange", target: "arrange", icon: "arrange", group: "arrange" },
  { name: "Auto-orient", target: "auto_orient", icon: "orient", group: "arrange" },
  { name: "Lay on face", target: "lay_face", icon: "face", group: "arrange" },
  { name: "Fit selected", target: "focus", icon: "focus", group: "arrange" },
  { name: "Split", target: "split", icon: "split", group: "geometry" },
  { name: "Cut", target: "cut", icon: "cut", group: "geometry" },
  { name: "Drill", target: "drill", icon: "drill", group: "geometry" },
  { name: "Hollow", target: "hollow", icon: "hollow", group: "geometry" },
  { name: "Mesh boolean", target: "boolean", icon: "boolean", group: "geometry" },
  { name: "Measure", target: "measure", icon: "measure", expandable: true, group: "inspect" },
  { name: "Support painting", target: "paint_support", icon: "paint-support", group: "paint" },
  { name: "Seam painting", target: "paint_seam", icon: "paint-seam", group: "paint" },
  { name: "Variable layer height", target: "variable_layers", icon: "layers", group: "paint" },
  { name: "Colour painting", target: "paint_colour", icon: "paint-colour", group: "paint" },
  { name: "Fuzzy skin painting", target: "paint_fuzzy", icon: "paint-fuzzy", group: "paint" },
];
const TOOL_SHORT_LABELS = {
  "Add model":"Add model","Add plate":"Add plate","Duplicate":"Duplicate",
  "Remove":"Delete","Centre selected":"Centre","Auto-arrange":"Arrange",
  "Auto-orient":"Auto-orient","Lay on face":"Lay on face","Fit selected":"Fit model",
  "Mesh boolean":"Boolean","Support painting":"Support painting","Seam painting":"Seam painting",
  "Variable layer height":"Variable layer", "Fuzzy skin painting":"Fuzzy skin",
  "Colour painting":"Colour paint",
};
const SECTION_ORDER = {
  Quality: ["Layer height", "Line width", "Seam", "Precision", "Ironing", "Z contouring", "Walls and surfaces", "Overhangs", "Bridging"],
  Strength: ["Walls", "Top/bottom shells", "Infill"],
  Speed: ["First layer speed", "Other layers speed", "Travel speed", "Acceleration"],
  Supports: ["Support", "Raft", "Support ironing", "Tree support", "Advanced"],
  Multifilament: ["Prime tower", "Flush options", "Ooze prevention"],
  Others: ["Skirt", "Brim", "Special mode", "Fuzzy skin", "G-code output"],
};
const GROUPS = [["Quality", "quality"], ["Strength", "strength"], ["Speed", "speed"],
  ["Supports", "supports"], ["Multifilament", "multifilament"], ["Others", "others"]];

// Group signed native controls under the same Workbench categories as other engines.
function curaPlateSettingGroup(key) {
  if (key.startsWith("support_")) return "Supports";
  if (key.startsWith("skirt_") || key.startsWith("brim_")) return "Others";
  if (key.endsWith("_speed")) return "Speed";
  if (key === "wall_loops" || key === "sparse_infill_density" || key.endsWith("_shell_layers")) return "Strength";
  return "Quality";
}

export default function SlicerPrepareWorkspace({
  objects, onChange, plateVolumes = [], onRemovePlateVolumes, files, plate, plateType = "default", plateLabel = "Plate 1",
  plates = [], activePlateId = "plate-1", onChoosePlate, onAddPlate, onRemovePlate, onMoveModelsToPlate,
  primeTower = null, onPrimeTowerChange,
  onPlateLabelChange, onPrimaryChange, onFilesUploaded,
  defaultColor, onManualColorChange, canEdit, busy, error, notice,
  onChangeProfiles, onOpenDevice, onSaveDraft, onSaveProject, onExportProject, onImportProject, onSlice, onSliceAll, onSaveCuraPlates, engine, printer,
  printerCatalogueImage,
  selectedProfiles, workerConfigured, engineCapabilities = {}, printerId, nativeToolTopology = null,
  anycubicTowerFlushQualified = false, anycubicNativeTowerQualified = false, anycubicNative3mfQualified = false, anycubicExpandedMaterialsQualified = false, anycubicFullMaterialsQualified = false, anycubicIndependentSupportQualified = false,
  processOverrides = {}, onProcessOverridesChange, onSaveCustomProcessProfile,
  flushSettings = null, onFlushSettingsChange,
  prusaNativeTools = null, onPrusaNativeToolsChange, onUsePrusaSingleMaterial, prusaProfileTopology = null,
  slotFilamentProfiles = [], onSlotFilamentProfilesChange, filamentProfiles = [], onFilamentProfilesReload, onRememberedProfiles, spools = [],
  processProfiles = [], onSelectProcessProfile, onResetProcessSettings,
  printerDetails, nozzleMm, selectedPlateType = "Native / profile default", bedBlockReason = "",
  localAssets = [], onLocalAssetsChange, onPlateIssuesChange, plateIssues = null,
  validationRefreshKey = 0, allowBundledArtwork = true, curaPreviewMode = null, curaProjectPending = false, onResumeCuraDraft, onExitCuraPreview, curaModelTools = {}, onCuraModelTool, onCuraTowerToggle, onCuraTowerTool, onCuraStandbyTool, onCuraAutoSupports, onCuraSupportStructure, onCuraSupportPlacement, onCuraSparseInfillPattern, onCuraProcess, onCuraExterior, onCuraSeamPosition, onCuraIroning, onCuraAdaptiveLayers, onCuraSpiralVase, onCuraAdhesion, curaSwatchAssignments = {}, onCuraSwatchAssignment,
}) {
  const editorRef = useRef(null);
  const [failedPrinterCatalogueImage, setFailedPrinterCatalogueImage] = useState("");
  const [sceneHeight, setSceneHeight] = useState(0);
  const latest = useRef(objects);
  const undoRef = useRef([]);
  const redoRef = useRef([]);
  const [, setHistoryVersion] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const [selectedModifierId, setSelectedModifierId] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);
  const [selectionClearVersion, setSelectionClearVersion] = useState(0);
  const [expandedAssemblies, setExpandedAssemblies] = useState([]);
  const [assemblySelectionOpen, setAssemblySelectionOpen] = useState(false);
  const [bulkFilamentOpen, setBulkFilamentOpen] = useState(false);
  const [movePlateTarget,setMovePlateTarget]=useState("");
  const [openSliceMenu, setOpenSliceMenu] = useState(null);
  const sliceMenuId = useId();
  const [showAllPlates,setShowAllPlates]=useState(false);
  const selectSingle = id => { setSelectedId(id); setSelectedIds(id ? [id] : []); setSelectedModifierId(null); };
  const finishPainting = () => {
    setToolMode("select");
    setPaintError("");
    setSelectedId("");
    setSelectedIds([]);
    // Clearing the selection state alone can leave Three.js helpers from the
    // previous frame visible. Explicitly clear transient viewport decoration.
    setSelectionClearVersion(version => version + 1);
  };
  const selectMultiple = (id, additive = false, partOnly = false) => {
    const volumeOwner = objects.find(row => (row.modifier_volumes || []).some(volume => volume.id === id));
    if (volumeOwner) {
      const volume=volumeOwner.modifier_volumes.find(row=>row.id===id);
      if (volume.assembly_id && !partOnly) {
        const members=allPlateRows.filter(row=>row.assembly_id===volume.assembly_id).map(row=>row.instance_id);
        setSelectedIds(current=>additive
          ? members.every(value=>current.includes(value))?current.filter(value=>!members.includes(value))
            : [...new Set([...current,...members])]
          : members);
        setSelectedId(volumeOwner.instance_id);
        setSelectedModifierId(additive && members.every(value => selectedIds.includes(value)) ? null : id);
      } else selectModifier(volumeOwner.instance_id, id, additive);
      return;
    }
    setSelectedModifierId(null);
    const item = objects.find(row => row.instance_id === id);
    if (!item) return;
    if (!additive) {
      const ids = item.assembly_id && !partOnly
        ? allPlateRows.filter(row => row.assembly_id === item.assembly_id).map(row => row.instance_id)
        : [id];
      setSelectedIds(ids);
      setSelectedId(id);
      return;
    }
    // The assembly header selects a group; its expanded tree children can
    // be selected independently for per-part positioning and settings.
    const memberIds = item.assembly_id && !partOnly
      ? allPlateRows.filter(row => row.assembly_id === item.assembly_id).map(row => row.instance_id)
      : [id];
    setSelectedIds(current => {
      const allSelected = memberIds.every(value => current.includes(value));
      const next = allSelected
        ? current.filter(value => !memberIds.includes(value))
        : [...new Set([...current, ...memberIds])];
      setSelectedId(next.at(-1) || "");
      return next;
    });
  };
  const [scope, setScope] = useState("global");
  const [group, setGroup] = useState("Quality");
  const [toolMode, setToolMode] = useState("select");
  const [paintMode, setPaintMode] = useState("brush");
  const [paintSlot, setPaintSlot] = useState(0);
  const [supportSlot, setSupportSlot] = useState(0);
  const [seamSlot, setSeamSlot] = useState(0);
  const [supportOverhangsOnly, setSupportOverhangsOnly] = useState(false);
  const [supportOverhangAngle, setSupportOverhangAngle] = useState(45);
  const [paintBrushMm, setPaintBrushMm] = useState(3);
  const [paintAngle, setPaintAngle] = useState(30);
  const [paintHeight, setPaintHeight] = useState([0, 10]);
  const [paintHeightFollow, setPaintHeightFollow] = useState(true);
  const [paintHeightRange, setPaintHeightRange] = useState(10);
  const [paintErase, setPaintErase] = useState(false);
  const [paintError, setPaintError] = useState("");
  const [paintMobileMinimised, setPaintMobileMinimised] = useState(false);
  const [variableBandDraft,setVariableBandDraft] = useState({from_mm:0,to_mm:10,layer_mm:0.12});
  const [variableBandFollow,setVariableBandFollow] = useState(false);
  const [variableBandTarget,setVariableBandTarget] = useState("from");
  const [splitRequest, setSplitRequest] = useState(0);
  const [solidRequest, setSolidRequest] = useState(null);
  const [autoOrientMenuOpen, setAutoOrientMenuOpen] = useState(false);
  const [addModelMenuOpen, setAddModelMenuOpen] = useState(false);
  const [modifierShapeMenuOpen, setModifierShapeMenuOpen] = useState(false);
  const [toolDescriptor, setToolDescriptor] = useState("");
  const [toolPopupStyle, setToolPopupStyle] = useState(null);
  const [autoOrientGoal, setAutoOrientGoal] = useState("balanced");
  const [autoOrientRequest, setAutoOrientRequest] = useState(0);
  const [measurementVisible, setMeasurementVisible] = useState(false);
  const [measureMode, setMeasureMode] = useState("distance");
  const [measureUnit, setMeasureUnit] = useState("mm");
  const [measureSnapMode, setMeasureSnapMode] = useState("auto");
  const [measureClearVersion, setMeasureClearVersion] = useState(0);
  const [nativeProcessFields, setNativeProcessFields] = useState({});
  const [settingsSearch, setSettingsSearch] = useState("");
  const [settingsLevel, setSettingsLevel] = useState("advanced");
  const [settingsExpanded, setSettingsExpanded] = useState(false);
  const [mobilePane, setMobilePane] = useState("plate");
  const [nativeFieldDrafts, setNativeFieldDrafts] = useState({});
  const [nativeProcessError, setNativeProcessError] = useState("");
  const [nativeProcessLoading, setNativeProcessLoading] = useState(false);
  const [showCustomProfileSave, setShowCustomProfileSave] = useState(false);
  const [customProfileName, setCustomProfileName] = useState("");
  const [customProfileError, setCustomProfileError] = useState("");
  const [savingCustomProfile, setSavingCustomProfile] = useState(false);
  const saveCustomProfile = async event => {
    event.preventDefault();
    if (!onSaveCustomProcessProfile || savingCustomProfile) return;
    setCustomProfileError("");
    setSavingCustomProfile(true);
    try {
      await onSaveCustomProcessProfile(customProfileName);
      setShowCustomProfileSave(false);
      setCustomProfileName("");
      setNativeFieldDrafts({});
    } catch (err) {
      setCustomProfileError(err?.message || "Could not save the custom profile.");
    } finally {
      setSavingCustomProfile(false);
    }
  };
  const stockPrusa3 = isPrusa3Stock(...String(engine || "").split(" "));
  useEffect(() => {
    const id = selectedProfiles?.process_id;
    if (!id || !["orcaslicer", "crealityprint", "prusaslicer", "snapmakerorca"].includes(String(engine || "").split(" ")[0])) {
      setNativeProcessFields({});
      setNativeProcessError("");
      return undefined;
    }
    if (stockPrusa3 && (!selectedProfiles?.printer_id || !selectedProfiles?.filament_id)) {
      setNativeProcessFields({});
      setNativeProcessLoading(false);
      setNativeProcessError("");
      return undefined;
    }
    let live = true;
    setNativeFieldDrafts({});
    setNativeProcessLoading(true);
    setNativeProcessError("");
    const query = stockPrusa3 ? "?" + new URLSearchParams({
      printer_profile_id:selectedProfiles.printer_id,filament_profile_id:selectedProfiles.filament_id
    }) : "";
    apiFetch("/api/printing/slicer/profiles/" + id + "/settings/" + query)
      .then(result => { if (live) setNativeProcessFields(result.fields || {}); })
      .catch(err => {
        if (live) {
          setNativeProcessFields({});
          setNativeProcessError(err?.message || "Native process settings could not be inspected.");
        }
      })
      .finally(() => { if (live) setNativeProcessLoading(false); });
    return () => { live = false; };
  }, [engine, selectedProfiles?.process_id, stockPrusa3,
      stockPrusa3 ? selectedProfiles?.printer_id : null, stockPrusa3 ? selectedProfiles?.filament_id : null]);
  const selectedObject = objects.find(row => row.instance_id === selectedId) || null;
  // Native modifier region drafts are child metadata, not printable plate objects.
  // A separate real-binary acceptance gate controls when execution may use them.
  const selectedModifiers = selectedObject?.modifier_volumes || [];
  const activeModifier = selectedModifiers.find(row => row.id === selectedModifierId) || null;
  const selectModifier = (parentId, modifierId, additive = false) => {
    if (!modifierId) { setSelectedModifierId(null); return; }
    const parent = latest.current.find(row => row.instance_id === parentId);
    if (!parent?.modifier_volumes?.some(row => row.id === modifierId)) return;
    setSelectedId(parentId);
    setSelectedIds(current => additive
      ? (current.includes(modifierId) ? current.filter(id => id !== modifierId) : [...current, modifierId])
      : [modifierId]);
    // Ctrl-clicking an already-selected free volume must deselect its active
    // transform target too; otherwise the ghost gizmo remains attached to a
    // row no longer present in the selection.
    setSelectedModifierId(additive && selectedIds.includes(modifierId) ? null : modifierId);
    setScope("objects");
    setMeasurementVisible(false);
    setToolMode(current => ["move","rotate","scale"].includes(current) ? current : "move");
  };
  useEffect(() => {
    if (selectedModifierId && !activeModifier) setSelectedModifierId(null);
  }, [selectedModifierId, activeModifier]);
  // Count canonical free volumes, including those temporarily detached from a
  // printable editor host, plus unchanged legacy model-local regions.
  const totalModifierCount = plateVolumes.length + objects.reduce((sum, item) =>
    sum + (item.modifier_volumes || []).filter(v => v.coordinate_space !== "world").length, 0);
  const changeModifier = (id, patch) => {
    if (!selectedObject) return;
    updatePlate(latest.current.map(item => item.instance_id !== selectedObject.instance_id ? item : {
      ...item, modifier_volumes: (item.modifier_volumes || []).map(row =>
        row.id === id ? {...row, ...patch} : row),
    }));
  };
  const updateCuraObjectSetting = (id, key, value) => updatePlate(latest.current.map(object => {
    if (object.instance_id !== id) return object;
    const {process_overrides: current, ...rest} = object;
    const overrides = {...current};
    if (value === null) delete overrides[key];
    else overrides[key] = value;
    return Object.keys(overrides).length ? {...rest, process_overrides: overrides} : rest;
  }));
  const objectOverrides = selectedObject?.process_overrides || {};
  const editingObject = scope === "objects";
  const editingOverrides = editingObject ? objectOverrides : processOverrides;
  const inheritedValue = (key, spec) => processOverrides[key] ?? spec.current;
  const changeEditingOverrides = updater => {
    if (editingObject) {
      if (!selectedObject) return;
      updatePlate(latest.current.map(item => {
        if (item.instance_id !== selectedObject.instance_id) return item;
        const changed = updater(item.process_overrides || {});
        const { process_overrides: _old, ...rest } = item;
        return Object.keys(changed).length ? { ...rest, process_overrides: changed } : rest;
      }));
    } else onProcessOverridesChange?.(updater);
  };
  useEffect(() => { setNativeFieldDrafts({}); }, [scope, selectedId]);
  const updateNativeChoice = (key, value) => {
    const spec = nativeProcessFields[key];
    if (!spec || (spec.kind !== "toggle" && !spec.options?.some(option => String(option.value) === String(value)))) return;
    changeEditingOverrides(current => {
      const next = { ...current };
      if (value === String(editingObject ? inheritedValue(key, spec) : spec.current)) delete next[key];
      else next[key] = value;
      return next;
    });
  };
  const updateNativeField = (key, raw) => {
    const spec = nativeProcessFields[key];
    setNativeFieldDrafts(current => ({ ...current, [key]: raw }));
    const value = Number(raw);
    if (!spec || raw === "" || !Number.isFinite(value) ||
        value < spec.minimum || value > spec.maximum ||
        (spec.integer && !Number.isInteger(value))) return;
    changeEditingOverrides(current => {
      const next = { ...current };
      if (value === Number(editingObject ? inheritedValue(key, spec) : spec.current)) delete next[key];
      else next[key] = value;
      return next;
    });
  };
  const resetSettings = () => {
    if (editingObject) {
      changeEditingOverrides(() => ({}));
    } else onResetProcessSettings?.();
    setNativeFieldDrafts({});
    setShowCustomProfileSave(false);
    setCustomProfileError("");
  };
  const visibleNativeFields = Object.entries(nativeProcessFields)
    .filter(([key, spec]) => {
      // Match the exact Prusa Object configuration keys serialized by
      // slicer_prusa_3mf. These use the same MakerVault controls as Global
      // settings; the imported native printer/profile remains authoritative.
      if (editingObject && String(engine || "").split(" ")[0] === "prusaslicer" &&
          !["wall_loops", "sparse_infill_density",
            "top_shell_layers", "bottom_shell_layers",
            "outer_wall_speed", "inner_wall_speed",
            "sparse_infill_speed", "top_surface_speed"].includes(key)) return false;
      const conditions = spec.enabled_when
        ? (Array.isArray(spec.enabled_when) ? spec.enabled_when : [spec.enabled_when])
        : [];
      const enabled = conditions.every(condition => {
        const master = nativeProcessFields[condition.key];
        if (!master) return true; // A missing native control must never be fabricated.
        const value = String(editingOverrides[condition.key] ?? (editingObject ? inheritedValue(condition.key, master) : master.current));
        if (condition.not !== undefined && value === condition.not) return false;
        if (Array.isArray(condition.in) && !condition.in.includes(value)) return false;
        return true;
      });
      if (!enabled) return false;
      return (settingsLevel === "expert" ||
              (settingsLevel === "advanced" && spec.level !== "expert") ||
              spec.level === "basic") &&
        (settingsSearch.trim()
          ? (key + " " + spec.label + " " + spec.category + " " + (spec.section || ""))
            .toLowerCase().includes(settingsSearch.trim().toLowerCase())
          : spec.category === group);
    })
    // Keep the controlling setting above its dependents regardless of the
    // order in which the backend schema declares numeric and choice fields.
    .sort(([a, sa], [b, sb]) => {
      const depKeys = spec => (Array.isArray(spec.enabled_when)
        ? spec.enabled_when : spec.enabled_when ? [spec.enabled_when] : [])
        .map(condition => condition.key);
      if (depKeys(sb).includes(a)) return -1;
      if (depKeys(sa).includes(b)) return 1;
      return 0;
    });
  const nativeSections = [...new Set(visibleNativeFields.map(([, spec]) => spec.section || "Other"))]
    .sort((a, b) => {
      const order = SECTION_ORDER[group] || [];
      const rank = section => order.includes(section) ? order.indexOf(section) : order.length;
      return rank(a) - rank(b) || a.localeCompare(b);
    });
  const [liveMaterials, setLiveMaterials] = useState([]);
  const [slotOfficialResults, setSlotOfficialResults] = useState({});
  const [slotOfficialSelections, setSlotOfficialSelections] = useState({});
  const [slotOfficialSearched, setSlotOfficialSearched] = useState({});
  const [slotOfficialBusy, setSlotOfficialBusy] = useState("");
  const [slotOfficialError, setSlotOfficialError] = useState("");
  const [editingSlotProfile,setEditingSlotProfile] = useState(null);
  const [detailsSlotId,setDetailsSlotId] = useState(null);
  const [filamentPickerId, setFilamentPickerId] = useState("");
  const [filamentNotice, setFilamentNotice] = useState("");
  // WCAG relative luminance: choose the more legible foreground for each
  // filament swatch rather than assuming all material colours are light.
  const materialTextColor = hex => {
    if (!/^#[0-9a-f]{6}$/i.test(hex || "")) return "#ffffff";
    const channel = offset => {
      const value = parseInt(hex.slice(offset, offset + 2), 16) / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    };
    const luminance = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
    return (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05)
      ? "#101722" : "#ffffff";
  };
  const validSlotColor = slot => /^#[0-9a-f]{6}$/i.test(slot?.color_hex || "")
    ? slot.color_hex.toUpperCase() : null;
  const effectivePreviewColour = model => {
    if (model.display_color_override) return model.display_color_override;
    const mapping = model.material_slot;
    if (mapping && String(mapping.printer_id) === String(printerId)) {
      const live = liveMaterials.find(slot => String(slot.id) === String(mapping.slot_id));
      const reported = validSlotColor(live);
      if (reported) return reported;
    }
    return model.color;
  };
  const slotName = slot => (slot.product_name || slot.material || "Unknown filament") +
    " · " + (slot.system_label || "Printer") + " slot " + ((slot.slot_index ?? 0) + 1);
  // A physical slot selection is an advisory project mapping, independent of
  // the preview colour and of the native slicer's filament preset. Never use it
  // to imply that a multi-material tool change has been configured.
  const changeModelsPreviewFilament = (instanceIds, slot) => {
    const ids = new Set(instanceIds);
    if (!canEdit || busy || !ids.size) return;
    if (!printerId || slot?.id == null) return;
    const hex = validSlotColor(slot);
    const materialSlot = {
      printer_id: String(printerId),
      slot_id: String(slot.id),
      slot_index: Number(slot.slot_index ?? 0),
    };
    updatePlate(latest.current.map(item => ids.has(item.instance_id)
      ? { ...item, ...(hex ? {color:hex} : {}), material_slot:materialSlot,
          display_color_override: undefined } : item));
    if (hex) ids.forEach(id => onManualColorChange?.(id));
    setFilamentPickerId("");
    setBulkFilamentOpen(false);
    setFilamentNotice("Assigned " + slotName(slot) +
      " to " + ids.size + " project model(s). Single-slot slicing uses that slot's native filament preset when assigned; multi-slot printing requires verified tool routing.");
  };
  const changeModelPreviewFilament = (instanceId, slot) => changeModelsPreviewFilament([instanceId], slot);
  const clearModelFilament = instanceId => {
    updatePlate(latest.current.map(item => {
      if (item.instance_id !== instanceId) return item;
      const {material_slot:unused, ...withoutSlot} = item;
      return withoutSlot;
    }));
    setFilamentPickerId("");
    setFilamentNotice("Model's intended printer slot cleared. The native filament preset is unchanged.");
  };
  const [suppressedSlotMatches, setSuppressedSlotMatches] = useState([]);
  const [slotImportBusy, setSlotImportBusy] = useState(false);
  const lookupEngine = String(engine).split(" ")[0];
  const lookupVersion = String(engine).split(" ").slice(1).join(" ");
  const canSearchSlotProfiles = Boolean(printerId && lookupVersion && [
    "orcaslicer", "crealityprint", "bambustudio", "prusaslicer",
    "snapmakerorca", "elegooslicer", "anycubicslicernext",
  ].includes(lookupEngine));
  const slotProfileContext = useMemo(() => ({}), [printerId, lookupEngine, lookupVersion]);
  const slotProfileContextRef = useRef(slotProfileContext);
  slotProfileContextRef.current = slotProfileContext;
  // Selections are durable material preferences, not just this draft's
  // slot bindings. Never derive a native profile from a physical bay alone.
  const touchedSlotsRef = useRef(new Set());
  const [preferencesLoaded,setPreferencesLoaded] = useState(false);
  useEffect(() => {
    touchedSlotsRef.current.clear();
    setPreferencesLoaded(false);
  }, [printerId,lookupEngine,lookupVersion]);
  useEffect(() => {
    if (!printerId || !lookupEngine || !lookupVersion || !liveMaterials.length) {
      setPreferencesLoaded(false);
      return;
    }
    let cancelled=false;
    setPreferencesLoaded(false);
    const query=new URLSearchParams({
      printer_id:String(printerId),engine:lookupEngine,version:lookupVersion,
    });
    apiFetch("/api/printing/slicer/material-profile-preferences/?"+query.toString())
      .then(async result=>{
        if(cancelled)return;
        const loaded=new Set(liveMaterials.map(slot=>String(slot.id)));
        const recovered=(result.assignments||[]).filter(row=>
          loaded.has(String(row.slot_id)) && !touchedSlotsRef.current.has(String(row.slot_id)));
        // The general profile list is capped. Restore the exact imported
        // profiles as well, otherwise the remembered IDs look unselected.
        const missing=recovered.filter(row=>row.profile &&
          !filamentProfiles.some(profile=>String(profile.id)===String(row.profile_id)));
        if(missing.length)onRememberedProfiles?.(missing.map(row=>row.profile));
        if(cancelled)return;
        if(recovered.length)onSlotFilamentProfilesChange?.(current=>{
          const already=new Set((current||[]).map(row=>String(row.slot_id)));
          const additions=recovered
            .filter(row=>!already.has(String(row.slot_id)) &&
              !touchedSlotsRef.current.has(String(row.slot_id)))
            .map(row=>({slot_id:String(row.slot_id),profile_id:String(row.profile_id)}));
          return additions.length ? [...(current||[]),...additions] : current;
        });
      })
      .catch(err=>{if(!cancelled)setMaterialMessage(
        "Couldn't restore remembered filament profiles: "+(err.message||"Please refresh."));})
      .finally(()=>{if(!cancelled)setPreferencesLoaded(true);});
    return ()=>{cancelled=true;};
  },[printerId,lookupEngine,lookupVersion,liveMaterials,filamentProfiles,onSlotFilamentProfilesChange]);
  const assignLoadedSlotProfile=async(slot,profileId)=>{
    const slotId=String(slot.id);
    const context = slotProfileContext;
    touchedSlotsRef.current.add(slotId);
    const previous=slotFilamentProfiles.find(row=>String(row.slot_id)===slotId);
    onSlotFilamentProfilesChange?.(current=>[
      ...(current||[]).filter(row=>String(row.slot_id)!==slotId),
      ...(profileId?[{slot_id:slotId,profile_id:String(profileId)}]:[]),
    ]);
    if(profileId)setSuppressedSlotMatches(current=>current.filter(id=>id!==slotId));
    else setSuppressedSlotMatches(current=>[...new Set([...current,slotId])]);
    try {
      await apiFetch("/api/printing/slicer/material-profile-preferences/",{
        method:"POST",body:{printer_id:String(printerId),slot_id:slotId,
          engine:lookupEngine,version:lookupVersion,profile_id:profileId||null},
      });
      if (slotProfileContextRef.current !== context) return false;
      setMaterialMessage(profileId?"Native filament preset remembered for "+slotName(slot)+"."
        :"Remembered native profile cleared for "+slotName(slot)+".");
      return true;
    } catch(err) {
      if (slotProfileContextRef.current !== context) return false;
      // Never claim persistence on a failed write. Restore the previous
      // selection and surface a visible message with the real failure.
      onSlotFilamentProfilesChange?.(current=>[
        ...(current||[]).filter(row=>String(row.slot_id)!==slotId),
        ...(previous?[previous]:[]),
      ]);
      setMaterialMessage("Could not save the filament profile assignment: "+
        (err.message||"Unknown error"));
      return false;
    }
  };
  const slotMatch = slot => matchLoadedSlotProfiles(resolveSlotLibrarySpool(slot,spools).slot, filamentProfiles, {
    engine: lookupEngine, version: lookupVersion, printer: printerDetails,
  });
  const officialSlotCandidateKey = row => JSON.stringify([row.vendor, row.sub_path, row.name]);
  const findOfficialSlotProfiles = async slot => {
    const id = String(slot.id);
    const context = slotProfileContext;
    if (!canSearchSlotProfiles || slotOfficialBusy || slotImportBusy) return;
    setSlotOfficialBusy(id);
    setSlotOfficialError("");
    setSlotOfficialResults(current => ({...current, [id]: []}));
    setSlotOfficialSelections(current => ({...current, [id]: ""}));
    setSlotOfficialSearched(current => ({...current, [id]: false}));
    try {
      const linked = resolveSlotLibrarySpool(slot,spools);
      const matchingSlot = linked.slot;
      const query = slotProfileSearchTerm(matchingSlot);
      if (!query || query.length < 2) throw new Error("This slot has no recognisable filament material.");
      const printerBrand = String([matchingSlot.manufacturer, matchingSlot.brand, printerDetails?.manufacturer,
        printerDetails?.brand].filter(Boolean).join(" "));
      const manufacturerCatalogue = /creality/i.test(printerBrand) ? "Creality"
        : /bambu/i.test(printerBrand) ? "BBL"
        : /elegoo/i.test(printerBrand) ? "Elegoo" : "";
      const isOrca = lookupEngine === "orcaslicer";
      const vendors = isOrca ? ["OrcaFilamentLibrary", ...(manufacturerCatalogue ? [manufacturerCatalogue] : [])] : [""];
      const searches = await Promise.allSettled(vendors.map(async vendor => {
        const params = new URLSearchParams({
          engine: lookupEngine, version: lookupVersion,
          kind: "filament", q: query, printer_id: String(printerId),
          slot_discovery: "1", material: matchingSlot.material || "",
          manufacturer: matchingSlot.manufacturer || matchingSlot.brand || "",
        });
        if (vendor) params.set("vendor", vendor);
        const result = await apiFetch("/api/printing/slicer/official-profiles/?" + params.toString());
        return (result.profiles || []).map(profile => ({...profile, vendor: profile.vendor || vendor}));
      }));
      const candidates = searches.filter(row => row.status === "fulfilled")
        .flatMap(row => row.value);
      if (slotProfileContextRef.current !== context) return;
      if (!searches.some(row => row.status === "fulfilled")) {
        throw searches[0]?.reason || new Error("The official filament catalogues could not be searched.");
      }
      // Candidate names can occur in multiple vendor catalogues.
      const distinct = new Map(candidates.map(profile =>
        [officialSlotCandidateKey(profile), profile]));
      const shortlisted = (isOrca ? [...distinct.values()].sort((a,b) => {
        // The selected printer's native/vendor preset appears before generic
        // @System candidates; internal @base candidates were already excluded.
        const priority = entry => {
          const title = String(entry.name || "").toLowerCase();
          const model = String(printerDetails?.model || "").toLowerCase();
          const variant = model.match(/\\bk[12]\\b/)?.[0] || "";
          const onPrinter = variant && title.includes("@" ) && title.includes(variant);
          return (onPrinter ? 0 : 3) + (entry.vendor === manufacturerCatalogue ? 0 : 1);
        };
        return priority(a) - priority(b) || a.name.localeCompare(b.name);
      }) : [...distinct.values()]).slice(0, 80);
      setSlotOfficialResults(current => ({...current, [id]: shortlisted}));
      setSlotOfficialSearched(current => ({...current, [id]: true}));
    } catch (err) {
      if (slotProfileContextRef.current === context) setSlotOfficialError(err.message || "Cannot search the official profile catalogue.");
    } finally {
      if (slotProfileContextRef.current === context) setSlotOfficialBusy("");
    }
  };
  const importOfficialSlotProfile = async (slot, candidate) => {
    if (!canEdit || slotImportBusy) return;
    if (!window.confirm("Import " + candidate.name + " for " + slotName(slot) + "?")) return;
    const context = slotProfileContext;
    setSlotImportBusy(true);
    setSlotOfficialError("");
    try {
      const result = await apiFetch("/api/printing/slicer/official-profiles/", {
        method: "POST",
        body: {kind:"filament",vendor:candidate.vendor,engine:lookupEngine,
          engine_version:lookupVersion,name:candidate.name,sub_path:candidate.sub_path},
      });
      const imported = result?.profile;
      if (!imported?.id || imported.kind !== "filament" ||
          imported.engine !== lookupEngine || imported.engine_version !== lookupVersion) {
        throw new Error("Imported preset did not match the active engine and version.");
      }
      // Return this exact profile to the parent's list immediately. The list
      // endpoint can be capped; reloading it alone must never hide a newly
      // imported preset just because it sorts after other installed parents.
      if (slotProfileContextRef.current !== context) return;
      await onFilamentProfilesReload?.(imported);
      if (slotProfileContextRef.current !== context) return;
      if (!await assignLoadedSlotProfile(slot, String(imported.id)))
        throw new Error("The native profile was imported, but its material association could not be saved.");
      if (slotProfileContextRef.current !== context) return;
      setSuppressedSlotMatches(current => current.filter(id => id !== String(slot.id)));
      setSlotOfficialResults(current => ({...current, [String(slot.id)]: []}));
      setSlotOfficialSelections(current => ({...current, [String(slot.id)]: ""}));
      setMaterialMessage(imported.name + " assigned to slot " +
        ((slot.slot_index ?? 0) + 1) + " (" +
        Math.max(0, (result.parent_chain_length || 1) - 1) + " parent preset(s)).");
    } catch (err) {
      if (slotProfileContextRef.current !== context) return;
      setSlotOfficialError(err.message || "Profile import failed.");
      setMaterialMessage("CRITICAL: The selected slot profile was not assigned. " +
        (err.message || "Check native preset import."));
    } finally {
      setSlotImportBusy(false);
    }
  };
  const [materialRefreshing, setMaterialRefreshing] = useState(false);
  const [materialMessage, setMaterialMessage] = useState("Select Refresh to read current printer filament slots.");
  useEffect(() => {
    setSuppressedSlotMatches([]);
    setSlotOfficialResults({});
    setSlotOfficialSelections({});
    setSlotOfficialSearched({});
    setSlotOfficialBusy("");
    setSlotOfficialError("");
  }, [slotProfileContext]);
  const requestRef = useRef(0);
  const previousSlotMaterialsRef = useRef(new Map());
  useEffect(()=>{previousSlotMaterialsRef.current.clear();},[printerId]);
  const refreshPrinterMaterials = useCallback(async () => {
    const requestId = ++requestRef.current;
    if (!printerId) {
      setLiveMaterials([]);
      setMaterialMessage("Choose a printer to view loaded filament slots.");
      return;
    }
    setMaterialRefreshing(true);
    try {
      // Reuse MakerVault's provider-neutral live slot inventory. No printer
      // commands or RFID writes are issued by this operation.
      const data = await apiFetch("/api/printing/?include_filaments=0");
      if (requestId !== requestRef.current) return;
      const selectedPrinter = (data.printers || []).find(p => String(p.id) === String(printerId));
      const loaded = (selectedPrinter?.slots || []).filter(slot => slot.is_loaded);
      const signature=slot=>JSON.stringify([
        slot.vendor||"",slot.product_name||"",slot.material||"",
        slot.color_hex||slot.color_name||"",slot.material_code||"",
        slot.spool_id||"",slot.rfid_uid||"",
      ]);
      const previous=previousSlotMaterialsRef.current;
      const latest=new Map(loaded.map(slot=>[String(slot.id),signature(slot)]));
      const changed=new Set([...previous].filter(([id,sig])=>
        !latest.has(id) || latest.get(id)!==sig).map(([id])=>id));
      if(changed.size){
        // A CFS bay may now contain a completely different filament. Do not
        // reuse that bay's previous session assignment while remembering a
        // separate preference for the new material.
        onSlotFilamentProfilesChange?.(current=>(current||[]).filter(row=>
          !changed.has(String(row.slot_id))));
        for(const id of changed)touchedSlotsRef.current.delete(id);
      }
      previousSlotMaterialsRef.current=latest;
      setLiveMaterials(loaded);
      setMaterialMessage(loaded.length
        ? "Assigned slots use their selected native filament preset for a single-filament slice. Multiple slots still require verified tool routing."
        : "No loaded slots reported for this printer.");
    } catch (err) {
      if (requestId !== requestRef.current) return;
      setLiveMaterials([]);
      setMaterialMessage(err?.message || "Live printer filament information is unavailable.");
    } finally {
      if (requestId === requestRef.current) setMaterialRefreshing(false);
    }
  }, [printerId,onSlotFilamentProfilesChange]);
  // Reconcile after slot inventory or imported presets change, never overwrite
  // existing selections. Stable objects and unchanged state do not trigger
  // a second profile assignment or a second printer refresh.
  useEffect(() => {
    if (!canEdit || !preferencesLoaded || !liveMaterials.length || !filamentProfiles.length) return;
    const existing = new Set(slotFilamentProfiles.map(row => String(row.slot_id)));
    const inferred = liveMaterials.filter(slot => !existing.has(String(slot.id)) && !suppressedSlotMatches.includes(String(slot.id)))
      .map(slot => ({slot, match: matchLoadedSlotProfiles(resolveSlotLibrarySpool(slot,spools).slot, filamentProfiles, {
        engine: String(engine).split(" ")[0],
        version: String(engine).split(" ").slice(1).join(" "),
        printer: printerDetails,
      })}))
      .filter(({match}) => match.level === "exact")
      .map(({slot, match}) => ({slot_id: String(slot.id), profile_id: String(match.profile.id)}));
    if (inferred.length) onSlotFilamentProfilesChange?.([...slotFilamentProfiles, ...inferred]);
  }, [canEdit, liveMaterials, filamentProfiles, slotFilamentProfiles, engine, printerDetails, onSlotFilamentProfilesChange, suppressedSlotMatches, spools, preferencesLoaded]);
  useEffect(() => {
    refreshPrinterMaterials();
    return () => { requestRef.current += 1; };
  }, [refreshPrinterMaterials]);
  useEffect(()=>{
    undoRef.current=[];redoRef.current=[];
    setSelectedId("");setSelectedIds([]);setSelectedModifierId(null);setSolidRequest(null);setMovePlateTarget("");
    setToolMode("select");setPaintError("");setMeasurementVisible(false);
    setSplitRequest(0);setHistoryVersion(version=>version+1);
  },[activePlateId]);
  latest.current = objects;

  const updatePlate = useCallback((next, options = {}) => {
    const old = latest.current;
    if (JSON.stringify(next) === JSON.stringify(old)) return;
    undoRef.current = [...undoRef.current.slice(-49), old.map(row => ({ ...row }))];
    redoRef.current = [];
    latest.current = next;
    onChange(next, options);
    if (next[0]?.asset_id !== old[0]?.asset_id) onPrimaryChange?.(next[0]?.asset_id || "");
    setHistoryVersion(value => value + 1);
  }, [onChange, onPrimaryChange]);
  const undo = useCallback(() => {
    if (!undoRef.current.length) return;
    const previous = undoRef.current.pop();
    redoRef.current.push(latest.current.map(row => ({ ...row })));
    const before = latest.current;
    latest.current = previous;
    onChange(previous);
    if (previous[0]?.asset_id !== before[0]?.asset_id) onPrimaryChange?.(previous[0]?.asset_id || "");
    setHistoryVersion(value => value + 1);
  }, [onChange, onPrimaryChange]);
  const redo = useCallback(() => {
    if (!redoRef.current.length) return;
    const next = redoRef.current.pop();
    undoRef.current.push(latest.current.map(row => ({ ...row })));
    const before = latest.current;
    latest.current = next;
    onChange(next);
    if (next[0]?.asset_id !== before[0]?.asset_id) onPrimaryChange?.(next[0]?.asset_id || "");
    setHistoryVersion(value => value + 1);
  }, [onChange, onPrimaryChange]);

  useEffect(() => {
    const listener = event => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const tag = event.target?.tagName?.toLowerCase();
      if (["input", "textarea", "select"].includes(tag) ||
          event.target?.isContentEditable) return;
      if (event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) redo(); else undo();
      } else if (event.key.toLowerCase() === "y") {
        event.preventDefault();
        redo();
      }
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, [undo, redo]);

  const visibleVolumeIds = new Set(objects.flatMap(row => (row.modifier_volumes || []).map(v => v.id)));
  const detachedVolumes = plateVolumes.filter(v => !visibleVolumeIds.has(v.id));
  const allPlateRows = [...objects.flatMap(row => [row, ...(row.modifier_volumes || []).map(volume => ({
    ...volume, instance_id: volume.id, owner_instance_id: row.instance_id,
    isPlateVolume: true,
  }))]), ...detachedVolumes.map(volume => ({...volume, instance_id: volume.id,
    owner_instance_id: null, isPlateVolume: true, detached: true}))];
  const validSelection = selectedIds.filter(id => allPlateRows.some(row => row.instance_id === id));
  // Touch/keyboard-accessible alternative to Ctrl-click. Select exact
  // plate parts (even members of an already assembled group) without
  // toggling the entire assembly through the scene's group selection logic.
  // Detached canonical volumes cannot be assembled until a model can host
  // their editor representation; retain them in the list but disable them.
  const chooseAssemblyPart = (id, checked) => {
    const row = allPlateRows.find(item => item.instance_id === id);
    if (!row || row.detached || !canEdit || busy) return;
    const next = checked
      ? [...new Set([...validSelection, id])]
      : validSelection.filter(item => item !== id);
    setSelectedIds(next);
    const focus = allPlateRows.find(item => item.instance_id === next.at(-1));
    setSelectedId(focus?.isPlateVolume ? focus.owner_instance_id || "" : focus?.instance_id || "");
    setSelectedModifierId(focus?.isPlateVolume ? focus.id : null);
    setScope("objects");
    setMeasurementVisible(false);
  };
  const selectedModels = objects.filter(row => validSelection.includes(row.instance_id));
  const bulkPrusaNative = String(engine || "").split(" ")[0] === "prusaslicer";
  const changeSelectedPrusaNativeTool = tool => {
    if (!canEdit || busy || !prusaNativeTools || !onPrusaNativeToolsChange ||
        !Number.isInteger(tool) || tool < 1 || tool > prusaNativeTools.tool_count) return;
    const ids = new Set(selectedModels.map(row => row.instance_id));
    if (!ids.size) return;
    const filamentId = prusaNativeTools.filament_profile_ids?.[tool - 1];
    const matchingProfile = filamentProfiles.find(row => String(row.id) === String(filamentId) &&
      row.engine === "prusaslicer" && row.engine_version === String(engine || "").split(" ")[1] &&
      row.kind === "filament");
    if (!matchingProfile) return;
    const entirePlateSelected = ids.size === objects.length;
    const hasPaintedColours = objects.some(row =>
      (row.colour_paint?.regions || []).length ||
      Object.keys(row.colour_paint?.faces || {}).length);
    if (entirePlateSelected && !hasPaintedColours && onUsePrusaSingleMaterial) {
      onUsePrusaSingleMaterial(matchingProfile.id);
      setBulkFilamentOpen(false);
      setFilamentNotice("All " + ids.size + " models now use " + matchingProfile.name +
        " with ordinary single-material Prusa slicing. Painting and modifier volumes are unchanged.");
      return;
    }
    const existing = (prusaNativeTools.model_tools || []).filter(row => !ids.has(row.instance_id));
    onPrusaNativeToolsChange({
      ...prusaNativeTools,
      model_tools: [...existing, ...selectedModels.map(row => ({
        instance_id: row.instance_id, tool,
      }))],
    });
    setBulkFilamentOpen(false);
    setFilamentNotice("Assigned native T" + (tool - 1) + " to " + ids.size +
      " model(s). The selected Prusa printer profile and native worker must validate this tool.");
  };
  const selectableRows = allPlateRows.filter(row => !row.detached);
  const allSelected = selectableRows.length > 0 && selectableRows.every(row => validSelection.includes(row.instance_id));
  const toggleSelectAll = () => {
    if (!canEdit || busy) return;
    const next = allSelected ? [] : selectableRows.map(row => row.instance_id);
    setSelectedIds(next);
    const focus = selectableRows.find(row => row.instance_id === next.at(-1));
    setSelectedId(focus?.isPlateVolume ? focus.owner_instance_id || "" : focus?.instance_id || "");
    setSelectedModifierId(focus?.isPlateVolume ? focus.id : null);
    setScope("objects");
    setMeasurementVisible(false);
    setBulkFilamentOpen(false);
  };
  const selectedRows = allPlateRows.filter(row => validSelection.includes(row.instance_id));
  // Assemblies display as contiguous logical groups regardless of the
  // underlying object order. Individual parts retain their instance IDs
  // and remain independently editable inside the expanded group.
  const modelTreeRows=(()=>{
    const visited=new Set(),result=[];
    for(const row of allPlateRows) {
      if(!row.assembly_id){result.push(row);continue;}
      if(visited.has(row.assembly_id))continue;
      visited.add(row.assembly_id);
      result.push(...allPlateRows.filter(item=>item.assembly_id===row.assembly_id));
    }
    return result;
  })();
  const activeAssembly = selectedRows.length > 0 && selectedRows.every(row =>
    row.assembly_id && row.assembly_id === selectedRows[0].assembly_id)
    ? selectedRows[0].assembly_id : "";
  function assembleSelected() {
    if (!canEdit || busy || selectedRows.length < 2) return;
    // Logical groups preserve original STL sources and object settings.
    const id = "assembly:" + (typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID() : Math.random().toString(36).slice(2));
    const grouped = objects.map(row => ({
      ...row,
      assembly_id: validSelection.includes(row.instance_id) ? id : row.assembly_id,
      modifier_volumes: (row.modifier_volumes || []).map(volume => validSelection.includes(volume.id)
        ? {...volume, assembly_id: id} : volume),
    }));
    const counts = new Map();
    grouped.flatMap(row => [row, ...row.modifier_volumes]).forEach(row => {
      if (row.assembly_id) counts.set(row.assembly_id, (counts.get(row.assembly_id) || 0) + 1);
    });
    const normalize = row => row.assembly_id && counts.get(row.assembly_id) < 2
      ? {...row, assembly_id: null} : row;
    updatePlate(grouped.map(row => ({...normalize(row), modifier_volumes: row.modifier_volumes.map(normalize)})));
    setExpandedAssemblies(current => [...current.filter(value=>value!==id),id]);
  }
  function disassembleSelected() {
    if (!canEdit || busy || !activeAssembly) return;
    updatePlate(objects.map(row => ({
      ...row,
      assembly_id: row.assembly_id === activeAssembly ? null : row.assembly_id,
      modifier_volumes: (row.modifier_volumes || []).map(volume => volume.assembly_id === activeAssembly
        ? {...volume, assembly_id: null} : volume),
    })));
    setExpandedAssemblies(current=>current.filter(id=>id!==activeAssembly));
  }
  const removableAssemblyMembers=selectedRows.filter(row=>row.assembly_id);
  function removeSelectedFromAssembly(){
    if(!canEdit||busy||!removableAssemblyMembers.length)return;
    const ids=new Set(removableAssemblyMembers.map(row=>row.instance_id));
    const remaining=objects.map(row=>({
      ...row, assembly_id: ids.has(row.instance_id) ? null : row.assembly_id,
      modifier_volumes: (row.modifier_volumes || []).map(volume => ids.has(volume.id)
        ? {...volume,assembly_id:null} : volume),
    }));
    const counts=new Map();
    remaining.flatMap(row=>[row,...(row.modifier_volumes||[])]).forEach(row=>{if(row.assembly_id)
      counts.set(row.assembly_id,(counts.get(row.assembly_id)||0)+1);});
    updatePlate(remaining.map(row=>({
      ...row, assembly_id: row.assembly_id && counts.get(row.assembly_id)<2 ? null : row.assembly_id,
      modifier_volumes: (row.modifier_volumes||[]).map(volume => volume.assembly_id && counts.get(volume.assembly_id)<2
        ? {...volume,assembly_id:null} : volume),
    })));
    setExpandedAssemblies(current=>current.filter(id=>counts.get(id)>=2));
    setSelectedIds([]);setSelectedId("");
  }
  const active = selectedId ? objects.find(row => row.instance_id === selectedId) : null;
  const itemName = object => {
    const file = [...localAssets, ...files].find(row => String(row.id) === String(object.asset_id));
    return file?.name || file?.filename || "STL model";
  };
  const toolbarAnchor = event => {
    const button=event?.currentTarget?.closest(".slicerToolTooltip")?.querySelector("button");
    const rect=(button||event?.currentTarget)?.getBoundingClientRect?.();
    return rect ? {left:rect.left,right:rect.right,top:rect.top,bottom:rect.bottom} : null;
  };
  function selectTool(tool, event) {
    if (activeModifier && !["import","add_plate","duplicate","remove","center","focus","x_mm","rotation_deg","scale_percent"].includes(tool.target)) return;
    const feature = NATIVE_TOOL_FEATURES[tool.target];
    if (feature && !["draft_only","test_only","verified"].includes(engineCapabilities[feature]?.status)) return;
    // Keep each menu inside the bordered toolbar, even when icons wrap.
    if (["import","auto_orient"].includes(tool.target)) {
      const anchor=event?.currentTarget?.closest(".slicerToolTooltip");
      const toolbar=anchor?.closest(".slicerPrepareTools");
      if (anchor && toolbar) {
        const frame=toolbar.getBoundingClientRect();
        const button=anchor.getBoundingClientRect();
        if (window.innerWidth <= 850) {
          const width=Math.min(260,window.innerWidth-24);
          setToolPopupStyle({
            position:"fixed",left:Math.max(12,Math.min(button.left,window.innerWidth-width-12))+"px",
            top:Math.min(button.bottom+8,window.innerHeight-175)+"px",
            right:"auto",transform:"none",width:width+"px",
            maxHeight:"min(65dvh, 360px)",overflowY:"auto",
          });
        } else {
          const width=Math.min(260,Math.max(160,frame.width-16));
          const desired=button.left+button.width/2-frame.left-width/2;
          const left=Math.max(8,Math.min(desired,frame.width-width-8));
          setToolPopupStyle({
            left:(left-(button.left-frame.left))+"px",
            right:"auto",transform:"none",width:width+"px",
          });
        }
      }
    }
    if (tool.target === "import") {
      setAutoOrientMenuOpen(false);
      setAddModelMenuOpen(open => !open);
      setModifierShapeMenuOpen(false);
      return;
    }
    setAddModelMenuOpen(false);
    setModifierShapeMenuOpen(false);
    if (["paint_colour","paint_support","paint_seam","paint_fuzzy"].includes(tool.target)) {
      if (!selectedId && objects[0]?.instance_id) selectSingle(objects[0].instance_id);
      setMeasurementVisible(false);setAutoOrientMenuOpen(false);
      setPaintError("");
      setToolMode(current => current === tool.target ? "select" : tool.target);
      setMobilePane("plate");
      return;
    }
    if (tool.target === "variable_layers") {
      if (!selectedId && objects[0]?.instance_id) selectSingle(objects[0].instance_id);
      setMeasurementVisible(false);setAutoOrientMenuOpen(false);
      setToolMode("variable_layers");setMobilePane("plate");return;
    }
    if (tool.target === "measure") {
      if (!selectedId && objects[0]?.instance_id) setSelectedId(objects[0].instance_id);
      setToolMode("select");
      setMeasurementVisible(true);
      setMobilePane("plate");
      return;
    }
    setMeasurementVisible(false);
    if (tool.target === "add_plate") {
      setShowAllPlates(false);onAddPlate?.();setToolMode("select");setMobilePane("plate");return;
    }
    if (tool.target === "auto_orient") {
      if (!selectedId && objects[0]?.instance_id) setSelectedId(objects[0].instance_id);
      setAutoOrientMenuOpen(current => !current);
      setMobilePane("plate");
      return;
    }
    setAutoOrientMenuOpen(false);
    if (["hollow", "drill", "cut", "boolean"].includes(tool.target)) {
      if (!selectedId && objects[0]?.instance_id) setSelectedId(objects[0].instance_id);
      setToolMode("select");
      setMobilePane("plate");
      setSolidRequest({ kind: tool.target, id: Date.now() + Math.random(), anchorRect:toolbarAnchor(event) });
      return;
    }
    if (tool.target === "split") {
      if (!selectedId && objects[0]?.instance_id) setSelectedId(objects[0].instance_id);
      setToolMode("select");
      setSplitRequest(value => value + 1);
      setMobilePane("plate");
      return;
    }
    if (tool.target === "lay_face") {
      if (!selectedId && objects[0]?.instance_id) setSelectedId(objects[0].instance_id);
      setToolMode(current => current === "lay_face" ? "select" : "lay_face");
      return;
    }
    if (["x_mm", "rotation_deg", "scale_percent"].includes(tool.target)) {
      // Selecting a handle-based tool should show its gizmo immediately,
      // including for the first model before it has been explicitly clicked.
      if (!selectedId && objects[0]?.instance_id) setSelectedId(objects[0].instance_id);
      const next = tool.target === "x_mm" ? "move" :
        tool.target === "rotation_deg" ? "rotate" : "scale";
      setToolMode(current => current === next ? "select" : next);
      return;
    }
    const el = editorRef.current?.querySelector(
      tool.target === "import" ? 'input[data-slicer-action="upload-models"]' :
        tool.target === "arrange" ? '[data-slicer-action="arrange"]' :
        tool.target === "center" ? '[data-slicer-action="center"]' :
        tool.target === "focus" ? '[data-slicer-action="focus"]' :
          tool.target === "duplicate" ? '[data-slicer-action="duplicate"]' :
            tool.target === "remove" ? '[data-slicer-action="remove"]' :
              '[data-slicer-field="' + tool.target + '"]'
    );
    if (["import", "arrange", "duplicate", "remove", "center", "focus"].includes(tool.target)) el?.click();
    else {
      el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
      el?.focus();
    }
  }
  const projectHasModels=plates.length?plates.some(item=>item.objects.length>0):objects.length>0;
  const plateReady = canEdit && projectHasModels && !busy;
  const curaDual = curaPreviewMode?.tools === 2;
  const curaColourActive = !!curaPreviewMode?.colourBrush &&
    objects.some(model => model.colour_paint?.regions?.length);
  const curaBothToolsUsed = objects.some(item => curaModelTools[item.instance_id] === 0) &&
    objects.some(item => curaModelTools[item.instance_id] === 1);
  const curaToolsReady = !curaDual || curaColourActive || (objects.length >= 1 && objects.length <= 12 &&
    objects.every(item => [0, 1].includes(curaModelTools[item.instance_id])) &&
    (!(curaPreviewMode.towerEnabled || curaPreviewMode.standby) || curaBothToolsUsed));
  const activePlateReady = canEdit && !!objects.length && !busy;
  const conflictsBlockSlice = !plateIssues || plateIssues.signature !== JSON.stringify(objects) ||
    plateIssues.issues.length > 0;
  const missingNativeProfiles = ["printer", "process", "filament"].filter(
    kind => !selectedProfiles?.[kind + "_id"]);
  const profilesReady = missingNativeProfiles.length === 0;
  const draftBlockReason = !canEdit
    ? "Your account cannot prepare slicing drafts."
    : busy ? "The slicer is still loading or processing a request."
    : !projectHasModels ? "Add a model to at least one build plate first."
    : !profilesReady ? "Missing native " + missingNativeProfiles.join(", ") + (missingNativeProfiles.length === 1 ? " profile" : " profiles") + ". Choose the matching profiles in Slicer setup."
    : "";
  // Preserve Orca's existing object-setting gate. Prusa independently
  // qualifies native shell metadata and must not be blocked by Orca's smaller
  // object-key set; neither engine inherits the other's verification.
  const verifiedObjectSettings = new Set(
    String(engine || "").split(" ")[0] === "prusaslicer"
      ? ["wall_loops", "sparse_infill_density",
         "top_shell_layers", "bottom_shell_layers",
         "outer_wall_speed", "inner_wall_speed",
         "sparse_infill_speed", "top_surface_speed",
         "internal_solid_infill_speed", "gap_infill_speed", "bridge_speed"]
      : String(engine || "").split(" ")[0] === "snapmakerorca"
        ? ["wall_loops", "sparse_infill_density", "enable_support"]
        : ["wall_loops", "sparse_infill_density"]);
  const objectSettingsPending = objects.some(item =>
    Object.keys(item.process_overrides || {}).some(key => !verifiedObjectSettings.has(key))
  );
  // Physical feeder slots are not Orca tool numbers. A single selected
  // feeder may annotate a normal one-filament slice; multiple feeders need
  // separate native palette + printer-changeover verification.
  const assignedSlots = objects.map(item => item.material_slot).filter(Boolean);
  const hasSingleSlot = assignedSlots.length > 0
    && assignedSlots.length === objects.length
    && assignedSlots.every(slot => String(slot.printer_id) === String(printerId)
      && slot.slot_id === assignedSlots[0].slot_id
      && slot.slot_index === assignedSlots[0].slot_index);
  const paintedSlotRefs = objects.flatMap(item => {
    const paint = item.colour_paint;
    if (!paint?.regions?.length || !Array.isArray(paint.palette)) return [];
    return [...new Set(paint.regions.map(region =>
      paint.palette[region.slot]?.slot_id).filter(Boolean))];
  });
  const requiredMultiSlots = [...new Set([
    ...assignedSlots.map(slot => String(slot.slot_id)), ...paintedSlotRefs,
  ])];
  const [activeEngine, activeEngineVersion] = String(engine || "").split(" ");
  const slotWithProfile = slotId => {
    const row = slotFilamentProfiles.find(entry => String(entry.slot_id) === String(slotId));
    return row && filamentProfiles.find(profile => String(profile.id) === String(row.profile_id));
  };
  const compatibleSlotProfile = slotId => {
    const profile = slotWithProfile(slotId);
    // Import approval is optional: the native profile is revalidated during
    // slicing, including ownership, content hash and inherited parents.
    return profile?.kind === "filament" && profile.engine === activeEngine &&
      profile.engine_version === activeEngineVersion &&
      ["candidate", "verified"].includes(profile.status);
  };
  const paintedObjectsWithoutBase = objects.filter(item =>
    (item.colour_paint?.regions?.length || Object.keys(item.colour_paint?.faces || {}).length) &&
    !item.material_slot);
  const baseCandidates = liveMaterials.filter(slot =>
    compatibleSlotProfile(slot.id) &&
    String(slotWithProfile(slot.id)?.id) === String(selectedProfiles?.filament_id));
  // Do not guess when several bays share a native filament preset.
  // The colour of a filament or model alone is not a safe physical tool ID.
  const suggestedBaseSlot = baseCandidates.length === 1 ? baseCandidates[0] : null;
  const incompletePaintSlot = objects.flatMap(item =>
    (item.colour_paint?.regions || []).map(region => item.colour_paint?.palette?.[region.slot]))
    .find(swatch => !swatch?.slot_id || String(swatch.printer_id) !== String(printerId));
  const missingToolProfile = requiredMultiSlots.find(slotId => !compatibleSlotProfile(slotId));
  // The server derives the main filament profile from the selected model's
  // assigned base CFS slot. Setup need not independently match that profile.
  const nativeMultiMaterialBaseReady =
    assignedSlots.length === objects.length &&
    assignedSlots.every(slot => String(slot.printer_id) === String(printerId)) &&
    requiredMultiSlots.length >= 2 &&
    requiredMultiSlots.every(slotId => liveMaterials.some(slot => String(slot.id) === slotId)) &&
    requiredMultiSlots.every(compatibleSlotProfile);
  const crealityTwoStlReady = activeEngine === "crealityprint" &&
    objects.length === 2 && requiredMultiSlots.length === 2 &&
    nativeMultiMaterialBaseReady &&
    objects.every(item =>
      !(item.colour_paint?.regions || []).length &&
      !Object.keys(item.colour_paint?.faces || {}).length &&
      !(item.support_paint?.regions || []).length &&
      !(item.seam_paint?.regions || []).length &&
      !(item.fuzzy_skin_paint?.regions || []).length &&
      !(item.variable_layer_profile?.bands || []).length &&
      !Object.keys(item.process_overrides || {}).length);
  const crealityExpandedShape = activeEngine === "crealityprint" && crealityExpandedPlainPlate(objects);
  const crealityExpandedSettingsBlocked = crealityExpandedShape &&
    flushSettings != null;
  const crealityExpandedReady = crealityExpandedShape && nativeMultiMaterialBaseReady &&
    !crealityExpandedSettingsBlocked;
  const crealityPaintReady = activeEngine === "crealityprint" &&
    objects.length === 1 && requiredMultiSlots.length === 2 &&
    nativeMultiMaterialBaseReady &&
    (objects[0].colour_paint?.regions || []).length > 0 &&
    !Object.keys(objects[0].process_overrides || {}).length &&
    (objects[0].colour_paint?.regions || []).every(region => {
      const swatch = objects[0].colour_paint?.palette?.[region.slot];
      return swatch && String(swatch.printer_id) === String(printerId)
        && requiredMultiSlots.includes(String(swatch.slot_id));
    });
  // Four actual U1 native tool regions passed genuine Snapmaker Orca 2.4.1
  // offline G-code deposition audits. The selected printer profile supplies
  // its real head topology; this is not a global four-filament UI ceiling.
  // Independent native per-model wall/infill controls passed combined T0/T1
  // spatial deposition and reverse-setting audits. Other mixed edits remain gated.
  const snapmakerIndependentLayers = activeEngine === "snapmakerorca" && requiredMultiSlots.length > 1 &&
    new Set(objects.map(item => JSON.stringify((item.variable_layer_profile?.bands || []).map(b =>
      [b.from_mm,b.to_mm,b.layer_mm]).sort((a,b)=>a[0]-b[0])))).size > 1;
  const snapmakerMultiReady = activeEngine === "snapmakerorca" &&
    nativeToolTopology?.topology === "independent_toolheads" &&
    Number.isInteger(nativeToolTopology?.native_tool_count) &&
    objects.length >= 2 && objects.length <= 200 &&
    nativeMultiMaterialBaseReady &&
    requiredMultiSlots.length <= Math.min(nativeToolTopology.native_tool_count, 4) &&
    !flushSettings &&
    objects.every(item =>
      Object.keys(item.process_overrides || {}).every(key =>
        ["wall_loops", "sparse_infill_density", "enable_support"].includes(key)) &&
      !(item.modifier_volumes || []).length &&
      !(item.colour_paint?.regions || []).length &&
      !Object.keys(item.colour_paint?.faces || {}).length);
  // Source-verified official 2.4.1 component-volume importer deposits
  // T0..T3 on one polygon-painted model, not merely in its prime tower.
  // Never infer physical head IDs from bay indices or colour swatches.
  const snapmakerPaintReady = activeEngine==="snapmakerorca" &&
    nativeToolTopology?.topology==="independent_toolheads" &&
    Number.isInteger(nativeToolTopology?.native_tool_count) &&
    objects.length>=1 && objects.length<=200 && nativeMultiMaterialBaseReady &&
    requiredMultiSlots.length<=Math.min(nativeToolTopology.native_tool_count,4) &&
    !flushSettings && objects.some(object => object.colour_paint?.regions?.length) &&
    objects.every(object => {
      const volumes = object.modifier_volumes || [];
      const volumeReady = !volumes.length || (objects.length <= 200 &&
        volumes.every(volume => volume.coordinate_space === "world"));
      return volumeReady && !Object.keys(object.colour_paint?.faces || {}).length &&
        Object.keys(object.process_overrides || {}).every(key => ["wall_loops", "sparse_infill_density", "enable_support"].includes(key)) &&
        (object.colour_paint?.regions || []).every(region => {
          const swatch = object.colour_paint.palette?.[region.slot];
          return swatch && String(swatch.printer_id) === String(printerId) &&
            requiredMultiSlots.includes(String(swatch.slot_id));
        });
    });
  // An actual 2.0.0.7 native A/B changed only the second painted model's
  // sparse infill. Do not let this waive the separate layer/support gates.
  const anycubicObjectInfillReady = activeEngine === "anycubicslicernext" &&
    activeEngineVersion === "2.0.0.7" && objects.length === 2 &&
    !Object.keys(objects[0].process_overrides || {}).length &&
    Object.keys(objects[1].process_overrides || {}).length === 1 &&
    Object.prototype.hasOwnProperty.call(
      objects[1].process_overrides || {}, "sparse_infill_density") &&
    typeof objects[1].process_overrides.sparse_infill_density === "number" &&
    Number.isFinite(objects[1].process_overrides.sparse_infill_density) &&
    objects[1].process_overrides.sparse_infill_density >= 0 &&
    objects[1].process_overrides.sparse_infill_density <= 100 &&
    objects.every(item => !(item.variable_layer_profile?.bands || []).length &&
      !(item.support_paint?.regions || []).length && !item.modifier_volumes?.length);
  // Anycubic's reviewed offline palette is logical, not physical ACE routing.
  const anycubicIndependentLayers = activeEngine === "anycubicslicernext" &&
    objects.length === 2 && anycubicIndependentLayerSchedules(objects);
  // The pinned 2.0.0.7 native research CLI now proved both T0/T1 on a
  // coloured source and either a regional infill differential or a wholly
  // empty native negative cutter. Backend and worker revalidate the signed
  // source, exact tool binding, and output independently.
  const anycubicPaintedRegionReady = activeEngine === "anycubicslicernext" &&
    activeEngineVersion === "2.0.0.7" && objects.length === 1 &&
    requiredMultiSlots.length === 2 &&
    (objects[0].colour_paint?.regions || []).length > 0 &&
    !Object.keys(objects[0].process_overrides || {}).length &&
    !(objects[0].variable_layer_profile?.bands || []).length &&
    ["support_paint", "seam_paint", "fuzzy_skin_paint"].every(
      field => !(objects[0][field]?.regions || []).length) &&
    !processOverrides?.flush_volumes_matrix &&
    !flushSettings &&
    !primeTower &&
    (objects[0].modifier_volumes || []).length === 1 &&
    (() => {
      const region = objects[0].modifier_volumes[0];
      const keys = Object.keys(region?.settings || {});
      return region?.coordinate_space === "world" &&
        ((region?.kind === "negative" && keys.length === 0) ||
         ((region?.kind || "modifier") === "modifier" && keys.length === 1 &&
          keys[0] === "sparse_infill_density"));
    })();
  const anycubicIndependentSupportReady = anycubicIndependentSupportQualified &&
    requiredMultiSlots.length === 4 &&
    objects.length === 2 && objects.some(item => item.support_paint?.regions?.length) &&
    objects.every(item => item.colour_paint?.version === 2 && item.colour_paint?.regions?.length &&
      (!item.support_paint?.regions?.length || (item.support_paint.version === 2 &&
        item.support_paint.regions.length === 1 && item.support_paint.regions.every(region => region.slot === 0))) &&
      !item.seam_paint?.regions?.length && !item.fuzzy_skin_paint?.regions?.length &&
      !item.variable_layer_profile?.bands?.length && !item.modifier_volumes?.length &&
      !item.negative_volumes?.length && !Object.keys(item.process_overrides || {}).length &&
      Math.abs(Number(item.rotation_deg || 0)) < .000001 &&
      Math.abs(Number(item.z_mm || 0)) < .000001 &&
      Math.abs(Number(item.scale_percent ?? 100) - 100) < .000001 &&
      (item.scale_xyz_percent || [100, 100, 100]).every(v => Math.abs(Number(v) - 100) < .000001) &&
      (item.rotation_xyz_deg || [0, 0]).every(v => Math.abs(Number(v)) < .000001));
  const anycubicTowerFlushShape = anycubicTowerFlushQualified &&
    requiredMultiSlots.length === 2 && objects.length === 2 &&
    objects.every(item => !item.modifier_volumes?.length && !item.negative_volumes?.length &&
      !Object.keys(item.process_overrides || {}).length && !item.variable_layer_profile?.bands?.length &&
      ["colour_paint", "seam_paint", "support_paint", "fuzzy_skin_paint"].every(key =>
        !item[key]?.regions?.length && !Object.keys(item[key]?.faces || {}).length));
  const anycubicTowerFlushReady = anycubicTowerFlushShape &&
    flushSettings?.prime_tower === "enabled" && Number.isFinite(flushSettings.multiplier) &&
    Number(processOverrides.prime_tower_width ?? nativeProcessFields.prime_tower_width?.current) === 60 &&
    String(processOverrides.enable_prime_tower ?? "1") !== "0" &&
    ["flush_into_support", "flush_into_infill", "flush_into_objects"].every(key =>
      String(processOverrides[key] ?? nativeProcessFields[key]?.current ?? "0") === "0") &&
    flushSettings.transitions?.length === 2 && requiredMultiSlots.every(from =>
      requiredMultiSlots.filter(to => to !== from).every(to => flushSettings.transitions.some(row =>
        row.from_slot_id === from && row.to_slot_id === to &&
        row.volume_mm3 * flushSettings.multiplier >= 80 && row.volume_mm3 * flushSettings.multiplier <= 260)));
  const anycubicMultiReady = activeEngine === "anycubicslicernext" &&
    anycubicNative3mfQualified &&
    nativeMultiMaterialBaseReady && (requiredMultiSlots.length <= 4 ||
      (anycubicExpandedMaterialsQualified && requiredMultiSlots.length <= (anycubicFullMaterialsQualified ? 16 : 8) &&
        objects.every(item => !item.modifier_volumes?.length &&
          !Object.keys(item.process_overrides || {}).length &&
          !item.colour_paint?.regions?.length && !Object.keys(item.colour_paint?.faces || {}).length &&
          !item.support_paint?.regions?.length && !item.seam_paint?.regions?.length &&
          !item.fuzzy_skin_paint?.regions?.length && !item.variable_layer_profile?.bands?.length))) &&
    objects.length >= 1 && objects.length <= (anycubicFullMaterialsQualified && requiredMultiSlots.length > 8 ? 16 : 12) && (!flushSettings || anycubicTowerFlushReady) &&
    objects.every(item => (!item.modifier_volumes?.length || anycubicPaintedRegionReady) &&
      !Object.keys(item.colour_paint?.faces || {}).length &&
      (item.colour_paint?.regions || []).every(region => {
        const swatch = item.colour_paint?.palette?.[region.slot];
        return swatch && String(swatch.printer_id) === String(printerId) &&
          requiredMultiSlots.includes(String(swatch.slot_id));
      })) &&
    (objects.length === 1 || anycubicIndependentSupportReady || !objects.some(item =>
      item.support_paint?.regions?.length || item.seam_paint?.regions?.length ||
      item.fuzzy_skin_paint?.regions?.length || item.variable_layer_profile?.bands?.length) ||
      (anycubicNative3mfQualified &&
        objects.length === 2 && objects.every(item =>
        item.colour_paint?.regions?.length && !item.support_paint?.regions?.length &&
        (!Object.keys(item.process_overrides || {}).length || anycubicObjectInfillReady)) &&
        (!anycubicIndependentLayers ||
         String(processOverrides.enable_prime_tower ?? "") === "0")));
  const elegooCanvasSlotCountSupported = (
    [2, 4].includes(requiredMultiSlots.length) && objects.length === requiredMultiSlots.length
  ) || (objects.length === 4 && requiredMultiSlots.length === 3);
  const elegooPlainCanvasReady = activeEngine === "elegooslicer" &&
    activeEngineVersion === "1.5.3.5" && nativeToolTopology?.qualified_plain_canvas_plate === true &&
    nativeMultiMaterialBaseReady && elegooCanvasSlotCountSupported &&
    flushSettings == null && primeTower == null && objects.every(item =>
      !item.modifier_volumes?.length && !item.negative_volumes?.length &&
      !item.variable_layer_profile?.bands?.length &&
      !Object.keys(item.process_overrides || {}).length &&
      ["colour_paint", "support_paint", "seam_paint", "fuzzy_skin_paint"].every(key =>
        !item[key]?.regions?.length && !Object.keys(item[key]?.faces || {}).length));
  const multiMaterialReadyForExport = elegooPlainCanvasReady || anycubicMultiReady || snapmakerMultiReady || snapmakerPaintReady ||
    activeEngine === "orcaslicer"
    && assignedSlots.length === objects.length
    && assignedSlots.every(slot => String(slot.printer_id) === String(printerId))
    && requiredMultiSlots.length >= 2
    && requiredMultiSlots.every(slotId => liveMaterials.some(slot => String(slot.id) === slotId))
    && requiredMultiSlots.every(compatibleSlotProfile)
    && objects.every(item => (item.colour_paint?.regions || []).every(region => {
      const swatch = item.colour_paint?.palette?.[region.slot];
      return swatch && String(swatch.printer_id) === String(printerId)
        && requiredMultiSlots.includes(String(swatch.slot_id));
    }));
  // The server inherits the explicitly assigned native filament for a
  // single-slot slice; it need not match the main profile shown in Setup.
  // An unrelated or missing native slot profile is still unsafe.
  // Other loaded slots may have saved native presets without participating
  // in this particular slice. Only the assigned slot selects the one native
  // logical filament. Multiple model-assigned slots remain blocked.
  const activeSlotProfiles = slotFilamentProfiles.filter(row =>
    row.slot_id === assignedSlots[0]?.slot_id);
  // A physical slot assignment must have an explicitly selected native
  // filament preset. Never silently use the main PLA/other material preset.
  const singleSlotProfileMatches = activeSlotProfiles.length === 1
    && filamentProfiles.some(profile =>
      String(profile.id) === String(activeSlotProfiles[0].profile_id)
      && profile.kind === "filament"
      && profile.engine === String(engine).split(" ")[0]
      && profile.engine_version === String(engine).split(" ").slice(1).join(" "));
  // Only model/paint-assigned slots participate. A loaded but unused CFS
  // bay requires no native preset and must never disable Slice.
  const materialRoutingPending = requiredMultiSlots.length > 1
    ? !(multiMaterialReadyForExport || crealityTwoStlReady || crealityPaintReady || crealityExpandedReady)
    : assignedSlots.length > 0 ? !(hasSingleSlot && singleSlotProfileMatches) : false;
  const prusaPaintedSlots=[...new Set(objects.flatMap(object=>
    object.colour_paint?.regions?.map(region=>region.slot)||[]))];
  const prusaSinglePaint=activeEngine==="prusaslicer" && objects.length===1 &&
    prusaPaintedSlots.length>=1 &&
    (["mmu","xl","indx"].includes(prusaNativeTools?.mode) &&
     (prusaPaintedSlots.length<=2 ||
      (prusaNativeTools?.mode==="xl" &&
       prusaNativeTools?.tool_count===5 &&
       prusaPaintedSlots.length===4))) &&
    prusaNativeTools?.model_tools?.length===1 &&
    prusaNativeTools.model_tools[0].instance_id===objects[0].instance_id &&
    prusaNativeTools.model_tools[0].tool===1 &&
    prusaNativeTools?.colour_tools?.length===prusaPaintedSlots.length &&
    prusaPaintedSlots.every(slot=>prusaNativeTools.colour_tools.some(row=>
      row.slot===slot && row.tool>=2 && row.tool<=Math.min(prusaNativeTools.tool_count,8))) &&
    new Set(prusaNativeTools.colour_tools.map(row=>row.tool)).size===
      prusaPaintedSlots.length;
  const prusaMultiPaint=activeEngine==="prusaslicer" &&
    objects.length>=2 && objects.length<=200 && ["mmu","xl","indx"].includes(prusaNativeTools?.mode) &&
    objects.some(object=>object.colour_paint?.regions?.length) &&
    prusaPaintedSlots.length>=1 && prusaPaintedSlots.length<prusaNativeTools.tool_count &&
    prusaNativeTools?.model_tools?.length===objects.length &&
    objects.every(object=>prusaNativeTools.model_tools.some(row=>
      row.instance_id===object.instance_id &&
      (object.colour_paint?.regions?.length || prusaNativeTools.mode==="mmu"
        ? row.tool===1
        : Number.isInteger(row.tool) && row.tool>=1 &&
          row.tool<=prusaNativeTools.tool_count))) &&
    prusaNativeTools?.colour_tools?.length===prusaPaintedSlots.length &&
    new Set(prusaNativeTools.colour_tools.map(row=>row.tool)).size===prusaPaintedSlots.length &&
    prusaPaintedSlots.every(slot=>Number.isInteger(slot) &&
      prusaNativeTools.colour_tools.some(row=>row.slot===slot &&
        Number.isInteger(row.tool) && row.tool>=2 && row.tool<=prusaNativeTools.tool_count));
  // Semantic paint is model-local. Each mixed MMU source must preserve a
  // complete T1 colour wall and own its independently signed support/seam/
  // fuzzy patches; the native worker verifies the actual deposited G-code.
  const prusaNativeSemanticReady=object=>
    (prusaSinglePaint || prusaMultiPaint) &&
    prusaNativeTools?.mode==="mmu" &&
    !!object.colour_paint?.regions?.length &&
    new Set(object.colour_paint.regions.map(region=>region.slot)).size===1 &&
    prusaNativeTools?.colour_tools?.some(row=>
      row.slot===object.colour_paint.regions[0].slot && row.tool===2) &&
    !object.modifier_volumes?.length &&
    !object.variable_layer_profile?.bands?.length;
  const prusaProfileMode = prusaProfileTopology?.kind==="single_nozzle_changer" ? "mmu"
    : prusaProfileTopology?.kind==="indx" ? "indx"
    : prusaProfileTopology?.kind==="independent_tools" ? "xl" : null;
  const prusaTopologyMatches = !!prusaProfileTopology && (
    prusaNativeTools?.tool_count===prusaProfileTopology.logical_tool_count &&
    !!prusaProfileMode && prusaNativeTools.mode===prusaProfileMode);
  const prusaNativeReady = activeEngine === "prusaslicer" && prusaNativeTools != null &&
    prusaTopologyMatches &&
    prusaNativeTools.version===1 && prusaNativeTools.filament_profile_ids?.length===prusaNativeTools.tool_count &&
    prusaNativeTools.filament_profile_ids.every(id=>filamentProfiles.some(profile=>
      String(profile.id)===String(id) && profile.engine==="prusaslicer" &&
      profile.engine_version===activeEngineVersion && profile.kind==="filament")) &&
    prusaNativeTools.filament_profile_ids.includes(selectedProfiles?.filament_id) &&
    ((objects.length>=2 && objects.length<=200) || prusaSinglePaint) &&
    prusaNativeTools.model_tools?.length===objects.length &&
    objects.every(object=>prusaNativeTools.model_tools?.some(row=>row.instance_id===object.instance_id)) &&
    (prusaSinglePaint || prusaMultiPaint ||
      new Set(prusaNativeTools.model_tools.map(row=>row.tool)).size>=2) &&
    !objects.some(object=>object.material_slot ||
      (object.process_overrides != null &&
        (typeof object.process_overrides !== "object" ||
         Array.isArray(object.process_overrides) ||
         Object.keys(object.process_overrides).some(key=>
           !["wall_loops","sparse_infill_density",
             "top_shell_layers","bottom_shell_layers",
             "outer_wall_speed","inner_wall_speed",
             "sparse_infill_speed","top_surface_speed",
             "internal_solid_infill_speed","gap_infill_speed","bridge_speed"].includes(key)))) ||
      (prusaMultiPaint && !object.colour_paint?.regions?.length &&
        object.modifier_volumes?.length &&
        !(prusaNativeTools?.mode!=="mmu" &&
          ((object.modifier_volumes.length===1 &&
            ["box","cone","cylinder","disc","sphere","torus"].includes(
              object.modifier_volumes[0]?.shape) &&
            ((object.modifier_volumes[0]?.kind==="modifier" &&
              Object.keys(object.modifier_volumes[0]?.settings||{}).length===1 &&
              Object.hasOwn(object.modifier_volumes[0]?.settings||{},
                            "sparse_infill_density")) ||
             (object.modifier_volumes[0]?.kind==="negative" &&
              Object.keys(object.modifier_volumes[0]?.settings||{}).length===0))) ||
           (object.modifier_volumes.length===2 &&
            object.modifier_volumes[0]?.kind==="modifier" &&
            object.modifier_volumes[0]?.shape==="box" &&
            object.modifier_volumes[0]?.coordinate_space==="world" &&
            Object.keys(object.modifier_volumes[0]?.settings||{}).length===1 &&
            Object.hasOwn(object.modifier_volumes[0]?.settings||{},
                          "sparse_infill_density") &&
            object.modifier_volumes[1]?.kind==="negative" &&
            object.modifier_volumes[1]?.shape==="box" &&
            object.modifier_volumes[1]?.coordinate_space==="world" &&
            Object.keys(object.modifier_volumes[1]?.settings||{}).length===0)))) ||
      (prusaMultiPaint && object.modifier_volumes?.length &&
        !((object.modifier_volumes.length===1 &&
          ["box","cone","cylinder","disc","sphere","torus"].includes(
            object.modifier_volumes[0]?.shape) &&
          ((object.modifier_volumes[0]?.kind==="modifier" &&
            Object.keys(object.modifier_volumes[0]?.settings||{}).length===1 &&
            Object.hasOwn(object.modifier_volumes[0]?.settings||{},
                          "sparse_infill_density")) ||
           (object.modifier_volumes[0]?.kind==="negative" &&
            Object.keys(object.modifier_volumes[0]?.settings||{}).length===0))) ||
         (object.modifier_volumes.length===2 &&
           (!object.colour_paint?.regions?.length
             ? ["xl","indx"].includes(prusaNativeTools?.mode)
             : (prusaNativeTools?.mode==="mmu" ||
                (prusaNativeTools?.mode==="xl" &&
                 prusaNativeTools?.tool_count===5))) &&
           object.modifier_volumes[0]?.kind==="modifier" &&
           object.modifier_volumes[0]?.shape==="box" &&
           object.modifier_volumes[0]?.coordinate_space==="world" &&
           Object.keys(object.modifier_volumes[0]?.settings||{}).length===1 &&
           Object.hasOwn(object.modifier_volumes[0]?.settings||{},
                         "sparse_infill_density") &&
           object.modifier_volumes[1]?.kind==="negative" &&
           object.modifier_volumes[1]?.shape==="box" &&
           object.modifier_volumes[1]?.coordinate_space==="world" &&
           Object.keys(object.modifier_volumes[1]?.settings||{}).length===0))) ||
      object.negative_volumes?.length ||
      (object.variable_layer_profile?.bands?.length &&
        prusaNativeTools?.mode==="mmu") ||
      (prusaSinglePaint && object.variable_layer_profile?.bands?.length &&
        !(["xl","indx"].includes(prusaNativeTools?.mode) &&
          prusaPaintedSlots.length===1 &&
          (!object.modifier_volumes?.length ||
            (prusaNativeTools?.mode==="xl" &&
             prusaNativeTools?.tool_count===5 &&
             prusaNativeTools?.colour_tools?.[0]?.tool===2 &&
             object.modifier_volumes?.length===2 &&
             object.modifier_volumes[0]?.kind==="modifier" &&
             object.modifier_volumes[0]?.shape==="box" &&
             object.modifier_volumes[1]?.kind==="negative" &&
             object.modifier_volumes[1]?.shape==="box")) &&
          !object.support_paint?.regions?.length &&
          !object.seam_paint?.regions?.length &&
          !object.fuzzy_skin_paint?.regions?.length)) ||
      (prusaSinglePaint && object.modifier_volumes?.length &&
        !((object.modifier_volumes.length===1 &&
            object.modifier_volumes[0]?.shape==="box" &&
            object.modifier_volumes[0]?.kind==="modifier" &&
            Object.keys(object.modifier_volumes[0]?.settings||{}).length===1 &&
            Object.hasOwn(object.modifier_volumes[0]?.settings||{},
                          "sparse_infill_density")) ||
          (prusaNativeTools?.mode==="mmu" &&
            prusaNativeTools?.colour_tools?.length===1 &&
            prusaNativeTools.colour_tools[0]?.tool===2 &&
            object.modifier_volumes.length===1 &&
            ["box","cone","cylinder","disc","sphere","torus"]
              .includes(object.modifier_volumes[0]?.shape) &&
            ((object.modifier_volumes[0]?.kind==="modifier" &&
              Object.keys(object.modifier_volumes[0]?.settings||{}).length===1 &&
              Object.hasOwn(object.modifier_volumes[0]?.settings||{},
                            "sparse_infill_density")) ||
             (object.modifier_volumes[0]?.kind==="negative" &&
              Object.keys(object.modifier_volumes[0]?.settings||{}).length===0))) ||
          ((prusaNativeTools?.mode==="mmu" ||
             (prusaNativeTools?.mode==="xl" &&
              prusaNativeTools?.tool_count===5 &&
              prusaPaintedSlots.length===1 &&
              prusaNativeTools?.colour_tools?.[0]?.tool===2)) &&
            object.modifier_volumes.length===2 &&
            object.modifier_volumes[0]?.kind==="modifier" &&
            object.modifier_volumes[0]?.shape==="box" &&
            object.modifier_volumes[0]?.coordinate_space==="world" &&
            Object.keys(object.modifier_volumes[0]?.settings||{}).length===1 &&
            Object.hasOwn(object.modifier_volumes[0]?.settings||{},
                          "sparse_infill_density") &&
            object.modifier_volumes[1]?.kind==="negative" &&
            object.modifier_volumes[1]?.shape==="box" &&
            object.modifier_volumes[1]?.coordinate_space==="world" &&
            Object.keys(object.modifier_volumes[1]?.settings||{}).length===0))) ||
      (object.support_paint?.regions?.length &&
        !(prusaNativeSemanticReady(object) &&
          object.support_paint.regions.length===1 &&
          object.support_paint.regions[0]?.slot===0)) ||
      (object.seam_paint?.regions?.length &&
        !prusaNativeSemanticReady(object)) ||
      (object.fuzzy_skin_paint?.regions?.length &&
        !prusaNativeSemanticReady(object)) ||
      (object.colour_paint?.regions?.length &&
        !(prusaSinglePaint || prusaMultiPaint))) &&
    Object.keys(processOverrides||{}).every(key=>[
      "layer_height","wall_loops","top_shell_layers",
      "bottom_shell_layers","sparse_infill_density",
      "outer_wall_speed",
      "inner_wall_speed","sparse_infill_speed",
      "travel_speed","top_surface_speed",
      "brim_width","skirt_loops",
      "initial_layer_speed","initial_layer_infill_speed",
      "internal_solid_infill_speed","gap_infill_speed","bridge_speed",
      "support_speed","support_interface_speed",
      "support_interface_top_layers","support_threshold_angle",
      "skirt_distance","skirt_height","resolution",
      "elefant_foot_compensation",
      "initial_layer_print_height","line_width",
      "outer_wall_line_width","inner_wall_line_width",
      "top_surface_line_width","initial_layer_line_width",
      "sparse_infill_line_width","support_line_width"
    ].includes(key)) && !flushSettings &&
    (["xl","indx"].includes(prusaNativeTools.mode) && !primeTower ||
      prusaNativeTools.mode==="mmu" && !!primeTower &&
      prusaNativeTools.purge_matrix?.every((row,i)=>row.every((volume,j)=>
        i===j || volume!=null&&volume>=1&&volume<=1000)));
  const prusaMaterialRoutingPending = prusaNativeTools && activeEngine==="prusaslicer"
    ? !prusaNativeReady : materialRoutingPending;

  const projectRoutingPending = plates.some(plate =>
    (plate.objects || []).some(item => item.material_slot != null)
  ) || slotFilamentProfiles.length > 0;
  // Creality's additional surface tools are experimental and currently
  // require the same one-model/two-filament painted CFS route.
  const crealityExperimentalPaint = activeEngine === "crealityprint" &&
    objects.some(item =>
      (item.support_paint?.regions || []).length ||
      (item.seam_paint?.regions || []).length ||
      (item.fuzzy_skin_paint?.regions || []).length ||
      (item.variable_layer_profile?.bands || []).length);
  const crealityExperimentalPaintReason = crealityExperimentalPaint && !crealityPaintReady
    ? "Creality experimental painting currently requires one colour-painted model with two assigned native CFS filament profiles; single-colour and two-model projects can save these edits but cannot slice them yet."
    : "";
  const paintedNativeReady = snapmakerPaintReady || (multiMaterialReadyForExport && activeEngine !== "snapmakerorca") || crealityPaintReady ||
    (activeEngine==="prusaslicer" &&
      (prusaSinglePaint || prusaMultiPaint) && prusaNativeReady);
  const hasPaintedColours = usedNativeFeatures([{objects}]).includes("colour_paint");
  const paintingRoutingNotice = hasPaintedColours && !paintedNativeReady
    ? activeEngine === "prusaslicer"
      ? "Prusa native colour painting needs a selected MMU or XL printer profile, an owned filament preset for each reported tool, an exact painted-swatch mapping and qualified native paint geometry. Check Prusa native tools."
      : activeEngine === "anycubicslicernext"
      ? "Anycubic native colour painting needs two to four assigned logical material tools, an official native preset for each, and a qualifying owned 3MF source. Four-colour and supported seam/fuzzy/layer combinations have software G-code evidence; two independently two-colour models with manual enforcer patches have scoped offline evidence on 2.0.0.7; other support combinations and physical ACE feeder mapping remain separate."
      : !(activeEngine === "orcaslicer") && activeEngine !== "crealityprint"
      ? "Native multi-colour slicing is not verified for this engine and version."
      : paintedObjectsWithoutBase.length
        ? "The loaded CFS slots have profiles, but the painted model has no base filament slot. Assign its base filament; this is separate from choosing native profiles for loaded slots."
        : incompletePaintSlot
          ? "One painted colour is a preview-only swatch. Link it to a loaded CFS slot in Colour painting."
          : missingToolProfile
            ? "A painted or base filament slot is missing a compatible Orca native profile. Select its Profile above."
            : requiredMultiSlots.length < 2
              ? "At least two different filament slots are needed for native multi-colour slicing."
              : "The saved model and painted slot assignments need checking before native multi-colour slicing."
    : "";
  const incompatibleEdits = usedNativeFeatures([{objects}]).filter(
    key => key !== "colour_paint" &&
      !["verified","test_only"].includes(engineCapabilities[key]?.status));
  const nativeEditReason = incompatibleEdits.length
    ? "Native export not yet verified for " + incompatibleEdits.map(key=>FEATURE_NAMES[key]).join(", ") +
      ". The project is preserved; choose an engine with verified native support before slicing."
    : "";
  const prusaUnsupportedObjectKeys = activeEngine==="prusaslicer" &&
    prusaNativeTools ? objects.flatMap(object=>
      Object.keys(object.process_overrides||{}).filter(key=>
        !["wall_loops","sparse_infill_density",
          "top_shell_layers","bottom_shell_layers",
             "outer_wall_speed","inner_wall_speed",
             "sparse_infill_speed","top_surface_speed",
             "internal_solid_infill_speed","gap_infill_speed","bridge_speed"].includes(key))) : [];
  const prusaUnsupportedGlobalKeys = activeEngine==="prusaslicer" &&
    prusaNativeTools ? Object.keys(processOverrides||{}).filter(key=>![
      "layer_height","wall_loops","top_shell_layers",
      "bottom_shell_layers","sparse_infill_density",
      "outer_wall_speed",
      "inner_wall_speed","sparse_infill_speed",
      "travel_speed","top_surface_speed",
      "brim_width","skirt_loops",
      "initial_layer_speed","initial_layer_infill_speed",
      "internal_solid_infill_speed","gap_infill_speed","bridge_speed",
      "support_speed","support_interface_speed",
      "support_interface_top_layers","support_threshold_angle",
      "skirt_distance","skirt_height","resolution",
      "elefant_foot_compensation",
      "initial_layer_print_height","line_width",
      "outer_wall_line_width","inner_wall_line_width",
      "top_surface_line_width","initial_layer_line_width",
      "sparse_infill_line_width","support_line_width"
    ].includes(key)) : [];
  const prusaNativeBlockReason = activeEngine==="prusaslicer" &&
    prusaNativeTools && !prusaNativeReady
      ? !prusaTopologyMatches
        ? !prusaProfileTopology
          ? "The selected Prusa printer profile topology has not been inspected yet. Select an imported native printer profile and wait for its verified tool count before slicing."
          : "The selected Prusa printer profile reports " +
            prusaProfileTopology.logical_tool_count + " native tools (" +
            String(prusaProfileTopology.kind || "unknown").replaceAll("_", " ") +
            "), which does not match this draft. Use Match native printer profile in the materials panel."
        : prusaUnsupportedObjectKeys.length
        ? "Prusa MMU/XL/INDX maps Object walls, shells, infill density and native perimeter/infill/top-surface speeds. Unsupported Object keys: " +
          [...new Set(prusaUnsupportedObjectKeys)].join(", ") +
          ". Restore those settings or save the draft."
        : prusaUnsupportedGlobalKeys.length
        ? "Prusa MMU/XL/INDX native slicing cannot apply these global settings yet: " +
          prusaUnsupportedGlobalKeys.join(", ") +
          ". Restore them to the imported native process defaults or save this draft."
        : prusaMmuVariableLayersUnsupported &&
          objects.some(row=>row.variable_layer_profile?.bands?.length)
        ? prusaMmuVariableLayersReason +
          " Remove the existing layer bands from this draft before slicing."
        : objects.some(row=>row.material_slot)
        ? "Prusa virtual tools use native extruder assignments from the selected printer profile, not physical filament bays. Clear the models' physical slot assignments."
        : (objects.length<2 || objects.length>200) && !prusaSinglePaint
        ? "Prusa MMU/XL/INDX requires two to 200 tool-assigned models, or one qualified painted MMU/XL model with T0 base."
        : "Complete the Prusa native tool editor, assign all model tools and owned filament presets, and specify an MMU tower and purge matrix when required."
      : "";
  const crealityImportedMaterialLimit = activeEngine === "crealityprint" &&
    requiredMultiSlots.length > 1 && (objects.length > 2 || requiredMultiSlots.length > 2) && !crealityExpandedShape
    ? `This plate uses ${objects.length} models and ${requiredMultiSlots.length} assigned filaments. Expanded Creality slicing needs plain parts with assignments to a qualified set of 3–16 loaded filaments. Parts can share a filament.`
    : "";
  const elegooRuntimeUnavailable = activeEngine === "elegooslicer" &&
    nativeToolTopology?.native_runtime_unavailable === true;
  const stockBlockReason = stockPrusa3 ? stockSliceBlock({objects,plates,plateVolumes,primeTower,
    flushSettings,slotFilamentProfiles,prusaNativeTools,processOverrides}) : "";
  const sliceBlockReason = draftBlockReason ||
    stockBlockReason ||
    (elegooRuntimeUnavailable ? nativeToolTopology.reason : "") ||
    bedBlockReason ||
    prusaNativeBlockReason ||
    crealityImportedMaterialLimit ||
    (crealityExpandedSettingsBlocked ? "Expanded Creality preview uses native flushing. Reset custom flushing before slicing." : "") ||
    paintingRoutingNotice ||
    crealityExperimentalPaintReason ||
    nativeEditReason ||
    (!activePlateReady ? "Select a plate containing models to slice." : "") ||
    (conflictsBlockSlice ? "Resolve build-plate conflicts or wait for models to finish loading before slicing." : "") ||
    (activeEngine === "anycubicslicernext" && requiredMultiSlots.length > 1 && !anycubicNative3mfQualified
      ? "The active Anycubic installation has no verified native 3MF qualification. Check the installed version in Engine Manager before changing profiles."
      : "") ||
    (activeEngine === "anycubicslicernext" && flushSettings != null && !anycubicTowerFlushReady ? "Anycubic manual purge needs an exact reviewed runtime, two plain assigned models, a 60 mm tower, an explicit multiplier and both effective directional volumes of 80–260 mm³." : "") ||
    (activeEngine === "snapmakerorca" && flushSettings != null ? "Clear the shared-nozzle flushing settings for Snapmaker independent toolheads." : "") ||
    (flushSettings != null && !(multiMaterialReadyForExport || crealityTwoStlReady || crealityPaintReady) ? "Custom flushing requires at least two assigned filaments with matching native profiles. Configure the loaded slot profiles before slicing." : "") ||
    (activeEngine === "elegooslicer" && requiredMultiSlots.length > 1 && !elegooPlainCanvasReady &&
      nativeToolTopology?.status === "unavailable" ? nativeToolTopology.reason : "") ||
    (activeEngine === "elegooslicer" && nativeToolTopology?.qualified_plain_canvas_plate === true &&
      requiredMultiSlots.length > 1 && !elegooCanvasSlotCountSupported
      ? `This plate has ${objects.length} parts and uses ${requiredMultiSlots.length} distinct filament slots. MakerVault’s Elegoo CANVAS slicing supports two plain parts using two slots, or four plain parts using three or four slots.`
      : "") ||
    (prusaMaterialRoutingPending ? (missingToolProfile
      ? "An assigned model uses a CFS slot without a matching native filament preset. Set its Profile before slicing."
      : "This plate has multiple assigned materials but its selected engine or model edits are not supported for native slicing.")
      : objectSettingsPending
      ? "Some Object settings are not yet verified for slicing. Wall loops and sparse infill density are supported; other Object overrides can be saved in drafts but cannot be sliced yet."
      : !workerConfigured
        ? "The selected slicing engine is not available in the verified worker. Check engine installations or choose an installed engine."
        : "");
  useEffect(() => {
    if (!settingsExpanded) return undefined;
    const closeOnEscape = event => {
      if (event.key === "Escape") setSettingsExpanded(false);
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [settingsExpanded]);

  // Match the scroll limit to the actual adjacent visual build-plate panel.
  // Responsive changes and expandable model controls can alter its height.
  useEffect(() => {
    const scene = editorRef.current;
    if (!scene) return undefined;
    const updateHeight = () => {
      const measured = Math.round(scene.getBoundingClientRect().height);
      if (measured > 0) setSceneHeight(previous => previous === measured ? previous : measured);
    };
    updateHeight();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", updateHeight);
      return () => window.removeEventListener("resize", updateHeight);
    }
    const observer = new ResizeObserver(updateHeight);
    observer.observe(scene);
    return () => observer.disconnect();
  }, []);

  const settingsScopeNavigation = (
    <div className="slicerPrepareScopes" role="group" aria-label="Setting scope">
          <button type="button" className={scope === "global" ? "selected" : ""}
            aria-pressed={scope === "global"} onClick={() => setScope("global")}>Global</button>
          <button type="button" className={scope === "objects" ? "selected" : ""}
            aria-pressed={scope === "objects"} onClick={() => setScope("objects")}>Object</button>
        </div>
  );
  const expandSettingsAction = (
    <button className="slicerExpandSettingsAction" type="button"
            aria-haspopup="dialog" aria-expanded={settingsExpanded}
            onClick={() => setSettingsExpanded(current => !current)}>
            {settingsExpanded ? "Close expanded settings" : "Expand settings"}
          </button>
  );
  const settingsCategories = (
    <nav aria-label="Process settings groups">
          {GROUPS.map(([name, icon]) => <button key={name} type="button"
            className={group === name ? "selected" : ""}
            onClick={() => setGroup(name)}><SlicerUiIcon name={icon} size={16} /><span>{name}</span></button>)}
        </nav>
  );
  const settingsPanel = curaPreviewMode ? (
    <aside id="slicer-prepare-settings" className={"slicerPrepareSettings" + (settingsExpanded ? " slicerPrepareSettingsExpanded" : "")} aria-label="Signed Cura profiles">
      <div className="slicerSettingsPanelHeader"><div><h4>Print settings</h4>
        <small>Settings change only this draft. The original profile is unchanged.</small></div></div>
      <div className="slicerProcessQuickSelect">
        <strong>Quality</strong><span>{curaPreviewMode.qualityLabel}</span>
        {curaPreviewMode.nozzle && <><strong>Signed nozzle</strong><span>{curaPreviewMode.nozzle.diameter_mm} mm</span></>}
        {curaPreviewMode.nozzle?.plain_only && <small>
          This nozzle is verified for plain plates with Cura's default adhesion. Painting and other optional edits
          have not been qualified with this nozzle profile.
        </small>}
        <strong>{curaDual ? "T0 material" : "Material"}</strong><span>{curaPreviewMode.materialLabel}</span>
        {curaDual && <><strong>T1 material</strong><span>{curaPreviewMode.material2Label}</span></>}
        <small>Edits for other slicer engines do not apply here.</small>
      </div>
      {settingsScopeNavigation}
      {settingsCategories}
      <h4>{group}</h4>
      <div className="slicerSettingsSearchRow">{expandSettingsAction}</div>
      <section aria-label={group + " native process controls"} className="slicerNativeSettingsFields">
      <div className="slicerNativeSettingSection slicerStackedProcessFields">
        {!editingObject && <>
        {group === "Supports" && <>
        {curaColourActive && curaPreviewMode.brushModes?.includes("support") && <small>
          For colour and support together, use the same material profile on T0 and T1. Supports use T0. {(objects.length > 1
            ? curaPreviewMode.colourPairSupportTower : curaPreviewMode.colourSupportTower)
            ? "An optional prime tower must clear the models and supports." : "Leave the prime tower off."}
        </small>}
        {curaPreviewMode.brushModes?.includes("support") &&
          objects.some(item => item.support_paint?.regions?.length) && <label>
            <input type="checkbox" checked={curaPreviewMode.autoSupports} disabled={busy || !canEdit}
              onChange={event => onCuraAutoSupports?.(event.target.checked)} />
            {curaColourActive && curaPreviewMode.mixedModelColourSupport
              ? "Generate automatic supports as well (including models with no support mask; blockers apply)"
              : "Generate automatic supports as well (support blockers apply)"}
          </label>}
        {curaPreviewMode.automaticSupportCutter && <small>
          Support painting still applies to the painted area. Automatic support may fill a new cavity made by the cutter.
        </small>}
        {curaPreviewMode.nozzle && (curaPreviewMode.plainNozzleControls || curaPreviewMode.nozzleSeamAuto ||
          (curaPreviewMode.nozzleBlocked && curaPreviewMode.autoSupports &&
           !objects.some(item => item.support_paint?.regions?.length))) && <label>
          <input type="checkbox" checked={curaPreviewMode.autoSupports} disabled={busy || !canEdit}
            onChange={event => onCuraAutoSupports?.(event.target.checked)} />
          Generate automatic supports
        </label>}
        {(curaPreviewMode.treeSupportAvailable || curaPreviewMode.supportStructure === "tree") && <label>
          Support structure
          <select value={curaPreviewMode.supportStructure} disabled={busy || !canEdit}
            onChange={event => onCuraSupportStructure?.(event.target.value)}>
            <option value="normal">Normal</option>
            <option value="tree" disabled={!curaPreviewMode.treeSupportAvailable}>Tree</option>
          </select>
          {curaPreviewMode.treeSupportBlocked && <small>Choose Normal supports to use this plate configuration.</small>}
        </label>}
        {(curaPreviewMode.adaptiveAvailable || curaPreviewMode.supportPlacement === "buildplate") && <label>
          Support placement
          <select value={curaPreviewMode.supportPlacement} disabled={busy || !canEdit}
            onChange={event => onCuraSupportPlacement?.(event.target.value)}>
            <option value="everywhere">Everywhere</option>
            <option value="buildplate" disabled={!curaPreviewMode.adaptiveAvailable}>On build plate only</option>
          </select>
          {curaPreviewMode.supportPlacementBlocked && <small>Choose Everywhere to use this plate configuration.</small>}
        </label>}
        {curaPreviewMode.nozzle && (curaPreviewMode.nozzleAdhesionAvailable || curaPreviewMode.adhesion !== "skirt") && <label>
          Model adhesion
          <select value={curaPreviewMode.adhesion} disabled={busy || !canEdit}
            onChange={event => onCuraAdhesion?.(event.target.value)}>
            <option value="skirt">Skirt</option>
            <option value="brim" disabled={!curaPreviewMode.nozzleAdhesionAvailable}>Brim</option>
            <option value="none" disabled={!curaPreviewMode.nozzleAdhesionAvailable}>None</option>
            {(curaPreviewMode.raftAvailable || curaPreviewMode.adhesion === "raft") &&
              <option value="raft" disabled={!curaPreviewMode.raftAvailable}>Raft</option>}
          </select>
          {curaPreviewMode.adhesion === "raft" && !curaPreviewMode.raftAvailable &&
            <small>Choose another adhesion style to use this Cura plate configuration.</small>}
        </label>}
        </>}
        {!editingObject && !curaPreviewMode.adaptiveAvailable &&
          Object.keys(CURA_PLATE_PROCESS).some(key => curaPlateSettingGroup(key) === group) &&
          <p>Profile settings are shown below. This plate configuration does not support new overrides for these fields.</p>}
        {group === "Multifilament" && <p>{curaDual
          ? "Use the assigned filaments and prime tower controls on the plate."
          : "The selected profile uses one tool."}</p>}
        {Object.entries(CURA_PLATE_PROCESS).map(([key, {label, min, max, step, nozzleBound, adhesion, modelLanding}]) => {
          if (curaPlateSettingGroup(key) !== group) return null;
          const value = curaPreviewMode.process?.[key];
          const inherited = curaPreviewMode.processDefaults?.[key];
          if (adhesion && adhesion !== curaPreviewMode.adhesion && value == null) return null;
          const maximum = nozzleBound && curaPreviewMode.nozzle
            ? Math.min(max, Number((.8 * curaPreviewMode.nozzle.diameter_mm).toFixed(5))) : max;
          return <label key={key}>
            {label}
            <input key={value ?? "profile-default"} aria-label={label} type="number" min={min} max={maximum}
              step={step} placeholder={String(inherited ?? "Profile default")} defaultValue={value ?? ""}
              disabled={busy || !canEdit || (!curaPreviewMode.adaptiveAvailable && value == null)}
              onBlur={event => {
                const raw = event.currentTarget.value;
                const parsed = curaPlateProcess({[key]: Number(raw)})[key];
                if (event.currentTarget.validity.badInput || (raw && (parsed == null || parsed > maximum || !curaPreviewMode.adaptiveAvailable))) {
                  event.currentTarget.value = value ?? "";
                } else {
                  onCuraProcess?.(key, raw ? parsed : null);
                }
              }} />
            {adhesion && adhesion !== curaPreviewMode.adhesion && <small>Applies only to {adhesion}.</small>}
            {modelLanding && <small>Applies to supports that start on a model, not on the bed.</small>}
            {["support_interface_top_layers", "support_interface_bottom_layers"].includes(key) &&
              <small>Uses Cura's nominal layer height. Zero disables only this interface.</small>}
            {!curaPreviewMode.adaptiveAvailable && value != null && <small>Clear this value to use Profile default on this plate.</small>}
          </label>;
        })}
        {group === "Quality" && Object.entries(CURA_EXTERIOR_SURFACES).map(([surface, {label, options}]) =>
          (curaPreviewMode.adaptiveAvailable || curaPreviewMode.exterior?.[surface]) && <div key={surface} className="slicerNativeSettingField slicerPatternSettingField">
            <span>{label}</span>
            <SlicerPatternChoice label={label} value={curaPreviewMode.exterior?.[surface] || ""} disabled={busy || !canEdit}
              options={curaPatternOptions(options, curaPreviewMode.adaptiveAvailable)}
              onChange={value => onCuraExterior?.(surface, value)} />
            {!curaPreviewMode.adaptiveAvailable && <small>Choose Profile default to use this Cura configuration.</small>}
          </div>)}
        {group === "Strength" && (curaPreviewMode.adaptiveAvailable || curaPreviewMode.sparseInfillPatternBlocked) &&
          <div className="slicerNativeSettingField slicerPatternSettingField">
            <span>Sparse infill pattern</span>
            <SlicerPatternChoice label="Sparse infill pattern" value={curaPreviewMode.sparseInfillPattern || ""} disabled={busy || !canEdit}
              options={curaPatternOptions(CURA_SPARSE_INFILL_PATTERNS, curaPreviewMode.adaptiveAvailable)}
              onChange={value => onCuraSparseInfillPattern?.(value)} />
            {curaPreviewMode.sparseInfillPatternBlocked && <small>Choose Profile default to use this Cura configuration.</small>}
          </div>}
        {group === "Quality" && (curaPreviewMode.adaptiveAvailable || curaPreviewMode.seamPositionBlocked) && <label>
          Seam position
          <select aria-label="Seam position" value={curaPreviewMode.seamPosition} disabled={busy || !canEdit}
            onChange={event => onCuraSeamPosition?.(event.target.value)}>
            <option value="">Profile default</option>
            <option value="nearest" disabled={!curaPreviewMode.adaptiveAvailable}>Nearest</option>
            <option value="rear" disabled={!curaPreviewMode.adaptiveAvailable}>Rear (relative to each model)</option>
            <option value="random" disabled={!curaPreviewMode.adaptiveAvailable}>Random</option>
            <option value="aligned" disabled>Aligned (not available for Cura)</option>
          </select>
          {curaPreviewMode.seamPositionBlocked && <small>Choose Profile default to use this Cura configuration.</small>}
        </label>}
        {group === "Quality" && (curaPreviewMode.adaptiveAvailable || curaPreviewMode.ironingBlocked) && <label>
          Ironing type
          <select value={curaPreviewMode.ironingType} disabled={busy || !canEdit}
            onChange={event => onCuraIroning?.(event.target.value)}>
            <option value="no ironing">No ironing</option>
            <option value="top" disabled={!curaPreviewMode.adaptiveAvailable}>All top surfaces</option>
            <option value="topmost" disabled={!curaPreviewMode.adaptiveAvailable}>Topmost surface only</option>
            <option value="solid" disabled>All solid layers (not available in Cura)</option>
          </select>
          {curaPreviewMode.ironingBlocked && <small>Turn off ironing to use this plate configuration.</small>}
        </label>}
        {group === "Others" && (curaPreviewMode.spiralAvailable || curaPreviewMode.spiralVase) && <>
          <label>
            <input type="checkbox" checked={curaPreviewMode.spiralVase}
              disabled={busy || !canEdit || (!curaPreviewMode.spiralAvailable && !curaPreviewMode.spiralVase)}
              onChange={event => onCuraSpiralVase?.(event.target.checked)} />
            Spiral vase
          </label>
          <small>Prints a solid bottom and one rising outer wall, with no top or infill. Use one continuous contour per layer.</small>
          {curaPreviewMode.spiralBlocked && <small>Clear the conflicting edits or turn Spiral vase off.</small>}
        </>}
        {group === "Quality" && (curaPreviewMode.adaptiveAvailable || curaPreviewMode.adaptiveLayers) && <>
          <label>
            <input type="checkbox" checked={curaPreviewMode.adaptiveLayers}
              disabled={busy || !canEdit || (!curaPreviewMode.adaptiveAvailable && !curaPreviewMode.adaptiveLayers)}
              onChange={event => onCuraAdaptiveLayers?.(event.target.checked)} />
            Automatic adaptive layers
          </label>
          <small>Cura chooses one geometry-driven layer schedule for the whole plate. This does not use per-model layer bands.</small>
          {curaPreviewMode.adaptiveBlocked && <small>Turn off adaptive layers to use this plate configuration.</small>}
        </>}
        </>}
        {editingObject && !["Strength", "Supports", "Others"].includes(group) &&
          <p>No object settings in this category for the selected engine.</p>}
        {editingObject && ((group === "Strength" && (curaPreviewMode.objectWallAvailable || objects.some(object =>
          object.process_overrides?.wall_loops != null || object.process_overrides?.sparse_infill_density != null ||
          object.process_overrides?.top_shell_layers != null || object.process_overrides?.bottom_shell_layers != null))) ||
          (group === "Supports" && (curaPreviewMode.objectSupportAvailable || objects.some(object => object.process_overrides?.enable_support != null))) ||
          (group === "Others" && (curaPreviewMode.objectSupportAvailable || objects.some(object => object.process_overrides?.fuzzy_skin != null)))) &&
          <fieldset className="slicerObjectSettingsInfo">
            <legend>Whole-object settings</legend>
            {objects.map(item => <div key={item.instance_id}>{group === "Strength" && <><label>
              <span>Wall loops · {itemName(item)}</span>
              <select aria-label={"Wall loops · " + itemName(item)}
                value={item.process_overrides?.wall_loops ?? ""} disabled={!canEdit || busy}
                onChange={event => {
                  const count = event.target.value;
                  updateCuraObjectSetting(item.instance_id, "wall_loops", count === "" ? null : Number(count));
                }}>
                <option value="">Inherit Cura profile</option>
                {Array.from({length: 12}, (_, index) => index + 1).map(count =>
                  <option key={count} value={count} disabled={!curaPreviewMode.objectWallAvailable}>{count}</option>)}
              </select>
            </label>
            {(curaPreviewMode.objectInfillAvailable || item.process_overrides?.sparse_infill_density != null) && <label>
              <span>Sparse infill % · {itemName(item)}</span>
              <input type="number" min="0" max="100" step="any" placeholder="Inherit Cura profile"
                aria-label={"Sparse infill % · " + itemName(item)}
                key={item.process_overrides?.sparse_infill_density ?? "inherit"}
                defaultValue={item.process_overrides?.sparse_infill_density ?? ""}
                disabled={!canEdit || busy}
                onBlur={event => {
                  const value = event.target.value;
                  const density = Number(value);
                  if (value === "" && !event.target.validity.badInput) {
                    updateCuraObjectSetting(item.instance_id, "sparse_infill_density", null);
                  } else if (curaPreviewMode.objectInfillAvailable && Number.isFinite(density) &&
                    (density === 0 || (density >= 1 && density <= 100))) {
                    updateCuraObjectSetting(item.instance_id, "sparse_infill_density", Number(density.toFixed(4)));
                  } else {
                    event.target.value = item.process_overrides?.sparse_infill_density ?? "";
                  }
                }} />
            </label>}
            {[["top_shell_layers", "Top shell layers"], ["bottom_shell_layers", "Bottom shell layers"]]
              .filter(([key]) => curaPreviewMode.objectInfillAvailable || item.process_overrides?.[key] != null)
              .map(([key, label]) => <label key={key}>
                <span>{label} · {itemName(item)}</span>
                <select aria-label={label + " · " + itemName(item)}
                  value={item.process_overrides?.[key] ?? ""} disabled={!canEdit || busy}
                  onChange={event => {
                    const count = event.target.value;
                    updateCuraObjectSetting(item.instance_id, key, count === "" ? null : Number(count));
                  }}>
                  <option value="">Inherit plate setting</option>
                  {Array.from({length: 21}, (_, count) => <option key={count} value={count}
                    disabled={!curaPreviewMode.objectInfillAvailable}>{count}</option>)}
                </select>
              </label>)}
            </>}
            {group === "Supports" && (curaPreviewMode.objectSupportAvailable || item.process_overrides?.enable_support != null) && <label>
              <span>Automatic supports · {itemName(item)}</span>
              <select aria-label={"Automatic supports · " + itemName(item)}
                value={item.process_overrides?.enable_support ?? ""} disabled={!canEdit || busy}
                onChange={event => updateCuraObjectSetting(item.instance_id, "enable_support", event.target.value || null)}>
                <option value="">Inherit plate setting</option>
                <option value="1" disabled={!curaPreviewMode.objectSupportAvailable}>On</option>
                <option value="0" disabled={!curaPreviewMode.objectSupportAvailable}>Off</option>
              </select>
            </label>}
            {group === "Others" && (curaPreviewMode.objectSupportAvailable || item.process_overrides?.fuzzy_skin != null) && <label>
              <span>Fuzzy skin · {itemName(item)}</span>
              <select aria-label={"Fuzzy skin · " + itemName(item)}
                value={item.process_overrides?.fuzzy_skin ?? ""} disabled={!canEdit || busy}
                onChange={event => updateCuraObjectSetting(item.instance_id, "fuzzy_skin", event.target.value || null)}>
                <option value="">Inherit Cura profile</option>
                <option value="disabled_fuzzy" disabled={!curaPreviewMode.objectSupportAvailable}>Off</option>
                <option value="external" disabled={!curaPreviewMode.objectSupportAvailable}>External walls</option>
              </select>
            </label>}</div>)}
            {group === "Others" && <small>Fuzzy skin textures the whole model exterior. Cura does not support the selective brush.</small>}
            <small>Applies to the entire model, not a modifier region.</small>
          </fieldset>}
      </div>
      </section>
    </aside>
  ) : (
      <aside id="slicer-prepare-settings" className={"slicerPrepareSettings" + (settingsExpanded ? " slicerPrepareSettingsExpanded" : "")}
        style={!settingsExpanded && sceneHeight ? { maxHeight: sceneHeight + "px" } : undefined}
        aria-label="Process settings categories">
        <div className="slicerSettingsPanelHeader">
          <div><h4>Print settings</h4><small>{selectedProfiles?.process || "Choose a process profile"}</small></div>
        </div>
        <div className="slicerProcessQuickSelect">
          <label htmlFor="slicer-process-quick-select">Process profile</label>
          <div className="slicerProcessQuickSelectRow">
            <select id="slicer-process-quick-select"
              value={selectedProfiles?.process_id || ""}
              disabled={!canEdit || busy || savingCustomProfile || !processProfiles.length}
              onChange={event => {
                setNativeFieldDrafts({});
                setShowCustomProfileSave(false);
                onSelectProcessProfile?.(event.target.value);
              }}>
              {!processProfiles.some(profile => profile.id === selectedProfiles?.process_id) &&
                <option value="">Choose a process profile</option>}
              {processProfiles.map(profile => <option key={profile.id} value={profile.id}>
                {profile.name}
              </option>)}
            </select>
            <button type="button" disabled={!canEdit || busy ||
              !Object.keys(editingOverrides).length} onClick={resetSettings}
              title="Discard this draft's changes and restore values from the selected process profile">
              Reset edits
            </button>
          </div>
          <small>{Object.keys(processOverrides).length
            ? Object.keys(processOverrides).length + " unsaved setting change(s) from " + (selectedProfiles?.process || "selected profile")
            : "Showing the selected native process preset without overrides."}</small>
        </div>
        {settingsScopeNavigation}
        {settingsCategories}
        <h4>{settingsSearch.trim() ? "Search results" : group}</h4>
        <div className="slicerSettingsSearchRow">
          <label className="slicerSettingsSearchLabel">
            <span>Find a setting</span>
            <input type="search" value={settingsSearch}
              placeholder="Search native process settings"
              onChange={event => setSettingsSearch(event.target.value)} />
          </label>
          <label className="slicerSettingsLevelLabel">
            <span>Detail</span>
            <select value={settingsLevel} onChange={event => setSettingsLevel(event.target.value)}>
              <option value="basic">Simple</option>
              <option value="advanced">Advanced</option>
              <option value="expert">Expert</option>
            </select>
          </label>
          {expandSettingsAction}
        </div>
        {editingObject && <div className="slicerObjectSettingsInfo">
          <label htmlFor="slicer-object-settings-instance">Selected object</label>
          <select id="slicer-object-settings-instance" value={selectedObject?.instance_id || ""}
            onChange={event => selectSingle(event.target.value)}>
            {!selectedObject && <option value="">Select a model</option>}
            {objects.map(item => <option key={item.instance_id} value={item.instance_id}>
              {itemName(item)}
            </option>)}
          </select>
          <small>Object overrides inherit Global values unless changed.
            {String(engine || "").split(" ")[0] === "prusaslicer"
              ? "PrusaSlicer supports per-object wall loops, top/bottom shell layers and infill density. Other print settings remain available at Global scope."
              : String(engine || "").split(" ")[0] === "snapmakerorca"
                ? "Snapmaker Orca maps per-object walls, infill density and support enablement. Painted support cannot be disabled on the same model. Other controls remain available globally."
                : "Wall loops and sparse infill density are verified per-object controls. Other Object settings can be saved in drafts but remain unavailable for slicing until verified."}</small>

          <div className="slicerModifierDrafts" aria-label="Regional volume settings">
            <strong>Regional slicing settings</strong>
            <small>Use Add model to insert a volume, and Edit volume in the object tree to change its shape, move, scale or rotate. Negative volumes have no regional process overrides. {totalModifierCount}/48 non-printing volumes on this plate.</small>
            {selectedModifiers.filter(modifier=>modifier.kind!=="negative").map((modifier,index) =>
              activeModifier && activeModifier.id !== modifier.id ? null :
              <fieldset key={modifier.id} style={{display:"grid",gap:6,border:"1px solid #53647a",borderRadius:6,padding:8}}>
                <legend>Parameter modifier {index+1}</legend>
                <label>Regional infill (%)
                  <input type="number" min="0" max="100" step="1" disabled={!canEdit||busy}
                    value={modifier.settings?.sparse_infill_density ?? 50}
                    onChange={e=>{const value=Number(e.target.value);if(Number.isFinite(value)&&value>=0&&value<=100)
                      changeModifier(modifier.id,{settings:{...modifier.settings,sparse_infill_density:value}});}} />
                </label>
                <label>Regional wall loops (blank = inherit)
                  <input type="number" min="0" max="20" step="1" disabled={!canEdit||busy}
                    value={modifier.settings?.wall_loops ?? ""}
                    onChange={e=>{
                      const raw=e.target.value;
                      const settings={...modifier.settings};
                      if(raw==="") delete settings.wall_loops;
                      else {
                        const value=Number(raw);
                        if(!Number.isInteger(value)||value<0||value>20) return;
                        settings.wall_loops=value;
                      }
                      changeModifier(modifier.id,{settings});
                    }} />
                </label>
              </fieldset>)}
          </div>
        </div>}
        <section aria-label={group + " native process controls"} className="slicerNativeSettingsFields">
            {nativeProcessLoading && <p role="status">Reading native process settings…</p>}
            {nativeProcessError && <p role="alert" className="integrationError">{nativeProcessError}</p>}
            {snapmakerIndependentLayers && group === "Multifilament" && <p role="status">Prime tower is disabled for this slice: Snapmaker Orca requires matching object layer schedules. Your saved process preference is retained.</p>}
            {anycubicIndependentLayers && group === "Multifilament" && <p role="status">Anycubic two-model layer schedules differ. Set Enable prime tower to Off in Process settings before slicing. MakerVault will not change your saved process setting automatically.</p>}
            {nativeSections.map(section => (
              <div key={section} className="slicerNativeSettingSection">
                <h5>{section}</h5>
                {visibleNativeFields.filter(([, spec]) => (spec.section || "Other") === section)
                  .map(([key, spec]) => {
                  const illustrated = !!spec.options && isSlicerPatternField(key);
                  const Row = illustrated ? "div" : "label";
                  return <Row key={key} className={"slicerNativeSettingField" + (illustrated ? " slicerPatternSettingField" : "")}>
                    <span>{spec.label} {spec.unit ? "(" + spec.unit + ")" : ""}
                      {settingsSearch.trim() && <small> · {spec.category}</small>}
                      {editingOverrides[key] !== undefined && <small className="slicerSettingModified">Modified</small>}
                    </span>
                    {spec.kind === "toggle" ? (
                      <input type="checkbox" aria-label={spec.label}
                        disabled={!canEdit || busy || (editingObject && !selectedObject) || (snapmakerIndependentLayers && key === "enable_prime_tower")}
                        checked={!(snapmakerIndependentLayers && key === "enable_prime_tower") && String(editingOverrides[key] ?? (editingObject ? inheritedValue(key, spec) : spec.current)) === "1"}
                        onChange={event => updateNativeChoice(key, event.target.checked ? "1" : "0")} />
                    ) : illustrated ? (
                      <SlicerPatternChoice label={spec.label} options={spec.options}
                        disabled={!canEdit || busy || (editingObject && !selectedObject)}
                        value={editingOverrides[key] ?? (editingObject ? inheritedValue(key, spec) : spec.current)}
                        onChange={value => updateNativeChoice(key, value)} />
                    ) : spec.options ? (
                      <select aria-label={spec.label}
                        disabled={!canEdit || busy || (editingObject && !selectedObject)}
                        value={editingOverrides[key] ?? (editingObject ? inheritedValue(key, spec) : spec.current)}
                        onChange={event => updateNativeChoice(key, event.target.value)}>
                        {spec.options.map(option =>
                          <option key={option.value} value={option.value}>{option.label}</option>)}
                      </select>
                    ) : (
                      <input type="number" min={spec.minimum} max={spec.maximum}
                        step={spec.integer ? 1 : 0.01}
                        disabled={!canEdit || busy || (editingObject && !selectedObject)}
                        value={nativeFieldDrafts[key] ?? editingOverrides[key] ?? (editingObject ? inheritedValue(key, spec) : spec.current)}
                        onChange={event => updateNativeField(key, event.target.value)}
                        onBlur={() => setNativeFieldDrafts(current => {
                          const next = { ...current };
                          delete next[key];
                          return next;
                        })}
                        aria-label={spec.label} />
                    )}
                  </Row>;
                })}
              </div>
            ))}
            {visibleNativeFields.length === 0 &&
              !nativeProcessLoading && !nativeProcessError && <p>
                {group === "Multifilament"
                  ? "Multicolour tool mappings and flushing volumes require engine-native multi-material support."
                  : "No matching settings in this native process profile at the selected detail level. Try Expert or another process profile."}
              </p>}
            {Object.keys(editingOverrides).length > 0 && <div className="slicerNativeSettingsActions">
              <span>{Object.keys(editingOverrides).length} {editingObject ? "object" : "global"} draft override(s) · Original profile unchanged</span>
              <div className="slicerNativeSettingsButtons">
                {!editingObject && !stockPrusa3 && <button type="button" disabled={!canEdit || busy || savingCustomProfile || !onSaveCustomProcessProfile}
                  onClick={event => {
                    setCustomProfileName((selectedProfiles?.process || "Custom process") + " - Custom");
                    setCustomProfileError("");
                    setShowCustomProfileSave(true);
                  }}>Save as custom profile</button>}
                <button type="button" disabled={!canEdit || busy || savingCustomProfile}
                  onClick={resetSettings}>
                  {editingObject ? "Clear object overrides" : "Restore profile defaults"}
                </button>
              </div>
            </div>}
            {!editingObject && showCustomProfileSave && Object.keys(processOverrides).length > 0 && <form
              className="slicerCustomProcessForm" onSubmit={saveCustomProfile}
              aria-label="Save custom process profile">
              <label htmlFor="slicer-custom-process-name">Custom profile name</label>
              <input id="slicer-custom-process-name" type="text"
                maxLength={200} required value={customProfileName}
                disabled={savingCustomProfile || busy}
                onChange={event => setCustomProfileName(event.target.value)}
                placeholder="e.g. 0.16mm Quality - PLA" />
              <small>The original profile will remain unchanged. The new profile is saved under this slicer engine and version.</small>
              {customProfileError && <p className="integrationError" role="alert">{customProfileError}</p>}
              <div className="slicerNativeSettingsButtons">
                <button type="submit" disabled={!canEdit || busy || savingCustomProfile ||
                  !customProfileName.trim()}>
                  {savingCustomProfile ? "Saving…" : "Save and select profile"}
                </button>
                <button type="button" disabled={savingCustomProfile} onClick={() => setShowCustomProfileSave(false)}>
                  Cancel
                </button>
              </div>
            </form>}
          </section>
        <p><strong>Printer:</strong> {selectedProfiles?.printer || "Not selected"}</p>
        <p><strong>Process:</strong> {selectedProfiles?.process || "Not selected"}</p>
        <p><strong>Filament:</strong> {selectedProfiles?.filament || "Not selected"}</p>
        <p className="projectUploadHint">Settings change only this draft and are validated by the native slicer.
          Other native process options remain available through custom profiles in Slicer setup.
          Printer startup and purge G-code are never changed here.</p>
      </aside>
  );
  const reassignPaintSwatch = (paletteIndex, slotId) => {
    if (!canEdit || !paintSelected?.colour_paint || !slotId) return;
    const slot = liveMaterials.find(row => String(row.id) === slotId);
    if (!slot) return;
    updatePlate(latest.current.map(row => {
      if (row.instance_id !== paintSelected.instance_id || !row.colour_paint) return row;
      return {...row, colour_paint: {...row.colour_paint,
        palette: row.colour_paint.palette.map((entry, index) =>
          index === paletteIndex ? {
            color: validSlotColor(slot) || entry.color,
            label: slotName(slot), printer_id: String(printerId),
            slot_id: String(slot.id), slot_index: Number(slot.slot_index ?? 0),
          } : entry),
      }};
    }));
  };
  const paintPalette = (() => {
    const saved = objects.find(item => item.instance_id === selectedId)?.colour_paint?.palette;
    if (Array.isArray(saved) && saved.length) return saved;
    if (curaPreviewMode?.colourBrush) return CURA_COLOUR_SWATCHES;
    // Show every reported material. Native slicing capabilities are checked separately.
    const loaded = [...liveMaterials].sort((a, b) => Number(a.slot_index ?? 0) - Number(b.slot_index ?? 0));
    return loaded.length ? loaded.map(slot => ({
      color: validSlotColor(slot) || "#8c80d9",
      label: slotName(slot),
      printer_id: String(printerId),
      slot_id: String(slot.id),
      slot_index: Number(slot.slot_index ?? 0),
    })) : ["#58b5e4","#f59e0b","#a78bfa","#10b981","#ef4444","#f472b6"].map((color, index) => ({
      color, label: "Preview colour " + (index + 1),
    }));
  })();
  // Shared brush and region selectors for colour and support painting.
  const paintTools = [
    ["brush","paint-brush","Brush · paint the visible surface with an adjustable pen"],
    ["sphere","paint-sphere","Sphere · paint a 3D region around the pointer"],
    ["smart_fill","paint-fill","Fill · paint the clicked surface until a sharp edge"],
    ["height","paint-height","Height range · paint between two model heights"],
  ];
  const paintSelected = objects.find(row => row.instance_id === selectedId);
  const isSupportPainting=toolMode==="paint_support";
  const isSeamPainting=toolMode==="paint_seam";
  const isFuzzyPainting=toolMode==="paint_fuzzy";
  const isSemanticPainting=isSeamPainting||isFuzzyPainting;
  const activeSemanticField=isSeamPainting?"seam_paint":"fuzzy_skin_paint";
  const activePaintState=isSupportPainting?paintSelected?.support_paint:
    isSemanticPainting?paintSelected?.[activeSemanticField]:paintSelected?.colour_paint;
  const paintPanel = ["paint_colour","paint_support","paint_seam","paint_fuzzy"].includes(toolMode) && (
    <section className={"slicerColourPaintPanel"+(paintMobileMinimised?" slicerPaintMinimised":"")} aria-label={isSupportPainting?"Support painting controls":isSeamPainting?"Seam painting controls":isFuzzyPainting?"Fuzzy skin painting controls":"Colour painting controls"}
      style={{position:"absolute",top:"var(--slicer-paint-top, 56px)",left:12,zIndex:20,width:"min(310px, calc(100% - 74px))",
        maxHeight:"min(490px, calc(100% - 24px))",overflowY:"auto",padding:10,
        border:"1px solid #476079",borderRadius:10,background:"rgba(17,27,42,.96)",
        boxShadow:"0 8px 26px rgba(0,0,0,.4)",display:"grid",gap:8}}>
      <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:8}}>
        <strong>{isSupportPainting?"Support painting":isSeamPainting?"Seam painting":isFuzzyPainting?"Fuzzy skin painting":"Colour painting"}</strong>
        <div style={{display:"flex",alignItems:"center",gap:5}}>
          <button type="button" className="slicerPaintMobileMinimise"
            aria-expanded={!paintMobileMinimised}
            onClick={()=>setPaintMobileMinimised(v=>!v)}>
            {paintMobileMinimised?"Tools":"Minimise"}
          </button>
        <button type="button" onClick={finishPainting}
          aria-label="Close painting">Done</button>
        </div>
      </div>
      <div role="group" aria-label="Painting tools" style={{display:"flex",flexWrap:"wrap",gap:5}}>
        {paintTools.map(([mode,icon,description])=><button type="button" key={mode}
          title={description} aria-label={description} aria-pressed={paintMode===mode}
          onClick={()=>setPaintMode(mode)} className={paintMode===mode?"isActive":""}
          style={{border:paintMode===mode?"2px solid #38bdf8":"1px solid #53647a",
            borderRadius:7,width:33,height:33,display:"grid",placeItems:"center",padding:5}}>
          <SlicerUiIcon name={icon} size={19}/></button>)}
      </div>
      {!isSupportPainting&&!isSemanticPainting&&<div role="group" aria-label="Paint filament palette" style={{display:"flex",gap:6,flexWrap:"wrap"}}>
        {paintPalette.map((slot,index)=><button key={index} type="button"
          title={slot.label} aria-label={"Paint with "+slot.label}
          aria-pressed={!paintErase&&paintSlot===index}
          onClick={()=>{setPaintSlot(index);setPaintErase(false);}}
          style={{display:"grid",justifyItems:"center",alignContent:"center",gap:1,
            padding:"3px",border:!paintErase&&paintSlot===index?"2px solid #38bdf8":"1px solid #53647a",
            borderRadius:8,minWidth:53,background:"transparent",maxWidth:85}}>
          <span style={{fontSize:10,maxWidth:74,overflow:"hidden",textOverflow:"ellipsis",
            whiteSpace:"nowrap"}}>{(slot.label||"Filament").split(" · ")[0]}</span>
          <span style={{width:25,height:25,borderRadius:"50%",backgroundColor:slot.color,
            border:"1px solid #9aa9bc",display:"grid",placeItems:"center",
            color:materialTextColor(slot.color),fontWeight:700,fontSize:11}}>{index+1}</span>
        </button>)}
      </div>}
      {!curaPreviewMode&&!isSupportPainting&&!isSemanticPainting&&paintSelected?.colour_paint?.regions?.length>0&&
        <label style={{display:"grid",gap:4,fontSize:12}}>
          Assigned printer filament for painted colour {paintSlot+1}
          <select value={paintPalette[paintSlot]?.slot_id || ""} disabled={!canEdit||!liveMaterials.length}
            onChange={event=>reassignPaintSwatch(paintSlot,event.target.value)}>
            <option value="">Preview only · choose a loaded filament</option>
            {liveMaterials.map(slot=><option key={slot.id} value={String(slot.id)}>
              {slotName(slot)} · slot {Number(slot.slot_index??0)+1}
            </option>)}
          </select>
          <small>Every painted colour needs a loaded slot and verified native filament profile for offline multi-colour slicing.</small>
        </label>}
      {isSupportPainting&&<>
        <div role="group" aria-label="Support painting action" style={{display:"flex",gap:5}}>
          {[[0,"Enforce supports"],[1,"Block supports"]].map(([slot,label])=><button type="button" key={slot}
            aria-pressed={!paintErase&&supportSlot===slot} className={!paintErase&&supportSlot===slot?"isActive":""}
            onClick={()=>{setSupportSlot(slot);setPaintErase(false);}}>{label}</button>)}
        </div>
        <label className="checkRow" style={{display:"flex",alignItems:"center",gap:7,fontSize:12}}>
          <input type="checkbox" checked={supportOverhangsOnly}
            onChange={event=>setSupportOverhangsOnly(event.target.checked)} />
          <span>Overhangs only</span>
        </label>
        {supportOverhangsOnly&&<label style={{display:"grid",gap:3,fontSize:12}}>
          Overhang angle · {supportOverhangAngle}° from vertical
          <input type="range" min="10" max="80" step="5" aria-label="Support overhang angle"
            value={supportOverhangAngle} onChange={event=>setSupportOverhangAngle(Number(event.target.value))} />
          <small style={{opacity:.8}}>Restricts new support-enforcer strokes to downward-facing overhangs. Blockers and erasing remain unrestricted.</small>
        </label>}
      </>}
      {isSeamPainting&&<div role="group" aria-label="Seam painting action" style={{display:"flex",gap:5}}>
        {[[0,"Enforce seam"],[1,"Block seam"]].map(([slot,label])=><button type="button" key={slot}
          aria-pressed={!paintErase&&seamSlot===slot} className={!paintErase&&seamSlot===slot?"isActive":""}
          onClick={()=>{setSeamSlot(slot);setPaintErase(false);}}>{label}</button>)}
      </div>}
      {isFuzzyPainting&&<small>{engineCapabilities.fuzzy_skin_paint?.status==="test_only"
        ? "Orca 2.5 uses Painted only mode automatically for the offline fuzzy test; texture thickness and point spacing come from the process profile."
        : "Painted fuzzy skin remains draft-only for this engine."}</small>}
      <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:5}}>
        <small>{isSupportPainting ? `${paintSelected?.support_paint?.regions?.reduce((n,r)=>n+r.patches.length,0)||0} support patches` : isSemanticPainting ? `${activePaintState?.regions?.reduce((n,r)=>n+r.patches.length,0)||0} ${isSeamPainting?"seam":"fuzzy skin"} patches` : paintSelected?.colour_paint?.version === 2 ? `${paintSelected.colour_paint.regions?.reduce((n,region)=>n+region.patches.length,0)||0} clipped patches` : `${paintSelected?.colour_paint ? Object.keys(paintSelected.colour_paint.faces||{}).length : 0} facets (legacy)`}</small>
        <div className="slicerPaintEditActions">
          <button type="button" title="Erase painted faces" aria-label="Erase painted faces"
            aria-pressed={paintErase} onClick={()=>setPaintErase(true)}
            className={paintErase?"isActive":""}>Erase</button>
        <button type="button" disabled={!activePaintState}
          onClick={()=>{updatePlate(latest.current.map(item=>{
            if(item.instance_id!==selectedId)return item;
            if(isSupportPainting){const {support_paint:unused,...rest}=item;return rest;}
            if(isSeamPainting){const {seam_paint:unused,...rest}=item;return rest;}
            if(isFuzzyPainting){const {fuzzy_skin_paint:unused,...rest}=item;return rest;}
            const {colour_paint:unused,...rest}=item;return rest;
          }));setPaintError("");}}>Clear all</button>
        </div>
      </div>
      {["brush","sphere"].includes(paintMode)&&<label style={{display:"grid",gap:2,fontSize:12}}>
        {paintMode==="brush"?"Brush":"Region"} radius · {paintBrushMm} mm
        <input aria-label="Paint radius" type="range" min="0.5" max="30" step="0.5"
          value={paintBrushMm} onChange={e=>setPaintBrushMm(Number(e.target.value))}/>
      </label>}
      {paintMode==="smart_fill"&&<label style={{display:"grid",gap:2,fontSize:12}}>
        Surface angle · {paintAngle}°
        <input type="range" min="0" max="90" aria-label="Smart fill angle"
          value={paintAngle} onChange={e=>setPaintAngle(Number(e.target.value))}/>
      </label>}
      {paintMode==="height"&&<div style={{display:"grid",gap:5}}>
        <label className="slicerPaintHeightFollowRow">
          <input type="checkbox" checked={paintHeightFollow}
            onChange={e=>setPaintHeightFollow(e.target.checked)}/>
          <span>Follow pointer to position band</span>
        </label>
        <label style={{display:"grid",gap:2,fontSize:12}}>
          Range thickness · {paintHeightRange} mm
          <input type="range" min="0.5" max="100" step="0.5" value={paintHeightRange}
            aria-label="Height painting range thickness"
            onChange={e=>{
              const mm=Number(e.target.value);setPaintHeightRange(mm);
              setPaintHeight(([from])=>[from,Math.round((from+mm)*2)/2]);
            }}/>
        </label>
        <small>{paintHeightFollow?"Move over the model to position the height band; click to paint.":
          "Fixed range: edit both heights below, then click the model to paint."}</small>
        <div style={{display:"flex",gap:7}}>
          <label style={{flex:1,minWidth:0,fontSize:11}}>From (mm)
            <input type="number" min="0" step=".5" aria-label="Paint from height" style={{width:"100%"}}
              value={paintHeight[0]} onChange={e=>{
                const from=Number(e.target.value);setPaintHeight(v=>{
                  setPaintHeightRange(Math.max(.5,Math.abs(v[1]-from)));return [from,v[1]];
                });setPaintHeightFollow(false);
              }}/>
          </label>
          <label style={{flex:1,minWidth:0,fontSize:11}}>To (mm)
            <input type="number" min="0" step=".5" aria-label="Paint to height" style={{width:"100%"}}
              value={paintHeight[1]} onChange={e=>{
                const to=Number(e.target.value);setPaintHeight(v=>{
                  setPaintHeightRange(Math.max(.5,Math.abs(to-v[0])));return [v[0],to];
                });setPaintHeightFollow(false);
              }}/>
          </label>
        </div>
      </div>}
      <small style={{fontSize:11,opacity:.8}}>Left drag: paint · Right drag: rotate view · Wheel: zoom · Ctrl+Z / Ctrl+Y: undo / redo.{!curaPreviewMode && <> {(isSupportPainting && engineCapabilities.support_paint?.status==="test_only") ||
         (isSeamPainting && engineCapabilities.seam_paint?.status==="test_only") ||
         (isFuzzyPainting && engineCapabilities.fuzzy_skin_paint?.status==="test_only")
        ? activeEngine === "crealityprint"
          ? "Experimental Creality 7.3.x offline CFS painting requires one two-colour model; check generated toolpaths before printing."
          : "This painting can be sliced for offline Orca 2.5 testing; printer submission remains blocked."
        : "Paint annotations are draft-only until native export is verified."}</>}</small>
      {isSupportPainting && (paintSelected?.support_paint?.regions?.reduce((n,r)=>n+r.patches.length,0)||0)>10000 &&
        <small className="slicerActionStatus" role="status">
          This is a dense support mask. MakerVault will use lossless compression
          when saving or slicing to preserve the painted boundaries. Native
          remeshing and toolpath generation may take longer than usual.
        </small>}
      {paintError&&<small role="alert" style={{color:"#fca5a5"}}>{paintError}</small>}
    </section>
  );
  // Pinned upstream PrusaSlicer 2.9.7 emits no qualified G-code
  // for a multi-material MMU project containing object-local Z bands.
  // Keep this restriction specific to the native MMU configuration:
  // XL/INDX and other installed slicer engines remain fully editable.
  const prusaMmuVariableLayersUnsupported =
    activeEngine==="prusaslicer" && prusaNativeTools?.mode==="mmu";
  const prusaMmuVariableLayersReason =
    "Unavailable for Prusa MMU: PrusaSlicer 2.9.7 does not generate usable " +
    "multi-material G-code with object-local variable layer heights. " +
    "Use XL/INDX or another slicer engine for this operation.";
  const variableLayersSelected=objects.find(row=>row.instance_id===selectedId);
  const variableLayerBands=variableLayersSelected?.variable_layer_profile?.bands || [];
  const variableLayerPanel=toolMode==="variable_layers" && (
    <section className="slicerColourPaintPanel slicerVariableLayerPanel"
      aria-label="Variable layer height controls"
      style={{position:"absolute",top:"var(--slicer-paint-top, 56px)",left:12,zIndex:20,
        width:"min(310px, calc(100% - 74px))",maxHeight:"min(490px, calc(100% - 24px))",
        overflowY:"auto",padding:10,border:"1px solid #476079",borderRadius:10,
        background:"rgba(17,27,42,.96)",boxShadow:"0 8px 26px rgba(0,0,0,.4)",
        display:"grid",gap:8}}>
      <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:8}}>
        <strong>Variable layer height</strong>
        <button type="button" onClick={finishPainting}>Done</button>
      </div>
      {prusaMmuVariableLayersUnsupported && <small role="alert">
        {prusaMmuVariableLayersReason}
        {variableLayerBands.length
          ? " Existing bands can be removed here; new bands cannot be added."
          : ""}
      </small>}
      <label className="slicerVariableLayerRange">
        <span>Band thickness <strong>{(Math.max(.5,Number(variableBandDraft.to_mm)-Number(variableBandDraft.from_mm))).toFixed(1)} mm</strong></span>
        <input type="range" min="0.5" max="50" step="0.5"
          aria-label="Variable layer height Z band thickness"
          value={Math.max(.5,Math.min(50,Number(variableBandDraft.to_mm)-Number(variableBandDraft.from_mm)))}
          onChange={e=>setVariableBandDraft(current=>({
            ...current,to_mm:Math.min(1000,Math.round((current.from_mm+Number(e.target.value))*2)/2)
          }))}/>
      </label>
       <div className="slicerVariableLayerPointerControls">
        <label className="checkRow" style={{display:"flex",gap:7,alignItems:"center"}}>
          <input type="checkbox" checked={variableBandFollow}
            onChange={event=>setVariableBandFollow(event.target.checked)} />
          Pick Z on model
        </label>
        <label>Pointer adjusts
          <select aria-label="Variable layer height pointer target"
            value={variableBandTarget}
            onChange={event=>setVariableBandTarget(event.target.value)}>
            <option value="from">Position entire band</option>
            <option value="to">Adjust end of band</option>
          </select>
        </label>
        <small>Hover to preview Z; click or tap to set it.</small>
      </div>
      <div className="slicerVariableLayerBandGrid">
        {[
          ["from_mm","From Z (mm)",0.5],
          ["to_mm","To Z (mm)",0.5],
          ["layer_mm","Layer height (mm)",0.01],
        ].map(([key,label,step])=><label key={key}>{label}
          <input type="number" min={key==="layer_mm" ? 0.05 : 0}
            max={key==="layer_mm" ? 0.5 : 1000} step={step}
            value={variableBandDraft[key]}
            onChange={event=>setVariableBandDraft(current=>({...current,
              [key]:Number(event.target.value)}))} />
        </label>)}
      </div>
      <div style={{display:"flex",gap:6,flexWrap:"wrap"}}>
      <button type="button" disabled={!variableLayersSelected || prusaMmuVariableLayersUnsupported} onClick={()=>{
        try{
          const bands=addVariableLayerBand(variableLayerBands,
            variableBandDraft.from_mm,variableBandDraft.to_mm,variableBandDraft.layer_mm);
          updatePlate(latest.current.map(row=>row.instance_id===selectedId
            ?{...row,variable_layer_profile:{version:1,bands}}:row));
          setPaintError("");
        }catch(error){setPaintError(error.message||"Invalid variable layer range.");}
      }}>Add layer range</button>
      <button type="button" disabled={!variableLayerBands.length} onClick={()=>{
        updatePlate(latest.current.map(row=>row.instance_id===selectedId
          ?(({variable_layer_profile:unused,...rest})=>rest)(row):row));
        setPaintError("");
      }}>Clear all</button>
      </div>
      {variableLayerBands.map((band,i)=><div key={i} className="slicerVariableLayerBandRow">
        <span>{band.from_mm}–{band.to_mm} mm · {band.layer_mm} mm layers</span>
        <button type="button" aria-label={"Remove layer range "+(i+1)}
          onClick={()=>{
            const bands=variableLayerBands.filter((_,j)=>i!==j);
            updatePlate(latest.current.map(row=>row.instance_id===selectedId
              ?(bands.length?{...row,variable_layer_profile:{version:1,bands}}:
                (({variable_layer_profile:unused,...rest})=>rest)(row)):row));
            setPaintError("");
          }}>Remove</button>
      </div>)}
      <small>{activeEngine==="prusaslicer"
        ? prusaMmuVariableLayersUnsupported
          ? "Native Prusa MMU variable layers are unsupported in 2.9.7."
          : "Prusa XL/INDX native layer-height bands are exported and verified against deposited G-code."
        : engineCapabilities.variable_layer_profile?.status==="verified"
          ? "Native layer-height export is available for the selected engine."
          : "Native layer-profile export depends on engine capability."}</small>
      {paintError&&<small role="alert" style={{color:"#fca5a5"}}>{paintError}</small>}
    </section>
  );
  // Mobile toolbar scroll viewports clip all descendants, even position:fixed.
  // Portal the menu on phones; keep the desktop popover in its original place.
  const addModelMenu = (
    <div
          className="slicerToolOptions slicerAddModelMenu" style={toolPopupStyle} id="slicer-add-model-toolbar-options"
          role="group" aria-label="Add model options">
          <div className="slicerToolOptionsHeader"><strong>Add model</strong>
            <button type="button" aria-label="Close Add model menu"
              onClick={() => setAddModelMenuOpen(false)}>Close</button>
          </div>
          <button type="button" className="slicerAddModelChoice" onClick={event => {
            setAddModelMenuOpen(false);
            editorRef.current?.querySelector('input[data-slicer-action="upload-models"]')?.click();
          }}><SlicerUiIcon name="add" /> Upload from device</button>
          <button type="button" className="slicerAddModelChoice" onClick={event => {
            setAddModelMenuOpen(false);
            setMobilePane("plate");
            editorRef.current?.querySelector('[data-slicer-add-models]')?.scrollIntoView({
              behavior: "smooth", block: "start"
            });
          }}><SlicerUiIcon name="models" /> Add from MakerVault</button>
          <button type="button" className="slicerAddModelChoice" onClick={event => {
            setAddModelMenuOpen(false);setMobilePane("plate");
            setSolidRequest({kind:"primitive",id:Date.now(),anchorRect:toolbarAnchor(event)});
          }}><SlicerUiIcon name="models" /> Add primitive shape</button>
          <button type="button" className="slicerAddModelChoice" onClick={event => {
            setAddModelMenuOpen(false);setMobilePane("plate");
            setSolidRequest({kind:"text",id:Date.now(),anchorRect:toolbarAnchor(event)});
          }}><SlicerUiIcon name="shape-text" /> Add text</button>
          <button type="button" className="slicerAddModelChoice" onClick={event => {
            setAddModelMenuOpen(false);setMobilePane("plate");
            setSolidRequest({kind:"svg",id:Date.now(),anchorRect:toolbarAnchor(event)});
          }}><SlicerUiIcon name="shape-svg" /> Add SVG</button>
          <button type="button" className="slicerAddModelChoice"
            aria-expanded={modifierShapeMenuOpen} aria-controls="slicer-add-modifier-shapes"
            disabled={!objects.length||!canEdit||busy||totalModifierCount>=48||
              (selectedObject?.modifier_volumes||objects[0]?.modifier_volumes||[]).length>=12}
            onClick={()=>setModifierShapeMenuOpen(open=>!open)}>
            <SlicerUiIcon name="models" /> Add parameter modifier
          </button>
          {modifierShapeMenuOpen && <div id="slicer-add-modifier-shapes"
            role="group" aria-label="Choose parameter modifier primitive"
            style={{display:"grid",gridTemplateColumns:"repeat(2,minmax(0,1fr))",gap:5,padding:"4px 8px"}}>
            {["box","cylinder","sphere","cone","disc","torus"].map(shape=>
              <button key={shape} type="button" className="slicerAddModelChoice"
                onClick={()=>{setSolidRequest({kind:"modifier",shape,id:Date.now()});setModifierShapeMenuOpen(false);setAddModelMenuOpen(false);setMobilePane("plate");}}>
                {shape[0].toUpperCase()+shape.slice(1)}
              </button>)}
          </div>}
          <button type="button" className="slicerAddModelChoice" disabled={!objects.length||!canEdit||busy} onClick={() => {
            setSolidRequest({kind:"negative",id:Date.now()});setAddModelMenuOpen(false);setMobilePane("plate");
          }}><SlicerUiIcon name="cut" /> Add negative volume</button>
        </div>
  );
  const modelToolbar = (
<div className="slicerPrepareTools" role="toolbar" aria-label="Model editing tools">
      <span className="slicerToolTooltip" onMouseEnter={() => setToolDescriptor("Undo · Ctrl+Z")}
        onMouseLeave={() => setToolDescriptor("")}
        onFocus={() => setToolDescriptor("Undo · Ctrl+Z")}
        onBlur={() => setToolDescriptor("")}>
        <button type="button" disabled={!undoRef.current.length || busy} onClick={undo}
          aria-label="Undo"><SlicerUiIcon name="undo" /><span className="slicerToolButtonLabel">Undo</span></button>
      </span>
      <span className="slicerToolTooltip" onMouseEnter={() => setToolDescriptor("Redo · Ctrl+Y")}
        onMouseLeave={() => setToolDescriptor("")}
        onFocus={() => setToolDescriptor("Redo · Ctrl+Y")}
        onBlur={() => setToolDescriptor("")}>
        <button type="button" disabled={!redoRef.current.length || busy} onClick={redo}
          aria-label="Redo"><SlicerUiIcon name="redo" /><span className="slicerToolButtonLabel">Redo</span></button>
      </span>
      {TOOLS.map((tool,index) => <div className={"slicerToolTooltip" + (index>0&&TOOLS[index-1].group!==tool.group?" slicerToolGroupStart":"") + (((tool.target === "auto_orient" && autoOrientMenuOpen) || (tool.target === "import" && addModelMenuOpen)) ? " slicerToolOptionsOpen" : "")} key={tool.name}
        onMouseEnter={() => setToolDescriptor(
          tool.target==="variable_layers" && prusaMmuVariableLayersUnsupported ?
          prusaMmuVariableLayersReason :
          NATIVE_TOOL_FEATURES[tool.target] ?
          tool.name + " · " + (engineCapabilities[NATIVE_TOOL_FEATURES[tool.target]]?.reason || "Native export has not been verified.") :
          tool.pending ? tool.name + " · Not yet available: " + tool.pending : tool.name)}
        onMouseLeave={() => setToolDescriptor("")}
        onFocus={() => setToolDescriptor(
          tool.target==="variable_layers" && prusaMmuVariableLayersUnsupported ?
            prusaMmuVariableLayersReason :
          tool.pending ? tool.name + " · Not yet available: " + tool.pending : tool.name)}
        onBlur={() => setToolDescriptor("")}
        data-tooltip={tool.target==="variable_layers" && prusaMmuVariableLayersUnsupported ?
            prusaMmuVariableLayersReason :
          NATIVE_TOOL_FEATURES[tool.target] ?
          tool.name + " · " + (engineCapabilities[NATIVE_TOOL_FEATURES[tool.target]]?.reason || "Not verified for this engine/version. Try OrcaSlicer for draft editing.") :
          tool.pending ? tool.name + " · Not yet available: " + tool.pending
          : tool.expandable ? tool.name + " · Options in the Measure panel" : tool.name}>
        <button type="button"
          className={((tool.target === "x_mm" && toolMode === "move") ||
            (tool.target === "rotation_deg" && toolMode === "rotate") ||
            (tool.target === "scale_percent" && toolMode === "scale") ||
            (tool.target === "measure" && measurementVisible) ||
            (tool.target === "paint_support" && toolMode === "paint_support") ||
            (tool.target === "paint_seam" && toolMode === "paint_seam") ||
            (tool.target === "paint_fuzzy" && toolMode === "paint_fuzzy") ||
            (tool.target === "variable_layers" && toolMode === "variable_layers") ||
            (tool.target === "paint_colour" && toolMode === "paint_colour") ||
            (tool.target === "lay_face" && toolMode === "lay_face") ||
            (tool.target === "auto_orient" && autoOrientMenuOpen) ||
            (tool.target === "import" && addModelMenuOpen)) ? "isActive" : ""}
          aria-pressed={["paint_colour","paint_support","paint_seam","paint_fuzzy"].includes(tool.target) ? toolMode === tool.target : tool.target === "measure" ? measurementVisible :
            tool.target === "lay_face" ? toolMode === "lay_face" :
            tool.target === "auto_orient" ? autoOrientMenuOpen :
            ["x_mm", "rotation_deg", "scale_percent"].includes(tool.target)
            ? (tool.target === "x_mm" ? toolMode === "move"
              : tool.target === "rotation_deg" ? toolMode === "rotate" : toolMode === "scale") : undefined}
          aria-label={tool.name}
          aria-expanded={tool.target === "import" ? addModelMenuOpen : tool.target === "auto_orient" ? autoOrientMenuOpen : undefined}
          aria-controls={tool.target === "import" ? "slicer-add-model-toolbar-options" : tool.target === "auto_orient" ? "slicer-auto-orient-toolbar-options" : undefined}
          disabled={!!tool.pending || !canEdit || busy ||
            (tool.target==="variable_layers" && prusaMmuVariableLayersUnsupported &&
              !objects.some(row=>row.variable_layer_profile?.bands?.length)) ||
            (activeModifier && !["import","add_plate","duplicate","remove","center","focus","x_mm","rotation_deg","scale_percent"].includes(tool.target)) ||
            (NATIVE_TOOL_FEATURES[tool.target] && !["draft_only","test_only","verified"].includes(
              engineCapabilities[NATIVE_TOOL_FEATURES[tool.target]]?.status)) ||
            (tool.target==="add_plate" && plates.length>=8) ||
            (!["import","add_plate"].includes(tool.target) && !objects.length)}
          onClick={event => selectTool(tool,event)}><SlicerUiIcon name={tool.icon || "others"} size={22}/><span className="slicerToolButtonLabel">{TOOL_SHORT_LABELS[tool.name] || tool.name}</span></button>
        {tool.target === "import" && addModelMenuOpen && (
          toolPopupStyle?.position === "fixed"
            ? createPortal(
                <div className="slicerAddModelOverlay" role="presentation"
                  onMouseDown={event => { if (event.target === event.currentTarget) setAddModelMenuOpen(false); }}>
                  {addModelMenu}
                </div>,
                document.body
              )
            : addModelMenu
        )}
        {tool.target === "auto_orient" && autoOrientMenuOpen && <div className="slicerToolOptions slicerAutoOrientMenu" style={toolPopupStyle} id="slicer-auto-orient-toolbar-options" role="group" aria-label="Auto-orient choices">
          <div className="slicerToolOptionsHeader"><strong>Auto-orient</strong><button type="button" onClick={() => setAutoOrientMenuOpen(false)}>Close</button></div>
          {[
            ["balanced", "Balanced", "Balance estimated time, material, support need and failure risk"],
            ["supports", "Fewest supports", "Prefer orientations with less unsupported geometry"],
            ["speed", "Fastest print", "Prioritise estimated print time and model height"],
          ].map(([goal, name, description]) => <button key={goal} type="button" className="slicerAutoOrientMenuChoice"
            title={description} onClick={() => {
              setAutoOrientGoal(goal);
              setAutoOrientRequest(request => request + 1);
              setAutoOrientMenuOpen(false);
            }}><strong>{name}</strong><span aria-hidden="true">ⓘ</span></button>)}
        </div>}
      </div>)}
      <div className="slicerToolbarDescriptor" role="status" aria-live="off">{toolDescriptor || "\u00a0"}</div>
    </div>
  );
  const sliceDisabled = busy || !!curaProjectPending || (curaPreviewMode
    ? curaPreviewMode.nozzleBlocked || curaPreviewMode.objectOverridesBlocked || !activePlateReady ||
      conflictsBlockSlice || objects.length > 12 || !curaToolsReady || (curaPreviewMode.towerEnabled && !primeTower)
    : !activePlateReady || !profilesReady || !workerConfigured || conflictsBlockSlice || objectSettingsPending || !!stockBlockReason ||
      !!bedBlockReason || elegooRuntimeUnavailable || !!crealityImportedMaterialLimit || crealityExpandedSettingsBlocked ||
      (hasPaintedColours && !paintedNativeReady) || prusaMaterialRoutingPending || materialRoutingPending);
  const hasSliceMenu = !curaProjectPending && (!curaPreviewMode || curaPreviewMode.batchAvailable) && !stockPrusa3;
  const sliceMenuDisabled = busy || (curaPreviewMode ? !projectHasModels
    : !!bedBlockReason || !plateReady || !profilesReady || !workerConfigured);
  const batchSliceDisabled = busy || (curaPreviewMode ? !projectHasModels
    : !!bedBlockReason || !projectHasModels || objectSettingsPending || projectRoutingPending);
  const sliceAction = position => {
    const top = position === "top";
    const open = hasSliceMenu && !sliceMenuDisabled && openSliceMenu === position;
    const menuId = sliceMenuId + "-" + position;
    return <div className={"slicerSliceSplit" + (hasSliceMenu ? "" : " slicerSliceSplitSingle")}
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget))
          setOpenSliceMenu(value => value === position ? null : value);
      }}
      onKeyDown={event => {
        if (event.key !== "Escape" || !open) return;
        event.stopPropagation();
        setOpenSliceMenu(null);
        event.currentTarget.querySelector("[aria-haspopup=menu]")?.focus();
      }}>
      <button type="button" className="primary" aria-label={top ? "Slice from top" : undefined}
        aria-describedby={bedBlockReason && !draftBlockReason ? "slicer-workbench-slice-status" : undefined}
        disabled={sliceDisabled}
        onClick={() => { setOpenSliceMenu(null); onSlice?.(); }}>Slice</button>
      {hasSliceMenu && <button type="button" aria-label={top ? "Top slice options" : "More slicing options"}
        aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined}
        disabled={sliceMenuDisabled}
        onClick={() => setOpenSliceMenu(value => value === position ? null : position)}>▾</button>}
      {open && <div id={menuId} className="slicerSliceMenu" role="menu">
        <button type="button" role="menuitem" disabled={sliceDisabled}
          onClick={() => { setOpenSliceMenu(null); onSlice?.(); }}>Slice active plate</button>
        <button type="button" role="menuitem" disabled={batchSliceDisabled}
          onClick={() => { setOpenSliceMenu(null); onSliceAll?.(); }}>
          Slice all plates ({plates.filter(plate => plate.objects.length).length})
        </button>
      </div>}
    </div>;
  };
  return <section className="panel printingSection slicerPrepareWorkspace"
    aria-label="Interactive slicer Prepare workspace">
    <div className="slicerPrepareHeader">
      <div>
        <span className="settingsEyebrow">MakerVault Slicer · Prepare</span>
        <h3>Interactive model editor</h3>
        <p>Engine: {engine || "Not selected"} · Printer: {printer || "Not selected"} ·
          Native profiles remain engine-specific.</p>
        {stockPrusa3 && <p role="status">Experimental stock-only slicing: one centred STL, stock 0.4 mm nozzle, private G-code preview. Physical printer submission is not qualified.</p>}
      </div>
      <div className="slicerPrepareHeaderActions">
        <button type="button" className="slicerChangeProfiles" onClick={onChangeProfiles}>
          <SlicerUiIcon name="others" /> Change profiles
        </button>
        {sliceAction("top")}
      </div>
    </div>
    <nav className="slicerMobilePaneTabs" role="tablist" aria-label="Mobile slicer workspace">
      {[
        ["plate", "Build", "slicer-prepare-plate"],
        ["models", "Printer & Filament", "slicer-prepare-models"],
        ["settings", "Print Settings", "slicer-prepare-settings"],
      ].map(([key, label, target]) => <button key={key} id={`slicer-mobile-tab-${key}`}
        type="button" role="tab" aria-selected={mobilePane === key}
        aria-controls={target} className={mobilePane === key ? "selected" : ""}
        onClick={() => setMobilePane(key)} title={label}>
        <SlicerUiIcon name={key === "models" ? "printer" : key} size={18} />
        <span className="slicerMobileTabLabel">{label}</span>
      </button>)}
    </nav>
    <div className="slicerPrepareStructure" data-mobile-pane={mobilePane}>
      <div id="slicer-prepare-models" className="slicerPrepareLeftRail" aria-labelledby="slicer-mobile-tab-models">
        <section className="slicerPreparePrinter" aria-label="Selected printer configuration">
          <span className="slicerPreparePrinterCaption">Printer</span>
          <div className="slicerPreparePrinterIdentity">
            {printerCatalogueImage?.url && printerCatalogueImage.url !== failedPrinterCatalogueImage ? (
              <img src={printerCatalogueImage.url} alt={printerCatalogueImage.alt} loading="lazy" referrerPolicy="no-referrer"
                onError={() => setFailedPrinterCatalogueImage(printerCatalogueImage.url)} />
            ) : ((printerDetails?.multi_material_installed && printerDetails?.catalogue?.image_multi_material)
              || printerDetails?.catalogue?.image) ? (
              <img src={(printerDetails.multi_material_installed && printerDetails.catalogue.image_multi_material)
                || printerDetails.catalogue.image}
                alt={printerDetails?.catalogue?.display_name || printerDetails?.model || "Selected printer"}
                loading="lazy" />
            ) : (
              <span className="slicerPreparePrinterFallback" aria-hidden="true">
                <svg viewBox="0 0 64 64" fill="none" stroke="currentColor" strokeWidth="2.4">
                  <path d="M11 13h42v40H11zM19 22h26M16 45h32M32 22v20M21 45l6-7h10l6 7" />
                  <path d="M32 27l-5 7h10zM7 56h50" />
                </svg>
              </span>
            )}
            <strong>{printerDetails?.name || printer || "No printer selected"}</strong>
          </div>
          <div className="slicerPreparePrinterMeta">
            <span>Nozzle: {nozzleMm ? Number(nozzleMm).toFixed(2) + " mm" : "Not selected"}</span>
            <span style={{display:"inline-flex",alignItems:"center",gap:5}}>
              <BedIllustration type={plateType} small/>
              Build plate: {selectedPlateType}
            </span>
            <span>Build area: {Array.isArray(plate?.size_mm)
              ? plate.size_mm.slice(0, 2).join(" × ") + " mm" : "Unknown"}</span>
          </div>
          <span className="slicerPreparePrinterProfile">{selectedProfiles?.printer || "Native printer profile not selected"}</span>
          <button type="button" onClick={onChangeProfiles}>Change printer/profile</button>
          <button type="button" onClick={() => onOpenDevice?.(printerId)}
            disabled={!printerId || !onOpenDevice}
            title={printerId ? "Open this printer's live monitoring in 3D Printing" : "Select a physical printer first"}>
            Device
          </button>
        </section>
        <aside className="slicerPrepareTree" aria-label="Build plate object tree">
        <h4>{plateLabel || "Plate 1"} · Objects ({allPlateRows.length})</h4>
        {objects.length === 0 && <p>Add an STL to start editing. Any saved independent volumes remain on this plate.</p>}
        {allPlateRows.length > 0 && <div className="slicerAssemblyActions">
          <div>
            <button type="button" disabled={!canEdit || busy || selectedRows.length < 2}
              onClick={assembleSelected}>Assemble selection</button>
            <button type="button" disabled={!canEdit || busy || !activeAssembly}
              onClick={disassembleSelected}>Disassemble</button>
            <button type="button" disabled={!canEdit||busy||!removableAssemblyMembers.length}
              onClick={removeSelectedFromAssembly}>Remove selected from assembly</button>
          </div>
          <button type="button" className="slicerAssemblySelectionToggle"
            aria-expanded={assemblySelectionOpen} aria-controls="slicer-assembly-selection"
            onClick={() => setAssemblySelectionOpen(current => !current)}>
            {assemblySelectionOpen ? "Hide model selection" : "Select models"}
            {validSelection.length > 0 ? " (" + validSelection.length + " selected)" : ""}
          </button>
          {assemblySelectionOpen && <div id="slicer-assembly-selection"
            className="slicerAssemblySelectionList" role="group"
            aria-label="Select models and volumes for assembly">
            <p>Tick models and volumes for selection actions. Ctrl-click also works on desktop.</p>
            <label className="slicerAssemblySelectionRow">
              <input type="checkbox" checked={allSelected}
                ref={node => { if (node) node.indeterminate = !allSelected && selectableRows.some(row => validSelection.includes(row.instance_id)); }}
                disabled={!canEdit || busy || !selectableRows.length} onChange={toggleSelectAll} />
              <span>Select all</span>
            </label>
            {modelTreeRows.map((row, index) =>
              <label key={row.instance_id} className={"slicerAssemblySelectionRow"+(row.detached?" unavailable":"")}>
                <input type="checkbox" checked={validSelection.includes(row.instance_id)}
                  disabled={!canEdit || busy || !!row.detached}
                  onChange={event => chooseAssemblyPart(row.instance_id, event.target.checked)} />
                <span>{row.isPlateVolume
                  ? (row.shape?.[0]?.toUpperCase() || "") + (row.shape?.slice(1) || "") + " " +
                    (row.kind === "negative" ? "negative volume" : "parameter modifier")
                  : (objects.findIndex(item => item.instance_id === row.instance_id) + 1) + ". " + itemName(row)}
                  {row.assembly_id && <small>Assembly member</small>}
                  {row.detached && <small>Add a printable model before assembling this volume.</small>}
                </span>
              </label>)}
            <div className="slicerAssemblySelectionFooter">
              <span role="status">{validSelection.length} selected</span>
              <button type="button" disabled={!canEdit || busy || !selectedModels.length ||
                  (bulkPrusaNative ? !prusaNativeTools : !liveMaterials.length)}
                aria-expanded={bulkFilamentOpen} onClick={() => setBulkFilamentOpen(current => !current)}>
                Change filament for selected
              </button>
              <button type="button" disabled={!validSelection.length}
                onClick={() => {setSelectedIds([]);setSelectedId("");setSelectedModifierId(null);}}>
                Clear selection
              </button>
            </div>
            {bulkFilamentOpen && selectedModels.length > 0 && <div className="slicerModelFilamentChoices">
              <strong>Assign one filament to {selectedModels.length} selected model(s)</strong>
              <small>Base material only; painted colours and modifier volumes remain unchanged.</small>
              {bulkPrusaNative ? Array.from({length:prusaNativeTools?.tool_count || 0},(_,index) => {
                const profile = filamentProfiles.find(item => String(item.id) ===
                  String(prusaNativeTools.filament_profile_ids?.[index]));
                return <button type="button" key={index} disabled={!canEdit || busy || !profile}
                  onClick={() => changeSelectedPrusaNativeTool(index + 1)}>
                  Native T{index} · {profile?.name || "Choose a filament profile in Prusa native tools"}
                </button>;
              }) : liveMaterials.map(slot => <button type="button" key={slot.id} disabled={!canEdit || busy}
                onClick={() => changeModelsPreviewFilament(selectedModels.map(model => model.instance_id), slot)}>
                <span className="slicerLiveMaterialSwatch" style={{backgroundColor:validSlotColor(slot) || "#697b91"}} aria-hidden="true" />
                <span>{slotName(slot)}</span>
              </button>)}
            </div>}
          </div>}
        </div>}
        {selectedModels.length>0 && plates.length>1 && <div className="slicerMoveToPlate">
          <label>Move {selectedModels.length} selected to plate
            <select value={movePlateTarget}
              onChange={event=>setMovePlateTarget(event.target.value)}>
              <option value="">Choose destination</option>
              {plates.filter(p=>p.id!==activePlateId).map(p=>
                <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <button type="button" disabled={!canEdit||busy||!movePlateTarget}
            onClick={()=>{
              onMoveModelsToPlate?.(selectedModels.map(item=>item.instance_id),movePlateTarget);
              setSelectedIds([]);setSelectedId("");setMovePlateTarget("");
            }}>Move models</button>
        </div>}
        {modelTreeRows.map((object, index) => {
          const assembly = object.assembly_id;
          const members = assembly ? modelTreeRows.filter(row=>row.assembly_id===assembly) : [];
          const firstMember = assembly && members[0]?.instance_id===object.instance_id;
          const expanded = assembly && expandedAssemblies.includes(assembly);
          if (object.detached) return <div key={object.instance_id} className="slicerPrepareModelEntry">
            <span className="slicerPrepareModelName">{object.shape} {object.kind==="negative"?"negative volume":"parameter modifier"} · saved independently</span>
            <button type="button" disabled={!canEdit || busy}
              onClick={()=>onRemovePlateVolumes?.([object.id])}>Remove volume</button>
            <small>Add a printable model to this plate to edit its volume.</small>
          </div>;
          if (object.isPlateVolume) return <React.Fragment key={object.instance_id}>
            {firstMember && <div className="slicerAssemblyTreeHeader">
              <button type="button" className={members.every(row=>validSelection.includes(row.instance_id))?"selected":""}
                onClick={event=>selectMultiple(object.instance_id,event.ctrlKey||event.metaKey||event.shiftKey)}>
                <SlicerUiIcon name="models"/> Assembly · {members.length} parts
              </button>
              <button type="button" aria-expanded={!!expanded}
                onClick={()=>setExpandedAssemblies(current=>expanded?current.filter(id=>id!==assembly):[...current,assembly])}>
                {expanded?"−":"+"}
              </button>
            </div>}
            {(!assembly || expanded) && <div className={"slicerPrepareModelEntry"+(assembly?" slicerAssemblyTreePart":"")}>
              <button type="button" className={validSelection.includes(object.id)?"selected":""}
                aria-pressed={validSelection.includes(object.id)}
                onClick={event=>selectModifier(object.owner_instance_id,object.id,event.ctrlKey||event.metaKey||event.shiftKey)}>
                <span aria-hidden="true" style={{color:object.kind==="negative"?"#fb7185":"#22d3ee"}}>
                  <SlicerUiIcon name="models" size={20}/>
                </span>
                <span className="slicerPrepareModelName">{object.shape[0].toUpperCase()+object.shape.slice(1)} {object.kind==="negative"?"negative volume":"parameter modifier"}</span>
              </button>
              <button type="button" className="slicerModelEditText"
                disabled={!canEdit || busy} aria-label={"Edit "+object.shape+" "+(object.kind==="negative"?"negative volume":"parameter modifier")}
                onClick={()=>{
                  selectModifier(object.owner_instance_id, object.id);
                  setMobilePane("plate");
                  setSolidRequest({kind:object.kind==="negative"?"negative":"modifier",
                    editTargetId:object.owner_instance_id,editVolumeId:object.id,
                    id:Date.now()+Math.random()});
                }}>Edit volume</button>
            </div>}
          </React.Fragment>;
          return <React.Fragment key={object.instance_id}>
          {firstMember && <div className="slicerAssemblyTreeHeader">
            <button type="button" className={members.every(row=>validSelection.includes(row.instance_id))?"selected":""}
              aria-label={"Select assembly of "+members.length+" parts"}
              onClick={event=>selectMultiple(object.instance_id,event.ctrlKey||event.metaKey||event.shiftKey)}>
              <SlicerUiIcon name="models"/> Assembly · {members.length} parts
            </button>
            <button type="button" aria-expanded={!!expanded} aria-label={expanded?"Collapse assembly":"Expand assembly"}
              onClick={()=>setExpandedAssemblies(current=>expanded?
                current.filter(id=>id!==assembly):[...current,assembly])}>
              {expanded?"−":"+"}
            </button>
          </div>}
          {(!assembly || expanded) && <div className={"slicerPrepareModelEntry"+(assembly?" slicerAssemblyTreePart"+(members.at(-1)?.instance_id===object.instance_id?" slicerAssemblyTreeLast":""):"")}>
          <button type="button"
            className={validSelection.includes(object.instance_id) ? "selected" : ""}
            onClick={event => selectMultiple(object.instance_id, event.ctrlKey || event.metaKey || event.shiftKey, !!assembly)}
            aria-pressed={validSelection.includes(object.instance_id)}>
            {(() => {
              const mapping = object.material_slot;
              const samePrinter = mapping && String(mapping.printer_id) === String(printerId);
              const liveSlot = samePrinter ? liveMaterials.find(slot =>
                String(slot.id) === String(mapping.slot_id)) : null;
              const rawMaterial = liveSlot?.material || "";
              const material = /^([A-Z]{2,6})(?:[- /]|$)/i.exec(rawMaterial.trim())?.[1]?.toUpperCase()
                || rawMaterial.trim().slice(0, 5).toUpperCase() || "";
              const slotNumber = mapping && Number.isInteger(Number(mapping.slot_index))
                ? Number(mapping.slot_index) + 1 : null;
              const status = !mapping ? "No printer slot assigned"
                : !samePrinter ? "Assigned to a different printer — reassign before printing"
                : !liveSlot ? "Assigned slot is no longer loaded — recheck before printing"
                : "Intended slot: " + slotName(liveSlot) + " (draft mapping only)";
              return <>
                <span className="slicerPrepareModelSwatch slicerPrepareMaterialSwatch"
                  style={{ background: object.color, color: materialTextColor(object.color) }}
                  title={liveSlot ? (rawMaterial || "Unknown material") : "Model preview colour"}
                  aria-hidden="true">{material}</span>
                <span className="slicerPrepareModelName">{objects.findIndex(row=>row.instance_id===object.instance_id) + 1}. {itemName(object)}</span>
                {mapping && <span className={"slicerPrepareSlotBadge"+(samePrinter && liveSlot ? "" : " stale")}
                  title={status} aria-hidden="true">{slotNumber ?? "?"}</span>}
                <span className="sr-only">{status}</span>
              </>;
            })()}
          </button>
          {object.text_model && <button type="button" className="slicerModelEditText"
            disabled={!canEdit || busy} onClick={()=>{
              selectSingle(object.instance_id);
              setMobilePane("plate");
              setSolidRequest({kind:"text",editTargetId:object.instance_id,
                id:Date.now()+Math.random()});
            }}>Edit text</button>}
          <label className="slicerModelDisplayColour">
            Thumbnail colour
            <input type="color" disabled={!canEdit || busy}
              aria-label={"Manual thumbnail colour for " + itemName(object)}
              value={effectivePreviewColour(object)}
              onChange={event => {
                const hex = event.target.value.toUpperCase();
                updatePlate(latest.current.map(row => row.instance_id === object.instance_id
                  ? {...row, display_color_override: hex} : row));
                onManualColorChange?.(object.instance_id);
              }}/>
          </label>
          {object.display_color_override && <button type="button"
            disabled={!canEdit || busy}
            onClick={() => updatePlate(latest.current.map(row =>
              row.instance_id === object.instance_id
                ? {...row, display_color_override: undefined} : row))}>
            Use loaded filament colour
          </button>}
          <button type="button" className="slicerModelChangeFilament"
            disabled={!canEdit || busy || (!liveMaterials.length && !object.material_slot)}
            aria-expanded={filamentPickerId === object.instance_id}
            onClick={() => {
              selectSingle(object.instance_id);
              setFilamentPickerId(current => current === object.instance_id ? "" : object.instance_id);
              setFilamentNotice("");
            }}>Change filament</button>
          {filamentPickerId === object.instance_id && <div className="slicerModelFilamentChoices">
            <strong>Loaded printer slots · intended mapping only</strong>
            {!liveMaterials.length && <small>No loaded slots reported. An existing assignment can still be cleared.</small>}
            {liveMaterials.map(slot => <button type="button" key={slot.id}
              disabled={!canEdit || busy}
              onClick={() => changeModelPreviewFilament(object.instance_id, slot)}>
              <span className="slicerLiveMaterialSwatch"
                style={{ backgroundColor: validSlotColor(slot) || "#697b91" }} aria-hidden="true" />
              <span>{slotName(slot)}</span>
            </button>)}
            {object.material_slot && <button type="button" disabled={!canEdit||busy}
              onClick={() => clearModelFilament(object.instance_id)}>Clear intended slot</button>}
          </div>}
        </div>}

        </React.Fragment>})}
        {filamentNotice && <p className="slicerModelFilamentNotice" role="status">{filamentNotice}</p>}
        </aside>
        <section className="slicerLiveMaterialSlots" aria-label="Loaded printer filament slots">
          <div className="slicerLiveMaterialHeader"><strong>Loaded printer filaments</strong>
            <button type="button" disabled={materialRefreshing || !printerId} onClick={refreshPrinterMaterials}>
              {materialRefreshing ? "Refreshing…" : "Refresh"}
            </button>
          </div>
          {liveMaterials.map(slot => {
            const chosen=slotFilamentProfiles.find(row=>row.slot_id===String(slot.id));
            const profile=filamentProfiles.find(row=>row.id===chosen?.profile_id);
            const suggestion=slotMatch(slot);
            return <div className="slicerLiveMaterialSlot slicerLiveMaterialSlotCompact" key={slot.id}>
              <span className="slicerLiveMaterialSwatch slicerLiveMaterialSwatchRound"
                style={{backgroundColor:validSlotColor(slot)||"#697b91"}} aria-hidden="true"/>
              <div className="slicerLiveMaterialSummary">
                <strong title={slot.product_name || slot.material || "Unknown filament"}>
                  {slot.product_name || slot.material || "Unknown filament"}</strong>
                <small>Slot {(slot.slot_index??0)+1} · {slot.material||"Unknown"}</small>
                {resolveSlotLibrarySpool(slot,spools).spool && <small>Matched MakerVault spool · {resolveSlotLibrarySpool(slot,spools).spool.spool_id}</small>}
                <small>{profile ? "Profile: " + profile.name +
                  (profile.status === "verified" ? " · Worker verified" : " · Imported")
                  : suggestion.level === "exact" ? "Matching installed profile found"
                  : suggestion.level === "ambiguous" ? "Multiple matching profiles — choose one"
                  : suggestion.level === "fallback" ? "Similar installed profiles available for review"
                  : "No matching native profile installed"}</small>
              </div>
              <div className="slicerLiveMaterialActions">
                <button type="button" onClick={()=>setDetailsSlotId(String(slot.id))}
                  aria-label={"Details for "+slotName(slot)}>Details</button>
                <button type="button" disabled={!canEdit||busy}
                  onClick={()=>setEditingSlotProfile(String(slot.id))}
                  aria-label={"Choose filament profile for "+slotName(slot)}>Profile</button>
              </div>
              {!profile && suggestion.suggestions.length > 0 && <div className="slicerSlotProfileSuggestions">
                <label>Suggested native profile
                  <select value="" disabled={!canEdit || busy} onChange={event => {
                    const id=event.target.value;
                    if (!id) return;
                    assignLoadedSlotProfile(slot,id);
                  }}>
                    <option value="">Review profile match…</option>
                    {suggestion.suggestions.map(row=><option key={row.id} value={row.id}>{row.name}</option>)}
                  </select>
                </label>
              </div>}
              {!profile && canSearchSlotProfiles && <div className="slicerSlotProfileSuggestions">
                {slotOfficialError && <small role="alert" className="formError">{slotOfficialError}</small>}
                <button type="button" disabled={Boolean(slotOfficialBusy) || slotImportBusy || busy || !canEdit}
                  onClick={() => findOfficialSlotProfiles(slot)}>
                  {slotOfficialBusy === String(slot.id) ? "Searching…" : "Find official profiles"}
                </button>
                {slotOfficialSearched[String(slot.id)] && <div>
                  {!(slotOfficialResults[String(slot.id)] || []).length && <small>No matching profiles found.</small>}
                  {(slotOfficialResults[String(slot.id)] || []).length > 0 && <>
                    <label>Available profiles
                      <select value={slotOfficialSelections[String(slot.id)] || ""}
                        onChange={event => setSlotOfficialSelections(current =>
                          ({...current,[String(slot.id)]:event.target.value}))}>
                        <option value="">Choose profile…</option>
                        {(slotOfficialResults[String(slot.id)] || []).map(row =>
                          <option key={officialSlotCandidateKey(row)} value={officialSlotCandidateKey(row)}>
                            {row.name} ({row.vendor})
                          </option>)}
                      </select>
                    </label>
                    <button type="button" disabled={slotImportBusy || !slotOfficialSelections[String(slot.id)]}
                      onClick={() => {
                        const selected=(slotOfficialResults[String(slot.id)] || []).find(row =>
                          officialSlotCandidateKey(row) === slotOfficialSelections[String(slot.id)]);
                        if (selected) importOfficialSlotProfile(slot,selected);
                      }}>Import & assign</button>
                  </>}
                </div>}
              </div>}
            </div>;
          })}
          {detailsSlotId && createPortal(<div className="slicerFlushModalBackdrop"
            onMouseDown={e=>{if(e.target===e.currentTarget)setDetailsSlotId(null);}}>
            <section className="slicerFlushModal slicerSlotProfileModal" role="dialog"
              aria-modal="true" aria-label="Loaded filament details">
              <header className="slicerFlushModalHeader">
                <h3>Loaded filament details</h3>
                <button type="button" onClick={()=>setDetailsSlotId(null)} aria-label="Close filament details">✕</button>
              </header>
              <div className="slicerFlushModalBody">
                {liveMaterials.filter(slot=>String(slot.id)===detailsSlotId).map(slot=>{
                  const chosen=slotFilamentProfiles.find(row=>row.slot_id===String(slot.id));
                  const profile=filamentProfiles.find(row=>row.id===chosen?.profile_id);
                  return <div key={slot.id} className="slicerSlotDetails">
                    <div className="slicerFlushSlotLabel"><span className="slicerLiveMaterialSwatch slicerLiveMaterialSwatchRound"
                      style={{backgroundColor:validSlotColor(slot)||"#697b91"}}/>
                      <strong>{slot.product_name||slot.material||"Unknown filament"}</strong></div>
                    <p>{slot.system_label||"Printer material"} · Slot {(slot.slot_index??0)+1}</p>
                    <p>{slot.spool_code||"Unlinked spool"}</p>
                    <p>Material: {slot.material||"Unknown"}</p>
                    <p>Remaining: {slot.remaining_percent==null?"Not reported":Math.round(slot.remaining_percent)+"%"}</p>
                    <p>Filament profile: {profile?.name||"Not assigned"}</p>
                    <button type="button" onClick={()=>{setDetailsSlotId(null);setEditingSlotProfile(String(slot.id));}}>
                      Change filament profile</button>
                  </div>;
                })}
              </div>
              <footer className="slicerFlushModalFooter">
                <button type="button" onClick={()=>setDetailsSlotId(null)}>Done</button>
              </footer>
            </section>
          </div>,document.body)}
          {editingSlotProfile && createPortal(<div className="slicerFlushModalBackdrop"
             onMouseDown={e=>{if(e.target===e.currentTarget)setEditingSlotProfile(null);}}>
            <section className="slicerFlushModal slicerSlotProfileModal" role="dialog"
              aria-modal="true" aria-label="Choose per-slot filament profile">
              <header className="slicerFlushModalHeader"><h3>Slot filament profile</h3>
                <button type="button" onClick={()=>setEditingSlotProfile(null)}>✕</button>
              </header>
              <div className="slicerFlushModalBody">
                <p className="projectUploadHint">Choose an imported native filament preset for this slot.
                  A single assigned slot's native preset is used automatically when slicing. Physical multi-slot tool routing still requires validation.</p>
                <label>Native filament preset
                  <select value={slotFilamentProfiles.find(row=>row.slot_id===editingSlotProfile)?.profile_id||""}
                    onChange={e=>{
                      const slot=liveMaterials.find(row=>String(row.id)===editingSlotProfile);
                      if(slot)assignLoadedSlotProfile(slot,e.target.value);
                    }}>
                    <option value="">No slot profile selected · slicing blocked when this slot is assigned</option>
                    {filamentProfiles.map(profile=><option key={profile.id} value={profile.id}>
                      {profile.name}
                    </option>)}
                  </select>
                </label>
                {!filamentProfiles.length&&<p className="projectUploadHint">No native filament presets are installed for this slicer engine and version.{canSearchSlotProfiles ? " Find an official preset below." : ""}</p>}
                {canSearchSlotProfiles && liveMaterials.filter(slot => String(slot.id) === editingSlotProfile).map(slot =>
                  <div key={slot.id} className="slicerSlotProfileSuggestions">
                    <button type="button" disabled={!canEdit || busy || slotImportBusy || Boolean(slotOfficialBusy)}
                      onClick={() => findOfficialSlotProfiles(slot)}>
                      {slotOfficialBusy === String(slot.id) ? "Searching…" : "Find official profiles"}
                    </button>
                    {slotOfficialSearched[String(slot.id)] && <>
                      {!(slotOfficialResults[String(slot.id)] || []).length && <p className="projectUploadHint">No matching official filament presets were found.</p>}
                      {!!(slotOfficialResults[String(slot.id)] || []).length && <>
                        <label>Available official profiles
                          <select value={slotOfficialSelections[String(slot.id)] || ""}
                            disabled={slotImportBusy || !canEdit}
                            onChange={event => setSlotOfficialSelections(current => ({...current,[String(slot.id)]:event.target.value}))}>
                            <option value="">Choose official profile…</option>
                            {(slotOfficialResults[String(slot.id)] || []).map(row =>
                              <option key={officialSlotCandidateKey(row)} value={officialSlotCandidateKey(row)}>
                                {row.name} ({row.vendor})
                              </option>)}
                          </select>
                        </label>
                        <button type="button" disabled={!canEdit || slotImportBusy || !slotOfficialSelections[String(slot.id)]}
                          onClick={() => {
                            const candidate = (slotOfficialResults[String(slot.id)] || []).find(row =>
                              officialSlotCandidateKey(row) === slotOfficialSelections[String(slot.id)]);
                            if (candidate) importOfficialSlotProfile(slot,candidate);
                          }}>
                          {slotImportBusy ? "Importing…" : "Import & assign"}
                        </button>
                      </>}
                    </>}
                    {slotOfficialError && <p className="formError" role="alert">{slotOfficialError}</p>}
                  </div>
                )}
              </div>
              <footer className="slicerFlushModalFooter">
                <button type="button" onClick={()=>setEditingSlotProfile(null)}>Done</button>
              </footer>
            </section>
          </div>,document.body)}
          <p role="status">{materialMessage}</p>
          {slotOfficialError && <p role="alert">{slotOfficialError}</p>}
          {activeEngine === "cura" ? <p>Cura uses native per-tool purge minimum and wipe on a qualified prime tower. Directional flushing matrices are not equivalent.</p> :
          activeEngine === "snapmakerorca" ? <div><p>Independent toolheads use native Prime volume and Enable prime tower in Process settings, not a shared-nozzle flushing matrix.</p>{flushSettings && <button type="button" disabled={!canEdit || busy} onClick={()=>onFlushSettingsChange?.(null)}>Clear incompatible flushing settings</button>}</div> :
          activeEngine === "anycubicslicernext" && anycubicTowerFlushShape ? <div>
            <p>Reviewed offline tower purge: set Prime tower width to 60 mm in Process settings, choose Enabled tower, explicitly enter the multiplier and both directional volumes (effective 80–260 mm³). Turn off Flush into infill, objects and support. Model/support purge is not included. Native output is independently audited before saving; firmware priming and physical printing remain unverified.</p>
            <SlicerFlushVolumes slots={liveMaterials.filter(slot => requiredMultiSlots.includes(String(slot.id)))} value={flushSettings}
              processProfileId={selectedProfiles?.process_id} engine={activeEngine} assignedSlotIds={requiredMultiSlots}
              onChange={onFlushSettingsChange} disabled={!canEdit || busy} />
          </div> : activeEngine === "anycubicslicernext" ? <div>
            <p>Anycubic Slicer Next calculates purge amounts from native filament colours. Manual directional flushing and flush multipliers are not yet verified by real G-code effects, so MakerVault preserves the original native process rather than silently ignoring your requested amounts. Prime tower placement is controlled separately.</p>
            {flushSettings && <button type="button" disabled={!canEdit || busy}
              onClick={()=>onFlushSettingsChange?.(null)}>Clear unverified custom flushing</button>}
          </div> : <SlicerFlushVolumes slots={liveMaterials} value={flushSettings}
            processProfileId={selectedProfiles?.process_id} engine={activeEngine}
            assignedSlotIds={requiredMultiSlots}
            onChange={onFlushSettingsChange} disabled={!canEdit || busy} />}
          {activeEngine==="prusaslicer" && !stockPrusa3 && <PrusaNativeToolEditor
            value={prusaNativeTools} onChange={onPrusaNativeToolsChange}
            printerTopology={prusaProfileTopology}
            models={objects.map(object=>({...object,label:itemName(object)}))}
            selectedModelIds={selectedModels.map(model => model.instance_id)}
            profileChoices={filamentProfiles} primaryProfileId={selectedProfiles?.filament_id}
            engineVersion={activeEngineVersion} primeTower={primeTower}
            onPrimeTowerChange={onPrimeTowerChange} disabled={!canEdit||busy}/>}
        </section>

      </div>
      <div id="slicer-prepare-plate" className="slicerPrepareScene" ref={editorRef} aria-labelledby="slicer-mobile-tab-plate">
      <div className="slicerPlateProjectNav" role="group" aria-label="Project build plates">
        <div className="slicerPlateProjectTabs">
          {plates.length>1 && <button type="button"
            className={showAllPlates?"active":""} aria-pressed={showAllPlates}
            onClick={()=>setShowAllPlates(true)}><SlicerUiIcon name="plates-overview" size={16}/> All plates</button>}
          {plates.map((item,index)=><button key={item.id} type="button"
            className={!showAllPlates&&item.id===activePlateId?"active":""}
            aria-current={item.id===activePlateId?"true":undefined}
            onClick={()=>{setShowAllPlates(false);onChoosePlate?.(item.id);}}>
            {item.name || "Plate "+(index+1)}
            <span className="slicerPlateProjectCount">{item.objects.length}</span>
          </button>)}
        </div>
        <button type="button" onClick={()=>{setShowAllPlates(false);onAddPlate?.();}} disabled={!canEdit||busy||plates.length>=8}
          aria-label="Add build plate" title="Add a new empty build plate">+ Plate</button>
        <button type="button" onClick={()=>onRemovePlate?.(activePlateId)}
          disabled={!canEdit||busy||plates.length<=1}
          aria-label="Remove active build plate">Remove</button>
      </div>

        {toolMode === "lay_face" && <p className="projectUploadHint" role="status">
          <strong>Lay on face:</strong> Tap or click the model face you want touching the build plate.
          MakerVault will rotate the model and place it back on the bed. Select the tool again to cancel.
        </p>}
        {showAllPlates && plates.length>1 ? <section className="slicerAllPlates" aria-label="All build plates overview">
          <div className="slicerAllPlatesHeading">
            <strong>All build plates</strong>
            <span>{plates.length} plates · {plates.reduce((sum,item)=>sum+item.objects.length,0)} models</span>
          </div>
          <div className="slicerAllPlatesGrid">
            {plates.map((entry,index)=>{
              const width=Number(plate?.size_mm?.[0])||260;
              const depth=Number(plate?.size_mm?.[1])||260;
              return <button type="button" key={entry.id}
                className="slicerAllPlatesCard"
                onClick={()=>{setShowAllPlates(false);onChoosePlate?.(entry.id);}}
                aria-label={"Edit "+entry.name+", "+entry.objects.length+" models"}>
                <span className="slicerAllPlatesCardTitle">
                  <strong>{index+1}. {entry.name}</strong>
                  <small>{entry.objects.length} models</small>
                </span>
                <svg viewBox="0 0 260 260" role="img"
                  aria-label={"Top-down plate placements for "+entry.name}>
                  <rect x="5" y="5" width="250" height="250" rx="5" fill="#293744" stroke="#6eaac5" strokeWidth="2"/>
                  {Array.from({length:9},(_,line)=>
                    <React.Fragment key={line}>
                      <path d={`M${30+line*25} 5V255`} stroke="#506478" strokeWidth=".5"/>
                      <path d={`M5 ${30+line*25}H255`} stroke="#506478" strokeWidth=".5"/>
                    </React.Fragment>)}
                  {entry.objects.map((item,itemIndex)=>{
                    const x=130+Number(item.x_mm||0)*250/width;
                    const y=130-Number(item.y_mm||0)*250/depth;
                    const angle=-Number(item.rotation_deg||0);
                    return <g key={item.instance_id}
                      transform={`translate(${Math.max(8,Math.min(252,x))} ${Math.max(8,Math.min(252,y))}) rotate(${angle})`}>
                      <rect x="-9" y="-9" width="18" height="18" rx="2"
                        fill={/^#[0-9a-f]{6}$/i.test(item.color||"")?item.color:"#8c80d9"}
                        stroke="#e8f3ff" strokeWidth="1" opacity=".88"/>
                      {itemIndex<25&&<text x="0" y="3" textAnchor="middle" fontSize="8" fill="#111827">{itemIndex+1}</text>}
                    </g>;
                  })}
                </svg>
                <span className="slicerAllPlatesOpen">Open plate for editing</span>
              </button>;
            })}
          </div>
        </section> : <SlicerPlateEditor key={activePlateId} plateIndex={Math.max(0,plates.findIndex(item=>item.id===activePlateId))} plateCount={plates.length||1} toolbar={modelToolbar} paintControls={variableLayerPanel || paintPanel} files={files} localAssets={localAssets}
          onLocalAssetsChange={onLocalAssetsChange} onPlateIssuesChange={onPlateIssuesChange} validationRefreshKey={validationRefreshKey} objects={objects} onChange={updatePlate}
          supportSettingState={supportSetting(curaPreviewMode ? curaPreviewMode.autoSupports :
            (processOverrides.enable_support ?? nativeProcessFields.enable_support?.current ?? nativeProcessFields.support_material?.current))}
          primeTower={primeTower} onPrimeTowerChange={onPrimeTowerChange}
          primeTowerEnabled={curaPreviewMode
            ? !!(curaPreviewMode.towerEnabled && curaPreviewMode.towerWidth && curaToolsReady)
            : ((["orcaslicer","crealityprint"].includes(activeEngine)) ||
            (activeEngine==="anycubicslicernext" &&
              (activeEngineVersion==="2.0.0.7" || anycubicNativeTowerQualified)) ||
            (activeEngine==="snapmakerorca" &&
              (snapmakerMultiReady || snapmakerPaintReady))) &&
            requiredMultiSlots.length>1 &&
            !snapmakerIndependentLayers && String(processOverrides.enable_prime_tower ?? nativeProcessFields.enable_prime_tower?.current ?? "1")!=="0" && flushSettings?.prime_tower!=="disabled"}
          primeTowerWidth={curaPreviewMode?.towerWidth || Number(processOverrides.prime_tower_width ??
            nativeProcessFields.prime_tower_width?.current ?? 35) || 35}
          colourPaintOptions={{mode:paintMode,slot:paintErase?null:(isSupportPainting?supportSlot:isSeamPainting?seamSlot:isFuzzyPainting?0:paintSlot),palette:paintPalette,
            radiusMm:paintBrushMm,angleDeg:paintAngle,minHeightMm:paintHeight[0],maxHeightMm:paintHeight[1],
            supportOverhangsOnly:supportOverhangsOnly,supportOverhangAngle:supportOverhangAngle}}
          onColourPaintHeightPick={z=>{
            if(!paintHeightFollow)return;
            setPaintHeight(([lower,upper])=>{
              const low=Math.max(0,Math.round(z*2)/2);
              const high=Math.round((low+paintHeightRange)*2)/2;
              return low===lower && high===upper?[lower,upper]:[low,high];
            });
          }}
          variableLayerPreview={toolMode==="variable_layers" ? variableBandDraft : null}
          onVariableLayerHeightPick={z=>{
            if(!variableBandFollow)return;
            const mm=Math.max(0,Math.round(z*2)/2);
            setVariableBandDraft(current=>{
              if(variableBandTarget==="from"){
                const span=Math.max(.5,current.to_mm-current.from_mm);
                const next={...current,from_mm:mm,to_mm:Math.min(1000,Math.round((mm+span)*2)/2)};
                return next.from_mm===current.from_mm&&next.to_mm===current.to_mm?current:next;
              }
              const next={...current,to_mm:Math.max(current.from_mm+.5,mm)};
              return next.to_mm===current.to_mm?current:next;
            });
          }}
          onVariableLayerHeightCommit={()=>setVariableBandFollow(false)}
          onColourPaintError={setPaintError}
          onPrimaryChange={onPrimaryChange} onFilesUploaded={onFilesUploaded}
          onManualColorChange={onManualColorChange} defaultColor={defaultColor}
          plate={plate} allowBundledArtwork={allowBundledArtwork} plateType={plateType} plateLabel={plateLabel}
          printerLabel={curaPreviewMode?.printer || selectedProfiles?.printer || printerDetails?.model || printerDetails?.name || ""}
          onPlateLabelChange={onPlateLabelChange} canEdit={canEdit && !busy} toolMode={toolMode} selectedInstanceId={selectedId}
          autoOrientGoal={autoOrientGoal} autoOrientRequest={autoOrientRequest}
          splitRequest={splitRequest} solidRequest={solidRequest}
          selectedInstanceIds={validSelection} selectionClearVersion={selectionClearVersion} onSelectModel={selectMultiple}
          selectedModifierId={activeModifier?.id || null} onSelectedModifierChange={(id,parentId,additive=false) => id ? selectModifier(parentId || selectedId, id, additive) : setSelectedModifierId(null)}
          onSelectedInstanceChange={selectSingle} measurementVisible={measurementVisible}
          measureMode={measureMode} measureUnit={measureUnit} measureSnapMode={measureSnapMode}
          measureClearVersion={measureClearVersion}
          onMeasureModeChange={setMeasureMode} onMeasureSnapModeChange={setMeasureSnapMode}
          onMeasureUnitChange={setMeasureUnit}
          onMeasureClear={() => setMeasureClearVersion(value => value + 1)}
          onMeasureFinish={() => setMeasurementVisible(false)}
          onExitToolMode={() => setToolMode("select")} />}
      </div>
      {settingsExpanded && !curaProjectPending ? createPortal(
        <div className="slicerSettingsModalBackdrop" role="presentation"
          onMouseDown={event => {
            if (event.target === event.currentTarget) setSettingsExpanded(false);
          }}>
          <div className="slicerSettingsModal" role="dialog" aria-modal="true"
            aria-label="Expanded print settings">
            {settingsPanel}
          </div>
        </div>, document.body
      ) : settingsPanel}
    </div>
    <div className="slicerPrepareActions">
      <div aria-live="polite">
        {objects.some(item => (item.fuzzy_skin_paint?.regions || []).length > 0) &&
          engineCapabilities.fuzzy_skin_paint?.status === "test_only" &&
          <p className="slicerActionStatus" role="status">
            {activeEngine==="snapmakerorca"
              ? "Paint fuzzy skin on upright, unscaled models. MakerVault checks for textured wall paths inside the selected region."
              : "Selective fuzzy skin is experimental. Creality 7.3.x requires one upright, unscaled, colour-painted CFS model with two assigned filaments; Orca 2.5.0 has a separate offline route. Inspect the generated outer-wall paths; test G-code is not approved for printer submission."}
          </p>}
        {objects.some(item => (item.seam_paint?.regions || []).length > 0) &&
          (curaPreviewMode || engineCapabilities.seam_paint?.status === "test_only") &&
          <p className="slicerActionStatus" role="status">
            {curaPreviewMode ? (curaPreviewMode.multiModelBrushLimit
              ? "Cura can slice up to " + curaPreviewMode.multiModelBrushLimit + " separated models with seam or support painting. Plain models can share the plate; other brushes and modifiers are not qualified on these plates."
              : curaPreviewMode.twoModelBrush
              ? "Cura can slice two separated models with one seam or support brush on each. Other brushes and modifiers are not qualified on those two-model plates."
              : "Cura can combine seam and support brushes on one model without colour, fuzzy paint or modifiers. On qualified profiles, seam or support alone can also use one regional infill modifier. Seam alone can use qualified negative cutters. Manual support enforcers can use one negative box or cylinder outside the painted area on qualified profiles, with automatic supports off.") :
              activeEngine==="snapmakerorca"
              ? "Paint seam enforcers or blockers on an upright, unscaled model. MakerVault checks the perimeter starts against the painted regions after slicing."
              : "Seam painting is an experimental offline native test. For Creality 7.3.x use one upright, unscaled colour-painted CFS model with two assigned filaments. Verify extrusion starts follow painted enforcer/blocker regions; generated G-code is not print-approved."}
          </p>}
        {objects.some(item => (item.support_paint?.regions || []).length > 0) &&
          !curaPreviewMode && engineCapabilities.support_paint?.status === "test_only" &&
          <p className="slicerActionStatus" role="status">
            {activeEngine==="snapmakerorca"
              ? "Use enforcers for manual supports. Adding a blocker selects automatic supports and excludes the marked ledge."
              : "Support painting is an experimental offline native test. Creality 7.3.x requires one upright, unscaled colour-painted CFS model and two assigned filaments. Enable supports in the process profile and inspect the generated supports; experimental G-code is not print-approved."}
          </p>}
        {objects.some(item => (item.variable_layer_profile?.bands || []).length > 0) &&
          engineCapabilities.variable_layer_profile?.status === "test_only" &&
          <p className="slicerActionStatus" role="status">
            Variable layer height is an experimental offline Orca/Creality test.
            Creality 7.3.x requires one upright, unscaled colour-painted CFS model
            with two assigned filaments. Inspect actual layer-height transitions
            in the generated G-code before treating this as verified.
          </p>}
        {incompatibleEdits.length > 0 && <p className="slicerActionStatus" role="status">
          Saved edits require verified native export: {incompatibleEdits.map(key => FEATURE_NAMES[key]).join(", ")}.
          None will be silently discarded from generated G-code.
        </p>}
        {error && <p role="alert" className="integrationError">{error}</p>}
        {notice && <p role="status">{notice}</p>}
        {!curaPreviewMode && !curaProjectPending && !draftBlockReason && !error && <p className="slicerActionStatus">
          Draft ready to save. Saving a draft does not require a slicing worker.
        </p>}
        {!curaPreviewMode && !curaProjectPending && draftBlockReason && <p className="slicerActionStatus" role="status">
          <strong>Draft unavailable:</strong> {draftBlockReason}
          {!busy && canEdit && !!objects.length && !profilesReady &&
            <button type="button" onClick={onChangeProfiles}>Choose profiles</button>}
        </p>}
        {hasPaintedColours && paintedObjectsWithoutBase.length > 0 && activeEngine === "orcaslicer" &&
          <div className="slicerActionStatus">
            <label htmlFor="slicer-painted-base-slot">Model base filament slot</label>
            <select id="slicer-painted-base-slot" value="" disabled={!canEdit || busy}
              onChange={event => {
                const slot = liveMaterials.find(row => String(row.id) === event.target.value);
                if (slot) changeModelsPreviewFilament(paintedObjectsWithoutBase.map(model => model.instance_id), slot);
              }}>
              <option value="">Choose a CFS slot for the model's unpainted areas</option>
              {liveMaterials.filter(slot => compatibleSlotProfile(slot.id)).map(slot =>
                <option key={slot.id} value={String(slot.id)}>
                  {slotName(slot)} · {slotWithProfile(slot.id)?.name}
                </option>)}
            </select>
            {suggestedBaseSlot && <button type="button"
              disabled={!canEdit || busy}
              onClick={() => changeModelsPreviewFilament(paintedObjectsWithoutBase.map(model => model.instance_id), suggestedBaseSlot)}>
              Use matching base profile: {slotName(suggestedBaseSlot)}
            </button>}
            <small>The base slot selects the main native filament preset when a job is saved.
              Different loaded slots can share a preset; select the intended physical bay.</small>
          </div>}
        {!curaPreviewMode && !curaProjectPending && !draftBlockReason && sliceBlockReason && <p id="slicer-workbench-slice-status" className="slicerActionStatus" role="status">
          <strong>Slicing unavailable:</strong> {sliceBlockReason}
          {bedBlockReason
            ? <button type="button" onClick={onChangeProfiles}>Choose build plate</button>
            : conflictsBlockSlice
            ? <button type="button" onClick={() => {
              setMobilePane("plate");
              editorRef.current?.scrollIntoView({ block: "start", behavior: "smooth" });
            }}>Review build plate</button>
            : <button type="button" onClick={onChangeProfiles}>Check profiles and engine</button>}
        </p>}
      </div>
      {activeEngine === "crealityprint" && (crealityTwoStlReady || crealityPaintReady || crealityExpandedReady) &&
        <p className="slicerActionStatus" role="status">
          {crealityExpandedReady
            ? `Creality Print will slice ${objects.length} positioned parts with ${requiredMultiSlots.length} filaments for preview only.`
            : crealityPaintReady
            ? "Creality Print will test one colour-painted object with two assigned CFS filaments in a native 3MF project. Check both colours in the sliced G-code preview before attempting any print."
            : "Creality Print will slice both positioned models using the native 3MF project."}
        </p>}
      <div className="settingsActions">
        {curaPreviewMode && <p className="slicerActionStatus" role="status">
          Cura {curaPreviewMode.version} · {curaPreviewMode.printer}{curaPreviewMode.nozzle &&
            ` · signed ${curaPreviewMode.nozzle.diameter_mm} mm nozzle`}.
          {curaPreviewMode.queueAvailable
            ? " Slices are saved to your private G-code Library."
            : " Slice opens a temporary preview without saving G-code."}
          {curaPreviewMode.objectOverridesBlocked && " Reset unsupported Object settings or select a qualifying plain single-tool Cura plate."}
          {curaPreviewMode.nozzleBlocked && (curaPreviewMode.nozzle?.plain_only
            ? " This nozzle is verified for up to two plain models with default adhesion. Your other edits are unchanged."
            : " This nozzle supports two plain models or one with seam paint, support paint or both. A qualified manual support plate can also use one disjoint negative box or cylinder. Return adhesion to Skirt and disable automatic supports if they are blocking another edit.")}
          {!curaPreviewMode.queueAvailable && <button type="button" className="secondary" disabled={busy} onClick={onExitCuraPreview}>Exit preview</button>}
        </p>}
        {curaPreviewMode && flushSettings && <div className="slicerActionStatus" role="status">
          This plate has a directional flushing matrix from another engine. Cura can’t use it.
          <button type="button" className="secondary" disabled={!canEdit || busy}
            onClick={()=>onFlushSettingsChange?.(null)}>Clear directional flushing</button>
        </div>}
        {curaDual && <p className="slicerActionStatus">
          Cura doesn’t use the shared standby offset or preheat schedule. Its ooze shield prints an extra shell, so it isn’t used in their place.
        </p>}
        {curaDual && curaPreviewMode.standbyAvailable && <fieldset className="slicerActionStatus">
          <legend>Cura standby temperature</legend>
          <small>For parked nozzles when both tools are used. Leave blank for the Cura default. A target can’t exceed that tool’s signed print temperature. Cura still manages preheating.</small>
          {curaPreviewMode.standby && !curaBothToolsUsed && !curaColourActive &&
            <small role="status">Assign models to both tools or clear the standby temperatures.</small>}
          {[0, 1].map(tool => <label key={tool}>T{tool} (°C)
            <input type="number" min={0} max={350} step="any" placeholder="Default"
              value={curaPreviewMode.standby?.[tool] ?? ""}
              disabled={busy || !canEdit || (!curaBothToolsUsed && !curaColourActive && curaPreviewMode.standby?.[tool] == null)}
              onChange={event => {
                const input = event.currentTarget;
                if (input.value === "" || input.validity.valid) {
                  onCuraStandbyTool?.(tool, input.value === "" ? null : input.valueAsNumber);
                }
              }} />
          </label>)}
        </fieldset>}
        {curaDual && curaPreviewMode.towerWidth && <label className="slicerActionStatus">
          <input type="checkbox" checked={curaPreviewMode.towerEnabled} disabled={busy || !canEdit}
            onChange={event => onCuraTowerToggle?.(event.target.checked)} />
          Prime tower{curaColourActive
            ? (!curaPreviewMode.colourTower && " · turn off for colour paint")
            : !curaBothToolsUsed && " · requires both tools"}
        </label>}
        {curaDual && curaPreviewMode.towerEnabled && curaPreviewMode.towerPosition && <fieldset className="slicerActionStatus">
          <legend>Prime tower</legend>
          {[0, 1].map(tool => {
            const options = curaPreviewMode.towerPosition.tools?.[tool] || {};
            return <div key={tool}>
              <label>T{tool} minimum volume per layer (mm³)
                <input key={options.min_volume_mm3 ?? "profile-default"} type="number" min={0} max={252}
                  step="any" placeholder="Profile default" defaultValue={options.min_volume_mm3 ?? ""}
                  disabled={busy || !canEdit} onBlur={event => {
                    const input = event.currentTarget;
                    if (input.validity.badInput || (input.value && !input.validity.valid)) {
                      input.value = options.min_volume_mm3 ?? "";
                      return;
                    }
                    onCuraTowerTool?.(tool, "min_volume_mm3", input.value === "" ? null : Number(Number(input.value).toFixed(3)));
                  }} />
              </label>
              <label>After T{tool} primes, wipe the other nozzle
                <select value={options.wipe_inactive_nozzle == null ? "" : String(options.wipe_inactive_nozzle)}
                  disabled={busy || !canEdit}
                  onChange={event => onCuraTowerTool?.(tool, "wipe_inactive_nozzle",
                    event.target.value === "" ? null : event.target.value === "true")}>
                  <option value="">Profile default</option><option value="true">On</option><option value="false">Off</option>
                </select>
              </label>
            </div>;
          })}
          <small>Cura plans the actual tower. A slice is rejected if both tools cannot deposit in the requested tower.</small>
        </fieldset>}
        {curaColourActive && <fieldset className="slicerActionStatus">
          <legend>Assign painted Cura swatches</legend>
          <p>T0 prints the unpainted base. Assign at least one region on each painted model to T1. These are Cura tools, not printer bays.</p>
          {objects.length >= 2 && objects.length <= curaPreviewMode.multiModelColourLimit && <p>Use the same signed material on both tools for a multi-model colour-painted plate. Leave modifiers off. {curaPreviewMode.colourPlainCompanions && "Unpainted models use T0. "}{curaPreviewMode.multiModelColourTower
            ? "You can add a prime tower clear of all models." : "Leave the prime tower off."}
            {curaPreviewMode.colourSupportCompanions && " Models with support paint only also print on T0."}
            {objects.length <= curaPreviewMode.multiModelColourSupportLimit
              ? (curaPreviewMode.mixedModelColourSupport ? " Support paint is optional on each model."
                : curaPreviewMode.colourPairSupportTower ? " You can also add support paint to every model."
                : " With the tower off, you can add support paint to every model.") : " Leave other brushes off."}</p>}
          {objects.flatMap((model, index) => curaPaintedSwatches(model, curaSwatchAssignments).map(({slot, tool}) =>
            <label key={model.instance_id + ":" + slot}>
              {objects.length > 1 && "Model " + (index + 1) + " · "}
              {model.colour_paint.palette?.[slot]?.label || "Swatch " + (slot + 1)}
              <select value={tool ?? ""} disabled={busy || !canEdit}
                onChange={event => onCuraSwatchAssignment?.(model, slot,
                  event.target.value === "" ? undefined : Number(event.target.value))}>
                <option value="">Choose a Cura tool</option>
                <option value="0">T0 · {curaPreviewMode.materialLabel}</option>
                <option value="1">T1 · {curaPreviewMode.material2Label}</option>
              </select>
            </label>))}
        </fieldset>}
        {curaDual && !curaColourActive && <fieldset className="slicerActionStatus">
          <legend>Assign Cura model tools</legend>
          <p>Assign each model to T0 or T1. A prime tower requires both tools. These assignments do not change printer bays.</p>
          {objects.map((item, index) => <label key={item.instance_id}>
            {index + 1}. {files.find(file => String(file.id) === String(item.asset_id))?.name || "Model"}
            <select aria-label={"Cura tool for model " + (index + 1)}
              value={curaModelTools[item.instance_id] ?? ""} disabled={busy}
              onChange={e => onCuraModelTool?.(item.instance_id,
                e.target.value === "" ? undefined : Number(e.target.value))}>
              <option value="">Choose a tool</option>
              <option value="0">T0 · {curaPreviewMode.materialLabel || curaPreviewMode.material?.split("/").pop()}</option>
              <option value="1">T1 · {curaPreviewMode.material2Label || curaPreviewMode.material2?.split("/").pop()}</option>
            </select>
          </label>)}
        </fieldset>}
        {!curaPreviewMode && !curaProjectPending && plates.length>1 && <p className="slicerPlateSliceScope" role="status">
          Save draft and project export preserve all {plates.length} plates. The main Slice button uses <strong>{plateLabel}</strong>.
        </p>}
        {!curaPreviewMode && !curaProjectPending &&
          <button type="button" disabled={!plateReady || !profilesReady} onClick={onSaveDraft}>Save draft</button>}
        {curaProjectPending && onResumeCuraDraft &&
          <button type="button" disabled={busy || !canEdit} onClick={onResumeCuraDraft}>Reuse saved profiles</button>}
          <button type="button" disabled={busy || ((curaPreviewMode || curaProjectPending)
            ? !projectHasModels || !canEdit : !plateReady || !profilesReady)}
            onClick={onExportProject}
            title="Download the complete MakerVault project, including every plate and its model settings.">
            Export Project (.3mf)
          </button>
        {curaPreviewMode?.queueAvailable && <button type="button"
          disabled={busy || !activePlateReady || conflictsBlockSlice || objects.length > 12
            || !curaToolsReady || (curaPreviewMode.towerEnabled && !primeTower)}
          onClick={onSaveDraft} title="Save only this plate without slicing.">Save draft</button>}
        {curaPreviewMode?.batchAvailable && plates.filter(plate => plate.objects.length).length > 1 && (
          <button type="button" disabled={busy} onClick={onSaveCuraPlates}
            title="Save separate drafts, one per plate. This does not export a project.">Save all plates as drafts</button>
        )}
        {sliceAction("bottom")}
      </div>
    </div>
  </section>;
}
