import React, { useEffect, useState } from "react";
import { apiFetch } from "../api";
import "./ApiKeysPanel.css";

const endpoint = "/api/account/notifications/";
const events = [
  ["print_completed", "Print completed"],
  ["print_failed", "Print failed"],
  ["upcoming", "Project due today or tomorrow"],
  ["overdue", "Project overdue"],
];

export default function NotificationsPanel() {
  const [result, setResult] = useState(null);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch(endpoint).then(data => {
      if (active) {
        setResult(data);
        setDraft(data.preferences);
      }
    }).catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, []);

  function change(key, value) {
    setDraft({ ...draft, [key]: value });
    setSaved(false);
    setError("");
  }

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      const data = await apiFetch(endpoint, { method: "POST", body: draft });
      setResult(data);
      setDraft(data.preferences);
      setDraft(data.preferences);
      setSaved(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="apiKeysPanel">
    <div className="apiKeysIntro">
      <h4>Notifications</h4>
      <p>Preview only. You can save your preferences, but no messages will be sent.</p>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {!draft && !error && <p role="status">Loading preferences…</p>}
    {draft && <form className="apiKeysForm" onSubmit={save}>
      <fieldset className="apiKeysScopes" disabled={busy}>
        <legend>Events</legend>
        <div className="apiKeysScopeList">
          {events.map(([key, label]) => <label className="apiKeysScope" key={key}>
            <input type="checkbox" checked={draft[key]} onChange={e => change(key, e.target.checked)} />
            <span>{label}</span>
          </label>)}
        </div>
      </fieldset>
      <div className="apiKeysField">
        <label htmlFor="notification-zone">Time zone</label>
        <select id="notification-zone" disabled={busy} value={draft.time_zone}
          onChange={e => change("time_zone", e.target.value)}>
          {result.time_zones.map(zone => <option key={zone}>{zone}</option>)}
        </select>
      </div>
      <div className="apiKeysActions">
        <button type="submit" disabled={busy}>{busy ? "Saving…" : "Save preferences"}</button>
        {saved && <span role="status">Preferences saved</span>}
      </div>
      {(draft.upcoming || draft.overdue) && <div className="apiKeysIntro">
        <h4>Deadline preview</h4>
        {draft !== result.preferences ? <p>Save to refresh the preview.</p> : <>
          {draft.upcoming && <p>Due today or tomorrow: {result.preview.upcoming}</p>}
          {draft.overdue && <p>Overdue: {result.preview.overdue}</p>}
        </>}
      </div>}
    </form>}
  </div>;
}
