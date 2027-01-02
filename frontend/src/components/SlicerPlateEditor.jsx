import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { threeMfGeometryToStl } from "./slicer3mfGeometry";
import { plateImportError } from "./slicerImportLimits.js";
import { createPlatePreviewLoader, platePreviewKey } from "./slicerPlatePreviewLoader.js";
import { geometryForPlateInstance } from "./slicerPlateMeshData.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { TransformControls } from "three/examples/jsm/controls/TransformControls.js";
import { createMakerVaultRotationGizmo } from "./slicerRotationGizmo";
import { SlicerOrientationCube } from "./slicerOrientationCube";
import SlicerUiIcon from "./SlicerUiIcon";
import { printFileAccept } from "./printFilePicker";
import { apiFetch } from "../api";
import { plateExtentWarning, plateEnvelope, plateFootprintsOverlap, autoArrangePlate, plateModelMeasurement,
  measurementDistance, measurementCircle, measurementFormat,
  findFreeDuplicatePosition, sharesPlateAssembly } from "./slicerPlateGeometry";
import { plateExclusionOverlays } from "./slicerPlateExclusions.js";
import { nativeBedArtwork } from "./slicerNativePlateArt";
import { loadPreferredBedArtwork } from "./slicerNativePlateMatcher.js";
import {autoPrimeTowerPosition,towerFits} from "./slicerPrimeTower";
import { detectMeshMeasurement, formatDetectedMeasurement } from "./slicerAutoMeasure";
import { evaluateAutoOrient, AUTO_ORIENT_GOALS } from "./slicerAutoOrient";
import { splitDisconnectedMesh } from "./slicerSplitObjects";
import { createPaintMesh, selectPaintFaces, applyPaint } from "./slicerColourPainting";
import { paintPreview, paintPreviewDelta } from "./slicerColourPaintPreview";
import { createPaintRegions, appendPaintRegion } from "./slicerPaintRegions";
import { clearPaintRegionOverlay } from "./slicerPaintRegionsPreview";
import { filterSupportOverhangFaces } from "./slicerSupportOverhang";
import { inspectSupportRisk, supportRiskPose, printabilityAdvisories } from "./slicerPrintability.js";
import {createSupportPaint,applySupportPaint} from "./slicerSupportPainting.js";
import {supportPaintPreview,clearSupportPaintPreview} from "./slicerSupportPaintPreview.js";
import {createSemanticPaint,applySemanticPaint} from "./slicerSemanticPainting.js";
import {semanticPaintPreview,clearSemanticPaintPreview} from "./slicerSemanticPaintPreview.js";
import { executeSolidOperation } from "./slicerSolidOperations";
import { PRIMITIVE_TYPES, TEXT_FONTS, createPrimitiveGeometry, createPrimitiveMesh, createPrimitiveStl, createTextStl, createSvgStl } from "./slicerPrimitives";
import { validateStackPlacement } from "./slicerStacking";
import { buildSectionCapGeometry } from "./slicerSectionCaps";
import { meshesProjectivelyOverlapXY } from "./slicerMeshFootprints";
import makerVaultLogoSvg from "../assets/slicer-bed-art/makervault-official-logo.svg?raw";

const PALETTE = ["#58b5e4", "#f59e0b", "#a78bfa", "#10b981", "#ef4444", "#f472b6"];
const MAX_OBJECTS = 200; // bounded by STL size and native slicing validation

const PLATE_SURFACE = {
  default: { base: "#263342", speckled: false, label: "Native default" },
  cool: { base: "#37465a", speckled: false, label: "Smooth Cool Plate" },
  engineering: { base: "#303c4d", speckled: false, label: "Engineering Plate" },
  high_temp: { base: "#344451", speckled: false, label: "Smooth High Temp Plate" },
  textured_pei: { base: "#2c3338", speckled: true, label: "Textured PEI Plate" },
  textured_cool: { base: "#303f4b", speckled: true, label: "Textured Cool Plate" },
  supertack: { base: "#3b3c45", speckled: false, label: "SuperTack Plate" },
};

function makeMakerVaultPlateTexture(type, bedX, bedY) {
  // A resolution-independent, locally generated MakerVault bed surface.
  // Geometry is supplied by the printer's native polygon, and UVs span that
  // polygon's bounding rectangle: no assumptions about brand or plate size.
  const canvas = document.createElement("canvas");
  canvas.width = 2048;
  canvas.height = 2048;
  const ctx = canvas.getContext("2d");
  // Paint in logical 1024-unit coordinates onto a sharper 2048px texture.
  ctx?.scale(2, 2);
  if (!ctx) return null;
  const surface = PLATE_SURFACE[type] || PLATE_SURFACE.default;
  ctx.fillStyle = surface.base;
  ctx.fillRect(0, 0, 1024, 1024);
  const light = ctx.createLinearGradient(0, 0, 1024, 1024);
  light.addColorStop(0, "rgba(145,177,204,.19)");
  light.addColorStop(.4, "rgba(80,120,150,.025)");
  light.addColorStop(1, "rgba(0,0,0,.2)");
  ctx.fillStyle = light;
  ctx.fillRect(0, 0, 1024, 1024);
  if (surface.speckled) {
    for (let i = 0; i < 6500; i++) {
      ctx.fillStyle = i % 3 ? "rgba(205,218,228,.09)" : "rgba(0,0,0,.12)";
      ctx.fillRect((i * 73 + 17) % 1024, (i * 137 + 43) % 1024, 2, 2);
    }
  }
  // The edge stripe and MakerVault signature are part of the physical
  // surface, behind models and independent of the optional user labels.
  const margin = 18;
  ctx.strokeStyle = "rgba(135,173,206,.72)";
  ctx.lineWidth = 5;
  ctx.strokeRect(margin, margin, 1024 - 2 * margin, 1024 - 2 * margin);
  ctx.strokeStyle = "rgba(82,115,144,.62)";
  ctx.lineWidth = 2;
  ctx.strokeRect(margin + 11, margin + 11, 1024 - 2 * (margin + 11), 1024 - 2 * (margin + 11));
  // Brand from the official uploaded MakerVault logo rather than a drawn placeholder.
  // Image loading is asynchronous, so refresh the canvas texture when it arrives.
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  texture.generateMipmaps = true;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.magFilter = THREE.LinearFilter;
  texture.userData = { makerVaultBed: true, width: bedX, depth: bedY };
  const logo = new Image();
  logo.onload = () => {
    // The supplied SVG embeds a small raster image including its light-grey
    // backing. Only the icon is reused. Erase the icon's edge-connected
    // backdrop, then typeset the lettering at native canvas resolution so
    // neither an opaque patch nor rasterised text fringes cover the bed.
    const iconCanvas = document.createElement("canvas");
    iconCanvas.width = 140;
    iconCanvas.height = 156;
    const iconCtx = iconCanvas.getContext("2d", { willReadFrequently: true });
    if (!iconCtx) return;
    iconCtx.drawImage(logo, 0, 0, 70, 78, 0, 0, 140, 156);
    const bitmap = iconCtx.getImageData(0, 0, 140, 156);
    const w = bitmap.width, h = bitmap.height, pixels = bitmap.data;
    const sample = (x, y) => Array.from(pixels.slice((y * w + x) * 4, (y * w + x) * 4 + 3));
    // Use the corners to derive the image's actual background colour.
    const corners = [sample(0, 0), sample(w - 1, 0),
      sample(0, h - 1), sample(w - 1, h - 1)];
    const background = [0, 1, 2].map(channel =>
      corners.reduce((sum, rgb) => sum + rgb[channel], 0) / corners.length);
    const colourDistance = index => Math.sqrt(
      (pixels[index] - background[0]) ** 2 +
      (pixels[index + 1] - background[1]) ** 2 +
      (pixels[index + 2] - background[2]) ** 2);
    const seen = new Uint8Array(w * h);
    const queue = [];
    const enqueue = (x, y) => {
      if (x < 0 || y < 0 || x >= w || y >= h) return;
      const index = y * w + x;
      if (seen[index] || colourDistance(index * 4) > 72) return;
      seen[index] = 1;
      queue.push(index);
    };
    for (let x = 0; x < w; x++) { enqueue(x, 0); enqueue(x, h - 1); }
    for (let y = 0; y < h; y++) { enqueue(0, y); enqueue(w - 1, y); }
    for (let pointer = 0; pointer < queue.length; pointer++) {
      const index = queue[pointer];
      const x = index % w, y = Math.floor(index / w);
      pixels[index * 4 + 3] = 0;
      enqueue(x - 1, y); enqueue(x + 1, y);
      enqueue(x, y - 1); enqueue(x, y + 1);
    }
    iconCtx.putImageData(bitmap, 0, 0);
    ctx.save();
    ctx.globalAlpha = 0.94;
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(iconCanvas, 371, 890, 78, 87);
    // Canvas text is resolution-independent and sits directly on the bed.
    // Keep the colour split from the official wordmark without its raster
    // anti-aliasing/background artefacts.
    const labelStart = 451, labelTop = 933, availableWidth = 199;
    let font = 39;
    ctx.font = "700 " + font + "px system-ui, sans-serif";
    while (font > 20 && ctx.measureText("MakerVault").width > availableWidth) {
      font -= 1;
      ctx.font = "700 " + font + "px system-ui, sans-serif";
    }
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#d4e2ed";
    ctx.fillText("Maker", labelStart, labelTop);
    ctx.fillStyle = "#49b9e8";
    ctx.fillText("Vault", labelStart + ctx.measureText("Maker").width, labelTop);
    ctx.restore();
    texture.needsUpdate = true;
  };
  logo.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(makerVaultLogoSvg);
  return texture;
}

function plateUuid() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  // crypto.getRandomValues is available in ordinary LAN HTTP contexts where
  // crypto.randomUUID (secure contexts only) is not exposed.
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

export function newPlateInstance(assetId, index = 0, defaultColor = null) {
  return {
    instance_id: plateUuid(), asset_id: String(assetId),
    x_mm: (index % 4) * 25, y_mm: Math.floor(index / 4) * 25, z_mm: 0,
    rotation_deg: 0, rotation_xyz_deg: [0, 0], scale_percent: 100, scale_xyz_percent: [100, 100, 100],
    color: defaultColor || PALETTE[0],
  };
}

function positionOrientedMesh(mesh, item) {
  const [rx, ry] = item.rotation_xyz_deg || [0, 0];
  mesh.rotation.set(THREE.MathUtils.degToRad(rx), THREE.MathUtils.degToRad(ry),
    THREE.MathUtils.degToRad(item.rotation_deg || 0), "XYZ");
  const xyz = item.scale_xyz_percent || [item.scale_percent, item.scale_percent, item.scale_percent];
  mesh.scale.set(...xyz.map(v => v / 100));
  mesh.position.set(item.x_mm, item.y_mm, 0);
  // Exact vertex minimum, not the tilted cuboid approximation. Cache the
  // expensive mesh scan by orientation and scale so dragging X/Y remains fast.
  const pose = [rx, ry, item.rotation_deg || 0, ...xyz].join(":");
  if (mesh.userData.bedPose !== pose) {
    mesh.updateMatrix();
    const positions = mesh.geometry.getAttribute("position");
    const e = mesh.matrix.elements;
    let minZ = Infinity;
    if (!rx && !ry && mesh.geometry.boundingBox) {
      // A rotation around Z cannot change the lowest point.
      minZ = e[10] * (e[10] < 0 ? mesh.geometry.boundingBox.max.z : mesh.geometry.boundingBox.min.z);
    } else if (positions) {
      for (let i = 0; i < positions.count; i++) {
        const z = e[2] * positions.getX(i) + e[6] * positions.getY(i) + e[10] * positions.getZ(i);
        if (z < minZ) minZ = z;
      }
    }
    mesh.userData.bedPose = pose;
    mesh.userData.bedZOffset = Number.isFinite(minZ) ? -minZ : 0;
  }
  mesh.position.z = mesh.userData.bedZOffset + Number(item.z_mm || 0);
  mesh.updateMatrix();
}

function pretty(value) {
  return Math.round(Number(value) * 100) / 100;
}

// These values are dimensionless geometry proxies, not minutes, grams or
// probabilities. Show their actual magnitude alongside a true delta from
// the best analysed pose. A zero baseline has no meaningful percent change.
function orientationComparison(metricValue) {
  if (!metricValue) return <span className="slicerOrientDelta isNeutral">—</span>;
  const value = Number(metricValue.absolute);
  const proxy = value === 0 ? "0" : Number(value.toPrecision(4)).toString();
  const percent = metricValue.percent;
  // All four proxies are costs: a smaller value is preferable.
  // The comparison is with the best value PER metric, not the first card.
  const tied = percent !== null && percent === 0;
  const deltaClass = percent === null ? "isNeutral" : tied ? "isBetter" : "isWorse";
  const deltaText = percent === null ? "↑ from zero baseline" :
    tied ? "✓ Best / tied" : "↑ +" + percent + "% worse";
  return <>
    <span className="slicerOrientProxy">{proxy}</span>
    <span className={"slicerOrientDelta " + deltaClass}>{deltaText}</span>
  </>;
}

/** Use the actual editor width, not window width, to limit toolbar rows.
 * Desktop may wrap to two rows; narrower editors page through two-row columns.
 */
function AdaptiveEditingToolbar({toolbar}) {
  const frameRef=useRef(null);
  const stripRef=useRef(null);
  const [compact,setCompact]=useState(false);
  const [scrollState,setScrollState]=useState({left:false,right:false});
  const measureScroll=useCallback(()=>{
    const strip=stripRef.current;
    if(!strip)return;
    setScrollState({
      left:strip.scrollLeft>2,
      right:strip.scrollLeft+strip.clientWidth<strip.scrollWidth-2,
    });
  },[]);
  useEffect(()=>{
    const frame=frameRef.current;
    if(!frame)return;
    const update=()=>{
      const next=frame.getBoundingClientRect().width<790;
      setCompact(next);
    };
    update();
    if(typeof ResizeObserver!=="undefined"){
      const observer=new ResizeObserver(update);
      observer.observe(frame);
      return ()=>observer.disconnect();
    }
    window.addEventListener("resize",update);
    return ()=>window.removeEventListener("resize",update);
  },[]);
  useEffect(()=>{
    const strip=stripRef.current;
    if(!strip)return;
    if(!compact)strip.scrollLeft=0;
    const observer=typeof ResizeObserver!=="undefined"
      ?new ResizeObserver(measureScroll):null;
    observer?.observe(strip);
    measureScroll();
    return ()=>observer?.disconnect();
  },[compact,toolbar,measureScroll]);
  const move=direction=>{
    const strip=stripRef.current;
    if(!strip)return;
    strip.scrollBy({left:direction*Math.max(61,Math.floor(strip.clientWidth/61)*61),behavior:"smooth"});
  };
  return <div ref={frameRef} className={"slicerPlateEditingToolbar"+(compact?" isCompact":"")}>
    <button type="button" className="slicerMobileToolArrow"
      aria-label="Previous editing tools" disabled={!scrollState.left}
      onClick={()=>move(-1)}>‹</button>
    <div ref={stripRef} className="slicerToolbarScrollViewport" onScroll={measureScroll}>
      {toolbar}
    </div>
    <button type="button" className="slicerMobileToolArrow"
      aria-label="Next editing tools" disabled={!scrollState.right}
      onClick={()=>move(1)}>›</button>
  </div>;
}

