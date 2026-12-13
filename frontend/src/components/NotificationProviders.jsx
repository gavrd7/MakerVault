import React, { useState } from "react";
import { apiFetch } from "../api";

const hints = {
  email: "Choose a verified account address for notifications.",
  gotify: "Enter the server URL and application token. MakerVault adds /message to a bare server URL.",
  apprise: "Enter the server URL and configuration key. MakerVault adds /notify/ and the key.",
  ntfy: "Enter the server URL and private topic. MakerVault adds the topic to the URL.",
  home_assistant: "Enter the server URL and long-lived access token. MakerVault adds /api/services/notify/ and the service name. Full endpoint URLs are used as entered.",
  push: "Generate the signing keys once for this instance. Push services receive the contact email. Each user must opt in on their device.",
};

const endpoint = "/api/account/notifications/";

export default function NotificationProviders({ result, disabled, reload, subscribe }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [details, setDetails] = useState(null);
  const [url, setUrl] = useState("");
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const email = name === "email";
  const push = name === "push";
  const label = result.channels[name];
  const available = result.available.includes(name);
  const locked = disabled || busy;
  const managed = !email && (!result.can_configure || (push && result.push_environment));

  function saved(key, data) {
    if (key === "email") return Boolean(data.notification_email);
    if (!data.can_configure) return false;
    if (key === "push") return Boolean(data.public_key && !data.push_environment);
    return data.saved_routes.includes(key);
  }

  const existing = saved(name, result);
  const usesHttp = /^http:\/\//i.test(url.trim());
  const serverOnly = !/^https?:\/\/[^/?#]+\/[^?#]/i.test(url);
  const needsTarget = (name === "ntfy" && serverOnly) ||
    (name === "apprise" && (serverOnly || /^https:\/\/[^/?#]+\/notify\/?(?:[?#]|$)/i.test(url)));
  const keepTarget = details?.has_target && details.url === url;
  const readOnly = existing && !editing;

  async function loadDetails(key, data) {
    setDetails(null);
    setUrl("");
    setEditing(false);
    if (!key || !saved(key, data)) return;
    if (key === "email") {
      setDetails({ email: data.notification_email });
      return;
    }
    const route = await apiFetch(endpoint + "providers/", {
      method: "POST", body: { action: "edit", provider: key },
    });
    setDetails(route);
    setUrl(route.url);
  }

  async function perform(action, form, key = name) {
    if (action === "remove" && !window.confirm(push
      ? "Delete browser push keys for the entire instance? All users will need to register their devices again."
      : "Delete this " + label + " notification destination and turn off its alerts for your account?")) return;
    setBusy(true);
    setNotice("");
    setError("");
    try {
      if (action === "select") {
        setName(key);
        await loadDetails(key, result);
        return;
      }
      if (action === "test") {
        const body = { action: "provider_test", channel: name };
        if (push) body.subscription = await subscribe(result.public_key);
        await apiFetch(endpoint, { method: "POST", body });
        window.dispatchEvent(new Event("mv-inbox-changed"));
        setNotice(label + " test queued. Check the bell for delivery status.");
        return;
      }
      const remove = action === "remove";
      const body = { action, provider: name };
      if (form) Object.assign(body, Object.fromEntries(new FormData(form)));
      if (email) body.action = remove ? "remove_email" : "assign_email";
      if (push && remove) body.confirm_instance = true;
      if (push && !existing && !remove) body.action = "push";
      if (!remove && details?.has_token && !body.token && !body.clear_token) {
        if (body.url !== details.url) {
          setError("Enter a token for the new destination or select Remove saved token.");
          return;
        }
        body.keep_token = true;
      }
      if (body.clear_token) body.token = "";
      await apiFetch(email ? endpoint : endpoint + "providers/", { method: "POST", body });
      form?.reset();
      const data = await reload(remove ? name : null);
      await loadDetails(name, data);
      setNotice(label + (remove ? " destination deleted." : " saved."));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function edit(value) {
    setEditing(value);
    setUrl(details?.url || "");
    setNotice("");
    setError("");
  }

  return <section className="apiKeysIntro">
    <h4>Notification providers</h4>
    <div className="settingsAccountSelector apiKeysActions" role="group" aria-label="Notification providers">
      {Object.keys(hints).filter(key => key === "email" || result.can_configure || result.available.includes(key))
        .map(key => <button key={key} type="button" disabled={locked}
          onClick={() => perform("select", null, name === key ? "" : key)}
          className={key === name ? "active" : ""} aria-expanded={name === key}>
          {result.channels[key]}
        </button>)}
    </div>
    {name && <fieldset key={name} className="apiKeysScopes" disabled={locked}>
      <legend>{label}</legend>
      <div className="apiKeysScopeList">
        <form autoComplete="off" className="apiKeysForm" key={readOnly ? "view" : "form"}
          onSubmit={e => { e.preventDefault(); if (!readOnly && !managed) perform("save", e.currentTarget); }}>
          {managed ? <p>This provider is managed by the server administrator.</p>
            : existing && !details ? (busy && <p>Loading destination…</p>) : <>
              <p>{push && existing ? "Editing the administrator contact keeps the existing signing keys." : hints[name]}</p>
              {email ? <div className="apiKeysField">
                <label htmlFor="notify-email">Notification email address</label>
                {readOnly ? <input id="notify-email" value={details.email} readOnly />
                  : <select id="notify-email" name="email" defaultValue={details?.email} required>
                    {result.verified_emails.map(address => <option key={address}>{address}</option>)}
                  </select>}
                {!result.verified_emails.length && <small>Verify an address under User Account → Email addresses first.</small>}
                {existing && !available && <small>Configure SMTP to send email notifications.</small>}
              </div> : push ? <div className="apiKeysField">
                <label htmlFor="push-contact">Administrator contact email</label>
                <input type="email" id="push-contact" name="contact" defaultValue={details?.contact} readOnly={readOnly} required />
              </div> : <>
                {available && !existing && <small>Configured in the environment. Saving here overrides it for your account.</small>}
                <div className="apiKeysField">
                  <label htmlFor="notify-url">HTTPS destination</label>
                  <input type="url" autoComplete="off" autoCapitalize="none" spellCheck={false} id="notify-url"
                    aria-invalid={usesHttp} aria-describedby={usesHttp ? "notify-url-error" : undefined}
                    value={url} onChange={e => setUrl(e.target.value)} name="url" placeholder="https://" readOnly={readOnly} required />
                  {usesHttp && <small id="notify-url-error" role="alert" className="error">
                    HTTP is unsupported, even on a local network. Use the HTTPS address of your server or reverse proxy.
                  </small>}
                </div>
                {name === "home_assistant" && serverOnly &&
                  <div className="apiKeysField">
                    <label htmlFor="notify-service">Notification service</label>
                    <input id="notify-service" name="service" defaultValue={details?.service || "notify"}
                      readOnly={readOnly} required autoCapitalize="none" spellCheck={false} />
                    <small>Use notify for the default service or a device name such as mobile_app_phone.</small>
                  </div>}
                {needsTarget && <div className="apiKeysField">
                  <label htmlFor="notify-target">{name === "apprise" ? "Configuration key" : "Private topic"}</label>
                  <input type="password" id="notify-target" name={name === "apprise" ? "config_key" : "topic"}
                    autoComplete="new-password" required={!keepTarget} readOnly={readOnly}
                    placeholder={keepTarget ? (readOnly ? "••••••••" : "Leave blank to keep the saved value") : ""} />
                  {readOnly && !keepTarget && <small>Select Edit to complete this destination.</small>}
                </div>}
                <div className="apiKeysField">
                  <label htmlFor="notify-token">Token (if required)</label>
                  <input type="password" autoComplete="new-password" id="notify-token" name="token" readOnly={readOnly}
                    placeholder={details?.has_token ? (readOnly ? "••••••••" : "Leave blank to keep the saved token") : ""} />
                </div>
                {editing && details?.has_token && <label className="apiKeysScope">
                  <input type="checkbox" name="clear_token" />Remove saved token
                </label>}
              </>}
            </>}
          <div className="apiKeysActions">
            {!managed && (readOnly ? <>
              <button type="button" disabled={!details} onClick={() => edit(true)}>Edit</button>
              <button type="button" className="danger" onClick={() => perform("remove")}>Delete</button>
            </> : <>
              <button type="submit" disabled={usesHttp || (email && !result.verified_emails.length)}>Save</button>
              {editing && <button type="button" onClick={() => edit(false)}>Cancel</button>}
            </>)}
            {!editing && (available || existing) &&
              <button type="button" disabled={!available || (needsTarget && !keepTarget && existing)} aria-label={"Test " + label} onClick={() => perform("test")}>Test</button>}
          </div>
        </form>
        {error && <p role="alert" className="error">{error}</p>}
        {notice && <p role="status">{notice}</p>}
      </div>
    </fieldset>}
  </section>;
}
