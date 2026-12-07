import React, {useCallback, useEffect, useState} from "react";
import {apiFetch} from "../api";

const BASE = "/api/printing/slicer/official-cura-profiles/";
const KINDS = ["printers", "instances", "materials"];

/**
 * Read-only view of version-bound official Cura resources.
 * This never selects a production engine, imports a profile or sends a slice.
 */
export default function CuraCandidateBrowser({refreshKey}) {
  const [open, setOpen] = useState(false);
  const [versions, setVersions] = useState([]);
  const [version, setVersion] = useState("");
  const [kind, setKind] = useState("printers");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [nextPage, setNextPage] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const [missingTexture, setMissingTexture] = useState(false);

  useEffect(() => {
    if (!open) return undefined;
    let active = true;
    setBusy(true);
    apiFetch(BASE + "?action=versions")
      .then(result => {
        if (!active) return;
        const candidates = (result.versions || []).filter(
          item => item.status === "baseline_qualified" && item.candidate_only === true,
        );
        setVersions(candidates);
        setVersion(previous => candidates.some(item => item.version === previous)
          ? previous : (candidates[0]?.version || ""));
        setError("");
      })
      .catch(() => {
        if (active) setError("The verified Cura candidate catalogue is unavailable.");
      })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [open, refreshKey]);

  const search = useCallback(async (requestedPage = 1, value = query) => {
    if (!version || !KINDS.includes(kind)) return;
    setBusy(true);
    setError("");
    setSelected(null);
    setMissingTexture(false);
    try {
      const params = new URLSearchParams({
        version, kind, q: value, page: String(requestedPage),
      });
      const result = await apiFetch(BASE + "?" + params);
      if (result.engine !== "cura" || result.engine_version !== version
          || result.kind !== kind || result.status !== "preview_only"
          || result.execution_available !== false || !Array.isArray(result.items)) {
        throw new Error("Unexpected Cura catalogue response.");
      }
      setItems(result.items);
      setTotal(result.total);
      setPage(requestedPage);
      setNextPage(result.next_page);
    } catch {
      setItems([]);
      setTotal(0);
      setNextPage(null);
      setError("Official Cura profile candidates could not be inspected.");
    } finally {
      setBusy(false);
    }
  }, [kind, query, version]);

  useEffect(() => {
    setItems([]);
    setTotal(0);
    setNextPage(null);
    setPage(1);
    setSelected(null);
    setMissingTexture(false);
  }, [version, kind]);

  const view = item => {
    if (kind !== "printers") return;
    setSelected(item);
    setMissingTexture(false);
  };

  return <div className="slicerEngineManagerControls" style={{marginTop:"0.75rem"}}>
    <button type="button" className="secondary" aria-expanded={open}
      onClick={() => setOpen(old => !old)}>
      {open ? "Hide Cura candidate profiles" : "Browse official Cura candidate profiles"}
    </button>
    {open && <div style={{marginTop:"0.65rem",display:"grid",gap:"0.55rem"}}>
      <small role="status">Read-only official Cura discovery. These profiles and artwork are not approved for production slicing or printer submission.</small>
      {error && <small role="alert">{error}</small>}
      {!error && !busy && !versions.length &&
        <small>No qualified Cura runtime versions are staged on this server.</small>}
      {!!versions.length && <form onSubmit={event => {event.preventDefault();search(1);}}
        style={{display:"grid",gap:"0.5rem"}}>
        <label>Qualified candidate version
          <select value={version} onChange={e => setVersion(e.target.value)}>
            {versions.map(item => <option key={item.version} value={item.version}>{item.version}</option>)}
          </select>
        </label>
        <label>Profile category
          <select value={kind} onChange={e => setKind(e.target.value)}>
            <option value="printers">Printers</option>
            <option value="instances">Qualities and variants</option>
            <option value="materials">Filaments and materials</option>
          </select>
        </label>
        <label>Search official resources
          <input maxLength={100} value={query} onChange={e => setQuery(e.target.value)}
            placeholder="Manufacturer, model or native resource"/>
        </label>
        <button disabled={busy} type="submit">{busy ? "Searching…" : "Search candidates"}</button>
      </form>}
      {!!items.length && <div>
        <small role="status">{total} matching official candidate{total===1?"":"s"} · page {page}</small>
        <ul style={{maxHeight:"17rem",overflowY:"auto",paddingLeft:"1.25rem"}}>
          {items.map(item => {
            const key = item.definition_id || item.resource_path;
            return <li key={key}>
              {kind==="printers"
                ? <button type="button" className="secondary" disabled={busy}
                    onClick={() => view(item)}>
                    {item.name} · {item.manufacturer}
                  </button>
                : <code>{item.resource_path}</code>}
            </li>;
          })}
        </ul>
        <div style={{display:"flex",gap:"0.5rem"}}>
          <button type="button" className="secondary" disabled={busy || page===1}
            onClick={() => search(page-1)}>Previous</button>
          <button type="button" className="secondary" disabled={busy || !nextPage}
            onClick={() => search(nextPage)}>Next</button>
        </div>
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
