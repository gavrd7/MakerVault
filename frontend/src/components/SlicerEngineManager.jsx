import React, {useCallback, useEffect, useMemo, useRef, useState} from "react";
import {apiFetch} from "../api";
import {GitHubTokenSettings} from "./GitHubTokenSettings";
import {SlicerEngineLogo} from "./SlicerEngineChoices";
import CuraCandidateBrowser from "./CuraCandidateBrowser";
import {isQualifiedCuraVersion} from "./curaVersionSelection";

const TERMINAL = new Set(["completed", "failed", "cancelled"]);

function EngineReleasePicker({engine, releases, installedVersions, installed, disabled, onRequest}) {
  const [selection,setSelection] = useState("");
  const available = useMemo(()=>{
    const options = [];
    const seen = new Set();
    for (const row of installedVersions) {
      if (!row || typeof row.version !== "string" || seen.has("local:"+row.version)) continue;
      seen.add("local:"+row.version);
      options.push({id:"local:"+row.version,version:row.version,local:true,digest:"",
        source:row.source||"installed",provider:row.provider,active:!!row.active});
    }
    for (const row of releases) {
      if (!row || typeof row.version !== "string" || typeof row.bundle_sha256 !== "string") continue;
      const id="release:"+row.bundle_sha256;
      if (seen.has(id)) continue;
      seen.add(id);
      options.push({id,version:row.version,local:false,digest:row.bundle_sha256,
        source:row.source||"official",provider:row.provider,active:false});
    }
    if (installed && engine.installed_version && !seen.has("local:"+engine.installed_version)) {
      options.push({id:"local:"+engine.installed_version,version:engine.installed_version,
        local:true,digest:"",source:"installed",active:true});
    }
    return options.sort((a,b)=>b.version.localeCompare(a.version,undefined,{numeric:true}) ||
      Number(b.local)-Number(a.local) ||
      Number(b.source==="official-anycubic-apt")-Number(a.source==="official-anycubic-apt"));
  },[installedVersions,releases,installed,engine.installed_version]);
  const activeVersion = engine.installed_version || installedVersions.find(row=>row.active)?.version;
  const chosen = available.find(row=>row.id===selection) ||
    available.find(row=>row.local && row.version===activeVersion) || available[0];

  if (!chosen) return engine.key === "anycubicslicernext"
    ? <small role="status">No approved Anycubic Linux release is currently available. Official packages are preferred; independently reviewed community AppImages can be offered if available. <a href="https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/issues/21" target="_blank" rel="noopener noreferrer">Publisher repository issue</a></small>
    : <small>Installation package not yet available.</small>;
  const current = installed && chosen.local && chosen.version === activeVersion;
  const sameVersionInstalled = !chosen.local && installedVersions.some(row=>row.version===chosen.version);
  const sourceLabel = row => {
    const origin = row.source==="community-anycubic-appimage"
      ? "community: "+(row.provider||"reviewed")
      : row.source==="official-anycubic-apt" ? "official Anycubic" : "official release";
    return row.local ? (row.source && row.source!=="installed" ? "installed · "+origin : "installed") : origin;
  };
  const canSelect = available.length>1 || !current;
  return <div className="slicerEngineManagerControls" style={{display:"flex",flexDirection:"column",gap:"0.5rem"}}>
    <label className="slicerEngineManagerRelease"
      style={{display:"flex",alignItems:"center",gap:"0.5rem",minWidth:0}}>
      <span>Version</span>
      <select aria-label={engine.label+" version"} value={chosen.id}
        onChange={event=>setSelection(event.target.value)}
        disabled={disabled || !canSelect}
        style={{flex:"1 1 auto",minWidth:0,width:"100%"}}>
        {available.map(row=><option key={row.id} value={row.id}>
          {row.version} ({sourceLabel(row)}){row.local && activeVersion===row.version ? " — active" : ""}
        </option>)}
      </select>
    </label>
    <div className="slicerEngineManagerActions"
      style={{display:"grid",gridTemplateColumns:installed?"1fr 1fr":"1fr",gap:"0.5rem",minWidth:0}}>
      {!current ? <button type="button" disabled={disabled || sameVersionInstalled}
        title={sameVersionInstalled ? "Remove the existing installation of this version before changing its distribution source." : undefined}
        onClick={()=>onRequest(engine.key, chosen.version,
          chosen.local ? "activate" : installed ? "update" : "install",chosen.digest,chosen.source)}>
        {chosen.local ? "Switch" : installed ? "Install version" : "Install"}
      </button> : installed ? <span aria-hidden="true"/> : null}
      {installed && <button type="button" disabled={disabled} className="secondary"
        onClick={()=>onRequest(engine.key,"all","uninstall","")}>
        Uninstall
      </button>}
    </div>
    {sameVersionInstalled && <small role="status">This application version is already installed. In-place replacement is blocked; remove it before installing a different distribution of the same version.</small>}
  </div>;
}

