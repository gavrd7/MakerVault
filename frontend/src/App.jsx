import { NotificationCentre } from "./components/NotificationsPanel";
import React, { useCallback, useEffect, useState } from "react";
import { AllCommunityModule, ModuleRegistry } from "ag-grid-community";
import { apiFetch } from "./api";
import { installRegionalSpelling, spellingVariant } from "./regionalSpelling";
import BoardsPage, { ImportBoardModal } from "./components/BoardsPage";
import ComponentsPage from "./components/ComponentsPage";
import { consumePrinterIntent } from "./components/printerNavigation";
import Dashboard from "./components/Dashboard";
import InventoryPage from "./components/InventoryPage";
import ProjectsPage from "./components/ProjectsPage";
import FilesPage from "./components/FilesPage";
import AboutPage from "./components/AboutPage";
import SettingsPage from "./components/SettingsPage";
import useAppearance from "./hooks/useAppearance";
import PrintingPage, { preloadSlicerWorkbench } from "./components/PrintingPage";
import GlobalSearch from "./components/GlobalSearch";
import ResponsiveNav from "./components/ResponsiveNav";
import SearchPage from "./components/SearchPage";
import MakerTagsPage from "./components/MakerTagsPage";
import WiringPage from "./components/WiringPage";

ModuleRegistry.registerModules([AllCommunityModule]);

const NAV = ["Dashboard", "Search", "Board Catalogue", "Components", "Projects", "Inventory", "3D Printing", "MakerVault Slicer", "Model Library", "Files", "Interactive Wiring", "MakerTags", "Settings", "About"];

function formatBackupBytes(value) {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let amount = bytes;
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  return `${amount >= 10 || unit === 0 ? amount.toFixed(0) : amount.toFixed(1)} ${units[unit]}`;
}

