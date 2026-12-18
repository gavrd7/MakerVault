import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "../api";
import { Modal } from "./Common";
import {
  ACTIVE_WEIGH_STATUSES, WEIGH_REQUESTS_URL, storedWeighRequest,
  weighRequestId, weighRequestStatus, weighStationProblem,
} from "./weighSpoolWorkflow";
import "./weighSpoolModal.css";

const STATIONS_URL = "/api/account/connected-devices/";
const grams = value => value == null ? "Not recorded" : `${value} g`;

export default function WeighSpoolModal({ spool, onClose, onChanged }) {
  const storeKey = `makervault.weigh-request.${spool.id}`;
  const [savedId, setSavedId] = useState(() => storedWeighRequest(storeKey));
  const [stations, setStations] = useState(null);
  const [selected, setSelected] = useState("");
  const [request, setRequest] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const sending = useRef(false);
  const sendingId = useRef(null);
  const mutation = useRef(0);
  const loading = useRef(false);
  const refreshed = useRef(false);
  const onChangedRef = useRef(onChanged);
  onChangedRef.current = onChanged;

  const loadStations = useCallback(async () => {
    if (loading.current) return;
    loading.current = true;
    setError("");
    try {
      const result = await apiFetch(STATIONS_URL);
      const rows = (result.rows || []).filter(row => row.device_type === "filament_scale");
      setStations(rows);
      setSelected(value => rows.some(row => row.id === value && !weighStationProblem(row))
        ? value : (rows.filter(row => !weighStationProblem(row)).length === 1 ? rows.find(row => !weighStationProblem(row)).id : ""));
    } catch (err) {
      setStations([]);
      setError(err.message);
    } finally {
      loading.current = false;
    }
  }, []);

  useEffect(() => { loadStations(); }, [loadStations]);

  const applyStatus = useCallback(next => {
    setRequest(next);
    setSavedId(next.id);
    if (ACTIVE_WEIGH_STATUSES.has(next.status)) {
      storedWeighRequest(storeKey, next.id);
    } else {
      storedWeighRequest(storeKey, "");
    }
    if (next.status === "confirmed" && !refreshed.current) {
      refreshed.current = true;
      Promise.resolve().then(() => onChangedRef.current?.()).catch(() => {
        setError("The weight was saved, but the spool list could not refresh. Reload to see it.");
      });
    }
  }, [storeKey]);

  const shouldPoll = Boolean(savedId && (!request || ACTIVE_WEIGH_STATUSES.has(request.status)));
  useEffect(() => {
    if (!shouldPoll) return;
    let stopped = false, checking = false;
    async function poll() {
      if (stopped || checking || sending.current || document.hidden) return;
      checking = true;
      const revision = mutation.current;
      try {
        const result = await apiFetch(`${WEIGH_REQUESTS_URL}${savedId}/`);
        if (!stopped && !sending.current && mutation.current === revision) {
          applyStatus(result.request);
          setPollError("");
        }
      } catch (err) {
        if (stopped || sending.current || mutation.current !== revision) return;
        if (err.status === 404) {
          storedWeighRequest(storeKey, "");
          setSavedId("");
          setRequest(null);
        }
        setPollError(err.status === 404 ? "The previous request is no longer available." : `Couldn’t refresh the request. Retrying… ${err.message}`);
      } finally {
        checking = false;
      }
    }
    poll();
    const timer = window.setInterval(poll, 2500);
    document.addEventListener("visibilitychange", poll);
    return () => {
      stopped = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [applyStatus, savedId, shouldPoll, storeKey]);

  async function send(event) {
    event.preventDefault();
    if (!selected || sending.current) return;
    sending.current = true;
    mutation.current += 1;
    setBusy(true);
    setError("");
    setPollError("");
    try {
      sendingId.current ||= weighRequestId();
      storedWeighRequest(storeKey, sendingId.current);
      const result = await apiFetch(WEIGH_REQUESTS_URL, {
        method: "POST", body: { device_id: selected, spool_id: spool.id, request_id: sendingId.current },
      });
      applyStatus(result.request);
      sendingId.current = null;
    } catch (err) {
      if (err.status >= 400 && err.status < 500 && err.status !== 429) {
        storedWeighRequest(storeKey, "");
        sendingId.current = null;
      }
      setError(err.message);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  async function decide(action) {
    if (!request?.id || sending.current) return;
    sending.current = true;
    mutation.current += 1;
    setBusy(true);
    setError("");
    setPollError("");
    try {
      const result = await apiFetch(`${WEIGH_REQUESTS_URL}${request.id}/`, { method: "POST", body: action === "confirm" ? { action, preview_id: request.preview_id } : { action } });
      applyStatus(result.request);
    } catch (err) {
      setError(err.message);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  function restart() {
    setRequest(null);
    setSavedId("");
    setPollError("");
    loadStations();
  }

  const preview = request?.status === "confirmed" ? request.measurement || request.preview : request?.preview;
  const active = ACTIVE_WEIGH_STATUSES.has(request?.status);
  const available = stations?.filter(row => !weighStationProblem(row)) || [];
  const title = `Weigh spool · ${spool.spool_id}`;
  const station = stations?.find(row => row.id === request?.device_id);

  return <Modal title={title} subtitle={spool.filament} onClose={() => { if (!sending.current) onClose(); }} className="weighSpoolModal" mobileForm>
    <div className="weighSpoolContent">
      {error && <p className="formError" role="alert">{error}</p>}
      {pollError && <p className="formError" role="status">{pollError}</p>}
      {!request && savedId && <p role="status">Checking your existing weighing request…</p>}
      {!request && !savedId && <form className="formGrid" onSubmit={send}>
        {stations === null ? <p className="full" role="status">Checking connected devices…</p> : <>
          <label className="full">Weigh Station<select required value={selected} disabled={!available.length || busy || Boolean(sendingId.current)} onChange={e => setSelected(e.target.value)}>
            <option value="">Select a station…</option>
            {stations.map(row => {
              const unavailable = weighStationProblem(row);
              return <option key={row.id} value={row.id} disabled={Boolean(unavailable)}>{row.name}{unavailable ? ` · ${unavailable}` : ""}</option>;
            })}
          </select></label>
          {!stations.length && !error && <p className="full">No Weigh Stations are paired. Add one in <strong>Settings → Connected Devices</strong>.</p>}
          {stations.length > 0 && !available.length && <p className="full">No Weigh Stations are available. Check power, network, permissions and firmware, then refresh.</p>}
          {available.length > 0 && <p className="full">You can weigh this spool without an RFID tag. MakerVault will ask you to review the reading before updating inventory.</p>}
        </>}
        <div className="formActions full">
          <button type="button" onClick={loadStations} disabled={busy || stations === null || Boolean(sendingId.current)}>Refresh stations</button>
          <button className="primary" disabled={busy || !selected}>{busy ? "Sending…" : sendingId.current ? "Retry request" : "Send weighing request"}</button>
        </div>
      </form>}
      {request && <>
        <div className="settingsCallout" role="status">
          {station && <strong>{station.name}</strong>}
          <p>{weighRequestStatus(request.status)}</p>
          {request.status === "accepted" && <p>If the station asks for an empty spool weight, enter or select a verified weight on the station. Confirm the final reading here.</p>}
          {active && request.expires_at && <p className="muted">Expires at {new Date(request.expires_at).toLocaleTimeString()}.</p>}
          {request.error && <p>{typeof request.error === "string" ? request.error : request.error.message}</p>}
        </div>
        {preview && (request.status === "ready" || request.status === "confirmed") && <dl className="weighSpoolReadings">
          <div><dt>Previous remaining weight</dt><dd>{grams(preview.previous_spool_weight_g ?? preview.previous_weight_g ?? spool.remaining_weight_g)}</dd></div>
          <div><dt>Gross measurement</dt><dd>{grams(preview.gross_weight_g)}</dd></div>
          <div><dt>Empty spool weight</dt><dd>{grams(preview.tare_weight_g)}</dd></div>
          <div><dt>Remaining filament</dt><dd><strong>{grams(preview.remaining_weight_g ?? preview.net_weight_g)}</strong></dd></div>
          {preview.remaining_percent != null && <div><dt>Remaining percentage</dt><dd>{preview.remaining_percent}%</dd></div>}
          {(preview.original_capacity_g ?? preview.initial_weight_g) != null && <div><dt>Original filament weight</dt><dd>{grams(preview.original_capacity_g ?? preview.initial_weight_g)}</dd></div>}
          {(preview.difference_g ?? preview.delta_g) != null && <div><dt>Change from previous weight</dt><dd>{grams(preview.difference_g ?? preview.delta_g)}</dd></div>}
        </dl>}
        <div className="formActions">
          {active && <button type="button" disabled={busy} onClick={() => decide("cancel")}>Cancel weighing</button>}
          {request.status === "ready" && <button type="button" className="primary" disabled={busy || !preview || !request.preview_id} onClick={() => decide("confirm")}>{busy ? "Please wait…" : "Confirm weight update"}</button>}
          {!active && request.status !== "confirmed" && <button type="button" onClick={restart}>Start again</button>}
          {active && <small className="weighSpoolReminder">Closing this window does not cancel an active request. Reopen Weigh spool to review it.</small>}
          {!active && <button type="button" onClick={onClose}>Close</button>}
        </div>
      </>}
    </div>
  </Modal>;
}
