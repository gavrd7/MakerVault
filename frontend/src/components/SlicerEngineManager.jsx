import React, {useCallback, useEffect, useMemo, useRef, useState} from "react";
import {engineOperationsUrl, engineRequest, engineStatusUrl} from "../slicerEngineRequests";
import {GitHubTokenSettings} from "./GitHubTokenSettings";
import {SlicerEngineLogo} from "./SlicerEngineChoices";

const TERMINAL = new Set(["completed", "failed", "cancelled"]);
const SIGNED_VERSION = /^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$/;

function EngineReleasePicker({engine, releases, installedVersions, installed, disabled, onRequest,
  emptyMessage, removeVersion, removalAvailable = true, pendingRemovals = []}) {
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
      // Cura has only one official distribution per version. An installed copy
      // switches in place rather than presenting a second, non-installable row.
      if (row.source === "official-cura-signed" && seen.has("local:"+row.version)) continue;
      const id="release:"+row.version+":"+row.bundle_sha256;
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
    available.find(row=>row.local && row.version===activeVersion) ||
    (installed && available.find(row=>row.local)) || available[0];

  if (!chosen) return emptyMessage || (engine.key === "anycubicslicernext"
    ? <small role="status">No approved Anycubic Linux release is currently available. Official packages are preferred; independently reviewed community AppImages can be offered if available. <a href="https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/issues/21" target="_blank" rel="noopener noreferrer">Publisher repository issue</a></small>
    : <small>Installation package not yet available.</small>);
  const current = installed && chosen.local && chosen.version === activeVersion;
  const sameVersionInstalled = !chosen.local && installedVersions.some(row=>row.version===chosen.version);
  const sourceLabel = row => {
    const origin = row.source==="community-anycubic-appimage"
      ? "community: "+(row.provider||"reviewed")
      : row.source==="official-anycubic-apt" ? "official Anycubic"
      : row.source==="official-cura-signed" ? "official signed release" : "official release";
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
      {installed && <button type="button" disabled={disabled || !removalAvailable ||
        (removeVersion && (!chosen.local || pendingRemovals.includes(chosen.version)))}
        className="secondary" onClick={()=>removeVersion ? removeVersion(chosen.version) : onRequest(engine.key,"all","uninstall","")}>
        Uninstall
      </button>}
    </div>
    {sameVersionInstalled && <small role="status">This application version is already installed. In-place replacement is blocked; remove it before installing a different distribution of the same version.</small>}
  </div>;
}

export default function SlicerEngineManager({engines = [], onChanged, onOperationQueued}) {
  const [state,setState] = useState(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [refreshError,setRefreshError] = useState("");
  const [notice,setNotice] = useState("");
  const activeOperation = (state?.operations || []).some(row=>!TERMINAL.has(row.status));
  const [releaseCatalogue,setReleaseCatalogue] = useState({catalogue_status:"loading"});
  const [curaCatalogue,setCuraCatalogue] = useState({status:"loading", releases:[]});
  const [catalogueRefresh,setCatalogueRefresh] = useState(0);
  const curaInstallAvailable = state?.host_updater_connected === true && state?.cura_preview_install_available === true;
  const hasCuraCard = engines.some(engine=>engine.key === "cura");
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
        const result=await engineRequest(engineStatusUrl);
        setState(previous=>result.host_updater_connected || !previous
          ? result : {...previous,...result,
            installed_versions:previous.installed_versions,
            cura_preview_versions:previous.cura_preview_versions,
            cura_preview_selected_version:previous.cura_preview_selected_version});
        setRefreshError(result.installer_configured && !result.host_updater_connected
          ? "The installer is not responding." : "");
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
      const active = !result || (result.installer_configured && !result.host_updater_connected)
        || (result.operations || []).some(row=>!TERMINAL.has(row.status));
      timer = window.setTimeout(poll, active ? 2500 : 10000);
    };
    poll();
    return ()=>{stopped=true; window.clearTimeout(timer);};
  },[refresh,activeOperation]);
  const installerConfigured = state?.installer_configured;
  const catalogueEnabled = installerConfigured !== false;
  useEffect(()=>{
    // Do not wait for local inventory, and never hold up an operation poll.
    if (!catalogueEnabled) return;
    const controller = new AbortController();
    let timer;
    const check = async()=>{
      let delay = 60000;
      try {
        const result = await engineRequest(engineOperationsUrl + "?view=releases",
          {signal:controller.signal,timeout:20000});
        if (controller.signal.aborted) return;
        setReleaseCatalogue(result);
        if (result.catalogue_status === "refreshing") delay = 5000;
      } catch {
        if (controller.signal.aborted) return;
        setReleaseCatalogue({catalogue_status:"unavailable"});
        delay = 15000;
      }
      timer = window.setTimeout(check,delay);
    };
    check();
    return ()=>{controller.abort(); window.clearTimeout(timer);};
  },[catalogueEnabled,catalogueRefresh]);

  useEffect(()=>{
    if (!curaInstallAvailable || !hasCuraCard) return;
    const controller = new AbortController();
    setCuraCatalogue({status:"loading", releases:[]});
    engineRequest(engineOperationsUrl + "?catalogue=cura-preview", {signal:controller.signal,timeout:20000})
      .then(result=>{
        if (controller.signal.aborted) return;
        const versions = Array.isArray(result.versions) ? result.versions : [];
        // The signed installer resolves and verifies the official archive again by exact version.
        const releases = versions.filter(version=>typeof version === "string" && SIGNED_VERSION.test(version))
          .map(version=>({version,bundle_sha256:"0".repeat(64),source:"official-cura-signed"}));
        setCuraCatalogue({status:"ready", releases});
      }).catch(()=>{
        if (!controller.signal.aborted) setCuraCatalogue({status:"error", releases:[]});
      });
    return ()=>controller.abort();
  },[curaInstallAvailable,hasCuraCard,catalogueRefresh]);

  const operation=(state?.operations||[]).find(row=>!TERMINAL.has(row.status));
  const lastOperation=(state?.operations||[])[0];
  const releases=releaseCatalogue.approved_releases||[];
  const canManage=state?.can_manage === true;
  const canOperate=!!state?.host_updater_connected && !refreshError && !busy && !operation && canManage;

  const request=async(engine,version,action,digest,source)=>{
    const curaPreview = engine === "cura" && ["install", "update"].includes(action);
    const curaSelect = engine === "cura" && ["activate", "rollback"].includes(action);
    if(!canOperate || (curaPreview ? !state?.cura_preview_install_available : curaSelect ? !state?.cura_preview_can_select : (action!=="activate" && action!=="uninstall" && !releaseCatalogue.installation_available)))return;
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
      const result=await engineRequest(engineOperationsUrl,{
        method:"POST",timeout:35000,body:{
          engine,version,action,
          release_sha256:curaSelect||action==="uninstall"||action==="activate"?"0".repeat(64):digest,
        },
      });
      setNotice(curaSelect ? "Cura preview "+result.selection.version+" selected." : label+" "+action+" requested.");
      if (result.operation) {
        onOperationQueued?.();
        setState(previous=>previous?.operations?.some(row=>row.id===result.operation.id) ? previous
          : {...previous,operations:[result.operation,...(previous?.operations||[])]});
      } else onChanged?.();
      await refresh(true);
    } catch(e){
      setError(e.status && e.status < 500 ? e.message :
        e.message + " Checking whether the installer received the request. Do not submit it again while the status is unknown.");
      // A lost acknowledgement can still mean the installer accepted the operation.
      await refresh(true);
    }
    finally{setBusy(false);}
  };

  const changeCuraRemoval = async (version, action) => {
    if (busy || !canOperate || (action === "remove" &&
      (!state?.cura_removal_enabled || (state.cura_pending_removals || []).includes(version)))) return;
    if (action === "remove" && !window.confirm("Remove Cura "+version+"? Saved G-code and drafts remain; slicing those drafts requires the original runtime or explicit reconfiguration.")) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await engineRequest(engineOperationsUrl, {method:"POST", timeout:35000, body:{engine:"cura",version,action,release_sha256:"0".repeat(64)}});
      setNotice("Cura "+version+": "+result.status);
    } catch(e) { setError(e.message); }
    finally { await refresh(true); setBusy(false); onChanged?.(); }
  };

  return <section className="slicerEngineManager" aria-label="Engine installations and updates">
    <div className="slicerEngineManagerHeading">
      <div>
        <h4>Installed engines and versions</h4>
        <p>Install, change versions or uninstall individual engines. An update installs alongside the active version; switch to it separately after its compatibility checks are reviewed.</p>
      </div>
      <button type="button" onClick={()=>{setError(""); refresh(true); setCatalogueRefresh(value=>value+1);}} disabled={busy}>Refresh</button>
    </div>
    {state && !canManage && <p role="status">Engine changes are restricted by this instance’s administrator.</p>}
    {error && <p role="alert" className="integrationError">{error}</p>}
    {refreshError && <p role="alert" className="integrationError">Could not refresh engine status: {refreshError} Retrying automatically.</p>}
    {busy && !activeOperation && !notice && !error && <p role="status">Contacting the installer…</p>}
    {notice && <p role="status">{notice}</p>}
    {!operation && lastOperation?.status==="failed" &&
      <p role="alert" className="integrationError">
        {lastOperation.engine} {lastOperation.version} {lastOperation.action} failed: {lastOperation.message || "Check installer status."}
      </p>}
    {!operation && lastOperation?.status==="completed" &&
      <p role="status">{lastOperation.engine} {lastOperation.version}: {lastOperation.message || "Engine operation complete."}</p>}
    <div className="slicerEngineManagerList">
      {engines.map(engine=>{
        const cura = engine.key === "cura";
        const approved=cura ? (curaInstallAvailable ? curaCatalogue.releases : []) : releases.filter(row=>row.engine===engine.key);
        const versions=cura ? (state?.cura_preview_versions || [])
          .filter(row=>row?.status === "baseline_qualified" && row.candidate_only === true &&
            typeof row.version === "string" && SIGNED_VERSION.test(row.version))
          .map(row=>({version:row.version,source:"official-cura-signed",active:row.version === state.cura_preview_selected_version}))
          : state?.installed_versions?.[engine.key]||[];
        const installed=cura ? versions.length > 0 : engine.available===true || engine.status==="validated" || versions.some(row=>row.active);
        const pickerEngine = cura ? {...engine,installed_version:versions.find(row=>row.active)?.version} : engine;
        const emptyMessage = cura ? <small role="status">{!curaInstallAvailable ? "Installation package not yet available."
          : curaCatalogue.status === "loading" ? "Checking official releases…"
          : curaCatalogue.status === "error" ? "Could not load signed releases. Refresh to try again." : "No signed release packages returned."}</small> : ["loading","refreshing"].includes(releaseCatalogue.catalogue_status) && installerConfigured !== false
            ? <small role="status">Checking releases…</small> : null;
        const matching=(state?.operations||[]).find(item=>item.engine===engine.key && !TERMINAL.has(item.status));
        return <article key={engine.key} className="slicerEngineManagerCard">
          <div className="slicerEngineManagerIdentity">
            <SlicerEngineLogo engine={engine.key} label={engine.label} size="small"/>
            <div><strong>{engine.label}</strong>
              <small>{installed
                ? "Installed · "+(pickerEngine.installed_version||versions.find(row=>row.active)?.version||(cura ? "Choose a version" : "Current"))
                : !state ? "Checking installation…"
                : refreshError || !state.host_updater_connected || engine.status === "unknown"
                  ? "Installation status unavailable" : "Not installed"}</small>
              {!refreshError && installed && engine.key === "anycubicslicernext" &&
                typeof engine.native_3mf_reviewed === "boolean" &&
                <small>{engine.native_3mf_reviewed
                  ? "Native 3MF slicing verified for the active installation."
                  : "Native 3MF slicing not verified for the active installation."}</small>}
            </div>
          </div>
          {matching && <div role="status" className="slicerEngineManagerRelease">
            <strong>{matching.action} · {matching.status} · {matching.progress}%</strong>
            <small>{matching.message}</small>
          </div>}
          <EngineReleasePicker engine={pickerEngine} releases={approved} installedVersions={versions}
            installed={installed} disabled={!canOperate} onRequest={request} emptyMessage={emptyMessage}
            removalAvailable={!cura || state?.cura_removal_enabled === true}
            pendingRemovals={cura ? state?.cura_pending_removals : undefined}
            removeVersion={cura ? version=>changeCuraRemoval(version,"remove") : null}/>
          {cura && <>
            {(state?.cura_pending_removals || []).map(version=><div key={version} role="status">Cura {version}: removal pending <button type="button" disabled={!canOperate} onClick={()=>changeCuraRemoval(version,"reconcile")}>Check removal status</button></div>)}
          </>}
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
      {releaseCatalogue.catalogue_status === "refreshing" && <p role="status">Checking official and reviewed community releases… approved packages will appear as available.</p>}
      {releaseCatalogue.github_retry_at && <p role="status">GitHub API rate limit reached. Previously verified releases remain usable. MakerVault will retry automatically after {new Date(releaseCatalogue.github_retry_at * 1000).toLocaleTimeString()}.</p>}
      {!releaseCatalogue.github_retry_at && releaseCatalogue.catalogue_status === "unavailable" && <p role="alert">Release catalogue temporarily unavailable. Existing installed versions remain accessible.</p>}
      {releaseCatalogue.catalogue_status === "empty" && <p role="status">No release packages returned. Check upstream availability or retry later.</p>}
      {state?.can_manage_github_token && <GitHubTokenSettings state={state} onChanged={()=>{setCatalogueRefresh(value=>value+1); return refresh(true);}} />}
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