export default function App() {
  const [section, setSection] = useState("Dashboard");
  const appearance = useAppearance(section === "Settings");
  const [makerTagIntent, setMakerTagIntent] = useState(null);
  const [makerTagReturn, setMakerTagReturn] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [inventory, setInventory] = useState([]);
  const [boards, setBoards] = useState([]);
  const [components, setComponents] = useState([]);
  const [projects, setProjects] = useState([]);
  const [config, setConfig] = useState(null);
  useEffect(()=>{
    if(!config)return undefined;
    document.documentElement.lang=spellingVariant(config.timezone);
    return installRegionalSpelling(document.body,config.timezone);
  },[config?.timezone]);

  const [slicerStatus, setSlicerStatus] = useState({ state: "checking" });
  const [pendingSlicerNavigation, setPendingSlicerNavigation] = useState(false);
  const [error, setError] = useState("");
  const [importOpen, setImportOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [projectTarget, setProjectTarget] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchTarget, setSearchTarget] = useState(null);
  const [tagResolveToken, setTagResolveToken] = useState("");
  const [backupWatchId, setBackupWatchId] = useState("");
  const [toast, setToast] = useState(null);
  const [bellSlot, setBellSlot] = useState(null);
  const [brandImageFailed, setBrandImageFailed] = useState(false);

  const showToast = useCallback((tone, title, message) => {
    setToast({ id: Date.now(), tone, title, message });
  }, []);

  const watchBackup = useCallback((backupId) => {
    if (backupId) setBackupWatchId(String(backupId));
  }, []);

  const refreshDashboard = useCallback(async () => {
    const result = await apiFetch("/api/dashboard/");
    setDashboard(result);
  }, []);

  const refreshInventory = useCallback(async () => {
    const result = await apiFetch("/api/inventory/");
    setInventory(result.rows || []);
  }, []);

  useEffect(() => {
    if (section !== "Projects") return;
    apiFetch("/api/projects/")
      .then(result => setProjects(result.rows || []))
      .catch(err => setError(err.message || "MakerVault could not refresh projects."));
  }, [section]);

  useEffect(() => {
    if (section !== "Dashboard") return undefined;
    refreshDashboard();
    const timer = window.setInterval(refreshDashboard, 15000);
    return () => window.clearInterval(timer);
  }, [section, refreshDashboard]);

  useEffect(() => {
    Promise.all([
      apiFetch("/api/dashboard/"), apiFetch("/api/inventory/"), apiFetch("/api/config/"),
      apiFetch("/api/boards/"), apiFetch("/api/components/"), apiFetch("/api/projects/"),
    ]).then(([d, i, c, b, comp, p]) => {
      setDashboard(d); setInventory(i.rows || []); setConfig(c); setBoards(b.rows || []); setComponents(comp.rows || []); setProjects(p.rows || []);
    }).catch(err => setError(err.message || "MakerVault could not load its initial data."));
  }, []);

  useEffect(() => {
    let active = true;
    const checkSlicer = async () => {
      try {
        const result = await apiFetch("/api/printing/slicer/engines/");
        if (!active) return;
        setSlicerStatus({
          state: result.worker_configured ? "ready"
            : result.preview_enabled ? "preview"
            : result.deployment_enabled ? "unavailable" : "not_installed",
        });
      } catch {
        if (active) setSlicerStatus({ state: "unknown" });
      }
    };
    checkSlicer();
    const timer = window.setInterval(checkSlicer, 60000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    if (!["ready", "preview"].includes(slicerStatus.state)) return;
    // Prefetch the lazy slicer once availability is known, avoiding a cold
    // module request on the user's first sidebar navigation.
    void preloadSlicerWorkbench().catch(() => {
      // Lazy import still has a dedicated error boundary if staging assets
      // change after this prefetch.
    });
  }, [slicerStatus.state]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const incomingTag = params.get("tag");
    if (incomingTag) {
      setTagResolveToken(incomingTag);
      setSection("MakerTags");
    }
  }, []);


  useEffect(() => {
    if (!toast) return undefined;
    const timer = window.setTimeout(() => setToast(current => current?.id === toast.id ? null : current), 9000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    if (!config?.is_superuser || backupWatchId) return undefined;
    let cancelled = false;
    apiFetch("/api/settings/backups/")
      .then(result => {
        if (cancelled) return;
        const running = (result.rows || []).find(item => item.status === "running");
        if (running?.id) setBackupWatchId(running.id);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [config?.is_superuser, backupWatchId]);

  useEffect(() => {
    if (!backupWatchId) return undefined;
    let cancelled = false;

    async function checkBackup() {
      try {
        const result = await apiFetch("/api/settings/backups/");
        if (cancelled) return;
        const item = (result.rows || []).find(row => row.id === backupWatchId);
        if (!item) return;

        if (item.status === "complete" && item.verified) {
          showToast(
            "success",
            "Backup complete",
            `Recovery bundle created and verified successfully · ${formatBackupBytes(item.size_bytes)}`
          );
          setBackupWatchId("");
          return;
        }

        if (["failed", "interrupted"].includes(item.status)) {
          showToast(
            "danger",
            "Backup failed",
            item.error || "MakerVault could not create a verified recovery bundle."
          );
          setBackupWatchId("");
        }
      } catch {
        // Keep watching; a transient request error should not discard completion notification.
      }
    }

    checkBackup();
    const timer = window.setInterval(checkBackup, 2500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [backupWatchId, showToast]);

  function openSearchResult(result) {
    if (!result) return;
    setSearchTarget({ ...result, token: Date.now() });
    if (result.type === "projects") {
      setProjectTarget(result.id);
      setSection("Projects");
      return;
    }
    setSection(result.section || "Search");
  }

  function openAdvancedSearch(query = "") {
    setSearchQuery(query);
    setSection("Search");
  }

  function openMakerTagsForRecord(type, id, originProjectId = null) {
    const returnTargetType = type === "reusable_spool" ? "reusable_spools" : type === "spool" ? "spools" : type;
    setMakerTagReturn({ section, searchTarget: { type: returnTargetType, id, token: Date.now() }, projectId: originProjectId || (type === "project" ? id : null) });
    setMakerTagIntent({ type, id, token: Date.now() });
    setSection("MakerTags");
  }

  function openTagTarget(tag) {
    if (!tag?.target?.id) return;
    const token = Date.now();
    if (tag.target_type === "project") {
      setProjectTarget(tag.target.id);
      setSection("Projects");
      return;
    }
    if (tag.target_type === "inventory") {
      setSearchTarget({ type: "inventory", id: tag.target.id, section: "Inventory", token });
      setSection("Inventory");
      return;
    }
    if (tag.target_type === "spool") {
      setSearchTarget({ type: "spools", id: tag.target.id, section: "3D Printing", token });
      setSection("3D Printing");
      return;
    }
    if (tag.target_type === "reusable_spool") {
      setSearchTarget({ type: "reusable_spools", id: tag.target.id, section: "3D Printing", token });
      setSection("3D Printing");
      return;
    }
    if (tag.target_type === "printer") {
      setSearchTarget({ type: "printers", id: tag.target.id, section: "3D Printing", token });
      setSection("3D Printing");
      return;
    }
    if (tag.target_type === "printed_part") {
      setSearchTarget({ type: "printed_parts", id: tag.target.id, section: "3D Printing", token });
      setSection("3D Printing");
      return;
    }
    if (tag.target_type === "location") {
      setSection("3D Printing");
    }
  }

  function returnFromMakerTags() {
    if (!makerTagReturn) return;
    setSearchTarget(makerTagReturn.searchTarget || null);
    if (makerTagReturn.projectId) setProjectTarget(makerTagReturn.projectId);
    setSection(makerTagReturn.section);
    setMakerTagReturn(null);
  }

  useEffect(() => {
    if (!pendingSlicerNavigation || slicerStatus.state === "checking") return;
    setPendingSlicerNavigation(false);
    if (["ready", "preview"].includes(slicerStatus.state)) {
      setMakerTagReturn(null);
      setSearchTarget(null);
      setSection("MakerVault Slicer");
    }
  }, [pendingSlicerNavigation, slicerStatus.state]);

  function navigateSection(next) {
    if (next === "MakerVault Slicer" && slicerStatus.state === "checking") {
      // Do not discard the first click while engine availability is loading.
      setPendingSlicerNavigation(true);
      return;
    }
    setPendingSlicerNavigation(false);
    if (next === "MakerVault Slicer" && !["ready", "preview"].includes(slicerStatus.state)) return;
    setMakerTagReturn(null);
    setSearchTarget(next === "Model Library" ? { type: "models", token: Date.now() } : null);
    setSection(next);
  }

  function page() {
    if (section === "Dashboard") return <Dashboard dashboard={dashboard} inventory={inventory} onNavigate={navigateSection} onOpenProject={project => { setProjectTarget(project.id); setSection("Projects"); }} onOpenCamera={printer => { setSearchTarget({ type: "printers", id: printer.id, openCamera: true, token: Date.now() }); setSection("3D Printing"); }} onChanged={refreshDashboard} onOpenLive={printer => { setSearchTarget({ type: "printers", id: printer.id, openLive: true, token: Date.now() }); setSection("3D Printing"); }} />;
    if (section === "Search") return <SearchPage initialQuery={searchQuery} projects={projects} onOpenResult={openSearchResult} />;
    if (section === "MakerTags") return <MakerTagsPage config={config} recordIntent={makerTagIntent} onReturnToRecord={returnFromMakerTags} onRecordIntentConsumed={() => setMakerTagIntent(null)} resolveToken={tagResolveToken} onResolveConsumed={() => { setTagResolveToken(""); const params = new URLSearchParams(window.location.search); params.delete("tag"); const query = params.toString(); window.history.replaceState({}, "", window.location.pathname + (query ? "?" + query : "") + window.location.hash); }} onChanged={refreshDashboard} onOpenTarget={openTagTarget} />;
    if (section === "Interactive Wiring") return <WiringPage boards={boards} components={components} inventory={inventory} projects={projects} config={config} onOpenProject={projectId => { setProjectTarget(projectId); setSection("Projects"); }} />;
    if (section === "Inventory") return <InventoryPage inventory={inventory} setInventory={setInventory} boards={boards} components={components} projects={projects} config={config} refreshDashboard={refreshDashboard} onOpenMakerTags={openMakerTagsForRecord} openItemId={searchTarget?.type === "inventory" ? searchTarget.id : ""} openToken={searchTarget?.token} />;
    if (section === "Board Catalogue") return <BoardsPage boards={boards} setBoards={setBoards} components={components} projects={projects} config={config} onOpenImport={() => setImportOpen(true)} refreshDashboard={refreshDashboard} openBoardId={searchTarget?.type === "boards" ? searchTarget.id : ""} openToken={searchTarget?.token} onInventoryCreated={async (item, items = [item]) => { setInventory(rows => { const ids = new Set(items.map(entry => entry.id)); return [...rows.filter(row => !ids.has(row.id)), ...items].sort((a,b) => a.inventory_id.localeCompare(b.inventory_id)); }); await refreshDashboard(); }} />;
    if (section === "Components") return <ComponentsPage components={components} setComponents={setComponents} boards={boards} projects={projects} config={config} refreshDashboard={refreshDashboard} openComponentId={searchTarget?.type === "components" ? searchTarget.id : ""} openToken={searchTarget?.token} onInventoryCreated={async (item, items = [item]) => { setInventory(rows => { const ids = new Set(items.map(entry => entry.id)); return [...rows.filter(row => !ids.has(row.id)), ...items].sort((a,b) => a.inventory_id.localeCompare(b.inventory_id)); }); await refreshDashboard(); }} />;
    if (section === "Projects") return <ProjectsPage projects={projects} setProjects={setProjects} config={config} refreshDashboard={refreshDashboard} refreshInventory={refreshInventory} onOpenMakerTags={openMakerTagsForRecord} boards={boards} components={components} inventory={inventory} openProjectId={projectTarget} onOpenConsumed={() => setProjectTarget("")} />;
    if (section === "3D Printing" || section === "MakerVault Slicer" || section === "Model Library") return <PrintingPage key={section} initialWorkspaceView={section === "MakerVault Slicer" ? "slicer" : "overview"} onOpenSlicer={(jobId = null) => { if (["ready", "preview"].includes(slicerStatus.state)) { setSearchTarget(jobId ? { type: "slicer_job", id: jobId, token: Date.now() } : null); setSection("MakerVault Slicer"); } }} slicerStatus={slicerStatus} config={config} projects={projects} onOpenMakerTags={openMakerTagsForRecord} onModelLibraryBack={() => { setSearchTarget(null); setSection("3D Printing"); }} searchTarget={searchTarget} onOpenConsumed={token => setSearchTarget(current => consumePrinterIntent(current, token))} />;
    if (section === "Files") return <FilesPage projects={projects} config={config} searchTarget={searchTarget?.type === "files" ? searchTarget : null} onOpenModel={modelId => { setSearchTarget({ type: "models", id: modelId, token: Date.now() }); setSection("Model Library"); }} onOpenProject={projectId => { setProjectTarget(projectId); setSection("Projects"); }} />;
    if (section === "Settings") return <SettingsPage appearance={appearance} config={config} onBackupStarted={watchBackup} onOpenPrinterConnections={() => { setSearchTarget(null); setSection("3D Printing"); }} />;
    return <AboutPage config={config} />;
  }

  return <div className="shell">
    <aside>
      <div className="brand">
        {!brandImageFailed ? <img className="brandLogo" src="/static/core/makervault-logo.jpg" alt="MakerVault" onError={() => setBrandImageFailed(true)} /> : <div className="brandFallback" role="img" aria-label="MakerVault">
          <svg viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="16" /><path d="M16 45V19h8l8 12 8-12h8v26h-8V31l-8 11-8-11v14z" /></svg>
          <span>MakerVault</span>
        </div>}
        <div className="mobileBellSlot" ref={setBellSlot} />
        <small className="brandVersion">{config?.version ? "v" + config.version : "version loading…"} · AGPL</small>
      </div>
      <GlobalSearch onOpenResult={openSearchResult} onOpenAdvanced={openAdvancedSearch} />
      <ResponsiveNav items={NAV} selected={section} onSelect={navigateSection}
        isDisabled={n => n === "MakerVault Slicer" && !["ready", "preview", "checking"].includes(slicerStatus.state)}
        getTitle={n => n === "MakerVault Slicer" && slicerStatus.state === "checking"
          ? "Slicer availability is loading. Select to open automatically when ready."
          : n === "MakerVault Slicer" && !["ready", "preview"].includes(slicerStatus.state)
          ? "The optional slicer service is not available. See 3D Printing for details." : undefined}
      />
      <div className="asideBottom">{config?.is_superuser && <a href="/admin/">Administration</a>}<a href="/accounts/logout/">Sign out</a></div>
    </aside>
    <main>
      <header><div><h1>{section}</h1><p>{config ? `${config.user} · ${config.timezone} · ${config.currency}` : "Loading MakerVault…"}</p></div>{section === "Board Catalogue" && config?.permissions?.add_board && <button className="primary" onClick={() => setImportOpen(true)}>Add from URL</button>}{config && <NotificationCentre key={config.user} mobileSlot={bellSlot} />}</header>
      {error && <div className="error">{error}</div>}{notice && <div className="notice">{notice}<button onClick={() => setNotice("")}>×</button></div>}
      {page()}
    </main>
    {toast && <div className={`globalToast globalToast-${toast.tone || "success"}`} role={toast.tone === "danger" ? "alert" : "status"} aria-live="polite">
      <div className="globalToastBody"><strong>{toast.title}</strong><span>{toast.message}</span></div>
      <button className="globalToastClose" type="button" aria-label="Dismiss notification" onClick={() => setToast(null)}>×</button>
    </div>}
    {importOpen && <ImportBoardModal onClose={() => setImportOpen(false)} onImported={async (board, created) => {
      setBoards(rows => {
        const filtered = rows.filter(existing => existing.id !== board.id);
        return [...filtered, board].sort((a,b) => a.display_name.localeCompare(b.display_name));
      });
      setImportOpen(false); setNotice(created ? `${board.display_name} was added to the catalogue.` : `${board.display_name} already existed; missing source details were merged.`); await refreshDashboard();
    }} />}
  </div>;
}