function CuraPreviewDownload({available, disabled, onRequest, installedVersions = []}) {
  const [version, setVersion] = useState("");
  const [releases, setReleases] = useState([]);
  const [loading, setLoading] = useState(false);
  const [catalogueError, setCatalogueError] = useState("");
  const valid = /^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$/.test(version);
  const alreadyQualified = isQualifiedCuraVersion(installedVersions, version);
  async function loadReleases() {
    setLoading(true);
    setCatalogueError("");
    try {
      const result = await apiFetch("/api/printing/slicer/engines/operations/?catalogue=cura-preview");
      const choices = Array.isArray(result.versions) ? result.versions : [];
      setReleases(choices);
      if (!choices.length) setCatalogueError("No recent stable signed Linux releases were found.");
    } catch {
      setCatalogueError("Could not load recent releases. You can still enter an exact version.");
    } finally {
      setLoading(false);
    }
  }
  if (!available) return <small>Production Cura is not available yet.</small>;
  return <form className="slicerEngineManagerControls"
    onSubmit={event=>{event.preventDefault(); if (valid && !disabled && !alreadyQualified) onRequest("cura",version,installedVersions.length ? "update" : "install","0".repeat(64));}}>
    <button type="button" className="secondary" disabled={disabled || loading} onClick={loadReleases}>
      {loading ? "Checking official Cura releases…" : "Find official Cura releases"}
    </button>
    {releases.length > 0 && <label>Recent Cura releases
      <select value={releases.includes(version) ? version : ""}
        onChange={event=>setVersion(event.target.value)} disabled={disabled}>
        <option value="">Choose a release</option>
        {releases.map(candidate=><option value={candidate} key={candidate}>{candidate}</option>)}
      </select>
    </label>}
    {catalogueError && <small role="status">{catalogueError}</small>}
    <label>
      Official Cura preview version
      <input value={version} maxLength={11} placeholder="e.g. 5.14.0" disabled={disabled}
        onChange={event=>setVersion(event.target.value.trim())}/>
    </label>
    <button type="submit" disabled={disabled || !valid || alreadyQualified}>Download signed preview</button>
    {alreadyQualified && <small role="status">This signed version is already installed. Select it below instead of downloading it again.</small>}
    <small>Downloads only Cura. Other engines stay unchanged. Installing a candidate does not itself enable slicing or printer submission.</small>
  </form>;
}

