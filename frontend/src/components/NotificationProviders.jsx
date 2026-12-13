import React, { useState } from "react";
import { apiFetch } from "../api";

const hints = {
  gotify: "Use the /message endpoint and application token.",
  apprise: "Use the saved configuration endpoint ending in /notify/CONFIG_KEY.",
  ntfy: "Use the full private topic URL. Add an access token if required.",
  home_assistant: "Use the /api/services/notify/SERVICE endpoint and a long-lived access token.",
  push: "Generate the signing keys once for this instance. Push services receive the contact email. Each user must opt in on their device.",
};

export default function NotificationProviders({ result, disabled, reload }) {
  const [name, setName] = useState("gotify");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const push = name === "push";
  const saved = result.saved_routes.includes(name);
  const active = result.options.channels.includes(name);

  async function configure(form, remove = false) {
    const body = remove ? { action: "remove", provider: name }
      : { action: push ? "push" : "save", provider: name, ...Object.fromEntries(new FormData(form)) };
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiFetch("/api/account/notifications/providers/", { method: "POST", body });
      form.reset();
      await reload();
      setNotice(remove ? "Saved destination removed." : "Saved. Select the channel below and save preferences to enable it.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return <details>
    <summary style={{ cursor: "pointer", paddingBlock: 8 }}>Configure notification providers</summary>
    <form className="apiKeysForm" autoComplete="off" onSubmit={e => { e.preventDefault(); configure(e.currentTarget); }}>
      <div className="apiKeysField">
        <label htmlFor="notify-provider">Provider</label>
        <select id="notify-provider" disabled={busy} value={name} onChange={e => {
          setName(e.target.value);
          setError("");
          setNotice("");
        }}>
          {Object.keys(hints).map(k => <option key={k} value={k}>{result.channels[k]}</option>)}
        </select>
      </div>
      {disabled ? <p>Save pending preferences before configuring providers.</p>
        : push && result.push_environment ? <p>Browser push keys are managed in the environment.</p>
        : push && result.public_key ? <p>Browser push signing keys are configured.</p>
        : active ? <p>Disable this channel and save preferences before replacing its destination.</p>
        : <fieldset key={name} className="apiKeysScopes" disabled={busy}>
          <legend>{result.channels[name]}</legend>
          <div className="apiKeysScopeList">
            <p>{hints[name]}</p>
            {push ? <div className="apiKeysField">
              <label htmlFor="push-contact">Administrator contact email</label>
              <input type="email" id="push-contact" name="contact" required />
            </div> : <>
              <small>For your account only. Saved details are encrypted and hidden. Enter the complete destination on each save.</small>
              <div className="apiKeysField">
                <label htmlFor="notify-url">HTTPS destination</label>
                <input type="url" autoComplete="off" autoCapitalize="none" spellCheck={false} id="notify-url" name="url" placeholder="https://" required />
              </div>
              <div className="apiKeysField">
                <label htmlFor="notify-token">Token (if required)</label>
                <input type="password" autoComplete="new-password" id="notify-token" name="token" />
              </div>
            </>}
            <div className="apiKeysActions">
              <button type="submit">{push ? "Generate push keys" : saved ? "Replace destination" : "Save destination"}</button>
              {saved && <button type="button" onClick={e => {
                if (window.confirm("Remove this saved destination and use any environment setting?")) configure(e.currentTarget.form, true);
              }}>Remove destination</button>}
            </div>
          </div>
        </fieldset>}
      {error && <p role="alert" className="error">{error}</p>}
      {notice && <p role="status">{notice}</p>}
    </form>
  </details>;
}
