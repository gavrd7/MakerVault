import React, { useState } from "react";
import { apiFetch } from "../api";

const hints = {
  gotify: "Use the /message endpoint and application token.",
  apprise: "Use the saved configuration endpoint ending in /notify/CONFIG_KEY.",
  ntfy: "Use the full private topic URL. Add an access token if required.",
  home_assistant: "Use the /api/services/notify/SERVICE endpoint and a long-lived access token.",
  push: "Generate the signing keys once for this instance. Push services receive the contact email. Each user must opt in on their device.",
};

export function ProviderTest({ name, result, subscribe, disabled }) {
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const label = result.channels[name];

  async function test() {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const body = { action: "provider_test", channel: name };
      if (name === "push") body.subscription = await subscribe(result.public_key);
      await apiFetch("/api/account/notifications/", { method: "POST", body });
      window.dispatchEvent(new Event("mv-inbox-changed"));
      setStatus(label + " test queued. Check the bell for delivery status.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  return <>
    <button type="button" disabled={busy || disabled} aria-label={"Test " + label} onClick={test}>Test</button>
    {status && <small role="status">{status}</small>}
    {error && <small role="alert" className="error">{error}</small>}
  </>;
}

export default function NotificationProviders({ result, disabled, reload, subscribe }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const push = name === "push";
  const label = result.channels[name];
  const available = result.available.includes(name);
  const saved = push ? result.public_key && !result.push_environment : result.saved_routes.includes(name);
  const locked = disabled || busy;

  function select(key) {
    setName(name === key ? "" : key);
    setEdit(null);
    setNotice("");
    setError("");
  }

  async function configure(action, form) {
    if (action === "remove" && !window.confirm(push
      ? "Remove browser push keys for the entire instance? All users will need to register their devices again."
      : "Remove " + label + " and turn off its alerts for your account?")) return;
    const body = { action, provider: name };
    if (push && action === "remove") body.confirm_instance = true;
    if (form) {
      Object.assign(body, Object.fromEntries(new FormData(form)));
      if (edit?.has_token && !body.token && !body.clear_token) {
        if (body.url !== edit.url) {
          setError("Enter a token for the new destination or select Remove saved token.");
          return;
        }
        body.keep_token = true;
      }
      if (body.clear_token) body.token = "";
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const data = await apiFetch("/api/account/notifications/providers/", { method: "POST", body });
      if (action === "edit") {
        setEdit(data);
        return;
      }
      form?.reset();
      setEdit(null);
      await reload(action === "remove" ? name : null);
      setNotice(action === "remove" ? label + " removed." : label + " saved.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="apiKeysIntro">
    <h4>Notification providers</h4>
    <div className="settingsAccountSelector apiKeysActions" role="group" aria-label="Notification providers">
      {Object.keys(hints).map(key => <button key={key} type="button" disabled={locked}
        onClick={() => select(key)} className={key === name ? "active" : ""} aria-expanded={name === key}>
        {result.channels[key]}
      </button>)}
    </div>
    {name && <fieldset key={name} className="apiKeysScopes" disabled={locked}>
      <legend>{label}</legend>
      <div className="apiKeysScopeList">
        {available && !edit && <div className="apiKeysActions">
          <ProviderTest name={name} result={result} subscribe={subscribe} disabled={locked} />
          {saved && <>
            <button type="button" onClick={() => configure("edit")}>Edit</button>
            <button type="button" className="danger" onClick={() => configure("remove")}>Remove</button>
          </>}
        </div>}
        {push && result.push_environment ? <p>Push keys are managed in the environment.</p>
          : saved && !edit ? <small>{push ? "Signing keys apply to the whole instance."
            : result.options.channels.includes(name) ? "Delivery enabled" : "Saved · Delivery off"}</small>
          : <form autoComplete="off" className="apiKeysForm"
              onSubmit={e => { e.preventDefault(); configure(push && !edit ? "push" : "save", e.currentTarget); }}>
            <p>{push && edit ? "Update the instance contact without changing signing keys." : hints[name]}</p>
            {push ? <div className="apiKeysField">
              <label htmlFor="push-contact">Administrator contact email</label>
              <input type="email" id="push-contact" name="contact" defaultValue={edit?.contact} required />
            </div> : <>
              {available && !saved && <small>Configured in the environment. Saving here overrides it for your account.</small>}
              <div className="apiKeysField">
                <label htmlFor="notify-url">HTTPS destination</label>
                <input type="url" autoComplete="off" autoCapitalize="none" spellCheck={false} id="notify-url"
                  defaultValue={edit?.url} name="url" placeholder="https://" required />
              </div>
              <div className="apiKeysField">
                <label htmlFor="notify-token">Token (if required)</label>
                <input type="password" autoComplete="new-password" id="notify-token" name="token"
                  placeholder={edit?.has_token ? "Leave blank to keep the saved token" : ""} />
              </div>
              {edit?.has_token && <label className="apiKeysScope">
                <input type="checkbox" name="clear_token" />Remove saved token
              </label>}
            </>}
            <div className="apiKeysActions">
              <button type="submit">{edit ? "Save changes" : push ? "Generate push keys" : "Save destination"}</button>
              {edit && <button type="button" onClick={() => { setEdit(null); setError(""); }}>Cancel</button>}
            </div>
          </form>}
        {error && <p role="alert" className="error">{error}</p>}
        {notice && <p role="status">{notice}</p>}
      </div>
    </fieldset>}
  </section>;
}