export default function SlicerPlateEditor({
  files = [], objects = [], onChange, onPrimaryChange, plate = null, plateType = "default",
  plateLabel = "Plate 1", onPlateLabelChange, plateIndex = 0, plateCount = 1, printerLabel = "",
  canEdit = false, onFilesUploaded, defaultColor = null, onManualColorChange, footer = null,
  selectedInstanceId = null, onSelectedInstanceChange, selectedInstanceIds = [], selectionClearVersion = 0, onSelectModel, toolMode = "select",
  selectedModifierId = null, onSelectedModifierChange,
  autoOrientGoal = "balanced", autoOrientRequest = 0, splitRequest = 0, solidRequest = null,
  measurementVisible = false, measureMode = "distance", measureUnit = "mm", measureSnapMode = "auto", measureClearVersion = 0,
  onMeasurePinPlaced, onMeasureModeChange, onMeasureSnapModeChange, onMeasureUnitChange,
  onMeasureClear, onMeasureFinish, colourPaintOptions = null, onColourPaintError, onColourPaintHeightPick,
  variableLayerPreview = null, onVariableLayerHeightPick, onVariableLayerHeightCommit,
  localAssets = [], onLocalAssetsChange, onExitToolMode, onPlateIssuesChange, toolbar = null, paintControls = null,
  primeTower = null, onPrimeTowerChange, primeTowerEnabled = false, primeTowerWidth = 35,
  validationRefreshKey = 0, allowBundledArtwork = true, supportSettingState = "unknown",
}) {
  const hostRef = useRef(null);
  const sceneRef = useRef(null);
  const uploadRef = useRef(null);
  useEffect(() => () => uploadRef.current?.abort(), []);
  const latestObjectsRef = useRef(objects);
  const latestPrimeTowerRef=useRef({position:primeTower,change:onPrimeTowerChange,enabled:primeTowerEnabled,width:primeTowerWidth});
  latestPrimeTowerRef.current={position:primeTower,change:onPrimeTowerChange,enabled:primeTowerEnabled,width:primeTowerWidth};
  const latestOnChangeRef = useRef(onChange);
  const latestToolModeRef = useRef(toolMode);
  const modifierSelectionRef = useRef({id:selectedModifierId,onChange:onSelectedModifierChange});
  modifierSelectionRef.current = {id:selectedModifierId,onChange:onSelectedModifierChange};
  const measurePinPlacedRef = useRef(onMeasurePinPlaced);
  measurePinPlacedRef.current = onMeasurePinPlaced;
  const exitToolModeRef = useRef(onExitToolMode);
  exitToolModeRef.current = onExitToolMode;
  const dimensionsRef = useRef({});
  const modelClipboardRef = useRef(null);
  const pendingArrangeRef = useRef(false);
  const pendingManualArrangeRef = useRef(false);
  const pendingAddIdsRef = useRef(new Set());
  latestObjectsRef.current = objects;
  latestOnChangeRef.current = onChange;
  latestToolModeRef.current = toolMode;
  const latestPaintOptionsRef = useRef(colourPaintOptions);
  const latestPaintErrorRef = useRef(onColourPaintError);
  const latestPaintHeightPickRef = useRef(onColourPaintHeightPick);
  const variableLayerRef=useRef({preview:variableLayerPreview,pick:onVariableLayerHeightPick,commit:onVariableLayerHeightCommit});
  latestPaintOptionsRef.current = colourPaintOptions;
  latestPaintErrorRef.current = onColourPaintError;
  latestPaintHeightPickRef.current = onColourPaintHeightPick;
  variableLayerRef.current={preview:variableLayerPreview,pick:onVariableLayerHeightPick,commit:onVariableLayerHeightCommit};
  const [localSelected, setLocalSelected] = useState("");
  const [showNativeArtwork, setShowNativeArtwork] = useState(true);
  const [supportRiskRows,setSupportRiskRows]=useState([]);
  const [showSupportRisk,setShowSupportRisk]=useState(false);
  const [sectionPercent, setSectionPercent] = useState(100);
  const [sectionAxis, setSectionAxis] = useState("z");
  const sectionPercentRef = useRef(100);
  const sectionCapsRef = useRef(new Map());
  const lastBooleanPlateSelectionRef = useRef("");
  const [undersidePlateMode, setUndersidePlateMode] = useState("auto");
  const undersidePlateModeRef = useRef(undersidePlateMode);
  undersidePlateModeRef.current = undersidePlateMode;
  const [nativeArtworkError, setNativeArtworkError] = useState("");
  const [nativeArtworkSource, setNativeArtworkSource] = useState("");
  const [showOrientationLabels, setShowOrientationLabels] = useState(false);
  const [showMachineLabel, setShowMachineLabel] = useState(false);
  const [showDimensionsLabel, setShowDimensionsLabel] = useState(false);
  const [showAxisLabels, setShowAxisLabels] = useState(false);
  const selected = selectedInstanceId === null ? localSelected : selectedInstanceId;
  const selection = selectedInstanceIds.length ? selectedInstanceIds : (selected ? [selected] : []);
  const selectionRef = useRef(selection);
  selectionRef.current = selection;
  const onSelectModelRef = useRef(onSelectModel);
  onSelectModelRef.current = onSelectModel;
  const setSelected = next => {
    if (selectedInstanceId === null) setLocalSelected(next);
    else onSelectedInstanceChange?.(next);
  };
  const [assetChoice, setAssetChoice] = useState("");
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadStatus, setUploadStatus] = useState("");
  const [saveImports, setSaveImports] = useState(false);
  // Temporary mesh previews belong to the parent workbench, not this view.
  const [error, setError] = useState("");
  const [arrangeNotice, setArrangeNotice] = useState("");
  const [dimensions, setDimensions] = useState({});
  const [measurePoints, setMeasurePoints] = useState([]);
  const [detectedFeature, setDetectedFeature] = useState(null);
  const [autoOrientAnalysis, setAutoOrientAnalysis] = useState(null);
  const [autoOrientChoice, setAutoOrientChoice] = useState(0);
  const [autoOrientBusy, setAutoOrientBusy] = useState(false);
  const [autoOrientModalOpen, setAutoOrientModalOpen] = useState(false);
  const [splitPreview, setSplitPreview] = useState(null);
  const [splitBusy, setSplitBusy] = useState(false);
  const [splitError, setSplitError] = useState("");
  const [solidDialog, setSolidDialog] = useState(null);
  const [solidInspectorCollapsed,setSolidInspectorCollapsed] = useState(false);
  useEffect(()=>setSolidInspectorCollapsed(false),[solidDialog?.kind,solidDialog?.id]);
  const solidDialogRef=useRef(null);
  solidDialogRef.current=solidDialog;
  const [solidViewportRect, setSolidViewportRect] = useState(null);
  const [solidPreview, setSolidPreview] = useState(null);
  const liveGhostRef = useRef(null);
  const negativeGhostRef = useRef(null);
  const operationGhostRef = useRef(null);
  const insertionGizmoRef = useRef(null);
  const [insertionMode, setInsertionMode] = useState("translate");
  const [solidBusy, setSolidBusy] = useState(false);
  const [solidError, setSolidError] = useState("");
  const [solidOptions, setSolidOptions] = useState({wall: 2, radius: 3, x_mm: 0, y_mm: 0, cutHeight: 5, cutAxis: "z", keep: "both", booleanMode: "union", secondId: "", booleanIds:[], primitiveType: "box", width: 20, depth: 20, height: 20, z_mm: 10,
    rotation_x:0,rotation_y:0,rotation_z:0,text:"MakerVault",font:"block",svgData:"",
    cavity_x_mm:0,cavity_y_mm:0,cavity_z_mm:0,
    cavity_scale_x:100,cavity_scale_y:100,cavity_scale_z:100,
    cavity_rotation_x:0,cavity_rotation_y:0,cavity_rotation_z:0});
  // An applied result must always correspond to the options actually shown.
  useEffect(() => { setSolidPreview(null); }, [solidOptions]);
  const lastPreviewKeyRef = useRef("");
  // Coalesce rapid changes so high-resolution CSG is not rerun every keystroke.
  useEffect(() => {
    if (!solidDialog || solidBusy || insertionGizmoRef.current?.dragging) return undefined;
    const key = JSON.stringify([solidDialog.kind,solidDialog.id,solidOptions]);
    if (lastPreviewKeyRef.current === key) return undefined;
    const handle = setTimeout(() => {
      lastPreviewKeyRef.current = key;
      previewSolid();
    }, ["primitive","modifier","negative","text","svg"].includes(solidDialog.kind)?350:900);
    return () => clearTimeout(handle);
  }, [solidDialog, solidOptions, solidBusy]);
  const [measureOverlayExpanded, setMeasureOverlayExpanded] = useState(false);
  const [transformOverlayExpanded, setTransformOverlayExpanded] = useState(false);
  const [liveRotation, setLiveRotation] = useState(null);
  const groupCommitRef = useRef(null);
  const [groupDeltaX, setGroupDeltaX] = useState(0);
  const [groupDeltaY, setGroupDeltaY] = useState(0);
  const [groupRotation, setGroupRotation] = useState(0);
  const [groupScale, setGroupScale] = useState(100);
  const latestMeasurementRef = useRef({ active: false, mode: "distance" });
  latestMeasurementRef.current = { active: measurementVisible, mode: measureMode, snapMode: measureSnapMode };
  dimensionsRef.current = dimensions;
  const sourceFiles = useMemo(() => [
    ...localAssets,
    ...files.filter(file =>
      file.category === "mesh" && /\.stl$/i.test(file.filename || file.name || "") &&
      file.url && !localAssets.some(local => local.id === String(file.id))
    ),
  ], [files, localAssets]);
  const bedX = Number(plate?.size_mm?.[0]) >= 1 && Number(plate?.size_mm?.[0]) <= 1000 ? Number(plate.size_mm[0]) : 220;
  const bedY = Number(plate?.size_mm?.[1]) >= 1 && Number(plate?.size_mm?.[1]) <= 1000 ? Number(plate.size_mm[1]) : 220;
  const previewTowerWidth=Number.isFinite(Number(primeTowerWidth))?
    Math.max(10,Math.min(120,Number(primeTowerWidth))):35;
  // Orca computes actual tower depth from flushing and the selected profile.
  const previewTowerDepth=Math.max(25,previewTowerWidth);
  const towerPlacementValid=!primeTowerEnabled||!primeTower||
    towerFits(primeTower,objects,dimensions,bedX,bedY,previewTowerWidth,previewTowerDepth);
  useEffect(()=>{
    if(!primeTowerEnabled||primeTower||!objects.length||!onPrimeTowerChange)return;
    const candidate=autoPrimeTowerPosition(objects,dimensions,bedX,bedY,previewTowerWidth,previewTowerDepth);
    if(candidate)onPrimeTowerChange(candidate);
  },[primeTowerEnabled,primeTower,objects,dimensions,bedX,bedY,previewTowerWidth,previewTowerDepth,onPrimeTowerChange]);
  // The controls show the first model by default; only an explicitly selected
  // mesh should receive a visual highlight.
  const chosen = objects.find(item => item.instance_id === selected) || objects[0] || null;
  const chosenModifier = chosen?.modifier_volumes?.find(row =>
    row.id === selectedModifierId && row.coordinate_space === "world") || null;
  const patchChosenModifier = patch => {
    if (!chosen || !chosenModifier || !canEdit) return;
    onChange(objects.map(item => item.instance_id !== chosen.instance_id ? item : {
      ...item, modifier_volumes: (item.modifier_volumes || []).map(modifier =>
        modifier.id === chosenModifier.id ? {...modifier, ...patch} : modifier),
    }));
  };
  const selectedMeasurement = chosen ? plateModelMeasurement(chosen, dimensions[chosen.instance_id]) : null;
  const pinDistance = measurePoints.length === 2 && measureMode === "distance"
    ? measurementDistance(measurePoints[0].point, measurePoints[1].point) : null;
  const pinCircle = measurePoints.length === 3 && measureMode === "circle"
    ? measurementCircle(...measurePoints.map(pin => pin.point)) : null;
  const objectKey = objects.map(item => item.instance_id + ":" + item.asset_id).join("|");
  const sourcesById = useMemo(() => new Map(sourceFiles.map(file => [String(file.id), file])), [sourceFiles]);
  const desiredPreviews = useMemo(() => new Map(objects.flatMap(({instance_id, asset_id}) => {
    const url = sourcesById.get(String(asset_id))?.url;
    return url ? [[instance_id, {url, key: platePreviewKey(asset_id, url)}]] : [];
  })), [objects, sourcesById]);
  const desiredPreviewsRef = useRef(desiredPreviews);
  desiredPreviewsRef.current = desiredPreviews;
  const selectedPreviewRef = useRef(selected);
  selectedPreviewRef.current = selected;
  const previewKey = JSON.stringify([...desiredPreviews].map(([id, source]) => [id, source.key]));
  const extentWarnings = objects.map((item, index) => ({
    id: item.instance_id,
    label: sourceFiles.find(file => String(file.id) === item.asset_id)?.name || "Model " + (index + 1),
    message: dimensions[item.instance_id]
      ? plateExtentWarning(item, dimensions[item.instance_id], bedX, bedY) : "",
  })).filter(row => row.message);
  const overlapWarnings = objects.flatMap((item, index) => objects.slice(index + 1)
    .filter(other => {
      // Mating parts can share their XY projections and bounding boxes.
      // Keep the parts editable, but only warn between separate assemblies
      // or standalone models. Bed extent and tower checks still use every part.
      if (sharesPlateAssembly(item, other)) return false;
      const first = Number(item.z_mm || 0), second = Number(other.z_mm || 0);
      const h1 = plateModelMeasurement(item, dimensions[item.instance_id])?.height;
      const h2 = plateModelMeasurement(other, dimensions[other.instance_id])?.height;
      if (h1 != null && h2 != null &&
        (first >= second + h2 - 0.1 || second >= first + h1 - 0.1)) return false;
      if(plateFootprintsOverlap(item,dimensions[item.instance_id],
        other,dimensions[other.instance_id],0)!==true)return false;
      // AABB intersection is only a broad phase. Long or multipart meshes
      // can have substantial genuinely empty space inside that envelope.
      const firstMesh=sceneRef.current?.meshes.get(item.instance_id);
      const secondMesh=sceneRef.current?.meshes.get(other.instance_id);
      const actual=meshesProjectivelyOverlapXY(firstMesh,secondMesh);
      // Unknown/complex geometry stays conservatively blocked.
      return actual!==false;
    })
    .map(other => ({
      id: item.instance_id + ":" + other.instance_id,
      message: (sourceFiles.find(file => String(file.id) === item.asset_id)?.name || "Model " + (index + 1)) +
        " overlaps " + (sourceFiles.find(file => String(file.id) === other.asset_id)?.name || "another model"),
    })));

  // Warnings deliberately do not block editing. They DO gate all new slices,
  // including Quick slice, until the models have been separated.
  const dimensionWarnings = objects.filter(item => !dimensions[item.instance_id]).map(item => ({
    id: item.instance_id, message: "A model is still loading its dimensions.",
  }));
  const towerWarnings=primeTowerEnabled && objects.length && (!primeTower || !towerPlacementValid)
    ? [{id:"prime-tower",message:primeTower
      ?"Prime tower placement conflicts with a model or estimated plate clearance."
      :"No safe prime tower position is available yet."}] : [];
  const plateIssues = [...dimensionWarnings, ...extentWarnings, ...overlapWarnings, ...towerWarnings];
  const conflictIds = new Set(overlapWarnings.flatMap(row => row.id.split(":")));
  const issueSignature = JSON.stringify(objects);
  const issueKey = JSON.stringify(plateIssues.map(row => [row.id, row.message]));
  // Advisory state is intentionally separate from placement blockers.
  // A transform or replacement invalidates stale geometry immediately.
  const currentRiskRows=supportRiskRows.filter(row=>objects.some(item=>
    item.instance_id===row.id && supportRiskPose(item)===row.pose &&
    desiredPreviews.get(row.id)?.key===row.sourceKey));
  const supportAdvisories=printabilityAdvisories(currentRiskRows,objects,supportSettingState);
  const supportKey=JSON.stringify(supportAdvisories);
  const clearRiskOverlay=mesh=>{
    const overlay=mesh.userData.supportRiskOverlay;
    if(overlay){mesh.remove(overlay);overlay.geometry.dispose();overlay.material.dispose();
      delete mesh.userData.supportRiskOverlay;}
  };
  useEffect(()=>{
    const state=sceneRef.current;
    if(!state)return;
    const rows=[];
    let remainingTriangles=500000;
    for(const [index,item] of objects.entries()){
      const mesh=state.meshes.get(item.instance_id);
      const sourceKey=desiredPreviews.get(item.instance_id)?.key;
      if(!mesh||!sourceKey||sourceKey!==mesh.userData.sourceKey)continue;
      const pose=supportRiskPose(item);
      if(mesh.userData.supportRisk?.pose!==pose){
        clearRiskOverlay(mesh);
        const positions=mesh.geometry.getAttribute("position")?.array;
        const count=(positions?.length||0)/9;
        const allowed=count<=remainingTriangles;
        if(allowed)remainingTriangles-=count;
        mesh.userData.supportRisk={pose,...inspectSupportRisk(allowed?positions:null,item)};
      }
      const {checked,raised,areaMm2,faces,highlightLimited}=mesh.userData.supportRisk;
      rows.push({id:item.instance_id,sourceKey,pose,checked,raised,areaMm2,highlightLimited,
        label:sourceFiles.find(f=>String(f.id)===String(item.asset_id))?.name||"Model "+(index+1)});
      // The overlay is opt-in, separate from original geometry and painting.
      const visible=showSupportRisk&&!toolMode.startsWith("paint")&&toolMode!=="variable_layers";
      if(!visible||!faces.length){clearRiskOverlay(mesh);continue;}
      if(!mesh.userData.supportRiskOverlay){
        const positions=mesh.geometry.getAttribute("position").array;
        const vertices=new Float32Array(faces.length*9);
        faces.forEach((face,i)=>vertices.set(positions.subarray(face*9,face*9+9),i*9));
        const geometry=new THREE.BufferGeometry();
        geometry.setAttribute("position",new THREE.BufferAttribute(vertices,3));
        const material=new THREE.MeshBasicMaterial({color:"#f59e0b",side:THREE.DoubleSide,
          polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-2,
          clippingPlanes:[state.sectionPlane]});
        const overlay=new THREE.Mesh(geometry,material);
        overlay.raycast=()=>{};
        mesh.add(overlay);mesh.userData.supportRiskOverlay=overlay;
      }
    }
    setSupportRiskRows(current=>JSON.stringify(current)===JSON.stringify(rows)?current:rows);
  },[objects,dimensions,previewKey,showSupportRisk,toolMode]);
  useEffect(() => {
    onPlateIssuesChange?.({ signature: issueSignature, issues: plateIssues, advisories:supportAdvisories });
  }, [issueSignature, issueKey, supportKey, onPlateIssuesChange, validationRefreshKey]);

  function arrangeModels(items = objects, announce = true) {
    if (items.some(item => !dimensionsRef.current[item.instance_id])) {
      pendingArrangeRef.current = true;
      pendingManualArrangeRef.current = true;
      setArrangeNotice("Measuring models before auto-arranging…");
      setError("");
      return false;
    }
    const result = autoArrangePlate(items, dimensionsRef.current, bedX, bedY, 5);
    if (result.error) {
      if (announce) { setError(result.error); setArrangeNotice(""); }
      return false;
    }
    onChange(result.objects);
    // Arranging is a plate-wide operation; do not leave the first/last mesh highlighted.
    setSelected("");
    if (announce) {
      setError("");
      setArrangeNotice(items.length === 1
        ? "Single model centred on the build plate."
        : "Models arranged with 5 mm clearance. Identical models are kept as separate instances.");
    }
    return true;
  }

  function validPlacement(candidate, items) {
    const own = dimensionsRef.current[candidate.instance_id];
    if (!own || plateExtentWarning(candidate, own, bedX, bedY)) return false;
    if (!items.some(item => Number(item.instance_id === candidate.instance_id
      ? candidate.z_mm || 0 : item.z_mm || 0) > 0)) return true;
    const state = sceneRef.current;
    const mesh = state?.meshes.get(candidate.instance_id);
    if (!mesh) return false;
    const previous = items.find(item => item.instance_id === candidate.instance_id);
    positionOrientedMesh(mesh, candidate);
    const verdict = validateStackPlacement(
      items.map(row => row.instance_id === candidate.instance_id ? candidate : row),
      state.meshes, candidate.instance_id, bedX, bedY, true);
    if (previous) positionOrientedMesh(mesh, previous);
    if (!verdict.valid) setError(verdict.reason);
    return verdict.valid;
  }

  // Newly imported STLs are measured asynchronously. Arrange them as soon as
  // ALL footprints are known; do not guess a size or stack at fixed 25mm steps.
  useEffect(() => {
    if (!pendingArrangeRef.current || !objects.length) return;
    if (objects.some(item => !dimensions[item.instance_id])) return;
    pendingArrangeRef.current = false;
    const wasManual = pendingManualArrangeRef.current;
    pendingManualArrangeRef.current = false;
    const result = autoArrangePlate(objects, dimensions, bedX, bedY, 5);
    if (result.objects) {
      pendingAddIdsRef.current.clear();
      onChange(result.objects);
      setSelected("");
      setError("");
      if (wasManual) setArrangeNotice(objects.length === 1
        ? "Single model centred on the build plate."
        : "Models arranged with 5 mm clearance.");
    } else if (wasManual || pendingAddIdsRef.current.size === 0) {
      pendingAddIdsRef.current.clear();
      setArrangeNotice("");
      setError(result.error + " Existing models were left unchanged.");
    } else {
      // A failed packing heuristic is not grounds for deleting the imported
      // mesh. Keep the object selectable and report its measured XY envelope.
      const sizes = objects.map(item => {
        const d = dimensions[item.instance_id];
        const name = sourceFiles.find(f => String(f.id) === String(item.asset_id))?.name || "Model";
        return d ? name + " (" + pretty(d.width) + " × " + pretty(d.depth) + " mm)" : name;
      });
      pendingAddIdsRef.current.clear();
      setArrangeNotice("");
      setError(result.error + " Models were kept on the plate for inspection. " +
        "Measured footprints: " + sizes.join("; ") +
        ". Available plate: " + pretty(bedX) + " × " + pretty(bedY) + " mm.");
    }
  }, [objectKey, dimensions, bedX, bedY]);

  function addAsset(id) {
    if (!id) return;
    if (objects.length >= MAX_OBJECTS) {
      setError("The editor currently supports at most 200 STL instances.");
      return;
    }
    const next = newPlateInstance(id, objects.length, defaultColor);
    pendingArrangeRef.current = true;
    pendingAddIdsRef.current.add(next.instance_id);
    onChange([...objects, next]);
    if (!objects.length && !String(id).startsWith("local:")) onPrimaryChange?.(id);
    setSelected(next.instance_id);
    setError("");
  }

  function duplicateSelected() {
    if (chosenModifier && canEdit) {
      const total = objects.reduce((sum,row) => sum + (row.modifier_volumes || []).length, 0);
      if (chosen.modifier_volumes.length >= 12 || total >= 48) { setError("Modifier count limit reached."); return; }
      const copy = {...chosenModifier,id:plateUuid(),settings:{...chosenModifier.settings},
        rotation_xyz_deg:[...(chosenModifier.rotation_xyz_deg || [0,0,0])],
        scale_xyz_percent:[...(chosenModifier.scale_xyz_percent || [100,100,100])],
        x_mm:pretty(Math.min(10000,chosenModifier.x_mm + 5))};
      onChange(objects.map(row => row.instance_id === chosen.instance_id ? {...row, modifier_volumes:[...row.modifier_volumes,copy]} : row));
      onSelectedModifierChange?.(copy.id,chosen.instance_id);
      setError("");return;
    }
    if (!chosen || objects.length >= MAX_OBJECTS) return;
    // A duplicate must retain orientation, colour and individual XYZ scale.
    // Assign a new instance identity, then arrange after its mesh is measured.
    const copy = { ...chosen, instance_id: plateUuid() };
    // A copied parent owns new modifier identities and independent settings.
    // A free volume is a separate plate item, not part of a printable copy.
    copy.modifier_volumes = [];
    if (Array.isArray(chosen.scale_xyz_percent))
      copy.scale_xyz_percent = [...chosen.scale_xyz_percent];
    const known={...dimensionsRef.current,
      [copy.instance_id]:dimensionsRef.current[chosen.instance_id]};
    const placed=findFreeDuplicatePosition(copy,objects,known,bedX,bedY,3);
    if (!placed) {
      setError("No available non-overlapping position for a duplicate on the plate.");
      return;
    }
    // Duplicating the *model plus its modifier drafts* places copies at the
    // same relative bed offsets initially. They remain independent after the
    // duplication; changing either model's pose never implicitly moves them.
    onChange([...objects,placed]);
    setSelected(copy.instance_id);
    setError("");
  }

  function removePlateItems(ids) {
    const targets = new Set(ids);
    if (!targets.size) return;
    // Free volumes remain on the plate when their storage model is deleted.
    const orphanVolumes = objects.filter(model => targets.has(model.instance_id))
      .flatMap(model => model.modifier_volumes || [])
      .filter(volume => !targets.has(volume.id));
    let remaining = objects.filter(model => !targets.has(model.instance_id))
      .map(model => ({
        ...model,
        modifier_volumes: (model.modifier_volumes || []).filter(volume => !targets.has(volume.id)),
      }));
    if (orphanVolumes.length && !remaining.length && orphanVolumes.some(v=>v.coordinate_space!=="world")) {
      setError("Legacy model-local regions cannot survive without their printable parent. Remove those regions explicitly first.");
      return;
    }
    if (orphanVolumes.length && remaining.length) {
      remaining = remaining.map(model => ({
        ...model, modifier_volumes: [...model.modifier_volumes],
      }));
      for (const volume of orphanVolumes) {
        const candidates=remaining.filter(model => model.modifier_volumes.length < 12);
        candidates.sort((a,b) => Math.hypot(
          Number(a.x_mm)-volume.x_mm,Number(a.y_mm)-volume.y_mm) -
          Math.hypot(Number(b.x_mm)-volume.x_mm,Number(b.y_mm)-volume.y_mm));
        if (!candidates.length) {
          setError("Could not preserve free volumes: each remaining model already stores twelve. Move or remove volumes first.");
          return;
        }
        candidates[0].modifier_volumes.push(volume);
      }
    }
    // Removing a selected part must not leave a singleton assembly in the tree.
    const assemblyCounts = new Map();
    for (const member of remaining.flatMap(model => [model, ...model.modifier_volumes])) {
      if (member.assembly_id) assemblyCounts.set(member.assembly_id, (assemblyCounts.get(member.assembly_id) || 0) + 1);
    }
    const clearSingleton = member => member.assembly_id && assemblyCounts.get(member.assembly_id) < 2
      ? {...member, assembly_id: null} : member;
    remaining = remaining.map(model => ({...clearSingleton(model), modifier_volumes: model.modifier_volumes.map(clearSingleton)}));
    // Explicitly selected non-printing rows may be deleted alongside their
    // last printable. All other free volumes remain persisted at plate level.
    const removedVolumeIds = objects.flatMap(model => model.modifier_volumes || [])
      .filter(volume => targets.has(volume.id)).map(volume => volume.id);
    onChange(remaining,{removedVolumeIds});
    onPrimaryChange?.(remaining.find(model =>
      !String(model.asset_id).startsWith("local:"))?.asset_id || "");
    onSelectedModifierChange?.(null);
    setSelected(remaining[0]?.instance_id || "");
    setError("");
  }

  function removeSelected() {
    if (!canEdit) return;
    if (selection.length > 1) {
      removePlateItems(selection);
    } else if (chosenModifier) {
      removePlateItems([chosenModifier.id]);
    } else if (chosen) {
      removePlateItems([chosen.instance_id]);
    }
  }

  // Model shortcuts use an internal clipboard. Keep the OS text clipboard
  // untouched, and preserve relative placement and assembly membership.
  useEffect(() => {
    const keydown = event => {
      if (!canEdit || uploadBusy || solidDialog || splitPreview) return;
      const tag = event.target?.tagName?.toLowerCase();
      if (["input","textarea","select"].includes(tag) ||
          event.target?.isContentEditable || event.target?.closest?.('[role="dialog"]')) return;
      if (document.getSelection()?.toString()) return;
      const mod=event.ctrlKey||event.metaKey;
      const key=event.key.toLowerCase();
      if (chosenModifier) {
        if (!mod && !event.altKey && (key==="delete"||key==="backspace")) {event.preventDefault();removeSelected();}
        else if (mod && !event.altKey && ["c","x","v"].includes(key)) {event.preventDefault();if(key==="v") duplicateSelected();}
        return;
      }
      const selectedRows=objects.filter(item=>selection.includes(item.instance_id));
      const removeRows=()=>removePlateItems(selection);
      if (!mod && !event.altKey && (key==="delete"||key==="backspace") &&
          selectedRows.length) {
        event.preventDefault();removeRows();return;
      }
      if(!mod||event.altKey||event.shiftKey)return;
      if((key==="c"||key==="x")&&selectedRows.length) {
        event.preventDefault();
        modelClipboardRef.current=selectedRows.map(model=>({
          model:{...model,
            scale_xyz_percent:Array.isArray(model.scale_xyz_percent)
              ?[...model.scale_xyz_percent]:model.scale_xyz_percent},
          size:dimensionsRef.current[model.instance_id],
        }));
        if(key==="x")removeRows();
        setError("");
      } else if(key==="v" && modelClipboardRef.current) {
        event.preventDefault();
        const source=modelClipboardRef.current;
        if(objects.length+source.length>MAX_OBJECTS) {
          setError("Cannot paste: the result would exceed 200 objects.");return;
        }
        if(source.some(row=>!row.size)) {
          setError("Cannot paste until all copied model dimensions have loaded.");return;
        }
        const assemblyMap=new Map();
        const copies=source.map(({model})=>{
          if(model.assembly_id&&!assemblyMap.has(model.assembly_id))
            assemblyMap.set(model.assembly_id,"assembly:"+plateUuid());
          return {...model,instance_id:plateUuid(),
            modifier_volumes: [],
            assembly_id:model.assembly_id?assemblyMap.get(model.assembly_id):null,
            scale_xyz_percent:Array.isArray(model.scale_xyz_percent)
              ?[...model.scale_xyz_percent]:model.scale_xyz_percent};
        });
        const known={...dimensionsRef.current};
        copies.forEach((row,i)=>{known[row.instance_id]=source[i].size;});
        if(copies.length===1) {
          const placed=findFreeDuplicatePosition(copies[0],objects,known,bedX,bedY,3);
          if(!placed){setError("Cannot paste: no free position on this plate.");return;}
          onChange([...objects,placed]);setSelected(placed.instance_id);setError("");return;
        }
        const envelopes=copies.map(row=>plateEnvelope(row,known[row.instance_id]));
        const otherEnvelopes=objects.map(row=>plateEnvelope(row,known[row.instance_id]));
        if([...envelopes,...otherEnvelopes].some(v=>!v)) {
          setError("Cannot paste until all build plate dimensions are known.");return;
        }
        const minX=Math.min(...envelopes.map(v=>v.minX)),
          maxX=Math.max(...envelopes.map(v=>v.maxX)),
          minY=Math.min(...envelopes.map(v=>v.minY)),
          maxY=Math.max(...envelopes.map(v=>v.maxY));
        const clearance=3;
        const shiftsX=[-bedX/2-minX+.1,bedX/2-maxX-.1,
          maxX-minX+clearance,-(maxX-minX+clearance)];
        const shiftsY=[-bedY/2-minY+.1,bedY/2-maxY-.1,
          maxY-minY+clearance,-(maxY-minY+clearance)];
        for(const envelope of otherEnvelopes){
          shiftsX.push(envelope.minX-maxX-clearance,envelope.maxX-minX+clearance);
          shiftsY.push(envelope.minY-maxY-clearance,envelope.maxY-minY+clearance);
        }
        const offsets=[];
        for(const dx of shiftsX)for(const dy of [0,...shiftsY])offsets.push([dx,dy]);
        for(const dy of shiftsY)offsets.push([0,dy]);
        offsets.sort((a,b)=>a[0]**2+a[1]**2-b[0]**2-b[1]**2);
        let placed=null;
        for(const [dx,dy] of offsets){
          const candidate=copies.map(row=>({...row,
            x_mm:pretty(Number(row.x_mm||0)+dx),
            y_mm:pretty(Number(row.y_mm||0)+dy)}));
          if(candidate.some(row=>plateExtentWarning(row,known[row.instance_id],bedX,bedY)))continue;
          if(candidate.some(row=>objects.some(other=>
            plateFootprintsOverlap(row,known[row.instance_id],
              other,known[other.instance_id],clearance)!==false)))continue;
          placed=candidate;break;
        }
        if(!placed) {
          setError("Cannot paste the selected group without moving existing models.");return;
        }
        onChange([...objects,...placed]);setSelected(placed[0].instance_id);setError("");
      }
    };
    window.addEventListener("keydown",keydown);
    return ()=>window.removeEventListener("keydown",keydown);
  }, [canEdit,uploadBusy,solidDialog,splitPreview,selection,objects,onChange,
      onPrimaryChange,bedX,bedY,chosenModifier,onSelectedModifierChange]);

  function patch(field, value) {
    if (!chosen) return;
    const candidate = { ...chosen, [field]: value };
    if (field === "scale_percent") candidate.scale_xyz_percent = [value, value, value];
    if (field === "z_mm" && (!Number.isFinite(value) || value < 0 || value > 1000)) {
      setError("Model elevation must be between 0 and 1000 mm.");
      return;
    }
    if (field === "scale_xyz_percent") {
      if (!Array.isArray(value) || value.length !== 3 ||
          value.some(axis => !Number.isFinite(axis) || axis < 5 || axis > 400)) {
        setError("Each axis scale must be between 5% and 400%.");
        return;
      }
      candidate.scale_percent = 100;
    }
    if (["x_mm", "y_mm", "z_mm", "rotation_deg", "rotation_xyz_deg", "scale_percent", "scale_xyz_percent"].includes(field) &&
        !validPlacement(candidate, objects)) {
      setError(Number(candidate.z_mm || 0) > 0 || objects.some(item => Number(item.z_mm || 0) > 0)
        ? "Move rejected: models must have a continuous contact path to the bed without intersecting."
        : "This transform overlaps another model, exceeds the build plate, or has dimensions still loading.");
      return;
    }
    setError("");
    onChange(objects.map(item => item.instance_id === chosen.instance_id ? candidate : item));
  }

  useEffect(() => {
    setAutoOrientAnalysis(null);
    setAutoOrientChoice(0);
  }, [selected, toolMode, objects.length, chosen?.rotation_deg,
    chosen?.rotation_xyz_deg?.[0], chosen?.rotation_xyz_deg?.[1],
    chosen?.scale_percent, chosen?.scale_xyz_percent?.[0],
    chosen?.scale_xyz_percent?.[1], chosen?.scale_xyz_percent?.[2],
    chosen?.x_mm, chosen?.y_mm]);

  const analyseOrientations = () => {
    if (!chosen || !canEdit || autoOrientBusy) return;
    const mesh = sceneRef.current?.meshes.get(chosen.instance_id);
    if (!mesh) {
      setAutoOrientAnalysis({ error: "The model mesh is still loading. Try again when it appears on the plate." });
      return;
    }
    setAutoOrientBusy(true);
    setAutoOrientAnalysis(null);
    // Yield to the browser to render progress before bounded mesh analysis.
    requestAnimationFrame(() => {
      try {
        const result = evaluateAutoOrient(mesh.geometry, chosen, bedX, bedY,
          objects, dimensionsRef.current);
        setAutoOrientAnalysis(result);
        setAutoOrientChoice(0);
      } catch (error) {
        setAutoOrientAnalysis({ error: error.message || "Unable to evaluate model orientations." });
      } finally {
        setAutoOrientBusy(false);
      }
    });
  };

  const applyAutoOrientation = () => {
    const candidate = autoOrientAnalysis?.choices?.[autoOrientGoal]?.[autoOrientChoice];
    if (!chosen || !candidate || !canEdit) return;
    applySelectedTransform(candidate.orientation,
      "The suggested orientation no longer fits the build plate. Move other models and analyse again.");
    setAutoOrientAnalysis(null);
    setAutoOrientModalOpen(false);
    exitToolModeRef.current?.();
  };

  // The toolbar owns the goal. Opening comparison never commits a transform.
  useEffect(() => {
    if (!autoOrientRequest) return;
    setAutoOrientModalOpen(true);
    setAutoOrientChoice(0);
    analyseOrientations();
  }, [autoOrientRequest]);

  // Preview the selected pose as a translucent duplicate beside the solid
  // original. The ghost is display-only and never changes objects or exports.
  useEffect(() => {
    if (!autoOrientModalOpen || !chosen) return undefined;
    const state = sceneRef.current;
    const original = state?.meshes.get(chosen.instance_id);
    const candidate = autoOrientAnalysis?.choices?.[autoOrientGoal]?.[autoOrientChoice];
    if (!state || !original || !candidate) return undefined;
    const ghost = new THREE.Mesh(original.geometry, new THREE.MeshBasicMaterial({
      color: "#89d9ff", transparent: true, opacity: 0.3,
      depthWrite: false, side: THREE.DoubleSide,
    }));
    ghost.userData.isOrientationPreview = true;
    positionOrientedMesh(ghost, { ...chosen, ...candidate.orientation });
    ghost.renderOrder = 8;
    state.scene.add(ghost);
    return () => {
      state.scene.remove(ghost);
      ghost.material.dispose();
    };
  }, [autoOrientModalOpen, autoOrientAnalysis, autoOrientGoal, autoOrientChoice,
    chosen?.instance_id, chosen?.x_mm, chosen?.y_mm]);

  useEffect(() => {
    if (!solidRequest?.id || !canEdit) return;
    const item = objects.find(row => row.instance_id === (solidRequest.editTargetId||selected)) || objects[0];
    const editingText = solidRequest.kind==="text" && !!solidRequest.editTargetId;
    const editingVolume = item?.modifier_volumes?.find(volume=>volume.id===solidRequest.editVolumeId);
    if(editingText && !item?.text_model) {
      setSolidError("This object was not created with the editable text tool.");
      return;
    }
    const mesh = item && sceneRef.current?.meshes.get(item.instance_id);
    setSolidError("");
    setSolidPreview(null);
    setInsertionMode("translate");
    if (!mesh && !["primitive","modifier","negative","text","svg"].includes(solidRequest.kind)) {
      setSolidError("Select a loaded STL model to edit.");
      return;
    }
    mesh?.updateMatrixWorld(true);
    const box = mesh ? new THREE.Box3().setFromObject(mesh) :
      new THREE.Box3(new THREE.Vector3(-10,-10,0),new THREE.Vector3(10,10,20));
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    lastBooleanPlateSelectionRef.current = selectedInstanceIds.join("|");
    setSolidOptions({
      wall: pretty(Math.max(0.4, Math.min(size.x,size.y,size.z)*0.08)),
      radius: pretty(Math.max(0.5,Math.min(size.x,size.y)/10)),
      x_mm: editingVolume?.x_mm ?? (["primitive","text","svg"].includes(solidRequest.kind)&&!editingText?0:pretty(center.x)),
      y_mm: editingVolume?.y_mm ?? (["primitive","text","svg"].includes(solidRequest.kind)&&!editingText?0:pretty(center.y)),
      cutHeight: pretty((box.min.z+box.max.z)/2), cutAxis: "z",
      keep: "both", booleanMode: "union",
      secondId: objects.find(row => row.instance_id!==item?.instance_id)?.instance_id || "",
      booleanIds: selectedInstanceIds.filter(id=>id!==item?.instance_id),
      primitiveType:editingVolume?.shape || solidRequest.shape || "box",
      volume_scale_xyz_percent:[...(editingVolume?.scale_xyz_percent || [100,100,100])],
      width:editingVolume?.width_mm ?? (editingText ? item.text_model.width : 20),
      depth:editingVolume?.depth_mm ?? (editingText ? item.text_model.depth : 20),
      height:editingVolume?.height_mm ?? (editingText ? item.text_model.height : 20),
      z_mm:editingVolume?.z_mm ?? (["negative","modifier"].includes(solidRequest.kind)?pretty(center.z):editingText?Number(item.z_mm||0):0),
      rotation_x:editingVolume?.rotation_xyz_deg?.[0] ?? (editingText?Number(item.text_model.rotation_x||0):0),
      rotation_y:editingVolume?.rotation_xyz_deg?.[1] ?? (editingText?Number(item.text_model.rotation_y||0):0),
      rotation_z:editingVolume?.rotation_xyz_deg?.[2] ?? (editingText?Number(item.text_model.rotation_z||0):0),
      text:editingText?item.text_model.text:"MakerVault",
      font:editingText?item.text_model.font||"block":"block",svgData:"",
      cavity_x_mm:0,cavity_y_mm:0,cavity_z_mm:0,
      cavity_scale_x:100,cavity_scale_y:100,cavity_scale_z:100,
      cavity_rotation_x:0,cavity_rotation_y:0,cavity_rotation_z:0,
    });
    setSolidDialog({kind:solidRequest.kind,id:item?.instance_id || null,
      editTargetId:editingText?item.instance_id:null,
      editVolumeId:solidRequest.editVolumeId||null,anchorRect:solidRequest.anchorRect||null,name:
      ["primitive","text","svg"].includes(solidRequest.kind) ? solidRequest.kind[0].toUpperCase()+solidRequest.kind.slice(1) :
      sourceFiles.find(file => String(file.id)===String(item?.asset_id))?.name || "Model"});
  }, [solidRequest?.id]);

  // Ctrl/Shift-clicking models on the plate updates Boolean operands while
  // the non-modal editor remains open; checkbox choices work independently.
  const booleanSelectionKey=selectedInstanceIds.join("|");
  useEffect(() => {
    if(solidDialog?.kind!=="boolean") return;
    // Only sync genuine plate-selection changes. Opening the dialog must
    // preserve initial preselection, and manually toggled checkboxes must
    // not be silently reset by unrelated renders.
    if(lastBooleanPlateSelectionRef.current===booleanSelectionKey) return;
    lastBooleanPlateSelectionRef.current=booleanSelectionKey;
    const ids=selectedInstanceIds.filter(id=>id!==solidDialog.id);
    setSolidOptions(old=>({...old,booleanIds:ids}));
  }, [booleanSelectionKey,solidDialog?.id,solidDialog?.kind]);

  // Results are previewed as translucent, independent STL ghosts. None of
  // the source geometry or its saved coordinates is mutated before Apply.
  useEffect(() => {
    if (!solidPreview) return undefined;
    const state=sceneRef.current;
    if (!state) return undefined;
    // Keep source models visible; ghosts overlay rather than replace.
    const original=solidDialog?.id ? state.meshes.get(solidDialog.id) : null;
    const revealCavity=["hollow","negative"].includes(solidDialog?.kind) ||
      (solidDialog?.kind==="boolean" && solidOptions.booleanMode==="difference");
    const originalMaterial=revealCavity && original?.material && !Array.isArray(original.material)
      ? original.material : null;
    let fadedMaterial=null;
    if(originalMaterial) {
      fadedMaterial=originalMaterial.clone();
      fadedMaterial.transparent=true;
      fadedMaterial.opacity=0.16;
      fadedMaterial.depthWrite=false;
      fadedMaterial.needsUpdate=true;
      original.material=fadedMaterial;
    }
    const overlays=[];
    for (const [index,part] of solidPreview.parts.entries()) {
      const geom=new STLLoader().parse(part.buffer);
      const mesh=new THREE.Mesh(geom,new THREE.MeshStandardMaterial({
        color: solidDialog?.kind === "hollow" ? "#f3b256" : PALETTE[(index+2)%PALETTE.length], transparent:true,
        opacity:solidDialog?.kind==="hollow"?0.64:0.32,
        depthWrite:false, roughness:0.75, side:THREE.DoubleSide,
        clippingPlanes:[state.sectionPlane],
      }));
      mesh.position.set(part.x_mm,part.y_mm,part.z_mm);
      mesh.userData.solidPreview=true;
      mesh.renderOrder=80;
      state.scene.add(mesh);overlays.push(mesh);
      if(index===0 && ["primitive","text","svg"].includes(solidDialog?.kind))liveGhostRef.current=mesh;
    }
    return () => {
      if(originalMaterial && original){
        original.material=originalMaterial;
        fadedMaterial?.dispose();
      }
      if(liveGhostRef.current===overlays[0])liveGhostRef.current=null;
      overlays.forEach(mesh=>{state.scene.remove(mesh);mesh.geometry.dispose();mesh.material.dispose();});
    };
  }, [solidPreview]);

  // Display the negative volume itself, not just the subtraction result.
  // Keep it interactive while the chosen model remains visible.
  useEffect(() => {
    if(!["negative","modifier"].includes(solidDialog?.kind))return undefined;
    const state=sceneRef.current;
    if(!state)return undefined;
    let ghost;
    try {
      // Volume geometry is centred at local (0,0,0); XYZ rotations are mesh
      // transforms, not baked bottom-aligned STL rotations. This matches the
      // worker's native plate-space volumes and the saved editor coordinates.
      const geometry=createPrimitiveGeometry(solidOptions);
      const material=new THREE.MeshBasicMaterial({
        color:solidDialog.kind==="negative"?"#fb7185":"#22d3ee",transparent:true,opacity:0.28,
        depthTest:false,depthWrite:false,side:THREE.DoubleSide,
        clippingPlanes:[state.sectionPlane],
      });
      ghost=new THREE.Mesh(geometry,material);
      ghost.position.set(Number(solidOptions.x_mm),Number(solidOptions.y_mm),
        Number(solidOptions.z_mm));
      ghost.rotation.set(...["rotation_x","rotation_y","rotation_z"].map(key=>
        THREE.MathUtils.degToRad(Number(solidOptions[key]||0))),"XYZ");
      ghost.scale.set(...(solidOptions.volume_scale_xyz_percent || [100,100,100])
        .map(value=>Number(value)/100));
      ghost.renderOrder=101;
      state.scene.add(ghost);negativeGhostRef.current=ghost;
    }catch { return undefined; }
    return ()=>{if(negativeGhostRef.current===ghost)negativeGhostRef.current=null;
      state.scene.remove(ghost);ghost.geometry.dispose();ghost.material.dispose();};
  }, [solidDialog?.kind,solidOptions]);

  // Positionable drill cylinder and cut plane; edits stay previews until Apply.
  useEffect(() => {
    if(!["drill","cut","hollow"].includes(solidDialog?.kind))return undefined;
    const state=sceneRef.current;
    const target=state?.meshes.get(solidDialog.id);
    if(!state||!target)return undefined;
    const bounds=new THREE.Box3().setFromObject(target);
    const size=bounds.getSize(new THREE.Vector3());
    const mid=bounds.getCenter(new THREE.Vector3());
    let geometry,ghost;
    const material=new THREE.MeshBasicMaterial({
      color:solidDialog.kind==="drill"?"#eab96a":solidDialog.kind==="hollow"?"#f3b256":"#6ed9e0",
      transparent:true,opacity:0.3,depthWrite:false,side:THREE.DoubleSide,
    });
    if(solidDialog.kind==="drill") {
      const radius=Math.max(.2,Number(solidOptions.radius||.2));
      geometry=new THREE.CylinderGeometry(radius,radius,size.z+4,48);
      geometry.rotateX(Math.PI/2);
      ghost=new THREE.Mesh(geometry,material);
      ghost.position.set(Number(solidOptions.x_mm||0),Number(solidOptions.y_mm||0),mid.z);
    } else if(solidDialog.kind==="hollow") {
      const wall=Number(solidOptions.wall||1);
      geometry=target.geometry.clone();
      geometry.applyMatrix4(target.matrixWorld);
      geometry.translate(-mid.x,-mid.y,-mid.z);
      const fit=axis=>Math.max(.001,(size[axis]-2*wall)/Math.max(.001,size[axis]))*
        Number(solidOptions["cavity_scale_"+axis]||100)/100;
      geometry.scale(fit("x"),fit("y"),fit("z"));
      // Keep vertices centred on their own pivot so TransformControls are
      // located at the selected model instead of the plate origin.
      ghost=new THREE.Mesh(geometry,material);
      ghost.position.set(mid.x+Number(solidOptions.cavity_x_mm||0),
        mid.y+Number(solidOptions.cavity_y_mm||0),mid.z+Number(solidOptions.cavity_z_mm||0));
      ghost.rotation.set(...["x","y","z"].map(axis=>
        THREE.MathUtils.degToRad(Number(solidOptions["cavity_rotation_"+axis]||0))));
    } else {
      const cover=Math.max(size.x,size.y,size.z)*2+20;
      geometry=new THREE.PlaneGeometry(cover,cover);
      ghost=new THREE.Mesh(geometry,material);
      const axis=solidOptions.cutAxis||"z";
      const normal=new THREE.Vector3(axis==="x"?1:0,axis==="y"?1:0,axis==="z"?1:0);
      ghost.quaternion.setFromUnitVectors(new THREE.Vector3(0,0,1),normal);
      ghost.position.copy(mid);
      ghost.position[axis]=Number(solidOptions.cutHeight||0);
    }
    ghost.renderOrder=75;
    operationGhostRef.current=ghost;
    state.scene.add(ghost);
    return ()=>{
      if(operationGhostRef.current===ghost)operationGhostRef.current=null;
      state.scene.remove(ghost);
      geometry.dispose();material.dispose();
    };
  }, [solidDialog?.kind,solidDialog?.id,solidOptions]);

  // Drag the real-time primitive or negative-volume ghost without dismissing
  // its settings panel. The committed STL remains untouched until Apply.
  useEffect(() => {
    if(!["primitive","negative","modifier","text","svg"].includes(solidDialog?.kind))
      return undefined;
    const state=sceneRef.current, canvas=hostRef.current?.querySelector("canvas");
    if(!state||!canvas)return undefined;
    const caster=new THREE.Raycaster(),pointer=new THREE.Vector2();
    const plane=new THREE.Plane(new THREE.Vector3(0,0,1),0);
    const point=new THREE.Vector3();
    let dragging=null;
    const ray=event=>{
      const box=canvas.getBoundingClientRect();
      pointer.set(((event.clientX-box.left)/box.width)*2-1,
        -((event.clientY-box.top)/box.height)*2+1);
      caster.setFromCamera(pointer,state.camera);
    };
    const down=event=>{
      if(insertionGizmoRef.current) return;
      if(event.button!==0)return;
      const ghost=["negative","modifier"].includes(solidDialog.kind)?negativeGhostRef.current:liveGhostRef.current;
      if(!ghost)return;
      ray(event);
      if(!caster.intersectObject(ghost,false).length)return;
      plane.constant=-ghost.position.z;
      if(!caster.ray.intersectPlane(plane,point))return;
      dragging={pointerId:event.pointerId,ghost,
        x:ghost.position.x,y:ghost.position.y,
        offsetX:point.x,offsetY:point.y};
      state.controls.enabled=false;
      canvas.setPointerCapture?.(event.pointerId);
      event.preventDefault();event.stopImmediatePropagation();
    };
    const move=event=>{
      if(!dragging||dragging.pointerId!==event.pointerId)return;
      ray(event);
      if(caster.ray.intersectPlane(plane,point)){
        dragging.ghost.position.x=dragging.x+point.x-dragging.offsetX;
        dragging.ghost.position.y=dragging.y+point.y-dragging.offsetY;
      }
      event.preventDefault();event.stopImmediatePropagation();
    };
    const up=event=>{
      if(!dragging||dragging.pointerId!==event.pointerId)return;
      const current=dragging;dragging=null;
      state.controls.enabled=true;
      if(canvas.hasPointerCapture?.(event.pointerId))
        canvas.releasePointerCapture(event.pointerId);
      setSolidOptions(old=>({...old,
        x_mm:pretty(current.ghost.position.x),
        y_mm:pretty(current.ghost.position.y),
      }));
      event.preventDefault();event.stopImmediatePropagation();
    };
    const wheel=event=>{
      if(insertionGizmoRef.current) return;
      if(!event.shiftKey)return;
      const ghost=["negative","modifier"].includes(solidDialog.kind)?negativeGhostRef.current:liveGhostRef.current;
      if(!ghost)return;
      ray(event);
      if(!caster.intersectObject(ghost,false).length)return;
      setSolidOptions(old=>({...old,rotation_z:
        ((Number(old.rotation_z||0)+(event.deltaY>0?5:-5)+360)%360)}));
      event.preventDefault();event.stopImmediatePropagation();
    };
    canvas.addEventListener("pointerdown",down,true);
    canvas.addEventListener("pointermove",move,true);
    canvas.addEventListener("pointerup",up,true);
    canvas.addEventListener("pointercancel",up,true);
    canvas.addEventListener("wheel",wheel,{capture:true,passive:false});
    return ()=>{
      state.controls.enabled=true;
      canvas.removeEventListener("pointerdown",down,true);
      canvas.removeEventListener("pointermove",move,true);
      canvas.removeEventListener("pointerup",up,true);
      canvas.removeEventListener("pointercancel",up,true);
      canvas.removeEventListener("wheel",wheel,true);
    };
  }, [solidDialog?.kind,solidDialog?.id,solidPreview]);

  // Independent insertion gizmo. Never attach the normal model control
  // to preview geometry: original objects and their transforms stay intact.
  useEffect(() => {
    if(!["primitive","negative","modifier","text","svg","drill","cut","hollow"].includes(solidDialog?.kind))return undefined;
    const state=sceneRef.current;
    const canvas=hostRef.current?.querySelector("canvas");
    const ghost=["drill","cut","hollow"].includes(solidDialog.kind)?operationGhostRef.current:
      ["negative","modifier"].includes(solidDialog.kind)?negativeGhostRef.current:liveGhostRef.current;
    if(!state||!canvas||!ghost)return undefined;
    const cavityTarget=solidDialog.kind==="hollow"?state.meshes.get(solidDialog.id):null;
    const cavityCentre=cavityTarget?new THREE.Box3().setFromObject(cavityTarget)
      .getCenter(new THREE.Vector3()):new THREE.Vector3();
    const gizmo=new TransformControls(state.camera,canvas);
    const helper=gizmo.getHelper();
    insertionGizmoRef.current=gizmo;
    state.scene.add(helper);
    gizmo.attach(ghost);
    gizmo.setMode(solidDialog.kind==="cut"?"translate":insertionMode);
    gizmo.setSize(0.8);
    if(solidDialog.kind==="drill")gizmo.showZ=false;
    if(solidDialog.kind==="cut"){
      const axis=solidOptions.cutAxis||"z";
      gizmo.showX=axis==="x";gizmo.showY=axis==="y";gizmo.showZ=axis==="z";
    }
    const draggingChanged=event=>{state.controls.enabled=!event.value;};
    const applyChange=()=>{
      const position=ghost.position;
      if(solidDialog.kind==="hollow") {
        const degrees=axis=>Math.round(THREE.MathUtils.radToDeg(axis)*10)/10;
        if(insertionMode==="translate") {
          setSolidOptions(old=>({...old,cavity_x_mm:pretty(position.x-cavityCentre.x),
            cavity_y_mm:pretty(position.y-cavityCentre.y),cavity_z_mm:pretty(position.z-cavityCentre.z)}));
        } else if(insertionMode==="scale") {
          setSolidOptions(old=>({...old,
            cavity_scale_x:Math.max(20,Math.min(150,pretty(Number(old.cavity_scale_x||100)*Math.abs(ghost.scale.x)))),
            cavity_scale_y:Math.max(20,Math.min(150,pretty(Number(old.cavity_scale_y||100)*Math.abs(ghost.scale.y)))),
            cavity_scale_z:Math.max(20,Math.min(150,pretty(Number(old.cavity_scale_z||100)*Math.abs(ghost.scale.z))))}));
        } else {
          setSolidOptions(old=>({...old,
            cavity_rotation_x:degrees(ghost.rotation.x),
            cavity_rotation_y:degrees(ghost.rotation.y),
            cavity_rotation_z:degrees(ghost.rotation.z)}));
        }
      } else if(solidDialog.kind==="cut") {
        const axis=solidOptions.cutAxis||"z";
        setSolidOptions(old=>({...old,cutHeight:pretty(position[axis])}));
      } else if(solidDialog.kind==="drill") {
        if(insertionMode==="scale") {
          const factor=(Math.abs(ghost.scale.x)+Math.abs(ghost.scale.y))/2;
          setSolidOptions(old=>({...old,radius:pretty(Math.max(.2,Math.min(500,
            Number(old.radius||1)*factor)))}));
        } else setSolidOptions(old=>({...old,x_mm:pretty(position.x),y_mm:pretty(position.y)}));
      } else if(insertionMode==="translate") {
        setSolidOptions(old=>({...old,x_mm:pretty(position.x),y_mm:pretty(position.y),
          z_mm:pretty(position.z)}));
      } else if(insertionMode==="scale") {
        if (["modifier","negative"].includes(solidDialog.kind)) {
          // Native regions have independent XYZ scale, distinct from their
          // nominal width/depth/height. Store the absolute gizmo values to
          // avoid multiplying a previously scaled region a second time.
          setSolidOptions(old=>({...old,volume_scale_xyz_percent:
            [ghost.scale.x,ghost.scale.y,ghost.scale.z]
              .map(value=>pretty(Math.max(5,Math.min(400,Math.abs(value)*100))))}));
        } else {
          const toSize=(old,scale)=>Math.max(0.5,Math.min(500,
            Math.round(Number(old||20)*Math.max(0.025,Math.abs(scale))*100)/100));
          setSolidOptions(old=>({...old,width:toSize(old.width,ghost.scale.x),
            depth:toSize(old.depth,ghost.scale.y),height:toSize(old.height,ghost.scale.z)}));
        }
      } else if(insertionMode==="rotate") {
        const degrees=axis=>Math.round(THREE.MathUtils.radToDeg(axis)*10)/10;
        const volume=["negative","modifier"].includes(solidDialog.kind);
        setSolidOptions(old=>({...old,
          rotation_x:degrees(ghost.rotation.x)+(volume?0:Number(old.rotation_x||0)),
          rotation_y:degrees(ghost.rotation.y)+(volume?0:Number(old.rotation_y||0)),
          rotation_z:degrees(ghost.rotation.z)+(volume?0:Number(old.rotation_z||0))}));
      }
    };
    gizmo.addEventListener("dragging-changed",draggingChanged);
    gizmo.addEventListener("mouseUp",applyChange);
    return ()=>{
      insertionGizmoRef.current=null;
      state.controls.enabled=true;
      gizmo.removeEventListener("dragging-changed",draggingChanged);
      gizmo.removeEventListener("mouseUp",applyChange);
      gizmo.detach();
      state.scene.remove(helper);
      gizmo.dispose();
    };
  }, [solidDialog?.kind,solidDialog?.id,solidPreview,solidOptions,insertionMode]);

  async function previewSolid() {
    if (!solidDialog || solidBusy) return;
    setSolidBusy(true);setSolidPreview(null);setSolidError("");
    try {
      // Allow React to render the busy state before potentially costly CSG.
      await new Promise(resolve=>setTimeout(resolve,0));
      const state=sceneRef.current;
      const target=state?.meshes.get(solidDialog.id);
      const booleanIds=solidDialog.kind==="boolean" ?
        [...new Set(solidOptions.booleanIds || [])].filter(id=>id!==solidDialog.id) : [];
      const second=solidDialog.kind==="boolean" ? state?.meshes.get(booleanIds[0]) : null;
      if (!target && !["primitive","modifier","negative","text","svg"].includes(solidDialog.kind))
        throw new Error("Selected model is not loaded.");
      if (solidDialog.kind==="boolean" && (!booleanIds.length ||
        booleanIds.some(id=>!state?.meshes.get(id))))
        throw new Error("Select at least one additional model to combine with the primary model.");
      let parts;
      if (["primitive","modifier","negative"].includes(solidDialog.kind)) {
        parts=[createPrimitiveStl(solidOptions)];
      } else if (solidDialog.kind==="text") {
        parts=[createTextStl(solidOptions)];
      } else if (solidDialog.kind==="svg") {
        parts=[createSvgStl(solidOptions)];
      } else if (solidDialog.kind==="boolean") {
        let working=target;
        const temporary=[];
        try {
          for(const id of booleanIds) {
            parts=await executeSolidOperation("boolean",working,{...solidOptions,allowOpenPreview:id===booleanIds.at(-1)},state.meshes.get(id));
            const next=parts[0];
            const geometry=new STLLoader().parse(next.buffer);
            const mesh=new THREE.Mesh(geometry,new THREE.MeshBasicMaterial());
            mesh.position.set(next.x_mm,next.y_mm,next.z_mm);
            mesh.updateMatrixWorld(true);
            temporary.push(mesh);working=mesh;
          }
        } finally {
          temporary.forEach(mesh=>{mesh.geometry.dispose();mesh.material.dispose();});
        }
      } else {
        parts=await executeSolidOperation(solidDialog.kind,target,{...solidOptions,allowOpenPreview:true},second);
      }
      if (["primitive","text","svg"].includes(solidDialog.kind))
        parts=parts.map(part=>({...part,
          x_mm:part.x_mm+Number(solidOptions.x_mm||0),
          y_mm:part.y_mm+Number(solidOptions.y_mm||0),
          z_mm:Number(solidOptions.z_mm||0),
        }));
      if (objects.length-(["primitive","text","svg"].includes(solidDialog.kind)?0:1)-booleanIds.length+parts.length>MAX_OBJECTS)
        throw new Error("The result would exceed the 200-object build plate limit.");
      setSolidPreview({parts,secondIds:booleanIds});
    } catch(error) {
      setSolidError(error.message || "The model could not be edited. Original meshes are unchanged.");
    } finally {setSolidBusy(false);}
  }
  async function applySolid() {
    if (!solidDialog || !solidPreview || solidBusy || solidPreview.parts.some(part=>part.validationWarning)) return;
    const selectedObject=objects.find(row=>row.instance_id===solidDialog.id);
    if (["modifier","negative"].includes(solidDialog.kind)) {
      if (!selectedObject) {setSolidError("Select a printable model to associate with this volume.");return;}
      const current = selectedObject.modifier_volumes || [];
      if (!solidDialog.editVolumeId && (current.length>=12 ||
          objects.reduce((total,row)=>total+(row.modifier_volumes||[]).length,0)>=48)) {
        setSolidError("Native volume limit reached on this plate.");return;
      }
      const numbers=[solidOptions.width,solidOptions.depth,solidOptions.height,
        solidOptions.x_mm,solidOptions.y_mm,solidOptions.z_mm,
        solidOptions.rotation_x,solidOptions.rotation_y,solidOptions.rotation_z].map(Number);
      const volumeScale=solidOptions.volume_scale_xyz_percent || [100,100,100];
      if (!Array.isArray(volumeScale) || volumeScale.length!==3 ||
          volumeScale.some(value=>!Number.isFinite(Number(value))||Number(value)<5||Number(value)>400) ||
          numbers.some(n=>!Number.isFinite(n)) || numbers.slice(0,3).some(n=>n<0.5||n>500)
          || numbers.slice(3,6).some(n=>Math.abs(n)>10000)
          || numbers.slice(6,9).some(n=>Math.abs(n)>360)) {
        setSolidError("Volume dimensions must be finite and 0.5–500 mm.");return;
      }
      const previous=current.find(v=>v.id===solidDialog.editVolumeId);
      if (solidDialog.editVolumeId && !previous) {
        setSolidError("Selected volume changed. Reopen its editor.");return;
      }
      const volume = {
        id:previous?.id || plateUuid(), shape:solidOptions.primitiveType,
        width_mm:pretty(numbers[0]),depth_mm:pretty(numbers[1]),height_mm:pretty(numbers[2]),
        x_mm:pretty(numbers[3]),y_mm:pretty(numbers[4]),z_mm:pretty(numbers[5]),
        coordinate_space:"world",rotation_xyz_deg:numbers.slice(6,9).map(pretty),
        scale_xyz_percent:(solidOptions.volume_scale_xyz_percent || [100,100,100])
          .map(value=>pretty(Number(value))),
        kind:solidDialog.kind,assembly_id:previous?.assembly_id||null,
        settings:solidDialog.kind==="negative"?{}:(previous?.settings||{sparse_infill_density:50}),
      };
      onChange(objects.map(row=>row.instance_id!==selectedObject.instance_id?row:{
        ...row,modifier_volumes:solidDialog.editVolumeId
          ? current.map(v=>v.id===solidDialog.editVolumeId?volume:v)
          : [...current,volume],
      }));
      onSelectedModifierChange?.(volume.id,selectedObject.instance_id,false);
      setSolidPreview(null);setSolidDialog(null);setError("");return;
    }
    if (!selectedObject && !["primitive","text","svg"].includes(solidDialog.kind)) {
      setSolidError("Selection changed. Reopen the mesh operation.");return;
    }
    setSolidBusy(true);setSolidError("");
    try {
      const created=[];
      for(const [index,part] of solidPreview.parts.entries()) {
        const filename=solidDialog.name.replace(/\.stl$/i,"").slice(0,72) +
          " - " + solidDialog.kind + (solidPreview.parts.length>1?"-"+(index+1):"") + ".stl";
        const file=new File([part.buffer],filename,{type:"model/stl"});
        const form=new FormData();form.append("file",file);
        const result=await apiFetch("/api/printing/slicer/meshes/temporary/",{
          method:"POST",body:form,
        });
        const id=String(result?.asset_id||"");
        if(!id) throw new Error("MakerVault did not return a validated STL identifier.");
        created.push({id,name:filename,file,part});
      }
      const creating=["primitive","text","svg"].includes(solidDialog.kind);
      const remaining=objects.filter(row=>
        (creating && !solidDialog.editTargetId) ||
        (row.instance_id!==solidDialog.id && !solidPreview.secondIds?.includes(row.instance_id)));
      const additions=created.map(({id,part},index)=>({
        ...(creating && !solidDialog.editTargetId ? {} : selectedObject),
        ...newPlateInstance(id,objects.length+index,defaultColor),
        ...(solidDialog.editTargetId ? {
          instance_id:solidDialog.editTargetId,color:selectedObject.color,
          assembly_id:selectedObject.assembly_id,
        } : {color:creating ? (defaultColor || PALETTE[0]) : (selectedObject?.color || defaultColor || PALETTE[0]),assembly_id:null}),
        x_mm:pretty(part.x_mm),y_mm:pretty(part.y_mm),z_mm:pretty(part.z_mm),
        text_model:solidDialog.kind==="text"?{
          text:solidOptions.text,font:solidOptions.font||"block",
          width:Number(solidOptions.width),depth:Number(solidOptions.depth),
          height:Number(solidOptions.height),
          rotation_x:Number(solidOptions.rotation_x||0),
          rotation_y:Number(solidOptions.rotation_y||0),
          rotation_z:Number(solidOptions.rotation_z||0),
        }:null,
      }));
      if (["primitive","text","svg"].includes(solidDialog.kind)) {
        // Replacing editable text preserves its tree position and instance identity.
        // New shapes retain their manually positioned preview coordinates.
        onChange(solidDialog.editTargetId
          ? objects.map(row=>row.instance_id===solidDialog.editTargetId?additions[0]:row)
          : [...remaining,...additions]);
      } else if (solidDialog.kind==="cut" && additions.length>1) {
        const dims={...dimensionsRef.current};
        additions.forEach((item,i)=>{const p=created[i].part;
          dims[item.instance_id]={width:p.width,depth:p.depth,height:p.height};item.z_mm=0;});
        const arranged=autoArrangePlate([...remaining,...additions],dims,bedX,bedY,5);
        if (arranged.error) throw new Error(arranged.error +
          " Use 'Keep top' or 'Keep bottom' to make a smaller result.");
        onChange(arranged.objects);
      } else {
        onChange([...remaining,...additions]);
      }
      onLocalAssetsChange?.(current=>[...current,...created.map(({id,name,file})=>({
        id,category:"mesh",name,filename:name,url:URL.createObjectURL(file),localOnly:true,
      }))]);
      setSelected(additions[0]?.instance_id||"");
      setArrangeNotice(solidDialog.kind+" completed. Source models remain saved; Undo restores this plate.");
      setSolidPreview(null);setSolidDialog(null);
    } catch(error) {
      setSolidError((error.message||"Mesh operation failed.")+" No partial replacement was applied.");
    } finally {setSolidBusy(false);}
  }

  // Preview only: the loaded model stays intact until every replacement STL
  // has passed the same private, server-side validation used by normal imports.
  useEffect(() => {
    if (!splitRequest || !chosen || !canEdit) return undefined;
    const mesh = sceneRef.current?.meshes.get(chosen.instance_id);
    setSplitError("");
    if (!mesh) {
      setSplitError("The selected STL is still loading. Try Split when it appears on the plate.");
      return undefined;
    }
    try {
      const analysis = splitDisconnectedMesh(mesh, MAX_OBJECTS - objects.length + 1);
      if (!analysis.parts.length) {
        setSplitError(analysis.message);
        setSplitPreview(null);
      } else {
        const source = sourceFiles.find(file => String(file.id) === String(chosen.asset_id));
        setSplitPreview({
          id: chosen.instance_id, name: source?.name || source?.filename || "Model",
          parts: analysis.parts,
        });
      }
    } catch (error) {
      setSplitError(error.message || "Could not inspect the selected STL.");
      setSplitPreview(null);
    }
    return undefined;
  }, [splitRequest]);

  // Show split components in independent colours without altering the draft.
  useEffect(() => {
    if (!splitPreview) return undefined;
    const state = sceneRef.current;
    const original = state?.meshes.get(splitPreview.id);
    if (!state || !original) return undefined;
    const overlays = [];
    const oldVisibility = original.visible;
    original.visible = false;
    for (const [index, part] of splitPreview.parts.entries()) {
      const geometry = new STLLoader().parse(part.buffer);
      const ghost = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({
        color: PALETTE[index % PALETTE.length], transparent: true,
        opacity: 0.78, depthWrite: true, side: THREE.DoubleSide,
      }));
      ghost.position.set(part.x_mm, part.y_mm, 0);
      ghost.userData.splitPreview = true;
      overlays.push(ghost);
      state.scene.add(ghost);
    }
    return () => {
      original.visible = oldVisibility;
      overlays.forEach(ghost => {
        state.scene.remove(ghost);
        ghost.geometry.dispose();
        ghost.material.dispose();
      });
    };
  }, [splitPreview]);

  async function applySplit() {
    if (!splitPreview || splitBusy || !canEdit) return;
    const selectedObject = objects.find(item => item.instance_id === splitPreview.id);
    if (!selectedObject) {
      setSplitError("The selected object changed. Reopen Split to inspect the current model.");
      return;
    }
    const remaining = objects.filter(item => item.instance_id !== splitPreview.id);
    const drafts = splitPreview.parts.map((part, i) => ({
      ...selectedObject, ...newPlateInstance("pending:" + i, objects.length + i),
      modifier_volumes: i === 0 ? (selectedObject.modifier_volumes || []) : [],
      x_mm: pretty(part.x_mm), y_mm: pretty(part.y_mm),
      color: selectedObject.color || defaultColor || PALETTE[0],
    }));
    const knownDimensions = { ...dimensionsRef.current };
    for (const [index, part] of splitPreview.parts.entries()) {
      knownDimensions[drafts[index].instance_id] = {
        width: part.width, depth: part.depth, height: part.height,
      };
    }
    // Arrange before uploading. Never replace the original if all pieces do
    // not fit on the bed together with the remaining objects.
    const packed = autoArrangePlate([...remaining, ...drafts], knownDimensions, bedX, bedY, 5);
    if (packed.error) {
      setSplitError(packed.error + " The original model has not been changed.");
      return;
    }
    setSplitBusy(true);
    setSplitError("");
    const created = [];
    try {
      for (const [index, part] of splitPreview.parts.entries()) {
        const name = splitPreview.name.replace(/\.stl$/i, "").slice(0, 85) +
          " - part " + (index + 1) + ".stl";
        const file = new File([part.buffer], name, { type: "model/stl" });
        const form = new FormData();
        form.append("file", file);
        const result = await apiFetch("/api/printing/slicer/meshes/temporary/", {
          method: "POST", body: form,
        });
        const id = String(result?.asset_id || "");
        if (!id) throw new Error("MakerVault did not return an STL input identifier.");
        created.push({ id, name, file });
      }
      const next = packed.objects.map(item => {
        const index = drafts.findIndex(draft => draft.instance_id === item.instance_id);
        return index === -1 ? item : { ...item, asset_id: created[index].id };
      });
      onLocalAssetsChange?.(current => [...current, ...created.map(part => ({
        id: part.id, category: "mesh", name: part.name, filename: part.name,
        url: URL.createObjectURL(part.file), localOnly: true,
      }))]);
      onChange(next);
      setSelected(drafts[0]?.instance_id || "");
      setArrangeNotice(created.length + " independent objects created and arranged. Use Undo to restore the original assembly.");
      setSplitPreview(null);
    } catch (error) {
      // No plate mutation: any accepted temporary uploads remain private and
      // unreferenced; no partial set of pieces is introduced into the draft.
      setSplitError((error.message || "Split upload failed.") + " The original model was not changed.");
    } finally {
      setSplitBusy(false);
    }
  }

  function transformGroup(dx = 0, dy = 0, angle = 0, scalePercent = 100) {
    if (!canEdit || selection.length < 2) return;
    const models = objects.filter(row => selection.includes(row.instance_id));
    const volumes = objects.flatMap(row => (row.modifier_volumes || [])
      .filter(volume => selection.includes(volume.id)));
    const members = [...models, ...volumes];
    if (members.length < 2) return;
    const centerX = members.reduce((sum, row) => sum + Number(row.x_mm || 0), 0) / members.length;
    const centerY = members.reduce((sum, row) => sum + Number(row.y_mm || 0), 0) / members.length;
    const theta = THREE.MathUtils.degToRad(angle), cos = Math.cos(theta), sin = Math.sin(theta);
    const scale = Number(scalePercent) / 100;
    if (!Number.isFinite(scale) || scale < 0.05 || scale > 4) {
      setError("Assembly scale must be between 5% and 400%."); return;
    }
    const movedModels = models.map(row => {
      const x = Number(row.x_mm) - centerX, y = Number(row.y_mm) - centerY;
      return {...row,
        x_mm: pretty(centerX + (x*cos-y*sin)*scale + dx),
        y_mm: pretty(centerY + (x*sin+y*cos)*scale + dy),
        scale_xyz_percent: (row.scale_xyz_percent || [row.scale_percent,row.scale_percent,row.scale_percent])
          .map(value => pretty(Number(value)*scale)),
        rotation_deg: pretty(((Number(row.rotation_deg||0)+angle+180)%360+360)%360-180),
      };
    });
    const movedVolumes = volumes.map(volume => {
      const x = Number(volume.x_mm)-centerX, y = Number(volume.y_mm)-centerY;
      const scales = (volume.scale_xyz_percent || [100,100,100]).map(value=>pretty(Number(value)*scale));
      const angles = [...(volume.rotation_xyz_deg || [0,0,0])];
      angles[2] = pretty(angles[2] + angle);
      return {...volume,
        x_mm:pretty(centerX+(x*cos-y*sin)*scale+dx),
        y_mm:pretty(centerY+(x*sin+y*cos)*scale+dy),
        scale_xyz_percent:scales, rotation_xyz_deg:angles,
      };
    });
    if (movedVolumes.some(volume => ![volume.x_mm,volume.y_mm,...volume.scale_xyz_percent]
      .every(Number.isFinite) || volume.scale_xyz_percent.some(value=>value<5||value>400))) {
      setError("Group transform exceeds supported volume position or scale.");return;
    }
    if (movedModels.some(item => {
      const d = dimensionsRef.current[item.instance_id];
      return !d || plateExtentWarning(item, d, bedX, bedY);
    })) {
      setError("Group transform would leave the build plate. No changes were applied.");return;
    }
    const modelsById = new Map(movedModels.map(row=>[row.instance_id,row]));
    const volumesById = new Map(movedVolumes.map(volume=>[volume.id,volume]));
    onChange(objects.map(row => ({
      ...(modelsById.get(row.instance_id)||row),
      modifier_volumes:(row.modifier_volumes||[]).map(volume=>volumesById.get(volume.id)||volume),
    })));
    setGroupDeltaX(0);setGroupDeltaY(0);setGroupRotation(0);setGroupScale(100);setError("");
  }

  groupCommitRef.current = transformGroup;

  function applySelectedTransform(fields, message) {
    if (!chosen || !canEdit) return;
    const candidate = { ...chosen, ...fields };
    if (!validPlacement(candidate, objects)) {
      setError(message || "The selected transformation would overlap another model or leave the build plate.");
      return;
    }
    setError("");
    onChange(objects.map(item => item.instance_id === chosen.instance_id ? candidate : item));
  }

  async function uploadFiles(event) {
    const imports = Array.from(event.target.files || []);
    event.target.value = "";
    if (!imports.length || !canEdit || uploadRef.current) return;
    if (imports.length + objects.length > MAX_OBJECTS) {
      setError("Maximum 200 models per build plate.");
      return;
    }
    const rejected = imports.map(plateImportError).find(Boolean);
    if (rejected) {
      setError(rejected);
      return;
    }
    const controller = new AbortController();
    const {signal} = controller;
    uploadRef.current = controller;
    setUploadBusy(true);
    setError("");
    const additions = [];
    const previews = [];
    const warmups = [];
    let accepted = false;
    let imported3mfCount = 0;
    let oversizedForSlice = 0;
    try {
      for (const [index, original] of imports.entries()) {
        const position = imports.length > 1 ? ` (${index + 1} of ${imports.length})` : "";
        // Geometry-only conversion uses the same owner-scoped STL upload
        // endpoint as normal imports; native project settings are not retained.
        const isProject = /\.3mf$/i.test(original.name);
        if (isProject) setUploadStatus(`Reading ${original.name}${position}…`);
        const converted = isProject ? await threeMfGeometryToStl(original) : null;
        signal.throwIfAborted();
        const file = converted?.file || original;
        if (converted) {
          imported3mfCount += 1;
          if (converted.exceedsPackagedSliceLimit) oversizedForSlice += 1;
        }
        const form = new FormData();
        form.append("file", file);
        if (saveImports) {
          form.append("category", "mesh");
          form.append("name", file.name);
        }
        setUploadStatus(`Uploading and checking ${original.name}${position}…`);
        const url = URL.createObjectURL(file);
        const loader = sceneRef.current?.previewLoader;
        warmups.push({url, loader});
        // Start browser geometry work while MakerVault receives and stores
        // the upload. Only an acknowledged server asset can join the plate.
        loader?.warmLocal(url, file);
        const result = await apiFetch(saveImports ? "/api/files/" :
          "/api/printing/slicer/meshes/temporary/", {method: "POST", body: form, signal});
        signal.throwIfAborted();
        const id = String(saveImports ? (result?.file?.id || "") : (result?.asset_id || ""));
        if (!id) throw new Error("MakerVault did not return an STL input identifier.");
        previews.push({ id, category: "mesh", name: file.name, filename: file.name,
          url, localOnly: !saveImports });
        const addition = newPlateInstance(id, objects.length + additions.length, defaultColor);
        additions.push(addition);
      }
    } catch (err) {
      if (!signal.aborted) setError((err.message || "Could not add models.") +
        (additions.length ? " Earlier models in this batch remain on the plate." : ""));
    } finally {
      if (!signal.aborted && previews.length) {
        accepted = true;
        const current = latestObjectsRef.current;
        onLocalAssetsChange?.(current => [...current, ...previews]);
        pendingArrangeRef.current = true;
        additions.forEach(item => pendingAddIdsRef.current.add(item.instance_id));
        latestOnChangeRef.current([...current, ...additions]);
        if (!current.length) onPrimaryChange?.(additions[0].asset_id);
        setSelected(additions[0].instance_id);
        if (imported3mfCount) {
          setArrangeNotice(imported3mfCount + " 3MF project" +
            (imported3mfCount === 1 ? "" : "s") +
            " imported as flattened STL geometry. Part positions within each project are retained, " +
            "but native 3MF settings, material painting, and separate part editing are not imported." +
            (oversizedForSlice
              ? " " + oversizedForSlice + " imported model(s) exceed the validated " +
                "3MF geometry limit. Slicing may be unavailable until the geometry is simplified."
              : ""));
        }
      }
      for (const [index, {url, loader}] of warmups.entries()) {
        if (accepted && index < previews.length) continue;
        loader?.discardLocal(url);
        URL.revokeObjectURL(url);
      }
      if (!signal.aborted) {
        setUploadStatus("");
        setUploadBusy(false);
      }
      uploadRef.current = null;
    }
    if (accepted && saveImports && !signal.aborted) {
      try { await onFilesUploaded?.(); }
      catch { if (!signal.aborted) setError("Models were saved but the Files list could not refresh."); }
    }
  }

  useEffect(() => {
    const mount = hostRef.current;
    if (!mount) return undefined;
    let disposed = false;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setError("WebGL is unavailable on this device; object controls remain accessible.");
      return undefined;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.localClippingEnabled = true;
    const sectionPlane = new THREE.Plane(new THREE.Vector3(0,0,-1),100000);
    mount.replaceChildren(renderer.domElement);

    const scene = new THREE.Scene();
    const towerProxy=new THREE.Group();
    const towerBody=new THREE.Mesh(new THREE.BoxGeometry(1,1,1),
      new THREE.MeshBasicMaterial({color:0x77d7f8,transparent:true,opacity:0.22,
        depthWrite:false,side:THREE.DoubleSide}));
    const towerCore=new THREE.Mesh(new THREE.BoxGeometry(1,1,1),
      new THREE.MeshBasicMaterial({color:0x5bbfe9,transparent:true,opacity:0.62,
        depthWrite:false}));
    towerProxy.add(towerBody,towerCore);
    scene.add(towerProxy);
    const syncTowerProxy=()=>{
      const state=latestPrimeTowerRef.current;
      towerProxy.visible=!!state.enabled&&!!state.position;
      if(!towerProxy.visible)return;
      const width=Math.max(10,Math.min(120,Number(state.width)||35));
      const depth=Math.max(25,width);
      towerProxy.position.set(state.position.x+width/2-bedX/2,
        state.position.y+depth/2-bedY/2,0);
      towerBody.scale.set(width,depth,14);
      towerBody.position.z=7;
      towerCore.scale.set(Math.min(10,width/3),Math.min(10,depth/3),10);
      towerCore.position.z=5;
      towerProxy.updateMatrixWorld(true);
    };
    // Let the themed canvas surface show through without rebuilding the scene.
    scene.add(new THREE.HemisphereLight(0xffffff, 0x26384b, 2.6));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2);
    sun.position.set(100, -120, 260);
    scene.add(sun);

    // Draw the selected native printer polygon where available; use a
    // plainly rectangular, labelled fallback when no inspected profile exists.
    const nativePoints = Array.isArray(plate?.polygon_mm) &&
      plate.polygon_mm.length >= 3 && plate.polygon_mm.length <= 24 &&
      plate.polygon_mm.every(row => Array.isArray(row) && row.length === 2 &&
        row.every(v => typeof v === "number" && Number.isFinite(v) && Math.abs(v) <= 10000))
      ? plate.polygon_mm : null;
    const nativeBounds = plate?.bounds_mm;
    const centerX = nativePoints && Array.isArray(nativeBounds?.min) && Array.isArray(nativeBounds?.max)
      ? (nativeBounds.min[0] + nativeBounds.max[0]) / 2 : bedX / 2;
    const centerY = nativePoints && Array.isArray(nativeBounds?.min) && Array.isArray(nativeBounds?.max)
      ? (nativeBounds.min[1] + nativeBounds.max[1]) / 2 : bedY / 2;
    const points = nativePoints
      ? nativePoints.map(([x, y]) => [x - centerX, y - centerY])
      : [[-bedX / 2, -bedY / 2], [bedX / 2, -bedY / 2],
        [bedX / 2, bedY / 2], [-bedX / 2, bedY / 2]];
    const plateShape = new THREE.Shape();
    points.forEach(([x, y], index) => {
      if (index === 0) plateShape.moveTo(x, y);
      else plateShape.lineTo(x, y);
    });
    plateShape.closePath();
    const profileArtwork = /^\/api\/printing\/slicer\/profiles\/[0-9a-f-]{36}\/artwork\/$/i.test(
      String(plate?.artwork_url || "")
    ) ? plate.artwork_url : null;
    const curaArtwork = /^\/api\/printing\/slicer\/official-cura-artwork\/\?version=[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}&machine=[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(String(plate?.artwork_url || "")) ? plate.artwork_url : null;
    const bundledArtwork = (allowBundledArtwork ? nativeBedArtwork(printerLabel, bedX, bedY) : null);
    const artworkPath = showNativeArtwork
      ? (curaArtwork || profileArtwork || bundledArtwork) : null;
    setNativeArtworkSource("");
    setNativeArtworkError("");
    const useMakerVaultBed = !artworkPath;
    // An official bed uses one stable, non-repeating surface. Drawing its
    // artwork on that same texture avoids coplanar z-fighting during orbit.
    const bedTexture = useMakerVaultBed
      ? makeMakerVaultPlateTexture(plateType, bedX, bedY)
      : (() => {
          const canvas = document.createElement("canvas");
          canvas.width = 2048;
          canvas.height = 2048;
          const context = canvas.getContext("2d");
          if (context) {
            context.fillStyle = PLATE_SURFACE[plateType]?.base || "#263342";
            context.fillRect(0, 0, canvas.width, canvas.height);
          }
          const texture = new THREE.CanvasTexture(canvas);
          texture.colorSpace = THREE.SRGBColorSpace;
          texture.minFilter = THREE.LinearMipmapLinearFilter;
          texture.magFilter = THREE.LinearFilter;
          texture.generateMipmaps = true;
          texture.anisotropy = Math.min(16, renderer.capabilities.getMaxAnisotropy());
          return texture;
        })();
    const bedGeometry = new THREE.ShapeGeometry(plateShape);
    {
      const positions = bedGeometry.getAttribute("position");
      const uv = bedGeometry.getAttribute("uv");
      for (let i = 0; i < positions.count; i++) {
        uv.setXY(i,
          (positions.getX(i) + bedX / 2) / bedX,
          (positions.getY(i) + bedY / 2) / bedY);
      }
      uv.needsUpdate = true;
    }
    const bed = new THREE.Mesh(
      bedGeometry,
      new THREE.MeshStandardMaterial({
        color: bedTexture ? "#ffffff" : (PLATE_SURFACE[plateType]?.base || "#263342"),
        map: bedTexture, side: THREE.DoubleSide, roughness: 0.97,
        metalness: 0.0,
        polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1,
      }),
    );
    scene.add(bed);
    const exclusionOverlays = plateExclusionOverlays(plate?.exclusion_rects_mm, bedX, bedY).map(zone => {
      const overlay = new THREE.Mesh(
        new THREE.PlaneGeometry(zone.width, zone.depth),
        new THREE.MeshBasicMaterial({color: "#f36c49", opacity: 0.32, transparent: true,
          side: THREE.DoubleSide, depthWrite: false, polygonOffset: true,
          polygonOffsetFactor: -3, polygonOffsetUnits: -3}),
      );
      overlay.position.set(zone.x, zone.y, 0);
      scene.add(overlay);
      return overlay;
    });
    // Use the same generated body for every slicer; native artwork is
    // only a texture on the printable sheet at Z=0.
    // The supporting chassis extends beyond the print surface and has a
    // recessed top: no nearly-coplanar faces or interpenetrating rims.
    const plateDepth = Math.max(5, Math.min(9, Math.min(bedX, bedY) * 0.028));
    const plateBodyGeometry = new THREE.ExtrudeGeometry(plateShape, {
      depth: plateDepth - 2.5,
      bevelEnabled: true, bevelSegments: 3,
      bevelSize: 0.7, bevelThickness: 0.35, curveSegments: 8,
    });
    const plateBody = new THREE.Mesh(plateBodyGeometry, [
      new THREE.MeshStandardMaterial({
        color: "#25313d", metalness: 0.18, roughness: 0.8,
        side: THREE.FrontSide,
      }),
      new THREE.MeshStandardMaterial({
        color: "#18212b", metalness: 0.24, roughness: 0.73,
        side: THREE.FrontSide,
      }),
    ]);
    plateBody.scale.set(1.035, 1.035, 1);
    plateBody.position.z = -plateDepth;
    plateBody.renderOrder = -2;
    scene.add(plateBody);

    // Thin removable print sheet, narrower than its supporting chassis.
    // Its upper face stops 0.6 mm below the textured printable surface.
    const rimGeometry = new THREE.ExtrudeGeometry(plateShape, {
      depth: 1.15,
      bevelEnabled: true,
      bevelSegments: 2, bevelSize: 0.16, bevelThickness: 0.15,
      curveSegments: 8,
    });
    const plateRim = new THREE.Mesh(rimGeometry, [
      new THREE.MeshStandardMaterial({
        color: useMakerVaultBed ? "#3a5365" : "#424b52",
        metalness: 0.3, roughness: 0.77,
      }),
      new THREE.MeshStandardMaterial({
        color: useMakerVaultBed ? "#2b4555" : "#333a42",
        metalness: 0.25, roughness: 0.74,
      }),
    ]);
    plateRim.position.z = -2.1;
    plateRim.renderOrder = -1;
    scene.add(plateRim);
    let artworkTextureController = null;
    if (artworkPath) {
      const controller = new AbortController();
      artworkTextureController = controller;
      const loadArtwork = async (url) => {
        const response = await fetch(url, {
          credentials: "same-origin", signal: controller.signal,
        });
        if (!response.ok || Number(response.headers.get("Content-Length") || 0) > 512 * 1024)
          throw new Error("Official bed artwork unavailable.");
        const raw = await response.arrayBuffer();
        if (raw.byteLength > 512 * 1024) throw new Error("Official artwork exceeds limit.");
        let blob;
        if (response.headers.get("Content-Type")?.split(";")[0] === "image/png") {
          blob = new Blob([raw], { type: "image/png" });
        } else {
          if (url === curaArtwork) throw new Error("Cura artwork must be a normalized PNG.");
          const svgText = new TextDecoder().decode(raw);
          if (!/^\s*(?:<\?xml[^>]*>\s*)?<svg\b/i.test(svgText))
            throw new Error("Official bed artwork must be an SVG or PNG.");
          // Do not inject duplicate width/height attributes. Preserve the
          // original viewBox and aspect ratio when rasterising.
          const doc = new DOMParser().parseFromString(svgText, "image/svg+xml");
          const svg = doc.documentElement;
          if (svg.localName !== "svg" || doc.querySelector("parsererror"))
            throw new Error("Malformed native SVG.");
          const view = svg.getAttribute("viewBox")?.trim().split(/[\s,]+/).map(Number);
          if (view?.length === 4 && view.every(Number.isFinite) && view[2] > 0 && view[3] > 0) {
            const scale = 2048 / Math.max(view[2], view[3]);
            svg.setAttribute("width", String(Math.max(1, view[2] * scale)));
            svg.setAttribute("height", String(Math.max(1, view[3] * scale)));
          }
          blob = new Blob([new XMLSerializer().serializeToString(svg)], { type: "image/svg+xml" });
        }
        const blobUrl = URL.createObjectURL(blob);
        try {
          const artworkImage = new Image();
          await new Promise((resolve, reject) => {
            artworkImage.onload = resolve;
            artworkImage.onerror = () => reject(new Error("SVG image failed to decode."));
            artworkImage.src = blobUrl;
          });
          if (disposed || controller.signal.aborted) return;
          const canvas = bedTexture.image;
          const context = canvas?.getContext("2d");
          if (!context) throw new Error("Artwork canvas is unavailable.");
          context.clearRect(0, 0, canvas.width, canvas.height);
          context.fillStyle = PLATE_SURFACE[plateType]?.base || "#263342";
          context.fillRect(0, 0, canvas.width, canvas.height);
          const rect = url === profileArtwork ? plate?.artwork_rect : null;
          if (Array.isArray(rect) && rect.length === 4 && rect.every(v => Number.isFinite(v) && Math.abs(v) <= 2)
              && rect[2] > 0 && rect[3] > 0) {
            context.drawImage(artworkImage, rect[0] * canvas.width, rect[1] * canvas.height,
              rect[2] * canvas.width, rect[3] * canvas.height);
          } else context.drawImage(artworkImage, 0, 0, canvas.width, canvas.height);
          bedTexture.needsUpdate = true;
        } finally {
          URL.revokeObjectURL(blobUrl);
        }
      };
      const useProceduralFallback = () => {
        if (disposed || controller.signal.aborted) return;
        const fallbackTexture = makeMakerVaultPlateTexture(plateType, bedX, bedY);
        if (fallbackTexture) {
          bed.material.map?.dispose();
          bed.material.map = fallbackTexture;
          bed.material.needsUpdate = true;
        }
        setNativeArtworkError("Official artwork is unavailable; displaying the MakerVault plate.");
      };
      void loadPreferredBedArtwork(curaArtwork || profileArtwork, bundledArtwork, loadArtwork, controller.signal)
        .then(source => {
          if (disposed || controller.signal.aborted) return;
          if (!source) return useProceduralFallback();
          setNativeArtworkSource(source === "profile"
            ? (plate?.artwork_source || "Imported official native profile")
            : "OrcaSlicer v2.4.2 (AGPL-3.0)");
        });
    }
    // Millimetre-accurate 10 mm minor / 50 mm major divisions. Clip grid
    // lines to the native polygon, rather than drawing an oversized square.
    const inside = (x, y) => {
      let hit = false;
      for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
        const [xi, yi] = points[i], [xj, yj] = points[j];
        if ((yi > y) !== (yj > y) &&
            x < (xj - xi) * (y - yi) / (yj - yi) + xi) hit = !hit;
      }
      return hit;
    };
    const minor = [], major = [];
    const drawReferenceGrid = !showNativeArtwork;
    const step = 2;
    for (let x = -bedX / 2; x <= bedX / 2 + 1e-5; x += step) {
      const isGridLine = Math.abs(x / 10 - Math.round(x / 10)) < 1e-5;
      if (!isGridLine || !drawReferenceGrid) continue;
      const target = Math.abs(x / 50 - Math.round(x / 50)) < 1e-5 ? major : minor;
      for (let y = -bedY / 2; y < bedY / 2; y += step) {
        const yy = Math.min(y + step, bedY / 2);
        if (inside(x, (y + yy) / 2)) target.push(x, y, 0.24, x, yy, 0.24);
      }
    }
    for (let y = -bedY / 2; y <= bedY / 2 + 1e-5; y += step) {
      const isGridLine = Math.abs(y / 10 - Math.round(y / 10)) < 1e-5;
      if (!isGridLine || !drawReferenceGrid) continue;
      const target = Math.abs(y / 50 - Math.round(y / 50)) < 1e-5 ? major : minor;
      for (let x = -bedX / 2; x < bedX / 2; x += step) {
        const xx = Math.min(x + step, bedX / 2);
        if (inside((x + xx) / 2, y)) target.push(x, y, 0.24, xx, y, 0.24);
      }
    }
    const gridLines = [minor, major].map((coords, index) => {
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.Float32BufferAttribute(coords, 3));
      const lines = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({
        color: index ? 0x637d97 : 0x3c536b, transparent: true, opacity: index ? 0.22 : 0.10,
        depthWrite: false,
      }));
      scene.add(lines);
      return lines;
    });
    const boundary = new THREE.LineLoop(
      new THREE.BufferGeometry().setFromPoints(points.map(([x, y]) => new THREE.Vector3(x, y, 0.5))),
      new THREE.LineBasicMaterial({ color: "#7dd3fc" }),
    );
    scene.add(boundary);
    const markings = [];
    const makeLabel = (message, x, y, width = 42) => {
      const canvas = document.createElement("canvas");
      canvas.width = 256; canvas.height = 80;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      // Fit long printer names inside the generated on-bed artwork instead
      // of cropping manufacturer/model strings against the canvas boundary.
      let fontSize = 39;
      ctx.font = "bold " + fontSize + "px sans-serif";
      while (fontSize > 15 && ctx.measureText(message).width > 236) {
        fontSize -= 2;
        ctx.font = "bold " + fontSize + "px sans-serif";
      }
      ctx.fillStyle = "#b3cada";
      ctx.textAlign = "center";
      ctx.fillText(message, 128, 52);
      const texture = new THREE.CanvasTexture(canvas);
      const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, width * 80 / 256),
        new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false, side: THREE.DoubleSide }));
      mesh.position.set(x, y, 0.7);
      scene.add(mesh); markings.push(mesh);
    };
    // Negative Y is front in the same coordinate system used by the camera.
    if (showOrientationLabels) {
      makeLabel("FRONT · −Y", 0, -bedY / 2 + 8, Math.min(bedX * 0.28, 64));
      makeLabel("REAR · +Y", 0, bedY / 2 - 8, Math.min(bedX * 0.28, 64));
    }
    if (showAxisLabels) {
      makeLabel("X →", bedX / 2 - 19, -bedY / 2 + 16, 28);
      makeLabel("Y ↑", -bedX / 2 + 18, bedY / 2 - 17, 28);
    }
    // Label the native printer identity, not a guessed manufacturer logo.
    // A generic bed remains visibly distinct without impersonating OEM art.
    const machineName = String(printerLabel || "").trim().slice(0, 38);
    if (showMachineLabel && machineName) makeLabel(machineName, 0, bedY / 2 - 21, Math.min(bedX * 0.58, 125));
    if (showDimensionsLabel) makeLabel(pretty(bedX) + " × " + pretty(bedY) + " mm", 0, -bedY / 2 + 23,
      Math.min(bedX * 0.35, 82));

    const camera = new THREE.PerspectiveCamera(45, 1, Math.max(2, Math.min(bedX, bedY) * 0.015), Math.max(4000, Math.max(bedX, bedY) * 12));
    camera.up.set(0, 0, 1);
    camera.position.set(bedX * 1.0, -bedY * 1.3, Math.max(bedX, bedY) * 1.35);
    camera.lookAt(0, 0, 0);
    const controls = new OrbitControls(camera, renderer.domElement);
    // Right drag is OrbitControls pan; it must continue to work in paint mode.
    controls.mouseButtons.RIGHT = THREE.MOUSE.PAN;
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    const transform = new TransformControls(camera, renderer.domElement);
    const rotationGizmo = createMakerVaultRotationGizmo(scene);
    const orientationCube = new SlicerOrientationCube(camera, renderer);
    transform.setSpace("world");
    transform.setTranslationSnap(0.5);
    // Rotation normally settles on 45° detents. Hold Shift for 5° precision.
    transform.setRotationSnap(THREE.MathUtils.degToRad(45));
    const onRotationKeyChange = event => {
      transform.setRotationSnap(THREE.MathUtils.degToRad(event.shiftKey ? 5 : 45));
    };
    window.addEventListener("keydown", onRotationKeyChange);
    window.addEventListener("keyup", onRotationKeyChange);
    const formatAngle = radians => {
      const degrees = THREE.MathUtils.radToDeg(radians);
      return Math.round(degrees * 10) / 10;
    };
    transform.addEventListener("objectChange", () => {
      if (!transform.object || latestToolModeRef.current !== "rotate") return;
      const r = transform.object.rotation;
      setLiveRotation({ x: formatAngle(r.x), y: formatAngle(r.y), z: formatAngle(r.z),
        axis: transform.axis || "" });
    });
    transform.showZ = false;
    scene.add(transform.getHelper());
    transform.addEventListener("dragging-changed", event => {
      controls.enabled = !event.value;
    });

    // Lightweight pivot for manipulating an assembly without merging or
    // reparenting its independently editable STL meshes.
    const groupProxy=new THREE.Object3D();
    groupProxy.userData.isAssemblyPivot=true;
    scene.add(groupProxy);
    const meshes = new Map();
    // The helper is owned by the selected instance, never by its STL asset.
    // This keeps two copies of the same model independently selectable and
    // prevents the highlight from changing filament/preview colours.
    const selectionOutlines = new Map();
    function setSelectionOutlines(targets) {
      const active = new Set(targets.filter(Boolean));
      for (const [mesh, helper] of selectionOutlines) {
        if (active.has(mesh)) continue;
        scene.remove(helper);helper.geometry.dispose();helper.material.dispose();
        selectionOutlines.delete(mesh);
      }
      for (const mesh of active) {
        if (selectionOutlines.has(mesh)) continue;
        const helper = new THREE.BoxHelper(mesh, 0x39d9ff);
        helper.material.depthTest=false;
        helper.material.transparent=true;
        helper.material.opacity=0.96;
        helper.renderOrder=90;
        scene.add(helper);selectionOutlines.set(mesh,helper);
      }
      selectionOutlines.forEach(helper=>helper.update());
    }
    const measurementOverlay = new THREE.Group();
    scene.add(measurementOverlay);
    const raycaster = new THREE.Raycaster();
    const bedPlane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
    let dragging = null;
    let towerDragging = null;
    let painting = null;
    const activeTouchPointers = new Set();
    let touchNavigation = false;
    function cancelTouchEdit() {
      if (variableHeightPointerId!==null) {
        if(renderer.domElement.hasPointerCapture?.(variableHeightPointerId))
          renderer.domElement.releasePointerCapture(variableHeightPointerId);
        variableHeightPointerId=null;
        controls.enabled=true;
      }
      if (painting) {
        const stroke=painting;
        painting=null;
        const original=latestObjectsRef.current.find(item=>item.instance_id===stroke.instanceId);
        const mesh=meshes.get(stroke.instanceId);
        if (original && mesh) {paintPreview(mesh, {...original,colour_paint:original.colour_paint});supportPaintPreview(mesh,latestToolModeRef.current==="paint_support"?original.support_paint:null);semanticPaintPreview(mesh,latestToolModeRef.current==="paint_seam"?original.seam_paint:null,"seam");semanticPaintPreview(mesh,latestToolModeRef.current==="paint_fuzzy"?original.fuzzy_skin_paint:null,"fuzzy");}
        if (renderer.domElement.hasPointerCapture?.(stroke.pointerId))
          renderer.domElement.releasePointerCapture(stroke.pointerId);
      }
      if (rotationPointerId !== null) {
        rotationGizmo.end();
        rotationPointerId=null;
        setLiveRotation(null);
      }
      if (dragging) {
        if (renderer.domElement.hasPointerCapture?.(dragging.pointerId))
          renderer.domElement.releasePointerCapture(dragging.pointerId);
        dragging=null;
      }
      controls.enabled=true;
    }
    // Lightweight on-mesh previews never alter STL geometry or project data.
    const brushGuide = new THREE.Mesh(new THREE.RingGeometry(.94, 1, 48),
      new THREE.MeshBasicMaterial({color:"#f9e65c",side:THREE.DoubleSide,depthTest:false,
        transparent:true,opacity:.92}));
    const sphereGuide = new THREE.Mesh(new THREE.SphereGeometry(1,18,12),
      new THREE.MeshBasicMaterial({color:"#f9e65c",wireframe:true,depthTest:false,
        transparent:true,opacity:.65}));
    const heightGuide = [0,1].map(()=>new THREE.Mesh(new THREE.PlaneGeometry(1,1),
      new THREE.MeshBasicMaterial({color:"#f9e65c",transparent:true,
        opacity:.22,depthTest:false,side:THREE.DoubleSide})));
    scene.add(brushGuide,sphereGuide,...heightGuide);
    // Variable-layer bands are independent of the ordinary blue selection
    // outline. Show horizontal lower/upper planes and the region between
    // them, without tinting the whole STL or changing its native colour.
    const variableGuide=[0,1].map(index=>{
      const guide=new THREE.Mesh(new THREE.PlaneGeometry(1,1),
        new THREE.MeshBasicMaterial({color:index===0?"#f6bd60":"#75e2c0",
          transparent:true,opacity:.23,depthTest:false,depthWrite:false,
          side:THREE.DoubleSide}));
      const perimeter=new THREE.LineSegments(
        new THREE.EdgesGeometry(guide.geometry),
        new THREE.LineBasicMaterial({color:index===0?"#f6bd60":"#75e2c0",
          transparent:true,opacity:1,depthTest:false,depthWrite:false}));
      perimeter.renderOrder=101;
      guide.add(perimeter);
      guide.renderOrder=100;
      scene.add(guide);
      return guide;
    });
    const variableBandGuide=new THREE.Mesh(new THREE.BoxGeometry(1,1,1),
      new THREE.MeshBasicMaterial({color:"#c4a5eb",transparent:true,opacity:.09,
        depthTest:false,depthWrite:false,side:THREE.DoubleSide}));
    variableBandGuide.renderOrder=99;
    scene.add(variableBandGuide);
    const hideVariableHeightGuide=()=>{
      variableGuide.forEach(guide=>{guide.visible=false;});
      variableBandGuide.visible=false;
    };
    const hidePaintGuides = () => {
      brushGuide.visible=false;sphereGuide.visible=false;
      heightGuide.forEach(guide=>{guide.visible=false;});
      hideVariableHeightGuide();
    };
    hidePaintGuides();
    let lastHoverHeight = null;
    let variableHeightPointerId=null;
    const showVariableHeightGuide=()=>{
      hideVariableHeightGuide();
      if(latestToolModeRef.current!=="variable_layers")return;
      const preview=variableLayerRef.current.preview;
      const id=selectionRef.current[0];
      const target=meshes.get(id);
      if(!target || !preview)return;
      const lower=Number(preview.from_mm);
      const upper=Number(preview.to_mm);
      if(!Number.isFinite(lower)||!Number.isFinite(upper)||upper<=lower)return;
      target.updateMatrixWorld(true);
      const bounds=new THREE.Box3().setFromObject(target);
      if(bounds.isEmpty())return;
      const from=Math.max(bounds.min.z,lower);
      const to=Math.min(bounds.max.z,upper);
      if(to<=from)return;
      const centre=bounds.getCenter(new THREE.Vector3());
      const width=Math.max(.5,bounds.max.x-bounds.min.x);
      const depth=Math.max(.5,bounds.max.y-bounds.min.y);
      variableGuide.forEach((guide,index)=>{
        guide.position.set(centre.x,centre.y,index===0?from:to);
        guide.scale.set(width,depth,1);
        guide.visible=true;
      });
      variableBandGuide.position.set(centre.x,centre.y,(from+to)/2);
      variableBandGuide.scale.set(width,depth,to-from);
      variableBandGuide.visible=true;
    };
    const pickVariableHeight=(hit)=>{
      if(!hit?.face)return;
      const height=Math.max(0,Math.round(hit.point.z*2)/2);
      variableLayerRef.current.pick?.(height);
      showVariableHeightGuide();
    };
    function previewPaintGuide(hit) {
      hidePaintGuides();
      if (!["paint_colour","paint_support","paint_seam","paint_fuzzy"].includes(latestToolModeRef.current) || !hit?.face) return;
      const target = hit.object;
      const options = latestPaintOptionsRef.current;
      if (!options) return;
      const local = target.worldToLocal(hit.point.clone());
      if (options.mode === "height") {
        // The guide is drawn at the model's local Z and follows its transform.
        // This also works when the model has been rotated on the plate.
        const box = target.geometry.boundingBox;
        if (!box) return;
        const centre = box.getCenter(new THREE.Vector3());
        for (let i=0;i<2;i++) {
          const plane=heightGuide[i];
          plane.position.copy(target.localToWorld(new THREE.Vector3(centre.x,centre.y,
            i===0?options.minHeightMm:options.maxHeightMm)));
          plane.quaternion.copy(target.getWorldQuaternion(new THREE.Quaternion()));
          const worldScale=target.getWorldScale(new THREE.Vector3());
          plane.scale.set(Math.max(.1,box.max.x-box.min.x)*worldScale.x,
            Math.max(.1,box.max.y-box.min.y)*worldScale.y,1);
          plane.visible=true;
        }
        return;
      }
      const radius = ["brush","circle","sphere"].includes(options.mode)
        ? Number(options.radiusMm)||2 : 1;
      const guide=options.mode==="sphere"?sphereGuide:brushGuide;
      guide.position.copy(hit.point).addScaledVector(
        hit.face.normal.clone().transformDirection(target.matrixWorld),.06);
      guide.quaternion.copy(options.mode==="circle"?target.getWorldQuaternion(new THREE.Quaternion()):
        new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0,0,1),
          hit.face.normal.clone().transformDirection(target.matrixWorld)));
      guide.scale.setScalar(radius * target.getWorldScale(new THREE.Vector3()).length()/Math.sqrt(3));
      guide.visible=true;
    }
    let rotationPointerId = null;
    let lastRotationPreview = null;

    function rayFromPointer(event) {
      const rect = renderer.domElement.getBoundingClientRect();
      const point = new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      );
      raycaster.setFromCamera(point, camera);
      return raycaster;
    }

    function paintHit(hit, pending) {
      if (!hit?.face || !Number.isInteger(hit.faceIndex)) return;
      const mesh = hit.object;
      if (mesh.userData.instanceId !== pending.instanceId) return;
      const options = latestPaintOptionsRef.current;
      if (!options || !["brush","circle","sphere","facet","fill","smart_fill","height"].includes(options.mode)) return;
      if (!mesh.userData.paintMesh) mesh.userData.paintMesh = createPaintMesh(mesh.geometry);
      const paintMesh = mesh.userData.paintMesh;
      let faces = selectPaintFaces(paintMesh, {
        mode:options.mode,face:hit.faceIndex,radiusMm:options.radiusMm,
        angleDeg:options.angleDeg,minHeightMm:options.minHeightMm,maxHeightMm:options.maxHeightMm,
        centre:mesh.worldToLocal(hit.point.clone()).toArray(),
        surfaceNormal:hit.face.normal.toArray(),
      });
      // Only new support ENFORCER paint is restricted; blocking and erasing
      // remain possible on any surface, including previously painted patches.
      // Calculate in printer/world coordinates, not STL-local coordinates:
      // rotated or non-uniformly scaled models must be classified correctly.
      if (pending.kind === "support" && pending.slot === 0 && options.supportOverhangsOnly) {
        mesh.updateMatrixWorld(true);
        const normalMatrix = new THREE.Matrix3().getNormalMatrix(mesh.matrixWorld);
        faces = filterSupportOverhangFaces(
          faces,paintMesh.normals,normalMatrix.elements,options.supportOverhangAngle ?? 45);
      }
      if (!faces.length) return;
      const original = latestObjectsRef.current.find(item => item.instance_id === pending.instanceId);
      if (!original) return;
      if (pending.kind === "support" || pending.kind === "seam" || pending.kind === "fuzzy") {
        const mode=options.mode==="height"?"height":
          ["brush","circle"].includes(options.mode)?"disc":
          options.mode==="sphere"?"sphere":"facet";
        const selection={
          mode,faces,centre:mesh.worldToLocal(hit.point.clone()).toArray(),
          normal:hit.face.normal.toArray(),radiusMm:options.radiusMm,
          minHeightMm:options.minHeightMm,maxHeightMm:options.maxHeightMm,
        };
        const next=pending.kind==="support"
          ?applySupportPaint(pending.paint,paintMesh,selection,pending.slot)
          :applySemanticPaint(pending.paint,paintMesh,pending.kind,selection,pending.slot);
        if(next!==pending.paint){
          pending.paint=next;
          if(pending.kind==="support")supportPaintPreview(mesh,next);
          else semanticPaintPreview(mesh,next,pending.kind);
          pending.changed=true;
        }
        return;
      }
      if (pending.paint?.version === 2) {
        // A v2 stroke records the actual local patch at each pointer position.
        // Do not deduplicate by original face: subsequent cursor positions on
        // a large triangle must paint adjacent portions of the SAME face.
        const centre = mesh.worldToLocal(hit.point.clone()).toArray();
        const normal = hit.face.normal.toArray(); // THREE face normals are mesh-local
        const mode = options.mode === "height" ? "height" :
          ["brush", "circle"].includes(options.mode) ? "disc" :
          options.mode === "sphere" ? "sphere" : "facet";
        const next = appendPaintRegion(pending.paint, paintMesh, {
          mode,faces,centre,normal,radiusMm:options.radiusMm,
          minHeightMm:options.minHeightMm,maxHeightMm:options.maxHeightMm,
        },pending.slot);
        if (next !== pending.paint) {
          pending.paint = next;
          paintPreview(mesh,{...original,colour_paint:next});
          pending.changed = true;
        }
        return;
      }
      // Retain v1 whole-facet editing for old drafts until explicitly migrated.
      const unique = faces.filter(face => !pending.touched.has(face) &&
        (pending.slot === null ? pending.paint?.faces?.[face] !== undefined :
          pending.paint?.faces?.[face] !== pending.slot));
      if (!unique.length) return;
      for (const face of unique) pending.touched.add(face);
      if (!pending.initialised) {
        pending.paint = applyPaint(pending.paint, paintMesh, unique, pending.slot);
        pending.paint.palette = pending.palette;
        paintPreview(mesh, { ...original, colour_paint:pending.paint });
        pending.initialised = true;
      } else {
        for (const face of unique) {
          if (pending.slot === null) delete pending.paint.faces[face];
          else pending.paint.faces[face] = pending.slot;
        }
        paintPreviewDelta(mesh, original, unique, pending.slot, pending.palette);
      }
      pending.changed = true;
    }
    // Capture phase runs before OrbitControls' bubble-phase listener.
    // Re-enable OrbitControls BEFORE the second touch arrives there, or it
    // will discard the second contact and pinch-to-zoom cannot begin.
    function captureTouchNavigation(event) {
      if (event.pointerType !== "touch" ||
          activeTouchPointers.has(event.pointerId) || activeTouchPointers.size < 1) return;
      touchNavigation=true;
      cancelTouchEdit();
    }
    function pointerDown(event) {
      if (event.pointerType === "touch") {
        activeTouchPointers.add(event.pointerId);
        if (activeTouchPointers.size > 1) {
          touchNavigation=true;
          cancelTouchEdit();
          return; // OrbitControls owns the two-finger gesture.
        }
        if (touchNavigation) return;
      }
      if (!canEdit || solidDialogRef.current || event.button > 0 || transform.dragging) return;
      rayFromPointer(event);
      // Direct hit testing against MakerVault's larger rotation handles
      // happens before ordinary model selection and plate dragging.
      if (latestToolModeRef.current === "rotate" && rotationGizmo.group.visible) {
        const axis = rotationGizmo.pick(raycaster.ray);
        if (axis && rotationGizmo.begin(axis, raycaster.ray)) {
          rotationPointerId = event.pointerId;
          lastRotationPreview = null;
          controls.enabled = false;
          renderer.domElement.setPointerCapture?.(event.pointerId);
          event.preventDefault();
          event.stopPropagation();
          return;
        }
      }
      if(latestPrimeTowerRef.current.enabled && latestPrimeTowerRef.current.position &&
          ["select","move"].includes(latestToolModeRef.current)){
        syncTowerProxy();
        if(raycaster.intersectObject(towerProxy,true).length){
          const location=new THREE.Vector3();
          if(raycaster.ray.intersectPlane(bedPlane,location)){
            const pos=latestPrimeTowerRef.current.position;
            towerDragging={pointerId:event.pointerId,
              offsetX:pos.x-location.x,offsetY:pos.y-location.y};
            controls.enabled=false;
            renderer.domElement.setPointerCapture?.(event.pointerId);
            event.preventDefault();
            return;
          }
        }
      }
      const hits = raycaster.intersectObjects([...meshes.values()], false);
      if (["select","move","rotate","scale"].includes(latestToolModeRef.current)) {
        const modifierGhosts = [...meshes.values()].flatMap(mesh =>
          (mesh.userData.modifierGhosts || []).filter(ghost => ghost.userData.isWorldModifier));
        const candidate = raycaster.intersectObjects(modifierGhosts, false)[0];
        if (candidate) {
          modifierSelectionRef.current.onChange?.(candidate.object.userData.modifierId, candidate.object.userData.modifierParentId, event.ctrlKey || event.metaKey || event.shiftKey);
          event.preventDefault();
          return;
        }
      }
      if(latestToolModeRef.current==="variable_layers"){
        const hit=hits.find(row=>row.object.userData.instanceId===selectionRef.current[0]);
        if(hit){
          pickVariableHeight(hit);
          variableHeightPointerId=event.pointerId;
          controls.enabled=false;
          renderer.domElement.setPointerCapture?.(event.pointerId);
          event.preventDefault();
        }
        return;
      }
      if (["paint_colour","paint_support","paint_seam","paint_fuzzy"].includes(latestToolModeRef.current)) {
        if (!hits.length) return;
        const hit = hits[0];
        if (hit.object.userData.instanceId !== selectionRef.current[0]) {
          setSelected(hit.object.userData.instanceId);
          return;
        }
        const options = latestPaintOptionsRef.current;
        if (!options) return;
        const item = latestObjectsRef.current.find(row => row.instance_id === hit.object.userData.instanceId);
        if (!item) return;
        try {
          const tool=latestToolModeRef.current;
          const kind=tool==="paint_support"?"support":tool==="paint_seam"?"seam":
            tool==="paint_fuzzy"?"fuzzy":"colour";
          const isColour=kind==="colour";
          const palette=isColour ? (item.colour_paint?.palette || options.palette) : null;
          if(isColour && (!Array.isArray(palette)||!palette.length||palette.length>64))
            throw new Error("Choose a valid filament preview palette first.");
          const slot=options.slot;
          const limit=kind==="support"||kind==="seam"?2:kind==="fuzzy"?1:palette.length;
          if(slot!==null && (!Number.isInteger(slot)||slot<0||slot>=limit))
            throw new Error("The selected paint action is no longer available.");
          if(!hit.object.userData.paintMesh)
            hit.object.userData.paintMesh=createPaintMesh(hit.object.geometry);
          const paintMesh=hit.object.userData.paintMesh;
          const field=kind==="support"?"support_paint":kind==="seam"?"seam_paint":
            kind==="fuzzy"?"fuzzy_skin_paint":"colour_paint";
          painting={pointerId:event.pointerId,instanceId:item.instance_id,slot,palette,kind,
            paint:item[field] || (isColour?{...createPaintRegions(paintMesh),palette}:
              kind==="support"?createSupportPaint(paintMesh):createSemanticPaint(paintMesh)),
            touched:new Set(),initialised:false,changed:false};
          paintHit(hit, painting);
          controls.enabled = false;
          renderer.domElement.setPointerCapture?.(event.pointerId);
          latestPaintErrorRef.current?.("");
        } catch (error) {
          painting = null;
          latestPaintErrorRef.current?.(error.message || "Could not paint this model.");
        }
        event.preventDefault();
        return;
      }
      if (latestMeasurementRef.current.active) {
        if (!hits.length) return;
        const hit = hits[0];
        const target = hit.object;
        if (latestMeasurementRef.current.mode === "detect") {
          const tolerance = Math.min(2.5, Math.max(0.2,
            hit.distance * 6 / Math.max(320, renderer.domElement.clientHeight)));
          const result = detectMeshMeasurement(target, hit, tolerance);
          setSelected(target.userData.instanceId);
          setMeasurePoints([]);
          setDetectedFeature(result);
          measurePinPlacedRef.current?.();
          event.preventDefault();
          return;
        }
        setDetectedFeature(null);
        const world = hit.point.clone();
        let snap = "Surface";
        let edgeLength = null;
        // STL is triangulated, so prefer a nearby real triangle vertex or
        // straight mesh edge. Never claim that an arbitrary triangle is a
        // recognised CAD circle or a fitted cylinder.
        if (hit.face && latestMeasurementRef.current.snapMode !== "surface") {
          const position = target.geometry.getAttribute("position");
          if (position) {
            target.updateMatrixWorld(true);
            const vertices = [hit.face.a, hit.face.b, hit.face.c].map(index =>
              new THREE.Vector3().fromBufferAttribute(position, index)
                .applyMatrix4(target.matrixWorld));
            const closestVertex = vertices.reduce((best, point) =>
              point.distanceTo(hit.point) < best.distanceTo(hit.point) ? point : best,
            vertices[0]);
            const vertexDistance = closestVertex.distanceTo(hit.point);
            const tolerance = Math.min(2, Math.max(0.15, hit.distance * 5 / Math.max(320, renderer.domElement.clientHeight)));
            if (latestMeasurementRef.current.snapMode !== "edge" && vertexDistance <= tolerance) {
              world.copy(closestVertex);
              snap = "Vertex";
            } else {
              let bestEdge = null, distance = Infinity, bestEdgeLength = null;
              for (let i = 0; i < 3; i++) {
                const a = vertices[i], b = vertices[(i + 1) % 3];
                const point = new THREE.Line3(a, b).closestPointToPoint(hit.point, true,
                  new THREE.Vector3());
                const candidate = point.distanceTo(hit.point);
                if (candidate < distance) {
                  distance = candidate;
                  bestEdge = point;
                  bestEdgeLength = a.distanceTo(b);
                }
              }
              if (latestMeasurementRef.current.snapMode !== "vertex" && distance <= tolerance && bestEdge) {
                world.copy(bestEdge);
                snap = "Triangle edge";
                edgeLength = bestEdgeLength;
              }
            }
          }
        }
        const pin = { point: [world.x, world.y, world.z],
          instanceId: target.userData.instanceId, snap, edgeLength };
        setSelected(target.userData.instanceId);
        measurePinPlacedRef.current?.();
        setMeasurePoints(current => {
          const max = latestMeasurementRef.current.mode === "circle" ? 3 : 2;
          return current.length >= max ? [pin] : [...current, pin];
        });
        event.preventDefault();
        return;
      }
      if (!hits.length) {
        setSelected("");
        exitToolModeRef.current?.();
        return;
      }
      const target = hits[0].object;
      if (latestToolModeRef.current === "lay_face") {
        const hit = hits[0];
        const current = latestObjectsRef.current;
        const selectedItem = current.find(item => item.instance_id === target.userData.instanceId);
        if (!selectedItem || !hit.face) return;
        target.updateMatrixWorld(true);
        const normal = hit.face.normal.clone().applyNormalMatrix(
          new THREE.Matrix3().getNormalMatrix(target.matrixWorld)).normalize();
        if (normal.lengthSq() < 0.9) return;
        const align = new THREE.Quaternion().setFromUnitVectors(normal,
          new THREE.Vector3(0, 0, -1));
        const orientation = new THREE.Euler().setFromQuaternion(
          align.multiply(target.quaternion), "XYZ");
        const candidate = {
          ...selectedItem,
          rotation_xyz_deg: [orientation.x, orientation.y].map(v =>
            Math.round(THREE.MathUtils.radToDeg(v) * 1000) / 1000),
          rotation_deg: Math.round(THREE.MathUtils.radToDeg(orientation.z) * 1000) / 1000,
        };
        setSelected(selectedItem.instance_id);
        if (!validPlacement(candidate, current)) {
          setError("That face orientation exceeds the plate or overlaps another model. Move or auto-arrange models and try again.");
          return;
        }
        setError("");
        latestOnChangeRef.current(current.map(item =>
          item.instance_id === selectedItem.instance_id ? candidate : item));
        exitToolModeRef.current?.();
        event.preventDefault();
        return;
      }
      const location = new THREE.Vector3();
      if (!raycaster.ray.intersectPlane(bedPlane, location)) return;
      const id = target.userData.instanceId;
      const additive = event.ctrlKey || event.metaKey || event.shiftKey;
      if (onSelectModelRef.current) onSelectModelRef.current(id, additive);
      else setSelected(id);
      if (additive) return;
      // A normal touch selects the model but keeps OrbitControls active:
      // one finger orbits, two fingers pan/zoom. Model manipulation on
      // mobile is performed with the explicit Move/Rotate controls.
      if (event.pointerType === "touch" && latestToolModeRef.current === "select") return;
      if (selectionRef.current.length > 1) {
        if (!selectionRef.current.includes(id) ||
          !["select","move"].includes(latestToolModeRef.current)) return;
        const members=[...latestObjectsRef.current.filter(row=>selectionRef.current.includes(row.instance_id)),
          ...latestObjectsRef.current.flatMap(row=>(row.modifier_volumes||[]).filter(volume=>selectionRef.current.includes(volume.id)))];
        dragging={
          groupIds:selectionRef.current.slice(),
          pointerId:event.pointerId,
          originX:location.x,originY:location.y,
          originals:members,
        };
        controls.enabled=false;
        renderer.domElement.setPointerCapture?.(event.pointerId);
        event.preventDefault();
        return;
      }
      if (latestToolModeRef.current !== "select") return;
      dragging = {
        id, pointerId: event.pointerId,
        deltaX: target.position.x - location.x,
        deltaY: target.position.y - location.y,
      };
      controls.enabled = false;
      renderer.domElement.setPointerCapture?.(event.pointerId);
      event.preventDefault();
    }

    function pointerMove(event) {
      if(towerDragging?.pointerId===event.pointerId){
        rayFromPointer(event);
        const location=new THREE.Vector3();
        if(raycaster.ray.intersectPlane(bedPlane,location)){
          const next={x:Math.round((location.x+towerDragging.offsetX)*2)/2,
            y:Math.round((location.y+towerDragging.offsetY)*2)/2};
          const state=latestPrimeTowerRef.current;
          const width=Math.max(10,Math.min(120,Number(state.width)||35));
          if(towerFits(next,latestObjectsRef.current,dimensionsRef.current,
              bedX,bedY,width,Math.max(25,width)))state.change?.(next);
        }
        event.preventDefault();
        return;
      }
      if (event.pointerType === "touch" && (touchNavigation || activeTouchPointers.size > 1)) return;
      if(latestToolModeRef.current==="variable_layers"){
        rayFromPointer(event);
        const hit=raycaster.intersectObjects([...meshes.values()],false)
          .find(row=>row.object.userData.instanceId===selectionRef.current[0]);
        if(hit && (event.buttons===0||event.pointerType==="touch"||variableHeightPointerId===event.pointerId))
          pickVariableHeight(hit);
        showVariableHeightGuide(hit);
        if(variableHeightPointerId===event.pointerId)event.preventDefault();
        return;
      }
      if (["paint_colour","paint_support","paint_seam","paint_fuzzy"].includes(latestToolModeRef.current) && !painting &&
          (event.buttons === 0 || event.pointerType === "touch")) {
        rayFromPointer(event);
        const hit=raycaster.intersectObjects([...meshes.values()],false)
          .find(row=>row.object.userData.instanceId===selectionRef.current[0]);
        if (hit && latestPaintOptionsRef.current?.mode==="height") {
          const local=hit.object.worldToLocal(hit.point.clone());
          const next=Math.max(0,Math.round(local.z*2)/2);
          if (next !== lastHoverHeight) {
            lastHoverHeight=next;
            latestPaintHeightPickRef.current?.(next);
          }
        }
        previewPaintGuide(hit);
      }
      if (painting?.pointerId === event.pointerId) {
        rayFromPointer(event);
        const hits = raycaster.intersectObjects([...meshes.values()], false);
        const hit = hits.find(row => row.object.userData.instanceId === painting.instanceId);
        if (hit && !["height","fill","smart_fill","facet"].includes(latestPaintOptionsRef.current?.mode)) {
          try {paintHit(hit, painting);}
          catch (error) {latestPaintErrorRef.current?.(error.message || "Painting failed.");}
        }
        if (hit) previewPaintGuide(hit);
        event.preventDefault();
        return;
      }
      if (rotationPointerId === event.pointerId && rotationGizmo.dragging) {
        rayFromPointer(event);
        const angle = rotationGizmo.drag(raycaster.ray, event.shiftKey, event.timeStamp);
        if (angle && (lastRotationPreview !== angle.delta || event.shiftKey)) {
          lastRotationPreview = angle.delta;
          // Re-seat the preview mesh on Z=0 as it tilts. The STL and saved
          // instance remain untouched until pointer-up passes placement checks.
          const mesh = rotationGizmo.activeMesh;
          const model = latestObjectsRef.current.find(row =>
            row.instance_id === mesh?.userData.instanceId);
          if (mesh && model) positionOrientedMesh(mesh, {
            ...model, rotation_xyz_deg: [angle.x, angle.y], rotation_deg: angle.z,
          });
          setLiveRotation(angle);
        }
        event.preventDefault();
        return;
      }
      if (!dragging || dragging.pointerId !== event.pointerId) return;
      rayFromPointer(event);
      const location = new THREE.Vector3();
      if (!raycaster.ray.intersectPlane(bedPlane, location)) return;
      if (dragging.groupIds) {
        const dx=Math.round((location.x-dragging.originX)*2)/2;
        const dy=Math.round((location.y-dragging.originY)*2)/2;
        const moved=dragging.originals.map(row=>({
          ...row,x_mm:pretty(Number(row.x_mm)+dx),
          y_mm:pretty(Number(row.y_mm)+dy),
        }));
        if(moved.some(row=>Math.abs(row.x_mm)>10000||Math.abs(row.y_mm)>10000))return;
        if(moved.some(row=>row.instance_id && plateExtentWarning(row,
          dimensionsRef.current[row.instance_id],bedX,bedY))) return;
        const byId=new Map(moved.filter(row=>row.instance_id).map(row=>[row.instance_id,row]));
        const byVolumeId=new Map(moved.filter(row=>row.id&&!row.instance_id).map(row=>[row.id,row]));
        latestOnChangeRef.current(latestObjectsRef.current.map(row=>({
          ...(byId.get(row.instance_id)||row),
          modifier_volumes:(row.modifier_volumes||[]).map(volume=>byVolumeId.get(volume.id)||volume),
        })));
        event.preventDefault();
        return;
      }
      const x = Math.max(-10000, Math.min(10000, Math.round((location.x + dragging.deltaX) * 2) / 2));
      const y = Math.max(-10000, Math.min(10000, Math.round((location.y + dragging.deltaY) * 2) / 2));
      const current = latestObjectsRef.current;
      if (!current.some(item => item.instance_id === dragging.id)) return;
      const target = current.find(item => item.instance_id === dragging.id);
      const candidate = { ...target, x_mm: x, y_mm: y };
      if (!validPlacement(candidate, current)) return;
      latestOnChangeRef.current(current.map(item => item.instance_id === dragging.id ? candidate : item));
    }

    function pointerUp(event) {
      if(towerDragging?.pointerId===event.pointerId){
        towerDragging=null;
        activeTouchPointers.delete(event.pointerId);
        controls.enabled=true;
        if(renderer.domElement.hasPointerCapture?.(event.pointerId))
          renderer.domElement.releasePointerCapture(event.pointerId);
        event.preventDefault();
        return;
      }
      if(variableHeightPointerId===event.pointerId){
        activeTouchPointers.delete(event.pointerId);
        variableHeightPointerId=null;
        controls.enabled=true;
        if(renderer.domElement.hasPointerCapture?.(event.pointerId))
          renderer.domElement.releasePointerCapture(event.pointerId);
        variableLayerRef.current.commit?.();
        event.preventDefault();
        return;
      }
      if (event.pointerType === "touch") {
        activeTouchPointers.delete(event.pointerId);
        if (touchNavigation) {
          if (activeTouchPointers.size === 0) touchNavigation=false;
          controls.enabled=true;
          return;
        }
      }
      if (painting?.pointerId === event.pointerId) {
        const stroke = painting;
        painting = null;
        controls.enabled = true;
        if (renderer.domElement.hasPointerCapture?.(event.pointerId))
          renderer.domElement.releasePointerCapture(event.pointerId);
        if (stroke.changed) {
          const current = latestObjectsRef.current;
          const item = current.find(row => row.instance_id === stroke.instanceId);
          if (item) {
            if (event.type === "pointercancel") {
              paintPreview(meshes.get(stroke.instanceId), {...item,colour_paint:item.colour_paint});
              supportPaintPreview(meshes.get(stroke.instanceId),latestToolModeRef.current==="paint_support"?item.support_paint:null);
              semanticPaintPreview(meshes.get(stroke.instanceId),latestToolModeRef.current==="paint_seam"?item.seam_paint:null,"seam");
              semanticPaintPreview(meshes.get(stroke.instanceId),latestToolModeRef.current==="paint_fuzzy"?item.fuzzy_skin_paint:null,"fuzzy");
            } else {
              latestOnChangeRef.current(current.map(row =>
                row.instance_id === stroke.instanceId ?
                  (stroke.kind==="support"?{...row,support_paint:stroke.paint}:
                    stroke.kind==="seam"?{...row,seam_paint:stroke.paint}:
                    stroke.kind==="fuzzy"?{...row,fuzzy_skin_paint:stroke.paint}:
                    {...row,colour_paint:stroke.paint}) : row));
            }
          }
        }
        event.preventDefault();
        return;
      }
      if (rotationPointerId === event.pointerId) {
        const cancelled = event.type === "pointercancel";
        rotationPointerId = null;
        lastRotationPreview = null;
        const operation = rotationGizmo.end();
        controls.enabled = true;
        setLiveRotation(null);
        if (renderer.domElement.hasPointerCapture?.(event.pointerId))
          renderer.domElement.releasePointerCapture(event.pointerId);
        if (operation?.mesh) {
          const mesh = operation.mesh;
          const current = latestObjectsRef.current;
          const original = current.find(item => item.instance_id === mesh.userData.instanceId);
          if (original) {
            if (cancelled) {
              positionOrientedMesh(mesh, original);
              rotationGizmo.update(mesh);
              return;
            }
            const candidate = {
              ...original,
              rotation_xyz_deg: [mesh.rotation.x, mesh.rotation.y].map(value =>
                Math.round(THREE.MathUtils.radToDeg(value) * 1000) / 1000),
              rotation_deg: Math.round(THREE.MathUtils.radToDeg(mesh.rotation.z) * 1000) / 1000,
            };
            if (!validPlacement(candidate, current)) {
              positionOrientedMesh(mesh, original);
              setError("Rotation would extend past the build plate or overlap another object. The original orientation was restored.");
            } else {
              setError("");
              latestOnChangeRef.current(current.map(item =>
                item.instance_id === original.instance_id ? candidate : item));
            }
          }
        }
        rotationGizmo.update(operation?.mesh);
        event.preventDefault();
        return;
      }
      if (!dragging || dragging.pointerId !== event.pointerId) return;
      dragging = null;
      controls.enabled = true;
      if (renderer.domElement.hasPointerCapture?.(event.pointerId)) {
        renderer.domElement.releasePointerCapture(event.pointerId);
      }
    }
    transform.addEventListener("mouseUp", () => {
      if(solidDialogRef.current)return;
      setLiveRotation(null);
      const mesh = transform.object;
      if (!mesh) return;
      if (mesh.userData.isWorldModifier) {
        const current = latestObjectsRef.current;
        const owner = current.find(item =>
          item.instance_id === mesh.userData.modifierParentId);
        const original = owner?.modifier_volumes?.find(row =>
          row.id === mesh.userData.modifierId && row.coordinate_space === "world");
        if (!original) return;
        const positions = [mesh.position.x, mesh.position.y, mesh.position.z];
        const rotations = [mesh.rotation.x, mesh.rotation.y, mesh.rotation.z]
          .map(v => pretty(THREE.MathUtils.radToDeg(v)));
        const scales = [mesh.scale.x, mesh.scale.y, mesh.scale.z]
          .map(v => pretty(v * 100));
        if (positions.some(v => !Number.isFinite(v) || Math.abs(v) > 10000)
            || rotations.some(v => !Number.isFinite(v) || Math.abs(v) > 360)
            || scales.some(v => !Number.isFinite(v) || v < 5 || v > 400)) {
          setError("Modifier position, rotation or scale exceeds the supported limits.");
          mesh.position.set(original.x_mm, original.y_mm, original.z_mm);
          mesh.rotation.set(...original.rotation_xyz_deg.map(v =>
            THREE.MathUtils.degToRad(v)), "XYZ");
          mesh.scale.set(...original.scale_xyz_percent.map(v => v / 100));
          return;
        }
        const updated = {
          ...original, x_mm: pretty(positions[0]), y_mm: pretty(positions[1]),
          z_mm: pretty(positions[2]), rotation_xyz_deg: rotations,
          scale_xyz_percent: scales,
        };
        setError("");
        latestOnChangeRef.current(current.map(row =>
          row.instance_id !== owner.instance_id ? row : {
            ...row, modifier_volumes: row.modifier_volumes.map(modifier =>
              modifier.id === original.id ? updated : modifier),
          }));
        return;
      }
      if (mesh===groupProxy) {
        const pivot=groupProxy.userData.pivot || {x:0,y:0,z:0};
        const dx=pretty(groupProxy.position.x-pivot.x);
        const dy=pretty(groupProxy.position.y-pivot.y);
        const rotation=pretty(THREE.MathUtils.radToDeg(groupProxy.rotation.z));
        const axisScale=[groupProxy.scale.x,groupProxy.scale.y,groupProxy.scale.z]
          .find(value=>Math.abs(value-1)>0.001) || 1;
        const scale=pretty(axisScale*100);
        groupProxy.position.set(pivot.x,pivot.y,pivot.z);
        groupProxy.rotation.set(0,0,0);
        groupProxy.scale.set(1,1,1);
        if (Math.abs(dx)>0.01 || Math.abs(dy)>0.01 ||
            Math.abs(rotation)>0.01 || Math.abs(scale-100)>0.01)
          groupCommitRef.current?.(dx,dy,rotation,scale);
        return;
      }
      const current = latestObjectsRef.current;
      const selectedItem = current.find(item => item.instance_id === mesh.userData.instanceId);
      if (!selectedItem) return;
      const candidate = { ...selectedItem,
        x_mm: Math.round(mesh.position.x * 2) / 2,
        y_mm: Math.round(mesh.position.y * 2) / 2,
        z_mm: Math.max(0, pretty(mesh.position.z - (mesh.userData.bedZOffset || 0))),
        rotation_deg: Math.round(THREE.MathUtils.radToDeg(mesh.rotation.z) * 1000) / 1000,
        rotation_xyz_deg: [mesh.rotation.x, mesh.rotation.y].map(v =>
          Math.round(THREE.MathUtils.radToDeg(v) * 1000) / 1000),
      };
      if (latestToolModeRef.current === "scale") {
        const xyz = [mesh.scale.x, mesh.scale.y, mesh.scale.z].map(axis =>
          Math.round(axis * 1000) / 10);
        if (xyz.some(axis => !Number.isFinite(axis) || axis < 5 || axis > 400)) {
          setError("Model scale must remain between 5% and 400% on every axis.");
          const original = selectedItem.scale_xyz_percent || [
            selectedItem.scale_percent, selectedItem.scale_percent, selectedItem.scale_percent,
          ];
          mesh.scale.set(...original.map(value => value / 100));
          return;
        }
        candidate.scale_percent = 100;
        candidate.scale_xyz_percent = xyz;
      }
      if (!validPlacement(candidate, current)) {
        positionOrientedMesh(mesh, selectedItem);
        setError("Move rejected: model is unsupported, intersects another model or exceeds the plate.");
        return;
      }
      setError("");
      latestOnChangeRef.current(current.map(item =>
        item.instance_id === selectedItem.instance_id ? candidate : item));
    });
    const orientationPointerDown = event => {
      if (event.button !== 0) return;
      const face = orientationCube.pick(event);
      if (face) {
        event.stopImmediatePropagation();
        event.preventDefault();
        setPlateCamera(face);
      }
    };
    const cancelRotationOnEscape = event => {
      if (event.key === "Escape" && rotationPointerId !== null) {
        pointerUp({ type: "pointercancel", pointerId: rotationPointerId,
          preventDefault: () => {} });
        event.preventDefault();
      }
    };
    window.addEventListener("keydown", cancelRotationOnEscape);
    renderer.domElement.addEventListener("pointerdown", orientationPointerDown, true);
    renderer.domElement.addEventListener("pointerdown", captureTouchNavigation, true);
    renderer.domElement.addEventListener("pointerdown", pointerDown);
    renderer.domElement.addEventListener("pointermove", pointerMove);
    renderer.domElement.addEventListener("pointerup", pointerUp);
    renderer.domElement.addEventListener("pointercancel", pointerUp);
    const pointerLeavePaint=()=>{
      if(!painting)hidePaintGuides();
      if(variableHeightPointerId===null)variableGuide.forEach(guide=>{guide.visible=false;});
    };
    renderer.domElement.addEventListener("pointerleave",pointerLeavePaint);
    const resize = () => {
      if (!mount.clientWidth || !mount.clientHeight) return;
      renderer.setSize(mount.clientWidth, mount.clientHeight, false);
      camera.aspect = mount.clientWidth / mount.clientHeight;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(mount);
    resize();
    // The whole generated bed becomes translucent below the surface, not
    // just the print sheet that sits above the chassis.
    let lastBedAppearance = "";
    const updateBedAppearance = () => {
      const mode = undersidePlateModeRef.current;
      const translucent = mode === "transparent" ||
        (mode === "auto" && camera.position.z < -0.5);
      const key = mode + ":" + translucent;
      if (key === lastBedAppearance) return;
      lastBedAppearance = key;
      const setMaterial = (material, opacity) => {
        material.transparent = translucent;
        material.opacity = translucent ? opacity : 1;
        material.depthWrite = !translucent;
        material.needsUpdate = true;
      };
      const setMaterials = (mesh, opacity) => {
        for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material])
          setMaterial(material, opacity);
      };
      setMaterials(bed, 0.22);
      setMaterials(plateBody, 0.12);
      setMaterials(plateRim, 0.18);
      // Reference grid and labels must not obscure the underside model.
      for (const line of gridLines) line.visible = !translucent;
      for (const mark of markings) mark.visible = !translucent;
      boundary.visible = !translucent;
    };
    renderer.setAnimationLoop(() => {
      controls.update();
      syncTowerProxy();
      updateBedAppearance();
      // Update continuously during gizmo and pointer drags, which can happen
      // between React object-state commits.
      selectionOutlines.forEach(helper=>helper.update());
      renderer.render(scene, camera);
      orientationCube.render();
    });
    const previewLoader = createPlatePreviewLoader();
    sceneRef.current = { scene, meshes, transform, rotationGizmo, camera, controls, bedX, bedY,
      previewLoader, pendingPreviews: new Map(),
      measurementOverlay, setSelectionOutlines, sectionPlane, groupProxy, hidePaintGuides, showVariableHeightGuide };
    return () => {
      disposed = true;
      sceneRef.current = null;
      previewLoader.dispose();
      observer.disconnect();
      window.removeEventListener("keydown", cancelRotationOnEscape);
      renderer.domElement.removeEventListener("pointerdown", orientationPointerDown, true);
      renderer.domElement.removeEventListener("pointerdown", captureTouchNavigation, true);
      renderer.domElement.removeEventListener("pointerdown", pointerDown);
      renderer.domElement.removeEventListener("pointermove", pointerMove);
      renderer.domElement.removeEventListener("pointerup", pointerUp);
      renderer.domElement.removeEventListener("pointercancel", pointerUp);
      renderer.domElement.removeEventListener("pointerleave",pointerLeavePaint);
      for(const guide of [brushGuide,sphereGuide,...heightGuide,...variableGuide,variableBandGuide]){
        scene.remove(guide);
        if(guide.children.length)guide.children.forEach(child=>{
          child.geometry.dispose();child.material.dispose();
        });
        guide.geometry.dispose();guide.material.dispose();
      }
      renderer.setAnimationLoop(null);
      window.removeEventListener("keydown", onRotationKeyChange);
      window.removeEventListener("keyup", onRotationKeyChange);
      controls.dispose();
      orientationCube.dispose();
      transform.detach();
      scene.remove(transform.getHelper());
      transform.dispose();
      scene.remove(groupProxy);
      scene.remove(towerProxy);
      towerBody.geometry.dispose();towerBody.material.dispose();
      towerCore.geometry.dispose();towerCore.material.dispose();
      rotationGizmo.dispose();
      setSelectionOutlines([]);
      for (const item of [...measurementOverlay.children]) {
        measurementOverlay.remove(item);
        item.geometry?.dispose();
        item.material?.map?.dispose();
        item.material?.dispose();
      }
      scene.remove(measurementOverlay);
      for (const mesh of meshes.values()) {
        syncModifierOverlays(mesh, {modifier_volumes: []}, sectionPlane);
        clearRiskOverlay(mesh);
        clearPaintRegionOverlay(mesh);
          clearSupportPaintPreview(mesh);
          clearSemanticPaintPreview(mesh,"seam");
          clearSemanticPaintPreview(mesh,"fuzzy");
        scene.remove(mesh);
        mesh.geometry.dispose();
        mesh.material.dispose();
      }
      artworkTextureController?.abort();
      plateRim.geometry.dispose();
      plateRim.material.forEach(material => material.dispose());
      plateBody.geometry.dispose();
      plateBody.material.forEach(material => material.dispose());
      bed.geometry.dispose();
      bed.material.map?.dispose();
      bed.material.dispose();
      for (const overlay of exclusionOverlays) {
        scene.remove(overlay);
        overlay.geometry.dispose();
        overlay.material.dispose();
      }
      gridLines.forEach(line => {
        scene.remove(line);
        line.geometry.dispose();
        line.material.dispose();
      });
      markings.forEach(mesh => {
        scene.remove(mesh);
        mesh.geometry.dispose();
        mesh.material.map?.dispose();
        mesh.material.dispose();
      });
      boundary.geometry.dispose();
      boundary.material.dispose();
      renderer.dispose();
      if (mount.contains(renderer.domElement)) mount.removeChild(renderer.domElement);
    };
  }, [bedX, bedY, plate?.polygon_mm, plate?.bounds_mm, plate?.exclusion_rects_mm, plateType, printerLabel,
    showNativeArtwork, showOrientationLabels, showMachineLabel, showDimensionsLabel, showAxisLabels, plate?.artwork_url, plate?.artwork_rect, plate?.artwork_source, allowBundledArtwork]);

  // Modifier meshes are non-printing, independently selectable region overlays.
  // World-space modifiers are scene siblings, never printable STL meshes.
  function syncModifierOverlays(parent, item, plane) {
    const previous = parent.userData.modifierGhosts || [];
    for (const ghost of previous) {
      ghost.parent?.remove(ghost);
      ghost.geometry.dispose();
      ghost.material.dispose();
    }
    const ghosts = [];
    for (const modifier of (item.modifier_volumes || []).slice(0, 12)) {
      const w = Number(modifier.width_mm), d = Number(modifier.depth_mm),
        h = Number(modifier.height_mm);
      if (![w,d,h].every(v => Number.isFinite(v) && v >= .5 && v <= 500)) continue;
      let geometry;
      switch (modifier.shape) {
        case "box": geometry = new THREE.BoxGeometry(w, d, h); break;
        case "cylinder":
        case "disc":
          geometry = new THREE.CylinderGeometry(w / 2, w / 2, h, 32);
          geometry.rotateX(Math.PI / 2);
          geometry.scale(1, d / w, 1); break;
        case "cone":
          geometry = new THREE.ConeGeometry(w / 2, h, 32);
          geometry.rotateX(Math.PI / 2);
          geometry.scale(1, d / w, 1); break;
        case "sphere":
          geometry = new THREE.SphereGeometry(1, 24, 16);
          geometry.scale(w / 2, d / 2, h / 2); break;
        case "torus":
          // Match the native fixture: major radius .30, minor radius .20.
          geometry = new THREE.TorusGeometry(.30, .20, 16, 32);
          geometry.scale(w, d, h / .4); break;
        default: continue;
      }
      const ghost = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({
        color: modifier.kind === "negative" ? "#fb7185" : "#22d3ee", transparent: true, opacity: .28,
        depthTest: false, depthWrite: false, side: THREE.FrontSide,
        clippingPlanes: [plane],
      }));
      const pos = [modifier.x_mm, modifier.y_mm, modifier.z_mm].map(Number);
      if (!pos.every(Number.isFinite)) {
        geometry.dispose();
        ghost.material.dispose();
        continue;
      }
      ghost.position.set(...pos);
      if (modifier.coordinate_space === "world") {
        // A free modifier has its own plate-space pose and remains stationary
        // when the associated printable mesh moves or rotates.
        const angles = modifier.rotation_xyz_deg || [0, 0, 0];
        const scales = modifier.scale_xyz_percent || [100, 100, 100];
        ghost.rotation.set(...angles.map(v => THREE.MathUtils.degToRad(Number(v))), "XYZ");
        ghost.scale.set(...scales.map(v => Number(v) / 100));
        (parent.parent || sceneRef.current?.scene || parent).add(ghost);
      } else {
        // Existing drafts are interpreted in parent-local coordinates.
        parent.add(ghost);
      }
      ghost.renderOrder = 18;
      if (modifier.id === modifierSelectionRef.current.id) {
        ghost.material.color.set(modifier.kind === "negative" ? "#fda4af" : "#67e8f9");
        ghost.material.opacity = .42;
      }
      ghost.userData.isModifierVolume = true;
      ghost.userData.modifierId = modifier.id;
      ghost.userData.modifierParentId = item.instance_id;
      ghost.userData.isWorldModifier = modifier.coordinate_space === "world";
      // The ordinary model raycast only tests printable meshes; free
      // modifiers have a separate explicit hit test for selecting their
      // own controls. Legacy parent-local overlays remain decorative.
      if (!ghost.userData.isWorldModifier) ghost.raycast = () => {};
      ghosts.push(ghost);
    }
    parent.userData.modifierGhosts = ghosts;
  }

  useEffect(() => {
    const state = sceneRef.current;
    if (!state) return undefined;
    const desired = desiredPreviewsRef.current;
    state.previewLoader.retain(new Set([...desired.values()].map(source => source.key)));
    for (const [id, pending] of state.pendingPreviews) {
      if (desired.get(id)?.key !== pending.key) state.pendingPreviews.delete(id);
    }
    for (const [id, mesh] of state.meshes) {
      if (desired.get(id)?.key === mesh.userData.sourceKey) continue;
      if (state.transform.object === mesh) state.transform.detach();
      clearRiskOverlay(mesh);
      clearPaintRegionOverlay(mesh);
      clearSupportPaintPreview(mesh);
      clearSemanticPaintPreview(mesh, "seam");
      clearSemanticPaintPreview(mesh, "fuzzy");
      syncModifierOverlays(mesh, {modifier_volumes: []}, state.sectionPlane);
      state.scene.remove(mesh);
      mesh.geometry.dispose();
      mesh.material.dispose();
      state.meshes.delete(id);
    }
    for (const item of latestObjectsRef.current) {
      if (state.meshes.has(item.instance_id) || state.pendingPreviews.has(item.instance_id)) continue;
      const source = desired.get(item.instance_id);
      if (!source) continue;
      const pending = {key: source.key};
      state.pendingPreviews.set(item.instance_id, pending);
      const isCurrent = () => sceneRef.current === state &&
        desiredPreviewsRef.current.get(item.instance_id)?.key === source.key &&
        state.pendingPreviews.get(item.instance_id) === pending;
      state.previewLoader.load(source.key, source.url)
        .then(data => {
          if (!isCurrent()) return;
          const geometry = geometryForPlateInstance(data);
          setDimensions(current => ({ ...current, [item.instance_id]: data.dimensions }));
          const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
            color: item.color || PALETTE[0], roughness: 0.72, metalness: 0.04, side: THREE.DoubleSide,
            clippingPlanes: [state.sectionPlane],
          }));
          mesh.userData.instanceId = item.instance_id;
          mesh.userData.assetId = item.asset_id;
          mesh.userData.sourceKey = source.key;
          const latest = latestObjectsRef.current.find(row => row.instance_id === item.instance_id) || item;
          positionOrientedMesh(mesh, latest);
          try {paintPreview(mesh, {...latest,colour_paint:latest.colour_paint}, PALETTE[0]);supportPaintPreview(mesh,latestToolModeRef.current==="paint_support"?latest.support_paint:null);semanticPaintPreview(mesh,latestToolModeRef.current==="paint_seam"?latest.seam_paint:null,"seam");semanticPaintPreview(mesh,latestToolModeRef.current==="paint_fuzzy"?latest.fuzzy_skin_paint:null,"fuzzy");}
          catch (error) {latestPaintErrorRef.current?.(error.message || "Invalid saved colour painting.");}
          state.meshes.set(item.instance_id, mesh);
          state.scene.add(mesh);
          syncModifierOverlays(mesh, latest, state.sectionPlane);
          if (latestToolModeRef.current === "variable_layers") state.showVariableHeightGuide?.();
          if (!modifierSelectionRef.current.id && latestToolModeRef.current !== "select" && item.instance_id === selectedPreviewRef.current &&
              ["move", "scale"].includes(latestToolModeRef.current)) {
            state.transform.setMode(latestToolModeRef.current === "move" ? "translate" : "scale");
            state.transform.attach(mesh);
          }
        })
        .catch(err => { if (isCurrent() && err.name !== "AbortError") setError(err.message || "STL preview failed."); })
        .finally(() => {
          if (state.pendingPreviews.get(item.instance_id) === pending) state.pendingPreviews.delete(item.instance_id);
        });
    }
  }, [previewKey, bedX, bedY, plate?.polygon_mm, plate?.bounds_mm, plate?.exclusion_rects_mm, plateType, printerLabel,
    showNativeArtwork, showOrientationLabels, showMachineLabel, showDimensionsLabel, showAxisLabels, plate?.artwork_url, plate?.artwork_rect, plate?.artwork_source, allowBundledArtwork]);

  // Keep the visible Z band in sync with the number inputs, slider, model
  // selection and tool changes, even before the pointer enters the canvas.
  useEffect(() => {
    const state=sceneRef.current;
    if(!state)return;
    if(toolMode==="variable_layers")state.showVariableHeightGuide?.();
    else state.hidePaintGuides?.();
  }, [variableLayerPreview?.from_mm,variableLayerPreview?.to_mm,
    toolMode,selected,objectKey]);

  // Painting consumes pointer drags; OrbitControls must not rotate the camera
  // underneath a brush stroke. Selecting another toolbar tool restores orbit.
  useEffect(() => {
    const state = sceneRef.current;
    if (state && !state.transform.dragging) state.controls.enabled = true;
    if (!["paint_colour","paint_support","paint_seam","paint_fuzzy","variable_layers"].includes(toolMode)) state?.hidePaintGuides?.();
  }, [toolMode, objectKey]);

  useEffect(() => {
    const state = sceneRef.current;
    if (!state) return;
    for (const item of objects) {
      const mesh = state.meshes.get(item.instance_id);
      if (!mesh) continue;
      positionOrientedMesh(mesh, item);
      if (state.transform.object?.userData?.isWorldModifier && mesh.userData.modifierGhosts?.includes(state.transform.object)) state.transform.detach();
      syncModifierOverlays(mesh, item, state.sectionPlane);
      // Position-only changes must never alter the displayed filament colour.
      try {paintPreview(mesh, {...item,colour_paint:item.colour_paint}, PALETTE[0]);supportPaintPreview(mesh,toolMode==="paint_support"?item.support_paint:null);semanticPaintPreview(mesh,toolMode==="paint_seam"?item.seam_paint:null,"seam");semanticPaintPreview(mesh,toolMode==="paint_fuzzy"?item.fuzzy_skin_paint:null,"fuzzy");}
      catch (error) {latestPaintErrorRef.current?.(error.message || "Invalid saved colour painting.");}
      mesh.material.emissive.set(["paint_colour","paint_support","paint_seam","paint_fuzzy","variable_layers"].includes(toolMode) ? "#000000" : conflictIds.has(item.instance_id) ? "#e84a53" :
        !selectedModifierId && selection.includes(item.instance_id) ? "#168ab4" : "#000000");
      mesh.material.emissiveIntensity = ["paint_colour","paint_support","paint_seam","paint_fuzzy","variable_layers"].includes(toolMode) ? 0 : conflictIds.has(item.instance_id) ? 0.72 :
        !selectedModifierId && selection.includes(item.instance_id) ? 0.32 : 0;
    }
    const selectedMesh = state.meshes.get(selected);
    const activeModifier = selectedMesh?.userData.modifierGhosts?.find(ghost =>
      ghost.userData.isWorldModifier && ghost.userData.modifierId === selectedModifierId);
    state.setSelectionOutlines(["paint_colour","paint_support","paint_seam","paint_fuzzy","variable_layers"].includes(toolMode) ? [] : [
      ...selection.map(id=>state.meshes.get(id)).filter(Boolean),
      ...[...state.meshes.values()].flatMap(mesh=>(mesh.userData.modifierGhosts||[]).filter(ghost=>
        selection.includes(ghost.userData.modifierId))),
    ]);
    const singleEditable = canEdit && toolMode !== "paint_colour" && !solidDialog && selectedMesh && selection.length < 2;
    const groupEditable = canEdit && !solidDialog && selection.length > 1 &&
      ["move","rotate","scale"].includes(toolMode);
    if (activeModifier && selection.length === 1 && canEdit && !solidDialog &&
        ["move", "rotate", "scale"].includes(toolMode)) {
      // Only the selected modifier is attached to the existing on-plate gizmo.
      // Its owning printable model does not move or rotate.
      state.rotationGizmo?.update(null);
      state.transform.setMode(toolMode === "move" ? "translate" :
        toolMode === "rotate" ? "rotate" : "scale");
      state.transform.setSpace(toolMode === "rotate" || toolMode === "scale" ? "local" : "world");
      state.transform.showX = true;
      state.transform.showY = true;
      state.transform.showZ = true;
      state.transform.attach(activeModifier);
    } else if (groupEditable) {
      const members=[...objects.filter(item=>selection.includes(item.instance_id)),
        ...objects.flatMap(row=>(row.modifier_volumes||[]).filter(modifier=>selection.includes(modifier.id)))];
      const centerX=members.reduce((sum,item)=>sum+Number(item.x_mm||0),0)/members.length;
      const centerY=members.reduce((sum,item)=>sum+Number(item.y_mm||0),0)/members.length;
      const pivot=state.groupProxy;
      pivot.position.set(centerX,centerY,0);
      pivot.rotation.set(0,0,0);
      pivot.scale.set(1,1,1);
      pivot.userData.pivot={x:centerX,y:centerY,z:0};
      state.rotationGizmo?.update(null);
      state.transform.setMode(toolMode==="move"?"translate":toolMode==="rotate"?"rotate":"scale");
      state.transform.setSpace("world");
      state.transform.showX=toolMode!=="rotate";
      state.transform.showY=toolMode!=="rotate";
      state.transform.showZ=toolMode==="rotate" || toolMode==="scale";
      state.transform.attach(pivot);
    } else if (singleEditable && toolMode === "rotate") {
      state.transform.detach();
      state.rotationGizmo?.update(selectedMesh);
    } else {
      state.rotationGizmo?.update(null);
      if (singleEditable && (toolMode === "move" || toolMode === "scale")) {
        state.transform.setMode(toolMode === "move" ? "translate" : "scale");
        state.transform.showX = true;
        state.transform.showY = true;
        state.transform.showZ = toolMode === "move" || toolMode === "scale";
        state.transform.setSpace("world");
        state.transform.setSize(1);
        state.transform.attach(selectedMesh);
      } else {
        state.transform.detach();
      }
    }
  }, [objects, selected, selectedInstanceIds, selectedModifierId, toolMode, canEdit, dimensions, issueKey, solidDialog]);

  // Done on a paint or variable-layer panel must remove the *rendered* selection
  // as well as clearing React selection state. These helpers live in Three.js
  // and are not managed by React's DOM reconciler.
  useEffect(() => {
    if (!selectionClearVersion) return;
    const state = sceneRef.current;
    if (!state) return;
    state.setSelectionOutlines([]);
    state.transform.detach();
    state.rotationGizmo?.update(null);
    for (const mesh of state.meshes.values()) {
      mesh.material.emissive?.set("#000000");
      mesh.material.emissiveIntensity = 0;
    }
  }, [selectionClearVersion]);

  const sectionBounds = (() => {
    if (sectionAxis === "z") return {min:0,max:Math.max(1,...objects.map(row => {
      const measure=plateModelMeasurement(row,dimensions[row.instance_id]);
      return Number(row.z_mm||0)+Number(measure?.height||0);
    }))};
    const axisLength=sectionAxis==="x"?bedX:bedY;
    return {min:-axisLength/2,max:axisLength/2};
  })();
  useEffect(() => {
    sectionPercentRef.current=sectionPercent;
    const plane=sceneRef.current?.sectionPlane;
    if (!plane) return;
    plane.normal.set(sectionAxis==="x"?-1:0,sectionAxis==="y"?-1:0,sectionAxis==="z"?-1:0);
    plane.constant=sectionPercent>=100?100000:
      sectionBounds.min+(sectionBounds.max-sectionBounds.min)*sectionPercent/100;
  }, [sectionPercent,sectionAxis,sectionBounds.min,sectionBounds.max]);

  // Keep cut faces mounted while the slider moves. The old effect removed all
  // caps immediately, then delayed rebuilding by 80 ms, so every wheel step
  // exposed the empty STL shell and caused the reported flashing.
  const disposeSectionCap = (state, id) => {
    const entry=sectionCapsRef.current.get(id);
    if(!entry)return;
    state?.scene.remove(entry.cap);
    entry.cap.geometry.dispose();
    entry.cap.material.dispose();
    sectionCapsRef.current.delete(id);
  };
  useEffect(() => {
    return () => {
      const state=sceneRef.current;
      for(const id of [...sectionCapsRef.current.keys()])disposeSectionCap(state,id);
    };
  }, []);

  useEffect(() => {
    const state=sceneRef.current;
    if(!state)return undefined;
    const caps=sectionCapsRef.current;
    if(sectionPercent>=100){
      for(const id of [...caps.keys()])disposeSectionCap(state,id);
      return undefined;
    }
    let cancelled=false;
    // Debounce the heavy intersection calculation while retaining the
    // previous cut faces until the new geometry is ready to swap in.
    const handle=setTimeout(()=>{
      if(cancelled||sceneRef.current!==state)return;
      const valid=new Set(state.meshes.keys());
      for(const id of [...caps.keys()])if(!valid.has(id))disposeSectionCap(state,id);
      const plane=state.sectionPlane.clone();
      for(const [id,model] of state.meshes){
        if(cancelled)break;
        let geometry=null;
        try{geometry=buildSectionCapGeometry(model,plane);}
        catch{ /* A malformed or open mesh must not crash the viewport. */ }
        const previous=caps.get(id);
        if(!geometry) {
          // No closed contour at this height. Do not invent infill or
          // leave a stale previous cap hiding the true cut.
          if(previous)disposeSectionCap(state,id);
          continue;
        }
        const source=Array.isArray(model.material)?model.material[0]:model.material;
        if(previous && previous.model===model) {
          const old=previous.cap.geometry;
          previous.cap.geometry=geometry;
          previous.cap.material.color.copy(source?.color||new THREE.Color("#a78bfa"));
          old.dispose();
        } else {
          if(previous)disposeSectionCap(state,id);
          const material=new THREE.MeshStandardMaterial({
            color:source?.color||"#a78bfa",roughness:0.83,metalness:0,
            side:THREE.DoubleSide,polygonOffset:true,polygonOffsetFactor:-2,
            polygonOffsetUnits:-2,
          });
          const cap=new THREE.Mesh(geometry,material);
          cap.userData.isSectionCap=true;
          cap.renderOrder=2;
          state.scene.add(cap);
          caps.set(id,{cap,model});
        }
      }
    },50);
    // Unlike the previous implementation, cleanup only cancels the pending
    // recalculation. Existing caps stay visible across successive slider steps.
    return ()=>{cancelled=true;clearTimeout(handle);};
  }, [sectionPercent,sectionAxis,objects,dimensions]);

  // Measured world points would become stale after a model is transformed.
  // Clear them rather than presenting a measurement for old geometry.
  useEffect(() => { setMeasurePoints([]); setDetectedFeature(null); }, [objects, measureMode, measureClearVersion]);
  useEffect(() => {
    if (!measurementVisible) { setMeasurePoints([]); setDetectedFeature(null); }
  }, [measurementVisible]);
  useEffect(() => {
    const state = sceneRef.current;
    if (!state?.measurementOverlay) return;
    const overlay = state.measurementOverlay;
    for (const item of [...overlay.children]) {
      overlay.remove(item);
      item.geometry?.dispose();
      item.material?.map?.dispose();
      item.material?.dispose();
    }
    if (!measurementVisible) return;
    const points = measurePoints.map(pin => new THREE.Vector3(...pin.point));
    if (detectedFeature?.point && detectedFeature?.value != null) {
      const marker = new THREE.Mesh(new THREE.SphereGeometry(1.65, 10, 8),
        new THREE.MeshBasicMaterial({ color: "#facc15", depthTest: false }));
      marker.position.set(...detectedFeature.point);
      marker.renderOrder = 101;
      overlay.add(marker);
      if (detectedFeature.kind === "face" && detectedFeature.highlightPositions?.length >= 9) {
        // A temporary overlay made from the very triangles contributing to the
        // measured area. It does not alter the STL or printable object colour.
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position",
          new THREE.Float32BufferAttribute(detectedFeature.highlightPositions, 3));
        geometry.computeVertexNormals();
        const material = new THREE.MeshBasicMaterial({
          color: "#facc15", side: THREE.DoubleSide, transparent: true,
          opacity: 0.38, depthTest: true, depthWrite: false,
          polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
        });
        const highlight = new THREE.Mesh(geometry, material);
        highlight.renderOrder = 95;
        overlay.add(highlight);
      }
      if (detectedFeature.kind === "edge" && detectedFeature.start && detectedFeature.end) {
        const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(...detectedFeature.start),
          new THREE.Vector3(...detectedFeature.end),
        ]), new THREE.LineBasicMaterial({ color: "#facc15", depthTest: false }));
        line.renderOrder = 100;
        overlay.add(line);
      }
    }
    for (const point of points) {
      const marker = new THREE.Mesh(new THREE.SphereGeometry(1.65, 10, 8),
        new THREE.MeshBasicMaterial({ color: "#facc15", depthTest: false }));
      marker.position.copy(point);
      marker.renderOrder = 101;
      overlay.add(marker);
    }
    if (points.length >= 2) {
      const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),
        new THREE.LineBasicMaterial({ color: "#facc15", depthTest: false }));
      line.renderOrder = 100;
      overlay.add(line);
    }
    // Label completed measurements in 3D rather than forcing the user to read
    // the details panel. Labels are display-only and never exported to STL/G-code.
    const distance = points.length === 2 && measureMode === "distance"
      ? measurementDistance(measurePoints[0].point, measurePoints[1].point) : null;
    const circle = points.length === 3 && measureMode === "circle"
      ? measurementCircle(...measurePoints.map(pin => pin.point)) : null;
    const caption = detectedFeature?.value != null
      ? formatDetectedMeasurement(detectedFeature, measureUnit)
      : distance !== null ? measurementFormat(distance, measureUnit)
      : circle ? "Ø " + measurementFormat(circle.diameter, measureUnit) : "";
    if (caption) {
      const canvas = document.createElement("canvas");
      canvas.width = 512; canvas.height = 96;
      const context = canvas.getContext("2d");
      if (context) {
        context.fillStyle = "rgba(10, 23, 37, 0.9)";
        context.fillRect(0, 0, 512, 96);
        context.font = "bold 38px sans-serif";
        context.fillStyle = "#fff5b5";
        context.textAlign = "center";
        context.textBaseline = "middle";
        context.fillText(caption, 256, 48, 490);
        const texture = new THREE.CanvasTexture(canvas);
        const label = new THREE.Sprite(new THREE.SpriteMaterial({
          map: texture, depthTest: false, transparent: true,
        }));
        const labelPoints = detectedFeature?.point && detectedFeature?.value != null
          ? [new THREE.Vector3(...detectedFeature.point)] : points;
        const middle = labelPoints.reduce((result, point) => result.add(point),
          new THREE.Vector3()).divideScalar(labelPoints.length);
        label.position.copy(middle).add(new THREE.Vector3(0, 0, 5));
        label.scale.set(37, 7, 1);
        label.renderOrder = 102;
        overlay.add(label);
      }
    }
  }, [measurePoints, detectedFeature, measurementVisible, measureUnit, measureMode]);

  function setPlateCamera(view) {
    const state = sceneRef.current;
    if (!state) return;
    const { camera, controls, meshes } = state;
    const focus = new THREE.Vector3(0, 0, 0);
    let span = Math.max(80, Math.hypot(bedX, bedY) * 1.35);
    if (view === "selection") {
      const parent = meshes.get(selected || chosen?.instance_id);
      const target = parent?.userData.modifierGhosts?.find(ghost=>ghost.userData.modifierId===selectedModifierId) || parent;
      if (target) {
        const box = new THREE.Box3().setFromObject(target);
        if (!box.isEmpty()) {
          box.getCenter(focus);
          const size = box.getSize(new THREE.Vector3());
          span = Math.max(35, size.length() * 2.3);
        }
      }
    }
    controls.target.copy(focus);
    camera.up.set(0, 0, 1);
    if (view === "top") {
      camera.position.copy(focus).add(new THREE.Vector3(0, -0.0001, span));
    } else if (view === "bottom") {
      camera.position.copy(focus).add(new THREE.Vector3(0, -0.0001, -span));
    } else if (view === "front") {
      camera.position.copy(focus).add(new THREE.Vector3(0, -span, span * 0.15));
    } else if (view === "rear") {
      camera.position.copy(focus).add(new THREE.Vector3(0, span, span * 0.15));
    } else if (view === "right") {
      camera.position.copy(focus).add(new THREE.Vector3(span, 0, span * 0.15));
    } else if (view === "left") {
      camera.position.copy(focus).add(new THREE.Vector3(-span, 0, span * 0.15));
    } else {
      camera.position.copy(focus).add(new THREE.Vector3(span * 0.7, -span, span * 0.85));
    }
    camera.lookAt(focus);
    controls.update();
  }

  // Align all Move/Rotate/Scale/Measure/group inspectors with the actual
  // first camera-button pixel, including when that toolbar wraps.
  useEffect(()=>{
    const viewport=hostRef.current?.closest(".slicerPlateCanvasViewport");
    const camera=viewport?.parentElement?.querySelector(".slicerPlateCameraToolbar");
    if(!viewport||!camera)return undefined;
    const measure=()=>{
      const offset=camera.getBoundingClientRect().top-
        viewport.getBoundingClientRect().top;
      viewport.style.setProperty("--slicer-overlay-top",offset+"px");
      const column=viewport.closest(".slicerPlateCanvasColumn");
      if(column){
        const columnTop=column.getBoundingClientRect().top;
        const bounds=camera.getBoundingClientRect();
        const mobile=window.matchMedia("(max-width:740px)").matches;
        column.style.setProperty("--slicer-paint-top",
          (mobile?bounds.bottom-columnTop+6:bounds.top-columnTop)+"px");
      }
    };
    measure();
    const observer=typeof ResizeObserver==="undefined"?null:new ResizeObserver(measure);
    observer?.observe(camera);observer?.observe(viewport);
    window.addEventListener("resize",measure);
    return ()=>{
      observer?.disconnect();window.removeEventListener("resize",measure);
      viewport.style.removeProperty("--slicer-overlay-top");
      viewport.closest(".slicerPlateCanvasColumn")?.style.removeProperty("--slicer-paint-top");
    };
  },[]);

  // The mesh editor must stay alongside the canvas, not below whichever
  // toolbar button opened it. Track viewport bounds as panes resize or scroll.
  useEffect(() => {
    if (!solidDialog && !splitPreview) return undefined;
    const viewport=hostRef.current?.closest(".slicerPlateCanvasViewport");
    if (!viewport) return undefined;
    const measure=()=>{
      const rect=viewport.getBoundingClientRect();
      const camera=viewport.closest(".slicerPlateCanvasColumn")
        ?.querySelector(".slicerPlateCameraToolbar")?.getBoundingClientRect();
      setSolidViewportRect(previous => {
        const next={left:rect.left,right:rect.right,top:rect.top,bottom:rect.bottom,
          cameraTop:camera?.top??rect.top,width:rect.width,height:rect.height};
        return previous && Object.keys(next).every(key=>Math.abs(previous[key]-next[key])<1)
          ? previous : next;
      });
    };
    measure();
    const observer=typeof ResizeObserver!=="undefined"
      ?new ResizeObserver(measure):null;
    observer?.observe(viewport);
    window.addEventListener("resize",measure);
    window.addEventListener("scroll",measure,true);
    return ()=>{
      observer?.disconnect();
      window.removeEventListener("resize",measure);
      window.removeEventListener("scroll",measure,true);
    };
  }, [solidDialog?.kind,solidDialog?.id,solidDialog?.editTargetId,Boolean(splitPreview)]);

  // On phones, mount mesh inspectors after the plate's controls rather than
  // over the 3D canvas. The desktop inspector stays in the document portal.
  const mobileMeshInspector = typeof window !== "undefined"
    && window.matchMedia("(max-width: 740px)").matches;
  // The dock is inside the 3D viewport, next to the existing Measure overlay.
  // Do not portal to the outer plate panel: its last child is below every
  // plate option, and puts the inspector at the bottom of the page on phones.
  const [mobileMeshDock, setMobileMeshDock] = useState(null);
  const meshInspectorHost = mobileMeshInspector ? mobileMeshDock : document.body;
  const solidPanelStyle=(()=>{
    if(typeof window==="undefined")return {pointerEvents:"auto"};
    const rect=solidViewportRect;
    const screenW=window.innerWidth,screenH=window.innerHeight;
    if(!rect)return {pointerEvents:"auto",position:"fixed",
      top:12,left:12,width:Math.min(430,screenW-24),
      maxHeight:Math.max(180,screenH-24)};
    const compact=screenW<740 || rect.width<620;
    if(compact){
      // The viewport is inset inside the page on phones. Its left coordinate
      // must NEVER be combined with a full-screen-width dialog: that pushes
      // half the editor outside Safari's visible area.
      const width=Math.max(0,Math.min(440,screenW-16));
      const left=Math.max(8,Math.min(rect.left+6,screenW-width-8));
      const preferredTop=rect.cameraTop??rect.top;
      // Keep a usable preview exposed instead of covering almost the whole
      // phone with a tall floating geometry inspector. The inspector scrolls.
      const top=Math.max(8,Math.min(preferredTop,screenH-160));
      return {pointerEvents:"auto",position:"fixed",
        left,top,width,maxWidth:"calc(100vw - 16px)",
        maxHeight:"min(35dvh, 300px)"};
    }
    // Left-side inspector: 38% or less of the build-plate viewport.
    // Reserve the remaining majority for the model and its transform handles.
    const width=Math.min(440,Math.max(320,rect.width*0.38),screenW-24);
    const left=Math.max(8,Math.min(rect.left+10,screenW-width-8));
    const top=Math.max(8,Math.min(rect.cameraTop??rect.top,screenH-300));
    const availableHeight=Math.min(screenH-top-8,rect.bottom-top-8);
    return {pointerEvents:"auto",position:"fixed",left,top,width,
      maxHeight:Math.max(220,availableHeight)};
  })();
  return <section className="panel printingSection slicerPlatePanel" aria-labelledby="slicer-plate-heading">
    <div className="slicerPlateHeading">
      <h3 id="slicer-plate-heading">Visual build plate</h3>
      <button type="button" onClick={() => arrangeModels()} disabled={!canEdit || !objects.length || uploadBusy}>Auto-arrange models</button>
    </div>
    <div className="slicerPlateIdentity">
      <label htmlFor="slicer-plate-name">Plate name
        <input id="slicer-plate-name" type="text" value={plateLabel}
          maxLength={64} disabled={!canEdit}
          onChange={event => onPlateLabelChange?.(event.target.value)}
          onBlur={() => { if (!plateLabel.trim()) onPlateLabelChange?.("Plate "+(plateIndex+1)); }}
          placeholder="Plate 1" />
      </label>
      <span>Plate {plateIndex+1} of {plateCount} · {PLATE_SURFACE[plateType]?.label || "Native default"} · {pretty(bedX)} × {pretty(bedY)} mm</span>
    </div>
    <div className="slicerPlateWorkspace">
      <div className="slicerPlateCanvasColumn">
    {toolbar && <AdaptiveEditingToolbar toolbar={toolbar} />}
    {paintControls}
    <div className="slicerPlateCameraToolbar" role="toolbar" aria-label="Build-plate camera views">
      <button type="button" onClick={() => setPlateCamera("iso")} title="Isometric build-plate view">Isometric</button>
      <button type="button" onClick={() => setPlateCamera("top")} title="Top-down build-plate view">Top</button>
      <button type="button" onClick={() => setPlateCamera("front")} title="View the front of the printer build plate">Front</button>
      <button type="button" onClick={() => setPlateCamera("right")} title="View the right side of the printer build plate">Right</button>
      <button data-slicer-action="focus" type="button" onClick={() => setPlateCamera("selection")} disabled={!chosen}
        title="Centre and zoom onto the currently selected model">Fit selected model</button>

    </div>
    <div className="slicerPlateCanvasViewport" style={{position:"relative"}}>
      <div className="slicerPlateSectionControl" aria-label="Build plate section view">
        <span className="slicerSectionTop">Section</span>
        <input type="range" min="0" max="100" step="1" value={sectionPercent}
          aria-label="Visible model section percentage" title="Scroll to reveal interior layers"
          onChange={event=>setSectionPercent(Number(event.target.value))}
          onWheel={event=>{
            event.preventDefault();
            setSectionPercent(value=>Math.max(0,Math.min(100,value+(event.deltaY>0?-2:2))));
          }}/>
        <span className="slicerSectionValue">{sectionPercent===100?"All":
          (sectionBounds.min+(sectionBounds.max-sectionBounds.min)*sectionPercent/100).toFixed(1)+" mm"}</span>
        <button type="button" onClick={()=>setSectionPercent(100)} aria-label="Show all model layers">All</button>
        <label className="slicerSectionAxisLabel">Axis
          <select aria-label="Section plane axis" value={sectionAxis}
            onChange={event=>setSectionAxis(event.target.value)}>
            <option value="z">Z</option><option value="x">X</option><option value="y">Y</option>
          </select>
        </label>
      </div>
      <div ref={hostRef} className="slicerPlateCanvas"
        aria-label="Interactive three-dimensional model plate preview with a clickable six-face orientation cube in the top right" />
      {selection.length > 1 && <aside className="slicerViewportMeasurement slicerViewportTransform slicerGroupTransformOverlay"
        aria-label="Multi-model assembly controls">
        <div className="slicerViewportMeasurementHeader"><strong>{selection.length} models selected</strong></div>
        <div className="slicerViewportTransformGrid">
          <label>Move X (mm)<input type="number" step="0.5" value={groupDeltaX}
            onChange={event => setGroupDeltaX(Number(event.target.value))} /></label>
          <label>Move Y (mm)<input type="number" step="0.5" value={groupDeltaY}
            onChange={event => setGroupDeltaY(Number(event.target.value))} /></label>
          <label>Rotate Z (°)<input type="number" step="1" value={groupRotation}
            onChange={event => setGroupRotation(Number(event.target.value))} /></label>
          <label>Group scale (%)<input type="number" step="5" min="5" max="400" value={groupScale}
            onChange={event => setGroupScale(Number(event.target.value))} /></label>
        </div>
        <button type="button" disabled={!canEdit || ![groupDeltaX, groupDeltaY, groupRotation, groupScale].every(Number.isFinite)}
          onClick={() => transformGroup(groupDeltaX, groupDeltaY, groupRotation, groupScale)}>Apply group transform</button>
      </aside>}
      {chosenModifier && ["move","rotate","scale"].includes(toolMode) && <aside
        className="slicerViewportMeasurement slicerViewportTransform slicerViewportToolDock"
        aria-label="Independent modifier transform controls">
        <div className="slicerViewportMeasurementHeader">
          <strong>{chosenModifier.kind === "negative" ? "Negative volume" : "Parameter modifier"} · {toolMode === "move" ? "Move" : toolMode === "rotate" ? "Rotate" : "Scale"}</strong>
          <button type="button" onClick={()=>onSelectedModifierChange?.(null)}>Select model</button>
        </div>
        <div className="slicerViewportMeasurementModel">
          {chosenModifier.shape[0].toUpperCase()+chosenModifier.shape.slice(1)} {chosenModifier.kind === "negative" ? "negative volume" : "parameter modifier"}
        </div>
        <div className="slicerViewportTransformGrid">
          {["X","Y","Z"].map((axis,index)=><label key={axis}>{axis} {toolMode === "move"?"(mm)":toolMode === "rotate"?"(°)":"(%)"}
            <input type="number" step={toolMode === "scale"?5:0.5}
              min={toolMode === "scale"?5:toolMode === "rotate"?-360:-10000}
              max={toolMode === "scale"?400:toolMode === "rotate"?360:10000}
              disabled={!canEdit}
              value={toolMode === "move" ? chosenModifier[["x_mm","y_mm","z_mm"][index]] :
                toolMode === "rotate" ? chosenModifier.rotation_xyz_deg[index] :
                chosenModifier.scale_xyz_percent[index]}
              onChange={event=>{
                const value=Number(event.target.value);
                const low=toolMode==="scale"?5:toolMode==="rotate"?-360:-10000;
                const high=toolMode==="scale"?400:toolMode==="rotate"?360:10000;
                if (!Number.isFinite(value)||value<low||value>high) return;
                if (toolMode==="move")
                  patchChosenModifier({[["x_mm","y_mm","z_mm"][index]]:value});
                else {
                  const key=toolMode==="rotate"?"rotation_xyz_deg":"scale_xyz_percent";
                  const next=[...chosenModifier[key]];
                  next[index]=value;
                  patchChosenModifier({[key]:next});
                }
              }}/>
          </label>)}
        </div>
        <small>These controls and the on-plate gizmo move only the modifier, not its associated printable model.</small>
      </aside>}
      {selection.length <= 1 && ["move", "rotate", "scale"].includes(toolMode) && chosen && !chosenModifier && <aside
        className="slicerViewportMeasurement slicerViewportTransform slicerViewportToolDock"
        aria-label={toolMode === "move" ? "On-plate position controls" : toolMode === "rotate" ? "On-plate rotation controls" : "On-plate scale controls"}>
        <div className="slicerViewportMeasurementHeader">
          <strong>{toolMode === "move" ? "Move · mm" : toolMode === "rotate" ? "Rotate · degrees" : "Scale · %"}</strong>
          <button type="button" aria-expanded={transformOverlayExpanded}
            onClick={() => setTransformOverlayExpanded(open => !open)}>
            {transformOverlayExpanded ? "Less" : "Details"}
          </button>
        </div>
        <div className="slicerViewportMeasurementModel">{sourceFiles.find(file =>
          String(file.id) === String(chosen.asset_id))?.name || "Selected model"}</div>
        {toolMode === "move" ? <>
          <div className="slicerViewportTransformGrid">
            {["X", "Y", "Z"].map((axis, index) => <label key={axis}>{axis} (mm)
              <input type="number" step="0.5" min={index === 2 ? 0 : -10000}
                max={index === 2 ? 1000 : 10000}
                value={index === 0 ? chosen.x_mm : index === 1 ? chosen.y_mm :
                  pretty(Number(chosen.z_mm || 0) + (selectedMeasurement?.height || 0) / 2)}
                disabled={!canEdit} onChange={event => {
                  const number = Number(event.target.value);
                  if (!Number.isFinite(number)) return;
                  if (index < 2) patch(index === 0 ? "x_mm" : "y_mm", number);
                  else patch("z_mm", pretty(number - (selectedMeasurement?.height || 0) / 2));
                }} /></label>)}
          </div>
          <button type="button" className="slicerTransformQuickAction" disabled={!canEdit}
            onClick={() => chosenModifier ? patchChosenModifier({x_mm:0,y_mm:0}) : applySelectedTransform({ x_mm: 0, y_mm: 0 },
              "The model cannot be centred without leaving the bed or overlapping another model.")}>
            <SlicerUiIcon name="center" /> <span>Centre model</span>
          </button>
          {transformOverlayExpanded && <small className="slicerViewportMeasurementHint">
            Move the model with the on-plate handles or enter X, Y and Z positions directly.
            Centre model restores its X and Y position to the plate centre.
          </small>}
        </> : toolMode === "rotate" ? <>
          <div className="slicerViewportTransformGrid">
            {["X", "Y", "Z"].map((axis, index) => <label key={axis}>{axis} (°)
              <input type="number" step="5" value={liveRotation
                ? [liveRotation.x, liveRotation.y, liveRotation.z][index]
                : index === 2 ? chosen.rotation_deg : chosen.rotation_xyz_deg?.[index] || 0} disabled={!canEdit}
                onChange={event => {
                  const next = Number(event.target.value);
                  if (!Number.isFinite(next)) return;
                  if (index === 2) patch("rotation_deg", next);
                  else {
                    const rotations = [...(chosen.rotation_xyz_deg || [0, 0])];
                    rotations[index] = next;
                    patch("rotation_xyz_deg", rotations);
                  }
                }} /></label>)}
          </div>
          {liveRotation && <div className="slicerTransformDragAngle" role="status" aria-live="off">
            {liveRotation.axis || "Rotation"} · X {liveRotation.x}° · Y {liveRotation.y}° · Z {liveRotation.z}°
          </div>}
          <button type="button" className="slicerTransformQuickAction" disabled={!canEdit}
            onClick={() => applySelectedTransform({
              rotation_deg: 0, rotation_xyz_deg: [0, 0],
            }, "Reset rotation would collide with another model or leave the plate.")}>
            <SlicerUiIcon name="rotate" /> <span>Reset rotation</span>
          </button>
          {transformOverlayExpanded && <small className="slicerViewportMeasurementHint">
            Drag a coloured ring or its labelled grip to rotate about X, Y or Z. Major marks show 45° detents; move slowly for 1° precision or move quickly for 5°/45° detents. Shift holds 1° precision.
          </small>}
        </> : <>
          <label className="slicerViewportScaleUniform">Uniform scale (%)
            <input type="number" min="5" max="400" step="5"
              value={chosen.scale_percent ?? 100} disabled={!canEdit}
              onChange={event => {
                const value = Number(event.target.value);
                if (!Number.isFinite(value) || value < 5 || value > 400) return;
                applySelectedTransform({
                  scale_percent: value, scale_xyz_percent: [value, value, value],
                }, "Scaling uniformly would overlap another model or leave the build plate.");
              }} />
          </label>
          <div className="slicerViewportTransformGrid">
            {["X", "Y", "Z"].map((axis, index) => <label key={axis}>{axis} (%)
              <input type="number" min="5" max="400" step="1"
                value={chosen.scale_xyz_percent?.[index] ?? chosen.scale_percent ?? 100}
                disabled={!canEdit} onChange={event => {
                  const value = Number(event.target.value);
                  if (!Number.isFinite(value) || value < 5 || value > 400) return;
                  const next = [...(chosen.scale_xyz_percent || [chosen.scale_percent, chosen.scale_percent, chosen.scale_percent])];
                  next[index] = value;
                  patch("scale_xyz_percent", next);
                }} /></label>)}
          </div>
          <button type="button" className="slicerTransformQuickAction" disabled={!canEdit}
            onClick={() => applySelectedTransform({
              scale_percent: 100, scale_xyz_percent: [100, 100, 100],
            }, "Resetting scale would overlap another object or leave the plate.")}>
            <SlicerUiIcon name="scale" /> <span>Reset scale</span>
          </button>
          {transformOverlayExpanded && <small className="slicerViewportMeasurementHint">
            Change all dimensions together with uniform scale, or edit X, Y and Z separately.
            Scale is restricted to 5–400% per axis.
          </small>}
        </>}
      </aside>}
      {selection.length <= 1 && measurementVisible && chosen && <aside className="slicerViewportMeasurement slicerViewportToolDock" aria-label="On-plate measurements">
        <div className="slicerViewportMeasurementHeader">
          <strong>Measure · {measureUnit === "mm" ? "mm" : "in"}</strong>
          <div className="slicerViewportMeasureHeaderActions">
            <button type="button" aria-expanded={measureOverlayExpanded}
              onClick={() => setMeasureOverlayExpanded(current => !current)}>
              {measureOverlayExpanded ? "Less" : "Details"}
            </button>
            <button type="button" onClick={() => onMeasureFinish?.()}
              aria-label="Close Measure panel">Done</button>
          </div>
        </div>
        <div className="slicerViewportMeasurementModel" title={
          sourceFiles.find(file => String(file.id) === String(chosen.asset_id))?.name || "Selected model"
        }>
          {sourceFiles.find(file => String(file.id) === String(chosen.asset_id))?.name || "Selected model"}
        </div>
        {selectedMeasurement ? <div className="slicerViewportMeasurementDimensions">
          <span>X {measurementFormat(selectedMeasurement.width, measureUnit)}</span>
          <span>Y {measurementFormat(selectedMeasurement.depth, measureUnit)}</span>
          <span>Z {measurementFormat(selectedMeasurement.height, measureUnit)}</span>
        </div> : <small>Loading STL dimensions…</small>}
        <div className="slicerViewportMeasurementReadout" role="status" aria-live="polite">
          {measureMode === "detect" && (detectedFeature ? <div>
            <strong>{detectedFeature.label}</strong>
            {detectedFeature.value != null && <span>{formatDetectedMeasurement(detectedFeature, measureUnit)}</span>}
            {detectedFeature.triangles != null && <span>{detectedFeature.triangles} connected triangles</span>}
          </div> : <span>Click an edge or planar face to inspect it</span>)}
          {pinDistance !== null ? <strong>Distance: {measurementFormat(pinDistance, measureUnit)}</strong>
            : measureMode === "distance" ? <span>{measurePoints.length}/2 distance pins</span> : null}
          {measureMode === "circle" && (pinCircle ?
            <div><strong>Ø {measurementFormat(pinCircle.diameter, measureUnit)}</strong>
              <span>Radius {measurementFormat(pinCircle.radius, measureUnit)}</span>
              <span>Circumference {measurementFormat(pinCircle.circumference, measureUnit)}</span>
            </div> : <span>{measurePoints.length}/3 circle pins
              {measurePoints.length === 3 ? " · Collinear points" : ""}</span>)}
        </div>
        {measureOverlayExpanded && <>
          {selectedMeasurement && <div className="slicerViewportMeasurementBounds">
            <span>X: {measurementFormat(selectedMeasurement.minX, measureUnit)} to {measurementFormat(selectedMeasurement.maxX, measureUnit)}</span>
            <span>Y: {measurementFormat(selectedMeasurement.minY, measureUnit)} to {measurementFormat(selectedMeasurement.maxY, measureUnit)}</span>
          </div>}
          {measurePoints.map((pin, index) => <div className="slicerViewportMeasurementPin" key={index}>
            {index + 1}. {pin.snap} · X {measurementFormat(pin.point[0], measureUnit)},
            Y {measurementFormat(pin.point[1], measureUnit)},
            Z {measurementFormat(pin.point[2], measureUnit)}
            {pin.edgeLength != null && <> · Edge {measurementFormat(pin.edgeLength, measureUnit)}</>}
          </div>)}
        </>}
        <small className="slicerViewportMeasurementHint">
          {measureMode === "detect" ? "Click a mesh edge or face to detect a measurable feature" :
            <>Click the model to {measureMode === "circle" ? "set three circle points" : "place two pins"}</>}.
          Use the controls below to change measurement mode, snapping and units.
        </small>
        <div className="slicerViewportMeasureControls" role="group" aria-label="Measure tool options">
          <label>Measurement mode
            <select aria-label="Measurement mode" value={measureMode}
              onChange={event => onMeasureModeChange?.(event.target.value)}>
              <option value="distance">Two-point distance</option>
              <option value="circle">Three-point circle</option>
              <option value="detect">Auto-detect mesh edge / face</option>
            </select>
          </label>
          <label>Snapping
            <select aria-label="Measurement snapping" value={measureSnapMode}
              onChange={event => onMeasureSnapModeChange?.(event.target.value)}>
              <option value="auto">Automatic · nearby vertex or triangle edge</option>
              <option value="vertex">Vertex only · otherwise surface</option>
              <option value="edge">Triangle edge only · otherwise surface</option>
              <option value="surface">Surface point · no snapping</option>
            </select>
          </label>
          <label>Units
            <select aria-label="Measurement units" value={measureUnit}
              onChange={event => onMeasureUnitChange?.(event.target.value)}>
              <option value="mm">Millimetres (mm)</option>
              <option value="in">Inches (in)</option>
            </select>
          </label>
          <div className="slicerViewportMeasureActions">
            <button type="button" onClick={() => onMeasureClear?.()}>Clear pins</button>
            <button type="button" onClick={() => onMeasureFinish?.()}>Finish measuring</button>
          </div>
        </div>
      </aside>}
      <div ref={setMobileMeshDock}
        className={"slicerMobileGeometryDock"+(solidDialog && ["primitive","text","svg","modifier","negative"].includes(solidDialog.kind)
          ? " slicerMobileAddGeometryDock" : "")}
        aria-label="On-plate geometry inspector" />
    </div>

    <fieldset className="slicerPlateDisplayOptions">
      <legend>Build plate display</legend>
      {plate?.exclusion_rects_mm?.length > 0 && <small>
        Shaded areas are excluded by the signed Cura printer profile.
      </small>}
      <div className="slicerPlateDisplayOptionsRow">
        {((allowBundledArtwork ? nativeBedArtwork(printerLabel, bedX, bedY) : null) || plate?.artwork_url) && <label>
          <input type="checkbox" checked={showNativeArtwork}
            onChange={event => {
              setNativeArtworkError("");
              setShowNativeArtwork(event.target.checked);
            }} />
          <span>Official bed artwork</span>
        </label>}
        <label><input type="checkbox" checked={showOrientationLabels}
          onChange={event => setShowOrientationLabels(event.target.checked)} />
          <span>Front / rear</span></label>
        <label><input type="checkbox" checked={showMachineLabel}
          onChange={event => setShowMachineLabel(event.target.checked)} />
          <span>Printer name</span></label>
        <label><input type="checkbox" checked={showDimensionsLabel}
          onChange={event => setShowDimensionsLabel(event.target.checked)} />
          <span>Dimensions</span></label>
        <label><input type="checkbox" checked={showAxisLabels}
          onChange={event => setShowAxisLabels(event.target.checked)} />
          <span>X / Y axes</span></label>
      <label className="slicerBedVisibilityControl">Build plate
        <select aria-label="Build plate visibility" value={undersidePlateMode}
          onChange={event => setUndersidePlateMode(event.target.value)}>
          <option value="auto">Auto (see through from below)</option>
          <option value="opaque">Always opaque</option>
          <option value="transparent">Always transparent</option>
        </select>
      </label>
        <button type="button" onClick={() => {
          const anyVisible = showOrientationLabels || showMachineLabel ||
            showDimensionsLabel || showAxisLabels;
          setShowOrientationLabels(!anyVisible);
          setShowMachineLabel(!anyVisible);
          setShowDimensionsLabel(!anyVisible);
          setShowAxisLabels(!anyVisible);
        }}>
          {showOrientationLabels || showMachineLabel || showDimensionsLabel || showAxisLabels
            ? "Hide all labels" : "Show all labels"}
        </button>
      </div>
    </fieldset>
    {showNativeArtwork && nativeArtworkError && <p role="status" className="integrationError">{nativeArtworkError}</p>}
    {showNativeArtwork && nativeArtworkSource && <p className="slicerPlateHint">
      Official surface artwork on the standard MakerVault 3D build plate.
    </p>}
    <p className="slicerPlateHint"><strong>Selected surface:</strong> {PLATE_SURFACE[plateType]?.label || "Native default"} · Physical plate not detected. {!showNativeArtwork || !nativeArtworkSource ? "MakerVault 3D build plate." : ""} {showNativeArtwork && nativeArtworkSource &&
      <small>Native artwork: {nativeArtworkSource}</small>}</p>
    {primeTowerEnabled && <section className="slicerPlateControlsGroup" aria-label="Prime tower placement">
       <strong>Prime tower placement</strong>
       <span className="slicerPlateHint">The translucent tower is a footprint estimate. Drag it on the plate, or enter its X/Y anchor (mm). Orca calculates final height and depth during slicing.</span>
       <div className="slicerPlateDisplayOptionsRow">
         {["x","y"].map(axis=><label key={axis}>Tower {axis.toUpperCase()} (mm)
           <input type="number" min="0" max={axis==="x"?bedX:bedY} step="0.5"
             value={primeTower?.[axis]??""} disabled={!canEdit}
             onChange={event=>{
               const value=Number(event.target.value);
               if(event.target.value===""||!Number.isFinite(value))return;
               const next={x:primeTower?.x??5,y:primeTower?.y??5,[axis]:value};
               if(towerFits(next,objects,dimensions,bedX,bedY,
                   previewTowerWidth,previewTowerDepth))onPrimeTowerChange?.(next);
             }}/>
         </label>)}
         <button type="button" disabled={!canEdit} onClick={()=>{
           const position=autoPrimeTowerPosition(objects,dimensions,bedX,bedY,
             previewTowerWidth,previewTowerDepth);
           if(position)onPrimeTowerChange?.(position);
           else setError("No safe prime tower location found. Move models to free plate space.");
         }}>Auto-position tower</button>
       </div>
       {!towerPlacementValid&&<p role="alert">Tower overlaps a model or the estimated plate margin. Reposition it before slicing.</p>}
     </section>}
     <p className="slicerPlateHint"><strong>Build plate volume:</strong> {pretty(bedX)} × {pretty(bedY)} mm (X × Y). Drag in 0.5 mm steps or enter coordinates below.</p>
    {uploadStatus && <p role="status" className="slicerPlateHint">{uploadStatus}</p>}
    {arrangeNotice && <p role="status" className="slicerPlateHint">{arrangeNotice}</p>}
    {extentWarnings.length > 0 && <div role="status" className="integrationError">
      <strong>Preliminary plate-fit warnings</strong>
      <ul>{extentWarnings.map(warning => <li key={warning.id}>{warning.label}: {warning.message}</li>)}</ul>
      These checks use an XY rectangular envelope of the preview mesh, not the exact printable polygon,
      excluded regions, model height or toolhead clearance. They do not certify printability.
    </div>}

    {overlapWarnings.length > 0 && <div role="alert" className="integrationError">
      <strong>Models overlap on the build plate.</strong>
      <ul>{overlapWarnings.map(row => <li key={row.id}>{row.message}</li>)}</ul>
      Separate the highlighted models before slicing. Saving a draft remains available.
    </div>}

    {supportAdvisories.length>0 && <div role="status" className="slicerPlateHint">
      <strong>Printability advisory · possible support needs</strong>
      <ul>{supportAdvisories.map(row=><li key={row.id}>{row.label}: {row.raised?"Raised above the bed. ":""}
        {row.areaMm2>0?row.areaMm2+" mm² of steep downward-facing surface. ":""}
        {row.support==="disabled"?"Supports are disabled.":row.support==="enabled"?"Supports enabled; inspect the sliced result.":"Check support settings."}</li>)}</ul>
      <label><input type="checkbox" checked={showSupportRisk} onChange={event=>setShowSupportRisk(event.target.checked)}/> Highlight potential overhangs</label>
      <p>Geometry estimate only. Bridges, stacked parts, painted and designed supports may be printable; slicing remains available.</p>
      {currentRiskRows.some(row=>row.highlightLimited)&&<small>Highlight limited on dense meshes.</small>}
    </div>}
    {currentRiskRows.some(row=>!row.checked)&&<p role="status" className="slicerPlateHint">Support estimate unavailable for some dense or ambiguous geometry. Review the sliced layers.</p>}

    {objects.length > 0 && <p role="status" className="slicerPlateHint">{objects.length} model{objects.length === 1 ? "" : "s"} on the plate
      {plateIssues.length ? " · Draft can be saved; slicing blocked until conflicts are fixed." : " · No model placement conflicts detected."}</p>}

      </div>
      <aside className="slicerPlateControls" aria-label="Build plate controls">
        <div className="slicerPlateControlsGroup" data-slicer-add-models>
          <h4>Add models</h4>
    <div className="formGrid slicerPlateImportFields">
      <label>Existing STL from Files
        <select value={assetChoice} onChange={event => setAssetChoice(event.target.value)} disabled={!canEdit || uploadBusy}>
          <option value="">Choose an STL to add</option>
          {sourceFiles.map(file => <option key={file.id} value={file.id}>{file.name || file.filename}</option>)}
        </select>
      </label>
      <div className="settingsActions">
        <button type="button" onClick={event => {
          // The file picker is below the viewport: return to the interactive
          // slicer after the selected STL has been placed on its active plate.
          const platePanel=event.currentTarget.closest("#slicer-prepare-plate");
          addAsset(assetChoice);
          if(platePanel) requestAnimationFrame(() =>
            platePanel.scrollIntoView({behavior:"smooth",block:"start"}));
        }} disabled={!canEdit || !assetChoice || uploadBusy || objects.length >= MAX_OBJECTS}>Add STL to plate</button>
      </div>
      <label className="full">Add STL or 3MF files from your device
        <input type="file" data-slicer-action="upload-models" accept={printFileAccept(".stl,.3mf")} multiple onChange={uploadFiles} disabled={!canEdit || uploadBusy || objects.length >= MAX_OBJECTS} />
      </label>
      <label className="full checkRow slicerPlateSaveImports"><input type="checkbox" checked={saveImports} onChange={event => setSaveImports(event.target.checked)} disabled={!canEdit || uploadBusy} />
        <span>Also save imported models to MakerVault Files</span>
      </label>
      <p className="full slicerPlateHint">This adds 3MF geometry as one STL object, without native materials, profiles or an editable part tree. Use Open project to restore projects saved by MakerVault. Unchecked: imported meshes are retained privately for slicing and saved drafts, without appearing in MakerVault Files.</p>
    </div>

        </div>
        {error && <p className="integrationError" role="alert">{error}</p>}
        <div className="slicerPlateControlsGroup">
          <h4>Selected model</h4>
    {objects.length > 0 && <div className="slicerPlateToolbar">
      <label>Selected object
        <select value={chosen?.instance_id || ""} onChange={event => setSelected(event.target.value)}>
          {objects.map((item, index) => <option key={item.instance_id} value={item.instance_id}>{index + 1}. {sourceFiles.find(file => String(file.id) === item.asset_id)?.name || "STL model"}</option>)}
        </select>
      </label>
      <button data-slicer-action="remove" type="button" disabled={!canEdit || !chosen} onClick={removeSelected}>Remove selected model</button>
      <button data-slicer-action="duplicate" type="button" disabled={!canEdit || !chosen || (!chosenModifier && objects.length >= MAX_OBJECTS)} onClick={duplicateSelected}>Duplicate selected</button>
    </div>}

    {measurementVisible && chosen && <section className="slicerPlateMeasurement" role="region"
      aria-label="Selected model measurements">
      <h5>Measure geometry</h5>
      {measureMode === "detect" && detectedFeature && <div role="status" className="slicerMeasurementResult">
        <strong>{detectedFeature.label}</strong>
        {detectedFeature.value != null && <p>{formatDetectedMeasurement(detectedFeature, measureUnit)}</p>}
      </div>}
      {measurePoints.length > 0 && <div role="status" className="slicerMeasurementResult">
        {measurePoints.map((pin, index) => <div key={index}>
          Pin {index + 1} · {pin.snap} · X {measurementFormat(pin.point[0], measureUnit)},
          Y {measurementFormat(pin.point[1], measureUnit)},
          Z {measurementFormat(pin.point[2], measureUnit)}
          {pin.edgeLength != null && <small> · Triangle segment length: {measurementFormat(pin.edgeLength, measureUnit)}</small>}
        </div>)}
        {pinDistance !== null && <strong>3D distance: {measurementFormat(pinDistance, measureUnit)}</strong>}
        {measureMode === "circle" && measurePoints.length === 3 &&
          (pinCircle ? <div><strong>Circle diameter: {measurementFormat(pinCircle.diameter, measureUnit)}</strong>
            <span> · Radius: {measurementFormat(pinCircle.radius, measureUnit)}</span>
            <span> · Circumference: {measurementFormat(pinCircle.circumference, measureUnit)}</span>
          </div> : <div>Three collinear or nearly coincident points cannot define a circle.</div>)}
      </div>}
      <h5>Selected model bounding box</h5>
      {selectedMeasurement ? <>
        <dl className="slicerMeasurementGrid">
          <div><dt>X envelope</dt><dd>{measurementFormat(selectedMeasurement.width, measureUnit)}</dd></div>
          <div><dt>Y envelope</dt><dd>{measurementFormat(selectedMeasurement.depth, measureUnit)}</dd></div>
          <div><dt>Model height</dt><dd>{measurementFormat(selectedMeasurement.height, measureUnit)}</dd></div>
          <div><dt>Centre X / Y</dt><dd>{measurementFormat(chosen.x_mm, measureUnit)} / {measurementFormat(chosen.y_mm, measureUnit)}</dd></div>
          <div><dt>X bounds</dt><dd>{measurementFormat(selectedMeasurement.minX, measureUnit)} to {measurementFormat(selectedMeasurement.maxX, measureUnit)}</dd></div>
          <div><dt>Y bounds</dt><dd>{measurementFormat(selectedMeasurement.minY, measureUnit)} to {measurementFormat(selectedMeasurement.maxY, measureUnit)}</dd></div>
        </dl>
      </> : <p role="status">Measuring the selected STL preview…</p>}
    </section>}

    {solidDialog && meshInspectorHost && createPortal(
      <div className="slicerAutoOrientModalBackdrop" role="presentation"
        style={{pointerEvents:"none"}}>
        <section className={"slicerAutoOrientPanel slicerAutoOrientModal slicerSolidModal slicerViewportAnchoredModal"+(solidInspectorCollapsed?" slicerSolidInspectorCollapsed":"")}
          role="dialog" aria-modal="false" style={solidInspectorCollapsed?{...solidPanelStyle,maxHeight:60}:solidPanelStyle} aria-label={solidDialog.kind+" model geometry"}>
          <header className="slicerAutoOrientModalHeader">
            <div><h3>{solidDialog.kind==="boolean"?"Mesh Boolean":
              ["modifier","negative"].includes(solidDialog.kind)
                 ? (solidDialog.kind==="modifier"?"Parameter modifier":"Negative volume")
                 : solidDialog.kind[0].toUpperCase()+solidDialog.kind.slice(1)+" model"}</h3>
              </div>
            <button type="button" className="slicerSolidCollapseButton"
              onClick={()=>setSolidInspectorCollapsed(value=>!value)}
              aria-expanded={!solidInspectorCollapsed}>
              {solidInspectorCollapsed?"Edit":"Hide"}
            </button>
            <button type="button" disabled={solidBusy} aria-label="Close mesh editor"
              onClick={()=>{setSolidPreview(null);setSolidDialog(null);}}>✕</button>
          </header>
          {["primitive","negative","modifier","text","svg"].includes(solidDialog.kind) && <>
            {["primitive","negative","modifier"].includes(solidDialog.kind) && <fieldset className="slicerPrimitivePicker">
              <legend>Shape</legend>
              <div className="slicerPrimitiveShapeGrid">
                {PRIMITIVE_TYPES.map(type=><button key={type} type="button"
                  className={solidOptions.primitiveType===type?"selected":""}
                  aria-pressed={solidOptions.primitiveType===type}
                  onClick={()=>setSolidOptions(v=>({...v,primitiveType:type}))}>
                  <SlicerUiIcon name={"shape-"+type}/>
                  {type[0].toUpperCase()+type.slice(1)}
                </button>)}
              </div>
            </fieldset>}
            {solidDialog.kind==="text" && <>
              <label>Text
                <input type="text" maxLength="40" value={solidOptions.text}
                  onChange={event=>setSolidOptions(v=>({...v,text:event.target.value}))}/></label>
              <label>Font
                <select aria-label="Text font" value={solidOptions.font||"block"}
                  onChange={event=>setSolidOptions(v=>({...v,font:event.target.value}))}>
                  {TEXT_FONTS.map(font=><option key={font.id} value={font.id}>{font.name}</option>)}
                </select>
              </label>
            </>}
            {solidDialog.kind==="svg" && <label>Vector artwork
              <input type="file" accept=".svg,image/svg+xml" onChange={async event=>{
                const file=event.target.files?.[0];
                if(!file)return;
                if(file.size>500000){setSolidError("SVG must be smaller than 500 KB.");return;}
                const content=await file.text();
                setSolidOptions(v=>({...v,svgData:content}));
              }}/></label>}
            <div className="slicerInsertionMode" role="group" aria-label="Insertion transform handles">
              {[
                ["translate","Move"],["scale","Scale"],["rotate","Rotate"],
              ].map(([mode,label])=><button key={mode} type="button"
                className={insertionMode===mode?"selected":""} aria-pressed={insertionMode===mode}
                onClick={()=>setInsertionMode(mode)}>{label}</button>)}
            </div>
            <div className="slicerSolidGrid">
              {["width","depth","height"].map((field,index)=><label key={field}>
                {["Width X","Depth Y","Height Z"][index]} (mm)
                <input type="number" min="0.5" max="500" step="0.5"
                  value={solidOptions[field]} onChange={event=>
                    setSolidOptions(v=>({...v,[field]:event.target.value}))}/></label>)}
            </div>
            {["negative","modifier"].includes(solidDialog.kind) && <div className="slicerSolidGrid">
              {(solidOptions.volume_scale_xyz_percent || [100,100,100]).map((value,index)=>
                <label key={"volume-scale-"+index}>
                  {"Scale "+["X","Y","Z"][index]+" (%)"}
                  <input type="number" min="5" max="400" step="1" value={value}
                    onChange={event=>setSolidOptions(old=>{
                      const axes=[...(old.volume_scale_xyz_percent || [100,100,100])];
                      axes[index]=event.target.value;
                      return {...old,volume_scale_xyz_percent:axes};
                    })}/>
                </label>)}
            </div>}
            {["primitive","negative","modifier","text","svg"].includes(solidDialog.kind) && <div className="slicerSolidGrid">
              {["rotation_x","rotation_y","rotation_z"].map((field,index)=><label key={field}>
                {["Rotate X","Rotate Y","Rotate Z"][index]} (°)
                <input type="number" min="-360" max="360" step="1"
                  value={solidOptions[field]} onChange={event=>
                    setSolidOptions(v=>({...v,[field]:event.target.value}))}/></label>)}
            </div>}
            {["primitive","modifier","negative","text","svg"].includes(solidDialog.kind) && <div className="slicerSolidGrid">
              {["x_mm","y_mm","z_mm"].map((field,index)=><label key={field}>
                {["Centre X","Centre Y","Centre Z"][index]} (mm)
                <input type="number" step="0.5" value={solidOptions[field]}
                  onChange={event=>setSolidOptions(v=>({...v,[field]:event.target.value}))}/></label>)}
            </div>}

          </>}
          {solidDialog.kind==="hollow" && <>
            <div className="slicerInsertionMode" role="group" aria-label="Hollow cavity handles">
              {[["translate","Move"],["scale","Scale"],["rotate","Rotate"]].map(([mode,label])=>
                <button type="button" key={mode} aria-pressed={insertionMode===mode}
                  className={insertionMode===mode?"selected":""}
                  onClick={()=>setInsertionMode(mode)}>{label}</button>)}
            </div>
            <label>Approximate wall thickness (mm)
              <input type="number" min="0.4" step="0.5" value={solidOptions.wall}
                onChange={event=>setSolidOptions(v=>({...v,wall:event.target.value}))}/></label>
            <div className="slicerSolidGrid">
              {["x","y","z"].map(axis=><label key={"cavity-offset-"+axis}>
                Cavity offset {axis.toUpperCase()} (mm)
                <input type="number" step="0.5" value={solidOptions["cavity_"+axis+"_mm"]}
                  onChange={event=>setSolidOptions(v=>({...v,["cavity_"+axis+"_mm"]:event.target.value}))}/>
              </label>)}
              {["x","y","z"].map(axis=><label key={"cavity-scale-"+axis}>
                Cavity scale {axis.toUpperCase()} (%)
                <input type="number" min="20" max="150" step="1"
                  value={solidOptions["cavity_scale_"+axis]}
                  onChange={event=>setSolidOptions(v=>({...v,["cavity_scale_"+axis]:event.target.value}))}/>
              </label>)}
              {["x","y","z"].map(axis=><label key={"cavity-rotation-"+axis}>
                Cavity rotate {axis.toUpperCase()} (°)
                <input type="number" min="-360" max="360" step="1"
                  value={solidOptions["cavity_rotation_"+axis]}
                  onChange={event=>setSolidOptions(v=>({...v,["cavity_rotation_"+axis]:event.target.value}))}/>
              </label>)}
            </div>

          </>}
          {["drill","cut"].includes(solidDialog.kind) && <div className="slicerInsertionMode"
            role="group" aria-label="Mesh operation preview handles">
            {(solidDialog.kind==="cut" ? [["translate","Move cut plane"]] :
              [["translate","Move"],["scale","Scale radius"]]).map(([mode,label])=>
              <button type="button" key={mode} aria-pressed={insertionMode===mode}
                className={insertionMode===mode?"selected":""}
                onClick={()=>setInsertionMode(mode)}>{label}</button>)}
          </div>}
          {solidDialog.kind==="drill" && <div className="slicerSolidGrid">
            <label>Hole radius (mm)<input type="number" min="0.2" step="0.5"
              value={solidOptions.radius}
              onChange={event=>setSolidOptions(v=>({...v,radius:event.target.value}))}/></label>
            <label>Centre X (mm)<input type="number" step="0.5" value={solidOptions.x_mm}
              onChange={event=>setSolidOptions(v=>({...v,x_mm:event.target.value}))}/></label>
            <label>Centre Y (mm)<input type="number" step="0.5" value={solidOptions.y_mm}
              onChange={event=>setSolidOptions(v=>({...v,y_mm:event.target.value}))}/></label>
          </div>}
          {solidDialog.kind==="cut" && <>
            <label>Cut plane axis
              <select value={solidOptions.cutAxis} onChange={event=>{
                const axis=event.target.value;
                const target=sceneRef.current?.meshes.get(solidDialog.id);
                const box=target ? new THREE.Box3().setFromObject(target) : null;
                setSolidOptions(v=>({...v,cutAxis:axis,
                  cutHeight:box ? pretty((box.min[axis]+box.max[axis])/2) : v.cutHeight}));
              }}>
                <option value="z">Z · horizontal</option>
                <option value="x">X · vertical</option>
                <option value="y">Y · vertical</option>
              </select></label>
            <label>Cut plane position (mm)
              <input type="number" step="0.5" value={solidOptions.cutHeight}
                onChange={event=>setSolidOptions(v=>({...v,cutHeight:event.target.value}))}/></label>
            <label>Keep pieces
              <select value={solidOptions.keep} onChange={event=>setSolidOptions(v=>({...v,keep:event.target.value}))}>
                <option value="both">Both pieces</option><option value="top">Top only</option>
                <option value="bottom">Bottom only</option>
              </select></label>
          </>}
          {solidDialog.kind==="boolean" && <>
            <fieldset className="slicerBooleanOperands">
              <legend>Models to combine · {1+(solidOptions.booleanIds||[]).length} selected</legend>
              {objects.map((row,index)=>{
                const primary=row.instance_id===solidDialog.id;
                return <label key={row.instance_id}>
                  <input type="checkbox" checked={primary||(solidOptions.booleanIds||[]).includes(row.instance_id)}
                    disabled={primary}
                    aria-label={primary?"Primary model (always included)":"Include model "+(index+1)}
                    onChange={event=>setSolidOptions(v=>({...v,
                      booleanIds:event.target.checked?[...new Set([...(v.booleanIds||[]),row.instance_id])]:
                        (v.booleanIds||[]).filter(id=>id!==row.instance_id),
                    }))}/>
                  {index+1}. {sourceFiles.find(file=>String(file.id)===String(row.asset_id))?.name||"Model"}
                  {primary && <strong className="slicerBooleanPrimary">Primary</strong>}
                </label>;
              })}
            </fieldset>
            <label>Operation
              <select value={solidOptions.booleanMode}
                onChange={event=>setSolidOptions(v=>({...v,booleanMode:event.target.value}))}>
                <option value="union">Union · combine solids</option>
                <option value="difference">Difference · subtract second model</option>
                <option value="intersection">Intersection · common volume</option>
              </select></label>
          </>}

          {solidPreview && <div className="slicerSolidResult" role="status">
            <strong>{solidPreview.parts.some(part=>part.validationWarning)?"Geometry preview · needs repair":"Preview ready: "+solidPreview.parts.length+" solid"+(solidPreview.parts.length===1?"":"s")}</strong>
            {solidPreview.parts.map((p,i)=><span key={i}>{p.triangles.toLocaleString()} triangles ·
              {p.width.toFixed(1)} × {p.depth.toFixed(1)} × {p.height.toFixed(1)} mm</span>)}
          </div>}
          {solidPreview?.parts.some(part=>part.geometryAdvisory) && <p className="slicerPlateHint" role="status">Font geometry may need slicer repair.</p>}
          {solidPreview?.parts.some(part=>part.validationWarning) && <p className="slicerPlateHint" role="status">This mesh has open edges. Preview is available, but Apply is disabled until the geometry is repaired or the operation changes.</p>}
          {solidError && <p className="integrationError" role="alert">{solidError}</p>}
          <footer className="slicerAutoOrientModalActions">
            <button type="button" disabled={solidBusy} onClick={()=>{setSolidPreview(null);setSolidDialog(null);}}>Cancel</button>
            <span className="slicerSolidPreviewStatus" role="status">
              {solidBusy?"Updating preview…":solidPreview?"Preview up to date":"Preview updates automatically"}
            </span>
            <button type="button" disabled={!solidPreview||solidBusy||solidPreview.parts.some(part=>part.validationWarning)} onClick={applySolid}>
              {solidBusy?"Saving…":["modifier","negative"].includes(solidDialog.kind)?(solidDialog.editVolumeId?"Save ":"Add ")+(solidDialog.kind==="negative"?"negative volume":"modifier"):"Apply mesh edit"}</button>
          </footer>
        </section>
      </div>,meshInspectorHost
    )}
    {splitPreview && meshInspectorHost && createPortal(
      <div className="slicerAutoOrientModalBackdrop" role="presentation"
        style={{pointerEvents:"none"}}>
        <section className="slicerAutoOrientPanel slicerAutoOrientModal slicerSolidModal slicerViewportAnchoredModal"
          role="dialog" aria-modal="false" style={solidPanelStyle}
          aria-label="Split disconnected objects">
          <header className="slicerAutoOrientModalHeader">
            <div><h3>Split into objects</h3>
              <p className="slicerPlateHint">{splitPreview.name}</p></div>
            <button type="button" disabled={splitBusy} aria-label="Cancel split"
              onClick={() => setSplitPreview(null)}>✕</button>
          </header>
          <div className="slicerSplitParts" role="list" aria-label="Detected parts">
            {splitPreview.parts.map((part, i) => <div role="listitem" key={i}>
              <span className="slicerSplitSwatch" style={{ background: PALETTE[i % PALETTE.length] }} />
              <div><strong>Part {i + 1}</strong><small>{part.triangles.toLocaleString()} triangles ·
                {part.width.toFixed(1)} × {part.depth.toFixed(1)} × {part.height.toFixed(1)} mm</small></div>
            </div>)}
          </div>
          {splitError && <p role="alert" className="integrationError">{splitError}</p>}
          <footer className="slicerAutoOrientModalActions">
            <button type="button" disabled={splitBusy} onClick={() => setSplitPreview(null)}>Cancel</button>
            <button type="button" disabled={splitBusy} onClick={applySplit}>
              {splitBusy ? "Creating objects…" : "Split into " + splitPreview.parts.length + " objects"}
            </button>
          </footer>
        </section>
      </div>, meshInspectorHost
    )}
    {splitError && !splitPreview && <p role="alert" className="integrationError">{splitError}</p>}
    {autoOrientModalOpen && createPortal(
      <div className="slicerAutoOrientModalBackdrop" role="presentation"
        onMouseDown={event => { if (event.target === event.currentTarget) setAutoOrientModalOpen(false); }}>
        <section className="slicerAutoOrientPanel slicerAutoOrientModal" role="dialog" aria-modal="true"
          aria-label="Compare model orientations">
          <header className="slicerAutoOrientModalHeader">
            <div><h3>Compare orientations</h3>
            </div>
            <button type="button" onClick={() => setAutoOrientModalOpen(false)} aria-label="Close comparison">✕</button>
          </header>
          {autoOrientBusy && <p role="status">Comparing mesh orientations…</p>}
          {autoOrientAnalysis?.error && <p role="alert" className="integrationError">{autoOrientAnalysis.error}</p>}
          {autoOrientAnalysis?.choices?.[autoOrientGoal] && <>
            <p className="slicerPlateHint">{autoOrientAnalysis.faceSamples.toLocaleString()}
              {autoOrientAnalysis.approximate ? " sampled" : ""} mesh faces analysed.</p>
            <div className="slicerAutoOrientChoices" role="group" aria-label="Suggested orientations">
              {autoOrientAnalysis.choices[autoOrientGoal].slice(0, 3).map((option, rank) =>
                <button key={option.index} type="button"
                  className={autoOrientChoice === rank ? "isActive" : ""}
                  aria-pressed={autoOrientChoice === rank}
                  onMouseEnter={() => setAutoOrientChoice(rank)}
                  onFocus={() => setAutoOrientChoice(rank)}
                  onClick={() => setAutoOrientChoice(rank)}>
                  <strong>{rank === 0 ? "Recommended" : "Alternative " + rank}</strong>
                  <span>{option.label}</span>
                  <small>Height {option.metrics.height.toFixed(1)} mm</small>
                </button>)}
            </div>
            {(() => {
              const option = autoOrientAnalysis.choices[autoOrientGoal][autoOrientChoice];
              const metrics = option?.metrics, relative = option?.relative;
              if (!metrics || !relative) return null;
              return <>
                <dl className="slicerAutoOrientMetrics">
                  <div><dt>Print-time proxy</dt><dd>{orientationComparison(relative.time)}</dd></div>
                  <div><dt>Extra material proxy</dt><dd>{orientationComparison(relative.material)}</dd></div>
                  <div><dt>Support-risk proxy</dt><dd>{orientationComparison(relative.support)}</dd></div>
                  <div><dt>Failure-risk proxy</dt><dd>{orientationComparison(relative.failure)}</dd></div>
                  <div><dt>Bed-contact area estimate</dt><dd>{metrics.contactArea.toFixed(1)} mm²</dd></div>
                  <div><dt>Print height</dt><dd>{metrics.height.toFixed(1)} mm</dd></div>
                </dl>
              </>;
            })()}
          </>}
          <footer className="slicerAutoOrientModalActions">
            <button type="button" onClick={() => setAutoOrientModalOpen(false)}>Cancel</button>
            <button type="button" disabled={!canEdit || !autoOrientAnalysis?.choices?.[autoOrientGoal]?.[autoOrientChoice]}
              onClick={applyAutoOrientation}>Apply orientation</button>
          </footer>
        </section>
      </div>, document.body
    )}

    {objects.length > 0 && <div className="formGrid slicerPlateTransformFields">
      <label>X position (mm)
        <input data-slicer-field="x_mm" type="number" min={-10000} max={10000} step="0.5" value={chosen?.x_mm ?? 0}
          disabled={!canEdit} onChange={event => patch("x_mm", pretty(event.target.value))} />
      </label>
      <label>Y position (mm)
        <input type="number" min={-10000} max={10000} step="0.5" value={chosen?.y_mm ?? 0}
          disabled={!canEdit} onChange={event => patch("y_mm", pretty(event.target.value))} />
      </label>
      <label>Z centre (mm)
        <input data-slicer-field="z_mm" type="number" min={0} max={1000} step="0.5"
          value={pretty(Number(chosen?.z_mm || 0) + (selectedMeasurement?.height || 0) / 2)}
          disabled={!canEdit} onChange={event =>
            patch("z_mm", pretty(Number(event.target.value) - (selectedMeasurement?.height || 0) / 2))} />
      </label>
      <div className="slicerTransformFieldWithReset">
        <label htmlFor="slicer-model-rotation">Rotation around Z (degrees)</label>
        <div className="slicerTransformInputRow">
          <input id="slicer-model-rotation" data-slicer-field="rotation_deg" type="number"
            min={-360} max={360} step="5" value={chosen?.rotation_deg ?? 0}
            disabled={!canEdit} onChange={event => patch("rotation_deg", pretty(event.target.value))} />
          <button type="button" title="Reset rotation to the model's imported orientation"
            disabled={!canEdit || !chosen || Number(chosen.rotation_deg || 0) === 0}
            onClick={() => applySelectedTransform({ rotation_deg: 0 },
              "Resetting the rotation would overlap another model or leave the build plate.")}>
            Reset
          </button>
        </div>
      </div>
      <div className="slicerTransformFieldWithReset">
        <label htmlFor="slicer-model-uniform-scale">Uniform scale (%)</label>
        <div className="slicerTransformInputRow">
          <input id="slicer-model-uniform-scale" data-slicer-field="scale_percent" type="number"
            min={5} max={400} step="5" value={chosen?.scale_percent ?? 100}
            disabled={!canEdit} onChange={event => patch("scale_percent", pretty(event.target.value))} />
          <button type="button" title="Restore 100% scale for all three axes"
            disabled={!canEdit || !chosen ||
              (Number(chosen.scale_percent ?? 100) === 100 &&
               (chosen.scale_xyz_percent || [100, 100, 100]).every(axis => Number(axis) === 100))}
            onClick={() => applySelectedTransform({
              scale_percent: 100, scale_xyz_percent: [100, 100, 100],
            }, "Resetting the scale would overlap another model or leave the build plate.")}>
            Reset
          </button>
        </div>
      </div>
      <fieldset className="slicerAxisScaling full">
        <legend>Independent axis scaling (%)</legend>
        {["X", "Y", "Z"].map((axis, index) => <label key={axis}>
          {axis} axis
          <input data-slicer-field={index === 0 ? "scale_xyz_percent" : undefined} type="number" min={5} max={400} step="1"
            value={chosen?.scale_xyz_percent?.[index] ?? chosen?.scale_percent ?? 100}
            disabled={!canEdit}
            onChange={event => {
              const current = chosen?.scale_xyz_percent || [
                chosen?.scale_percent || 100, chosen?.scale_percent || 100, chosen?.scale_percent || 100,
              ];
              const next = [...current];
              next[index] = pretty(event.target.value);
              patch("scale_xyz_percent", next);
            }} />
        </label>)}
      </fieldset>
      <label>Preview/material colour
        <input type="color" value={chosen?.color || PALETTE[0]} disabled={!canEdit}
          onChange={event => { onManualColorChange?.(chosen.instance_id); patch("color", event.target.value); }} />
      </label>
      <div className="settingsActions slicerModelActions">
        <button type="button" disabled={!canEdit} onClick={() => patch("rotation_deg", ((chosen.rotation_deg + 90) % 360))}>Rotate 90°</button>
        <button data-slicer-action="center" type="button" disabled={!canEdit || !chosen}
          onClick={() => applySelectedTransform({ x_mm: 0, y_mm: 0 },
            "Cannot centre this model without overlapping another model or leaving the build plate.")}>
          Centre selected
        </button>
        <button type="button" disabled={!canEdit || !chosen}
          onClick={() => applySelectedTransform({
            rotation_deg: 0, rotation_xyz_deg: [0, 0], scale_percent: 100,
            scale_xyz_percent: [100, 100, 100],
          }, "Resetting the model would overlap another object or leave the plate.")}>
          Reset orientation / scale
        </button>
        <button data-slicer-action="arrange" type="button" disabled={!canEdit || !objects.length || uploadBusy}
          onClick={() => arrangeModels()}>Auto-arrange</button>
      </div>
    </div>}

        </div>
      </aside>
    </div>
    {footer && <div className="slicerPlateFooter">{footer}</div>}
  </section>;
}
