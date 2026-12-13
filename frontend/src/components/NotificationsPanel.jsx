import React, { useEffect, useRef, useState } from "react";
import { apiFetch } from "../api";
import { Modal } from "./Common";
import "./ApiKeysPanel.css";
import NotificationProviders, { ProviderTest } from "./NotificationProviders";

const endpoint = "/api/account/notifications/";

async function subscribe(publicKey) {
  if (!navigator.serviceWorker || !window.PushManager || !window.Notification) {
    throw new Error("Push requires a supported browser and HTTPS.");
  }
  if (await Notification.requestPermission() !== "granted") throw new Error("Notifications are blocked on this device.");
  const registration = await navigator.serviceWorker.register(endpoint + "worker.js");
  if (!registration.active) {
    const worker = registration.installing || registration.waiting;
    if (worker) await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Push registration timed out.")), 15000);
      worker.onstatechange = () => {
        if (worker.state === "activated") { clearTimeout(timer); resolve(); }
      };
    });
  }
  const key = Uint8Array.from(atob(publicKey.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
  return (await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key })).toJSON();
}

export default function NotificationsPanel() {
  const [result, setResult] = useState(null);
  const [testChannel, setTestChannel] = useState("");
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  function load(data) {
    setResult(data);
    setTestChannel("");
    setDraft(data.preferences);
  }
  useEffect(() => {
    let active = true;
    apiFetch(endpoint).then(data => { if (active) load(data); })
      .catch(err => { if (active) setError(err.message); });
    return () => { active = false; };
  }, []);

  const options = draft?.options || result?.options;
  const dirty = draft !== result?.preferences;
  function change(values) {
    setDraft({ ...draft, ...values });
    setNotice("");
    setError("");
  }
  function update(values) { change({ options: { ...options, ...values } }); }
  function toggle(group, key) {
    const current = options[group];
    update({ [group]: current.includes(key) ? current.filter(k => k !== key) : [...current, key] });
  }

  async function reload(removed) {
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const data = await apiFetch(endpoint);
      setResult(data);
      setTestChannel("");
      setDraft(current => {
        if (current === result.preferences) return data.preferences;
        const pending = current.options || result.options;
        return { ...current, options: { ...pending, channels: pending.channels.filter(k => k !== removed) } };
      });
    }
    finally { setBusy(false); }
  }

  async function submit(test) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const body = test ? { action: "test", channel: testChannel || undefined } : { ...draft, options };
      if (!test && options.channels.includes("push") && !result.options.channels.includes("push")) {
        body.subscription = await subscribe(result.public_key);
      }
      const data = await apiFetch(endpoint, { method: "POST", body });
      if (!test) load(data);
      else window.dispatchEvent(new Event("mv-inbox-changed"));
      setNotice(test ? "Test queued. Check the notification centre for delivery status." : "Preferences saved.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="apiKeysPanel">
    <div className="apiKeysIntro">
      <h4>Notifications</h4>
      <p>Choose where to receive alerts. Clear all channels to turn notifications off.</p>
    </div>
    {!draft && !error && <p role="status">Loading preferences…</p>}
    {result?.can_configure && <NotificationProviders result={result} disabled={busy} reload={reload} subscribe={subscribe} />}
    {draft && <form className="apiKeysForm" onSubmit={e => { e.preventDefault(); submit(false); }}>
      <fieldset className="apiKeysScopes" disabled={busy}>
        <legend>Delivery channels</legend>
        <div className="apiKeysScopeList">
          {Object.entries(result.channels).map(([key, label]) => {
            const checked = options.channels.includes(key);
            const unavailable = !result.available.includes(key);
            return <div className="apiKeysActions" key={key}><label className="apiKeysScope">
              <input type="checkbox" checked={checked} disabled={unavailable && !checked}
                onChange={() => toggle("channels", key)} />
              <span>{label}{unavailable && (key === "email" ? (result.email_verified ? " (configure SMTP)" : " (verify your account email)") : " (not configured)")}</span>
            </label>
              {!unavailable && key !== "inbox" && (key === "email" || !result.can_configure) &&
                <ProviderTest name={key} result={result} subscribe={subscribe} disabled={busy} />}
            </div>;
          })}
          <small>External channels receive alert details. Browser push uses the last registered device and shows a generic alert.</small>
        </div>
      </fieldset>
      {Object.entries(result.groups).map(([title, events]) => <details key={title}>
        <summary style={{ cursor: "pointer", paddingBlock: 8 }}>{title}</summary>
        <fieldset className="apiKeysScopes" disabled={busy} aria-label={title}>
          <div className="apiKeysScopeList">
            {Object.entries(events).map(([key, label]) => <React.Fragment key={key}>
              <label className="apiKeysScope">
                <input type="checkbox" checked={draft[key] ?? options.events.includes(key)}
                  onChange={() => key in draft ? change({ [key]: !draft[key] }) : toggle("events", key)} />
                <span>{label}</span>
              </label>
              {key === "update" && <small>Checks GitHub for releases every six hours.</small>}
              {options.events.includes(key) && Object.entries({ filament: "grams", stock: "units", maintenance: "hours" })
                .filter(([event]) => event === key).map(([, field]) => <div key={field} className="apiKeysField">
                  <label htmlFor={field}>Threshold ({field})</label>
                  <input id={field} type="number" min="1" max="100000" required value={options[field]}
                    onChange={e => update({ [field]: e.target.valueAsNumber || "" })} />
                </div>)}
            </React.Fragment>)}
          </div>
        </fieldset>
      </details>)}
      <div className="apiKeysField">
        <label htmlFor="notification-zone">Time zone</label>
        <select id="notification-zone" disabled={busy} value={draft.time_zone}
          onChange={e => change({ time_zone: e.target.value })}>
          {result.time_zones.map(zone => <option key={zone}>{zone}</option>)}
        </select>
      </div>
      <fieldset className="apiKeysScopes" disabled={busy}>
        <legend>Quiet hours for external delivery</legend>
        <div className="apiKeysScopeList">
          {["start", "end"].map(key => <div className="apiKeysField" key={key}>
            <label htmlFor={"quiet-" + key}>{key === "start" ? "From" : "Until"}</label>
            <input id={"quiet-" + key} type="time" value={options[key]} onChange={e => update({ [key]: e.target.value })} />
          </div>)}
          <button type="button" onClick={() => update({ start: "", end: "" })}>Clear quiet hours</button>
        </div>
      </fieldset>
      {(draft.upcoming || draft.overdue) && <div className="apiKeysIntro">
        <h4>Deadline preview</h4>
        {dirty ? <p>Save to refresh the preview.</p> : <>
          {draft.upcoming && <p>Due today or tomorrow: {result.preview.upcoming}</p>}
          {draft.overdue && <p>Overdue: {result.preview.overdue}</p>}
        </>}
      </div>}
      {!dirty && options.channels.length > 1 && <div className="apiKeysField">
        <label htmlFor="notify-test">Test destination</label>
        <select id="notify-test" value={testChannel} disabled={busy} onChange={e => setTestChannel(e.target.value)}>
          <option value="">All enabled channels</option>
          {options.channels.map(name => <option key={name} value={name}>{result.channels[name]}</option>)}
        </select>
      </div>}
      <div className="apiKeysActions">
        <button type="submit" disabled={busy}>Save preferences</button>
        <button type="button" disabled={busy || dirty || !options.channels.length}
          onClick={() => submit(true)}>Send test now</button>
      </div>
    </form>}
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}

