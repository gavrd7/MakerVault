import React, { useState } from "react";
import { apiFetch } from "../api";

const PALETTES = [
  ["original", "Original"],
  ["ocean", "Ocean"],
  ["plum", "Plum"],
  ["forest", "Forest"],
  ["ember", "Ember"],
  ["graphite", "Graphite"],
  ["midnight", "Midnight"],
];

export default function AppearancePanel() {
  const [saved, setSaved] = useState(() => {
    const palette = document.documentElement.dataset.mvPalette;
    return PALETTES.some(([id]) => id === palette) ? palette : "original";
  });
  const [draft, setDraft] = useState(saved);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function save(palette) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await apiFetch("/api/account/appearance/", { method: "PATCH", body: { palette } });
      document.documentElement.dataset.mvPalette = result.palette;
      setSaved(result.palette);
      setDraft(result.palette);
      setNotice(palette === "original" ? "Original palette restored." : "Appearance saved.");
    } catch (err) {
      setError(err.message || "Could not save your appearance.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="panel settingsPanel">
    <div className="panelHead"><div><h3>Appearance</h3><p>Choose an accent palette for your MakerVault account.</p></div></div>
    <form className="appearanceForm" onSubmit={event => { event.preventDefault(); if (!busy && draft !== saved) save(draft); }}>
      <label htmlFor="appearance-palette">Accent palette</label>
      <select id="appearance-palette" value={draft} disabled={busy} onChange={event => {
        setDraft(event.target.value); setNotice(""); setError("");
      }}>
        {PALETTES.map(([id, name]) => <option value={id} key={id}>{name}</option>)}
      </select>
      <div className="appearancePreview" data-mv-palette={draft} aria-label="Palette preview">
        <strong>Preview</strong>
        <div className="toolbarActions">
          <span className="appearancePreviewAction">Primary action</span>
          <span className="appearancePreviewFocus">Focus</span>
        </div>
      </div>
      <div className="toolbarActions">
        <button className="primary" type="submit" disabled={busy || draft === saved}>Save appearance</button>
        <button type="button" disabled={busy || (draft === "original" && saved === "original")} onClick={() => {
          if (saved === "original") { setDraft("original"); setNotice("Original palette restored."); setError(""); }
          else save("original");
        }}>Reset to default</button>
      </div>
      {error && <p className="formError" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
    </form>
  </section>;
}
