import React, {useEffect, useState} from "react";
import {apiFetch} from "../api";
import {Badge, Modal} from "./Common";
import "./bomSubstitutionModal.css";

// Preserve genuine fractions and avoid rounding the availability shown by the API.
const stockQuantity = value => String(value).replace(/(\.\d*?[1-9])0+$|\.0+$/, "$1");

export default function BomSubstitutionModal({project, item, onClose, onApplied}) {
  const endpoint = `/api/projects/${project.id}/bom/${item.id}/substitutions/`;
  const [data, setData] = useState(null);
  const [selected, setSelected] = useState(null);
  const [reviewed, setReviewed] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setSelected(null);
    setReviewed(false);
    setError("");
    apiFetch(endpoint, {signal: controller.signal}).then(setData)
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [endpoint, reload]);

  async function confirm(event) {
    event.preventDefault();
    if (busy || !selected || (selected.classification === "review" && !reviewed)) return;
    setBusy(true);
    setError("");
    try {
      await apiFetch(endpoint, {
        method: "POST", body: {confirmation: selected.confirmation, confirmed: true, reviewed},
      });
      await onApplied();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return <Modal title="Find stock alternatives" subtitle={item.name} wide mobileForm onClose={() => { if (!busy) onClose(); }}>
    {error && <p className="formError" role="alert">{error} <button type="button" disabled={busy} onClick={() => setReload(value => value + 1)}>Refresh suggestions</button></p>}
    {!data && !error && <p role="status">Checking available stock…</p>}
    {data && <>
      <p>These suggestions use your catalogue data. Verify fit and electrical compatibility before using a different part.</p>
      {data.has_allocations && <p role="status">Release existing allocations on this BOM line before replacing the requirement. Release history will be retained.</p>}
      {!data.candidates.length && <p>No stocked alternatives matched. Check that the stock is available to this project and linked to a different catalogue part with matching specifications. To use stock of the original part, choose Allocate on the BOM line.</p>}
      {data.candidate_count > data.candidates.length && <p>Showing {data.candidates.length} of {data.candidate_count} stock records.</p>}
      {!selected && <div className="bomList">
        {data.candidates.map(candidate => <article className="bomRow bomSubstitutionCandidate" key={candidate.inventory_item_id}>
          <div className="bomMain">
            <div className="bomTitleRow"><strong>{candidate.name}</strong>
              <Badge tone={candidate.classification === "review" ? "accent" : "neutral"}>
                {candidate.classification === "review" ? "Needs review" : "Catalogue fields match"}
              </Badge></div>
            <p>{candidate.inventory_id} · {stockQuantity(candidate.available)} available · {candidate.location || "No location set"}{!candidate.covers_requirement ? " · Less than required" : ""}</p>
            {candidate.matched_fields.length > 0 && <p>Matching fields: {candidate.matched_fields.join(", ")}.</p>}
            {candidate.unverified_fields.length > 0 && <p>Unverified: {candidate.unverified_fields.join(", ")}.</p>}
          </div>
          <div className="bomRowActions"><button type="button" disabled={data.has_allocations} onClick={() => {setSelected(candidate); setReviewed(false);}}>Review replacement</button></div>
        </article>)}
      </div>}
      {selected && <form className="formGrid" onSubmit={confirm}>
        <section className="projectSection full">
          <h3>Confirm replacement</h3>
          <p>Replace <strong>{item.name}</strong> with <strong>{selected.name}</strong> ({selected.inventory_id}).</p>
          <p>{stockQuantity(selected.available)} available at {selected.location || "an unset location"}. Your required quantity, unit and notes stay. The old part label and estimated unit cost are cleared and retained in history. Nothing is reserved or moved.</p>
          {!selected.covers_requirement && <p>This stock does not cover the full requirement.</p>}
          {selected.classification === "review" && <label className="bomSubstitutionReview"><input type="checkbox" checked={reviewed} onChange={event => setReviewed(event.target.checked)}/><span>I reviewed the unverified specifications: {selected.unverified_fields.join(", ")}.</span></label>}
        </section>
        <div className="formActions full">
          <button type="button" disabled={busy} onClick={() => setSelected(null)}>Back to alternatives</button>
          <button className="primary" disabled={busy || (selected.classification === "review" && !reviewed)}>{busy ? "Replacing…" : "Replace requirement"}</button>
        </div>
      </form>}
      {data.history.length > 0 && <section className="projectSection">
        <h3>Replacement history</h3>
        <ul>{data.history.map((event, index) => <li key={index}>
          {event.original.custom_name || event.original.catalogue_name} → {event.replacement.catalogue_name} · {new Date(event.created_at).toLocaleString()}
        </li>)}</ul>
      </section>}
    </>}
  </Modal>;
}
