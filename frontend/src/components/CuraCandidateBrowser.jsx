import React, {useCallback, useEffect, useRef, useState} from "react";
import {apiFetch} from "../api";
import {checkedCuraNozzleOptions, curaNozzleLabel, curaNozzleFields, curaNozzleOptionsPath, curaNozzleRequest} from "./slicerCuraNozzle";
import {chooseCuraVersion, retainCuraMachineProfiles} from "./curaVersionSelection";

const BASE = "/api/printing/slicer/official-cura-profiles/";
const KINDS = ["printers", "instances", "materials"];

/**
 * Read-only view of version-bound official Cura resources.
 * This never selects a production engine, imports a profile or sends a slice.
 */
export default function CuraCandidateBrowser({refreshKey, preferredVersion, previewAllowed, previewSource, onPreview, onConfigurePlate,
  embedded = false}) {
  const [expanded, setExpanded] = useState(false);
  const open = embedded || expanded;
  const [versions, setVersions] = useState([]);
  const [version, setVersion] = useState("");
  const [kind, setKind] = useState("printers");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [items, setItems] = useState([]);
  const [resultContext, setResultContext] = useState(null);
  const [total, setTotal] = useState(0);
  const [nextPage, setNextPage] = useState(null);
  const [searchBusy, setBusy] = useState(false);
  const [inventoryBusy, setInventoryBusy] = useState(false);
  const busy = searchBusy || inventoryBusy;
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const [missingTexture, setMissingTexture] = useState(false);
  const [quality, setQuality] = useState(null);
  const [material, setMaterial] = useState(null);
  const [material2, setMaterial2] = useState(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [nozzleOptions, setNozzleOptions] = useState(null);
  const [nozzleChoice, setNozzleChoice] = useState(null);
  const [nozzleLookup, setNozzleLookup] = useState(null);
  const machineId = selected?.definition_id;
  const qualityPath = quality?.resource_path;
  const materialPath = material?.resource_path;
  const nozzleKey = JSON.stringify([version, machineId, qualityPath, materialPath]);
  const previewRequest = useRef(null);
  const searchGeneration = useRef(0);
  const searchRequest = useRef(null);
  useEffect(() => () => previewRequest.current?.abort(), []);

  const dual = selected?.native_extruder_trains === 2;
  const profilesChosen = previewAllowed && (selected?.native_extruder_trains === 1 || dual)
    && selected?.version === version && quality?.version === version && material?.version === version
    && (!dual || material2?.version === version);
  const currentOptions = nozzleOptions?.key === nozzleKey ? nozzleOptions.choices : [];
  const catalogueOptions = nozzleOptions?.key === nozzleKey ? (nozzleOptions.catalogue || []) : [];
  const nozzleLabel = option => curaNozzleLabel(option, [...currentOptions, ...catalogueOptions]);
  const selectedNozzlePath = nozzleChoice?.key === nozzleKey ? nozzleChoice.path : "";
  const chosenNozzle = currentOptions.find(item => item.variant_path === selectedNozzlePath);
  const nozzleUnavailable = !!selectedNozzlePath && !chosenNozzle;
  const canPreview = profilesChosen && !dual && !selectedNozzlePath && onPreview && previewSource?.id;

  useEffect(() => {
    setNozzleLookup(null);
    setNozzleChoice(null);
  }, [open, nozzleKey]);


  useEffect(() => {
    setNozzleOptions(null);
    if (!open || !profilesChosen || dual || inventoryBusy || !onConfigurePlate ||
        nozzleLookup?.key !== nozzleKey) return undefined;
    const controller = new AbortController();
    const identity = {version, machine: machineId};
    const recipe = {...identity, quality: qualityPath, material: materialPath};
    apiFetch("/api/printing/slicer/cura-preview/placement/", {
      method: "POST", signal: controller.signal, body: identity,
    }).then(async placement => {
      const receipt = placement.source_receipt;
      if (controller.signal.aborted) return;
      if (placement.engine !== "cura" || placement.preview_only !== true ||
          placement.version !== version || placement.machine !== machineId ||
          !/^[a-f0-9]{64}$/.test(receipt || "") || placement.bed?.offline_queue_available !== true) {
        throw new Error("Cura nozzle options need the exact installed source.");
      }
      const result = await apiFetch(curaNozzleOptionsPath, {
        method: "POST", signal: controller.signal, body: curaNozzleRequest(recipe, receipt),
      });
      if (!controller.signal.aborted) {
        setNozzleOptions({key: nozzleKey, receipt, choices: checkedCuraNozzleOptions(result, recipe, receipt),
          catalogue: result.catalogue_nozzle_options || []});
      }
    }).catch(() => {
      // Optional signed variants must not break the legacy profile recipe.
      if (!controller.signal.aborted) setNozzleOptions({key: nozzleKey, choices: [], failed: true});
    });
    return () => controller.abort();
  }, [open, profilesChosen, dual, inventoryBusy, !!onConfigurePlate, nozzleLookup, nozzleKey]);

  useEffect(() => {
    if (!previewAllowed) previewRequest.current?.abort();
  }, [previewAllowed]);


  useEffect(() => {
    if (!open) return undefined;
    let active = true;
    const inventoryRequest = new AbortController();
    searchGeneration.current += 1;
    searchRequest.current?.abort();
    setBusy(false);
    setInventoryBusy(true);
    previewRequest.current?.abort();
    // Keep profile choices until inventory resolution changes the qualified version.
    // The version effect below clears them on removal, failure or version switch.
    setItems([]);
    setResultContext(null);
    setTotal(0);
    setNextPage(null);
    apiFetch(BASE + "?action=versions", {signal: inventoryRequest.signal})
      .then(result => {
        if (!active) return;
        const candidates = (result.versions || []).filter(
          item => item.status === "baseline_qualified" && item.candidate_only === true,
        );
        setVersions(candidates);
        setVersion(previous => chooseCuraVersion(candidates, preferredVersion, previous));
        setError("");
      })
      .catch(() => {
        if (active) {
          setVersions([]);
          setVersion("");
          setError("The verified Cura candidate catalogue is unavailable.");
        }
      })
      .finally(() => { if (active) setInventoryBusy(false); });
    return () => {
      active = false;
      inventoryRequest.abort();
      searchGeneration.current += 1;
      searchRequest.current?.abort();
      previewRequest.current?.abort();
    };
  }, [open, refreshKey, preferredVersion]);

  const search = useCallback(async (requestedPage = 1, value = query) => {
    if (!version || inventoryBusy || !KINDS.includes(kind)) return;
    const generation = ++searchGeneration.current;
    searchRequest.current?.abort();
    const controller = new AbortController();
    searchRequest.current = controller;
    setBusy(true);
    setError("");
    try {
      const params = new URLSearchParams({
        version, kind, q: value, page: String(requestedPage),
      });
      const result = await apiFetch(BASE + "?" + params, {signal: controller.signal});
      if (controller.signal.aborted || generation !== searchGeneration.current) return;
      if (result.engine !== "cura" || result.engine_version !== version
          || result.kind !== kind || result.status !== "preview_only"
          || result.execution_available !== false || !Array.isArray(result.items)) {
        throw new Error("Unexpected Cura catalogue response.");
      }
      setItems(result.items);
      setResultContext({version, kind, query: value});
      setTotal(result.total);
      setPage(requestedPage);
      setNextPage(result.next_page);
    } catch {
      if (controller.signal.aborted || generation !== searchGeneration.current) return;
      setItems([]);
      setResultContext(null);
      setTotal(0);
      setNextPage(null);
      setError("Official Cura profile candidates could not be inspected.");
    } finally {
      if (searchRequest.current === controller) searchRequest.current = null;
      if (generation === searchGeneration.current) setBusy(false);
    }
  }, [kind, query, version, inventoryBusy]);

  useEffect(() => {
    searchGeneration.current += 1;
    searchRequest.current?.abort();
    setBusy(false);
    setItems([]);
    setResultContext(null);
    setTotal(0);
    setNextPage(null);
    setPage(1);
  }, [version, kind]);

  useEffect(() => {
    previewRequest.current?.abort();
    setPreviewBusy(false);
    setSelected(null);
    setQuality(null);
    setMaterial(null);
    setMaterial2(null);
    setMissingTexture(false);
  }, [version]);

  async function showPreview(preparePlate = false) {
    if (!(preparePlate ? profilesChosen && onConfigurePlate && !nozzleUnavailable : canPreview) ||
        busy || previewRequest.current) return;
    const controller = new AbortController();
    previewRequest.current = controller;
    setPreviewBusy(true);
    setError("");
    try {
      const identity = {version, machine: selected.definition_id};
      const selection = {...identity, quality: quality.resource_path, material: material.resource_path,
        ...(dual ? {material_2: material2.resource_path} : {})};
      if (preparePlate) {
        const result = await apiFetch("/api/printing/slicer/cura-preview/placement/", {
          method: "POST", signal: controller.signal, body: identity,
        });
        if (result.engine !== "cura" || result.preview_only !== true
            || result.version !== version || result.machine !== selected.definition_id
            || !/^[a-f0-9]{64}$/.test(result.source_receipt || "")
            || (result.bed?.tools ?? 1) !== (dual ? 2 : 1)
            || !Array.isArray(result.bed?.size_mm) || result.bed.size_mm.length !== 2) {
          throw new Error("Could not verify Cura’s build volume.");
        }
        if (chosenNozzle && (result.source_receipt !== nozzleOptions.receipt || result.bed.offline_queue_available !== true)) {
          throw new Error("The signed Cura nozzle source changed. Choose the profiles again.");
        }
        if (!controller.signal.aborted) onConfigurePlate({
          ...selection, ...(chosenNozzle ? {...curaNozzleFields(chosenNozzle), nozzle: chosenNozzle.nozzle} : {}),
          bed: result.bed, sourceReceipt: result.source_receipt, printerLabel: selected.name,
          qualityLabel: quality.name || quality.resource_path,
          materialLabel: material.name || material.resource_path,
          material2Label: dual ? material2.name || material2.resource_path : null,
        });
        return;
      }
      const result = await apiFetch("/api/printing/slicer/cura-preview/", {
        method: "POST", signal: controller.signal, body: {asset_id: previewSource.id, ...selection},
      });
      if (result.engine !== "cura" || result.preview_only !== true
          || !Array.isArray(result.preview?.segments)) {
        throw new Error("Unexpected Cura preview response.");
      }
      if (!controller.signal.aborted) onPreview(result.preview);
    } catch (error) {
      if (!controller.signal.aborted) setError(error.message || "Could not make the Cura preview.");
    } finally {
      if (previewRequest.current === controller) {
        previewRequest.current = null;
        setPreviewBusy(false);
      }
    }
  }


  const view = item => {
    if (kind !== "printers") return;
    if (!retainCuraMachineProfiles(selected, item)) {
      // Quality and material compatibility must be reconsidered for the new machine.
      setQuality(null);
      setMaterial(null);
      setMaterial2(null);
    }
    setSelected(item);
    setMissingTexture(false);
  };

  return <div className="slicerEngineManagerControls" style={{marginTop:"0.75rem"}}>
    {!embedded && <button type="button" className="secondary" aria-expanded={open}
      onClick={() => setExpanded(old => !old)}>
      {open ? "Hide Cura candidate profiles" : "Browse official Cura candidate profiles"}
    </button>}
    {open && <div style={{marginTop:"0.65rem",display:"grid",gap:"0.55rem"}}>
      <small role="status">Choose official signed profiles for this plate. Printer submission is not enabled.</small>
      {error && <small role="alert">{error}</small>}
      {!error && !busy && !versions.length &&
        <small>No qualified Cura runtime versions are staged on this server.</small>}
      {!!versions.length && <form onSubmit={event => {event.preventDefault();search(1);}}
        style={{display:"grid",gap:"0.5rem"}}>
        <label>Qualified candidate version
          <select value={version} disabled={busy || previewBusy} onChange={e => setVersion(e.target.value)}>
            <option value="">Choose an installed version</option>
            {versions.map(item => <option key={item.version} value={item.version}>{item.version}</option>)}
          </select>
        </label>
        <label>Profile category
          <select value={kind} disabled={busy || previewBusy} onChange={e => setKind(e.target.value)}>
            <option value="printers">Printers</option>
            <option value="instances">Qualities and variants</option>
            <option value="materials">Filaments and materials</option>
          </select>
        </label>
        <label>Search official resources
          <input maxLength={100} value={query} onChange={e => setQuery(e.target.value)}
            placeholder="Manufacturer, model or native resource"/>
        </label>
        <button disabled={!version || busy || previewBusy} type="submit">{busy ? "Searching…" : "Search candidates"}</button>
      </form>}
      {resultContext?.version === version && resultContext?.kind === kind && <div>
        <small role="status">{total} matching official candidate{total===1?"":"s"} · page {page}</small>
        {!items.length && <small role="status">{total ? "No candidates on this page. Return to a previous page or search again." : "No matching official candidates."}</small>}
        <ul style={{maxHeight:"17rem",overflowY:"auto",paddingLeft:"1.25rem"}}>
          {items.map(item => {
            const key = item.definition_id || item.resource_path;
            return <li key={key}>
              {kind==="printers"
                ? <button type="button" className="secondary" disabled={busy || previewBusy}
                    onClick={() => view(item)}>
                    {item.name} · {item.manufacturer}
                  </button>
                : <>
                    <code>{item.resource_path}</code>
                    {previewAllowed && kind === "instances" && item.resource_path?.startsWith("quality/") &&
                      <button type="button" className="secondary" disabled={busy || previewBusy}
                        onClick={() => setQuality(item)}>Use as preview quality</button>}
                    {previewAllowed && kind === "materials" && item.resource_path?.startsWith("materials/") &&
                      <button type="button" className="secondary" disabled={busy || previewBusy}
                        onClick={() => setMaterial(item)}>{dual ? "Use for Cura T0" : "Use as preview material"}</button>}
                    {previewAllowed && dual && kind === "materials" && item.resource_path?.startsWith("materials/") &&
                      <button type="button" className="secondary" disabled={busy || previewBusy}
                        onClick={() => setMaterial2(item)}>Use for Cura T1</button>}
                  </>}
            </li>;
          })}
        </ul>
        <div style={{display:"flex",gap:"0.5rem"}}>
          <button type="button" className="secondary" disabled={busy || previewBusy || page===1}
            onClick={() => search(page-1, resultContext.query)}>Previous</button>
          <button type="button" className="secondary" disabled={busy || previewBusy || !nextPage}
            onClick={() => search(nextPage, resultContext.query)}>Next</button>
        </div>
      </div>}
      {previewAllowed && version && <div style={{display:"grid",gap:"0.4rem"}}>
        <strong>Staging: Cura slice preview</strong>
        <small>Use the prepared plate to keep model placement, rotation and scale. Both modes are preview only.</small>
        <small>Model: {previewSource?.name || "Put one saved STL on the active plate."}</small>
        <small>Printer: {selected?.name || "Choose an official printer above."}</small>
        <small>Quality: {quality?.resource_path || "Choose a global quality under Qualities and variants."}</small>
        <small>{dual ? "T0 material:" : "Material:"} {material?.resource_path || "Choose a material under Filaments and materials."}</small>
        {dual && <div style={{display:"flex",alignItems:"center",gap:"0.5rem",flexWrap:"wrap"}}>
          <small>T1 material: {material2?.resource_path || "Choose a signed material for T1."}</small>
          {material?.version === version && <button type="button" className="secondary"
            disabled={busy || previewBusy || material2?.resource_path === material.resource_path}
            onClick={() => setMaterial2(material)}>Use T0 material profile for T1</button>}
        </div>}
        {profilesChosen && !dual && onConfigurePlate && <div>
          <button type="button" className="secondary" disabled={busy || previewBusy}
            onClick={() => setNozzleLookup({key: nozzleKey})}>Find signed Cura nozzles</button>
          {nozzleLookup?.key === nozzleKey && (nozzleOptions?.key !== nozzleKey
            ? <small role="status"> Checking the installed signed profiles…</small>
            : !currentOptions.length && !catalogueOptions.length && <small role="status">{nozzleOptions.failed
              ? " Could not verify nozzle options. The existing default profile is still available."
              : " No explicit signed nozzle and tool-quality matches were found for these profiles."}</small>)}
        </div>}
        {catalogueOptions.length > 0 && <small role="status">
          The Cura catalogue recognises {catalogueOptions.map(nozzleLabel).join(", ")}
          {" for these profiles, but MakerVault cannot slice those options yet."}
        </small>}
        {(currentOptions.length > 0 || catalogueOptions.length > 0 || nozzleUnavailable) && <label>Signed Cura nozzle
          <select value={selectedNozzlePath} disabled={busy || previewBusy}
            onChange={event => setNozzleChoice({key: nozzleKey, path: event.target.value})}>
            <option value="">Use the existing default nozzle profile</option>
            {nozzleUnavailable && <option value={selectedNozzlePath} disabled>Selected nozzle is no longer verified</option>}
            {currentOptions.map(option => <option key={option.variant_path} value={option.variant_path}>
              {nozzleLabel(option)}
            </option>)}
            {catalogueOptions.map(option => <option key={option.variant_path} value={option.variant_path} disabled>
              {nozzleLabel(option)} (catalogue only)
            </option>)}
          </select>
        </label>}
        {chosenNozzle && <small>Use the prepared plate to preview or slice with this nozzle.</small>}
        {onConfigurePlate && <button type="button" disabled={!profilesChosen || nozzleUnavailable || busy || previewBusy}
          onClick={() => showPreview(true)}>Use Cura for prepared plate</button>}
        {!dual && <button type="button" className="secondary" disabled={!canPreview || busy || previewBusy}
          onClick={() => showPreview(false)}>
          {previewBusy ? "Preparing preview…" : "Preview original STL only"}
        </button>}
      </div>}
      {selected && kind==="printers" && <div style={{display:"grid",gap:"0.4rem"}}>
        <strong>{selected.name}</strong>
        <small>{selected.manufacturer} · {selected.native_extruder_trains} native extruder train(s)</small>
        {!missingTexture
          ? <img
              key={version+":"+selected.definition_id}
              src={"/api/printing/slicer/official-cura-artwork/?" +
                new URLSearchParams({version,machine:selected.definition_id})}
              alt={"Official Cura build-plate artwork for "+selected.name}
              style={{width:"100%",maxWidth:"220px",height:"auto",objectFit:"contain"}}
              onError={() => setMissingTexture(true)}/>
          : <small>Official image unavailable; MakerVault's procedural plate remains the fallback.</small>}
      </div>}
    </div>}
  </div>;
}