export function NotificationCentre() {
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState({ unread: 0, items: [] });
  const [error, setError] = useState("");
  const path = endpoint + "inbox/";
  const sequence = useRef(0);
  useEffect(() => {
    const refresh = () => {
      if (document.hidden) return;
      const id = ++sequence.current;
      apiFetch(path + (open ? "" : "?count=1")).then(data => {
        if (id === sequence.current) { setResult(data); setError(""); }
      }).catch(err => { if (id === sequence.current) setError(err.message); });
    };
    refresh();
    const timer = setInterval(refresh, 60000);
    window.addEventListener("mv-inbox-changed", refresh);
    return () => {
      sequence.current++;
      clearInterval(timer);
      window.removeEventListener("mv-inbox-changed", refresh);
    };
  }, [open]);

  useEffect(() => {
    let stream;
    const refresh = () => window.dispatchEvent(new Event("mv-inbox-changed"));
    function connect() {
      stream?.close();
      if (document.hidden || !window.EventSource) return;
      stream = new window.EventSource(endpoint + "events/");
      stream.onmessage = refresh;
    }
    function visibility() {
      connect();
      if (!document.hidden) refresh();
    }
    connect();
    document.addEventListener("visibilitychange", visibility);
    return () => {
      stream?.close();
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);

  async function markRead() {
    try {
      await apiFetch(path, { method: "POST", body: { through: result.items[0].id } });
      window.dispatchEvent(new Event("mv-inbox-changed"));
    } catch (err) { setError(err.message); }
  }
  return <>
    <button type="button" onClick={() => setOpen(true)} aria-label={"Notifications, " + result.unread + " unread"}>
      <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" />
      </svg>{result.unread > 0 && <span> {result.unread}</span>}
    </button>
    {open && <Modal title="Notifications" onClose={() => setOpen(false)}>
      <div className="apiKeysPanel">
        {error && <p role="alert">{error}</p>}
        {result.unread > 0 && result.items.length > 0 && <button onClick={markRead}>Mark all as read</button>}
        {!result.items.length && !error && <p>No recent notifications. Choose alerts in Settings → User Account → Notifications.</p>}
        {result.items.map(item => <div className="apiKeysRow" key={item.id}>
          <div className="apiKeysRowInfo">
            {item.unread ? <strong>{item.message}</strong> : <span>{item.message}</span>}
            <small>{new Date(item.created).toLocaleString()}</small>
            {Object.entries(item.deliveries).map(([name, state]) => <small key={name}>{name} · {state}</small>)}
          </div>
        </div>)}
      </div>
    </Modal>}
  </>;
}