export default function SlicerEngineManager({engines = [], onChanged, curaPreviewSource, onCuraPreview, onConfigureCuraPlate}) {
  const [state,setState] = useState(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [refreshError,setRefreshError] = useState("");
  const [notice,setNotice] = useState("");
  const lastInstalledSnapshot = useRef(null);
  const refreshing = useRef(null);
  const onChangedRef = useRef(onChanged);
  useEffect(()=>{onChangedRef.current = onChanged;},[onChanged]);

  const refresh=useCallback(async(force=false)=>{
    if (refreshing.current) {
      if (!force) return refreshing.current;
      await refreshing.current;
      return refresh();
    }
    const pending = (async()=>{
      try {
        const result=await apiFetch("/api/printing/slicer/engines/operations/");
        setState(result);
        setRefreshError("");
        return result;
      } catch(e){setRefreshError(e.message); return null;}
    })();
    refreshing.current = pending;
    try { return await pending; }
    finally { if (refreshing.current === pending) refreshing.current = null; }
  },[]);
  useEffect(()=>{
    let stopped = false;
    let timer;
    const poll = async()=>{
      const result = await refresh();
      if (stopped) return;
      if (result?.host_updater_connected) {
        const current = JSON.stringify({
          installed: result.installed_versions || {},
          cura: result.cura_preview_versions || [],
          selected: result.cura_preview_selected_version || null,
        });
        if (lastInstalledSnapshot.current !== null && current !== lastInstalledSnapshot.current)
          onChangedRef.current?.();
        lastInstalledSnapshot.current = current;
      }
      // Avoid overlapping requests and slow idle polling.
      const active = (result?.operations || []).some(row=>!TERMINAL.has(row.status));
      timer = window.setTimeout(poll, active ? 2500 : 10000);
    };
    poll();
    return ()=>{stopped=true; window.clearTimeout(timer);};
  },[refresh]);

  const operation=(state?.operations||[]).find(row=>!TERMINAL.has(row.status));
  const lastOperation=(state?.operations||[])[0];
  const releases=state?.approved_releases||[];
  const canManage=state?.can_manage === true;
  const canOperate=!!state?.host_updater_connected && !refreshError && !busy && !operation && canManage;

  const request=async(engine,version,action,digest,source)=>{
    const curaPreview = engine === "cura" && ["install", "update"].includes(action);
    const curaSelect = engine === "cura" && ["activate", "rollback"].includes(action);
    if(!canOperate || (curaPreview ? !state?.cura_preview_install_available : curaSelect ? !state?.cura_preview_can_select : (action!=="activate" && action!=="uninstall" && !state?.installation_available)))return;
    const label=engines.find(row=>row.key===engine)?.label||engine;
    const question=curaPreview
      ? "Download and check the signed Cura "+version+" preview? This will not enable production slicing or change other engines."
      : curaSelect
      ? "Select signed Cura "+version+" for preview? This does not enable production slicing."
      : action==="uninstall"
      ? "Uninstall "+label+" and all its stored engine versions? Existing G-code and MakerVault data will remain. This cannot be undone without reinstalling."
      : action==="activate"
        ? "Switch "+label+" to the already installed version "+version+"? Active slicing jobs must finish first."
        : action==="update"
          ? "Install "+label+" "+version+" from "+
            (source==="community-anycubic-appimage" ? "a reviewed community source" : "the approved distribution")+
            " alongside the current version? Your active version stays selected until you explicitly switch. Existing jobs and versions are preserved."
          : "Install "+label+" "+version+"? MakerVault will verify the "+
            (source==="community-anycubic-appimage" ? "reviewed community archive and native compatibility." : "official download and compatibility.");
    if(!window.confirm(question))return;
    setBusy(true);setError("");setNotice("");
    try {
      const result=await apiFetch("/api/printing/slicer/engines/operations/",{
        method:"POST",body:{
          engine,version,action,
          release_sha256:curaSelect||action==="uninstall"||action==="activate"?"0".repeat(64):digest,
        },
      });
      setNotice(curaSelect ? "Cura preview "+result.selection.version+" selected." : label+" "+action+" requested.");
      await refresh(true);
      onChanged?.();
    } catch(e){
      setError(e.message);
      // A lost acknowledgement can still mean the installer accepted the operation.
      await refresh(true);
    }
    finally{setBusy(false);}
  };

  const [curaRefresh, setCuraRefresh] = useState(0);
  const changeCuraRemoval = async (version, action) => {
    if (busy || !canOperate) return;
    if (action === "remove" && !window.confirm("Remove Cura "+version+"? Saved G-code and drafts remain; slicing those drafts requires the original runtime or explicit reconfiguration.")) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await apiFetch("/api/printing/slicer/engines/operations/", {method:"POST", body:{engine:"cura",version,action,release_sha256:"0".repeat(64)}});
      setNotice("Cura "+version+": "+result.status);
    } catch(e) { setError(e.message); }
    finally { await refresh(true); setCuraRefresh(value=>value+1); setBusy(false); onChanged?.(); }
  };

  return <section className="slicerEngineManager" aria-label="Engine installations and updates">
    <div className="slicerEngineManagerHeading">
      <div>
        <h4>Installed engines and versions</h4>
        <p>Install, change versions or uninstall individual engines. An update installs alongside the active version; switch to it separately after its compatibility checks are reviewed.</p>
      </div>
      <button type="button" onClick={()=>{setError(""); refresh(true);}} disabled={busy}>Refresh</button>
    </div>
    {!canManage && <p role="status">Engine changes are restricted by this instance’s administrator.</p>}
    {error && <p role="alert" className="integrationError">{error}</p>}
    {refreshError && <p role="alert" className="integrationError">Engine status unavailable: {refreshError}. Refresh before making changes.</p>}
    {notice && <p role="status">{notice}</p>}
    {!operation && lastOperation?.status==="failed" &&
      <p role="alert" className="integrationError">
        {lastOperation.engine} {lastOperation.version} {lastOperation.action} failed: {lastOperation.message || "Check installer status."}
      </p>}
    {!operation && lastOperation?.status==="completed" &&
      <p role="status">{lastOperation.engine} {lastOperation.version}: {lastOperation.message || "Engine operation complete."}</p>}
    <div className="slicerEngineManagerList">
      {engines.map(engine=>{
        const approved=releases.filter(row=>row.engine===engine.key);
        const versions=state?.installed_versions?.[engine.key]||[];
        const installed=engine.available===true || engine.status==="validated" || versions.some(row=>row.active);
        const curaQualified = (state?.cura_preview_versions || []).filter(row=>row.status === "baseline_qualified" && row.candidate_only === true);
        const matching=(state?.operations||[]).find(item=>item.engine===engine.key && !TERMINAL.has(item.status));
        return <article key={engine.key} className="slicerEngineManagerCard">
          <div className="slicerEngineManagerIdentity">
            <SlicerEngineLogo engine={engine.key} label={engine.label} size="small"/>
            <div><strong>{engine.label}</strong>
              <small>{refreshError ? "Installation status unavailable"
                : engine.key === "cura" && curaQualified.length ? `${curaQualified.length} qualified preview version${curaQualified.length === 1 ? "" : "s"} installed`
                : installed
                ? "Installed · "+(engine.installed_version||versions.find(row=>row.active)?.version||"Current")
                : !state?.host_updater_connected || engine.status === "unknown" ? "Installation status unavailable" : "Not installed"}</small>
            </div>
          </div>
          {matching && <div role="status" className="slicerEngineManagerRelease">
            <strong>{matching.action} · {matching.status} · {matching.progress}%</strong>
            <small>{matching.message}</small>
          </div>}
          {engine.key === "cura" ? <>
            <CuraPreviewDownload available={state?.cura_preview_install_available}
              disabled={!canOperate} onRequest={request} installedVersions={state?.cura_preview_versions || []}/>
            {state?.cura_preview_can_select && <div className="slicerEngineManagerControls">
              <small>Selected preview: {state.cura_preview_selected_version || "None"}</small>
              {(state.cura_preview_versions || []).map(row => <div key={row.version}>
                <span>{row.version} · {row.status === "baseline_qualified" ? "Qualified preview" : "Invalid"}</span>
                <button type="button" disabled={!canOperate || row.status !== "baseline_qualified" || row.version === state.cura_preview_selected_version}
                  onClick={()=>request("cura",row.version,"activate","0".repeat(64))}>
                  {row.version === state.cura_preview_selected_version ? "Selected" : "Select preview"}
                </button>
                {state.cura_removal_enabled && <button type="button" disabled={!canOperate || row.status !== "baseline_qualified" || (state.cura_pending_removals || []).includes(row.version)} onClick={()=>changeCuraRemoval(row.version,"remove")}>Remove version</button>}
              </div>)}
              <small>Select an older installed version to roll back the preview selection. Existing explicit plate recipes are unchanged.</small>
            </div>}
            {(state?.cura_pending_removals || []).map(version=><div key={version} role="status">Cura {version}: removal pending <button type="button" disabled={!canOperate} onClick={()=>changeCuraRemoval(version,"reconcile")}>Check removal status</button></div>)}
            <CuraCandidateBrowser key={curaRefresh} preferredVersion={state?.cura_preview_selected_version}
              previewAllowed={!refreshError && state?.host_updater_connected === true && state?.cura_preview_slice_allowed === true}
              previewSource={curaPreviewSource} onPreview={onCuraPreview} onConfigurePlate={onConfigureCuraPlate}
              refreshKey={JSON.stringify([state?.cura_preview_versions || [], lastOperation?.engine === "cura" && lastOperation?.status === "completed" ? lastOperation.id : null])}/>
          </> : <EngineReleasePicker engine={engine} releases={approved} installedVersions={versions}
            installed={installed} disabled={!canOperate} onRequest={request}/>}
        </article>;
      })}
    </div>
    <div className="slicerEngineManagerStatus">
      <h4>Installation service</h4>
      <p>{state?.host_updater_connected
        ? "Installer connected."
        : !state ? "Checking installation service…"
        : state.installer_configured ? "Installer unreachable. Check service connectivity; installed engines have not been removed."
        : "Installer not configured on this server."}</p>
      {state?.catalogue_status === "refreshing" && <p role="status">Checking official and reviewed community releases… approved packages will appear as available.</p>}
      {state?.github_retry_at && <p role="status">GitHub API rate limit reached. Previously verified releases remain usable. MakerVault will retry automatically after {new Date(state.github_retry_at * 1000).toLocaleTimeString()}.</p>}
      {!state?.github_retry_at && state?.catalogue_status === "unavailable" && <p role="alert">Release catalogue temporarily unavailable. Existing installed versions remain accessible.</p>}
      {state?.catalogue_status === "empty" && <p role="status">No release packages returned. Check upstream availability or retry later.</p>}
      {state?.can_manage_github_token && <GitHubTokenSettings state={state} onChanged={refresh} />}
      {operation && <p role="status"><strong>{operation.engine} {operation.version}</strong> ·
        {" "+operation.action+" · "+operation.status+" · "+operation.progress+"%"}
        {operation.message && " · "+operation.message}</p>}
      {state?.operations?.length>0 && <details>
        <summary>Recent engine operations</summary>
        <ul>{state.operations.slice(0,10).map(item=><li key={item.id}>
          {item.engine} {item.version} · {item.action} · {item.status}
          {item.status==="failed" && item.message ? " · "+item.message : ""}
        </li>)}</ul>
      </details>}
      <small>Engine changes do not start printer jobs. Your models and existing G-code remain untouched.</small>
    </div>
  </section>;
}
