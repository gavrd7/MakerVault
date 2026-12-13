import React, { useState } from "react";
import { apiFetch } from "../api";

export default function SmtpSettings({ settings, onChange }) {
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const source = settings.smtp_source;
  function edit() {
    setDraft({ ...settings.smtp, username: "", password: "", timeout: settings.smtp_timeout });
    setNotice("");
    setError("");
  }
  async function save(body) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await apiFetch("/api/settings/account-onboarding/", { method: "POST", body });
      onChange(result.settings);
      setDraft(null);
      setNotice("SMTP settings updated.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  function field(key, label, type = "text", props = {}) {
    return <label><span>{label}</span>
      <input type={type} value={draft[key]} {...props} onChange={e =>
        setDraft({ ...draft, [key]: type === "number" ? e.target.valueAsNumber || "" : e.target.value })} />
    </label>;
  }
  return <div className="settingsCallout">
    <strong>SMTP settings</strong>
    <p>{source === "unreadable" ? "Saved settings could not be decrypted. Replace them or restore .env."
      : source === "settings" ? "Using saved settings instead of .env." : "Using .env settings."}</p>
    {draft ? <form className="settingsForm" onSubmit={e => { e.preventDefault(); save(draft); }}>
      {field("host", "SMTP host", "text", { required: true })}
      {field("port", "Port", "number", { min: 1, max: 65535, required: true })}
      <label><span>Transport</span><select value={draft.transport} onChange={e => setDraft({ ...draft, transport: e.target.value })}>
        <option>STARTTLS</option><option>SSL</option><option value="Plain">Plain (trusted relay only)</option>
      </select></label>
      {field("from_email", "Sender address", "text", { required: true })}
      {field("timeout", "Timeout (seconds)", "number", { min: 1, max: 60, required: true })}
      <p>Re-enter both credentials each time you save. Leave both blank for an unauthenticated relay.</p>
      {field("username", "Username", "text", { autoComplete: "off" })}
      {field("password", "Password", "password", { autoComplete: "new-password" })}
      <div className="settingsActions">
        <button disabled={busy}>Save SMTP settings</button>
        <button type="button" disabled={busy} onClick={() => { setDraft(null); setError(""); }}>Cancel</button>
      </div>
    </form> : <div className="settingsActions">
      <button type="button" disabled={busy} onClick={edit}>Configure SMTP</button>
      {source !== "environment" && <button type="button" disabled={busy} onClick={() => {
        if (window.confirm("Delete the saved SMTP configuration and use .env settings?")) save({ action: "environment" });
      }}>Restore .env settings</button>}
    </div>}
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}
