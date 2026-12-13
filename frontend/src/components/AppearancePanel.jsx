import React, { useLayoutEffect } from "react";
import { DEFAULT_APPEARANCE, MODES, PALETTES } from "../hooks/useAppearance";

export default function AppearancePanel({ appearance }) {
  const { draft, previewing, canReset, busy, error, notice, choose, save, discardPreview } = appearance;
  useLayoutEffect(() => discardPreview, [discardPreview]);

  return <section className="panel settingsPanel" id="settings-appearance-panel" role="tabpanel" aria-labelledby="settings-appearance-tab">
    <div className="panelHead"><div><h3>Appearance</h3><p>Choose a mode and colour palette for your MakerVault account.</p></div></div>
    <form className="appearanceForm" onSubmit={event => { event.preventDefault(); if (!busy && previewing) save(draft); }}>
      <label htmlFor="appearance-mode">Colour mode</label>
      <select id="appearance-mode" aria-describedby="appearance-mode-help" value={draft.mode} disabled={busy} onChange={event => choose({mode: event.target.value})}>
        {MODES.map(([id, name]) => <option value={id} key={id}>{name}</option>)}
      </select>
      <p className="appearancePreviewHelp" id="appearance-mode-help">Follow device switches when your device changes between light and dark.</p>
      <label htmlFor="appearance-palette">Colour palette</label>
      <select id="appearance-palette" aria-describedby="appearance-preview-help" value={draft.palette} disabled={busy} onChange={event => choose({palette: event.target.value})}>
        {PALETTES.map(([id, name]) => <option value={id} key={id}>{name}</option>)}
      </select>
      <p className="appearancePreviewHelp" id="appearance-preview-help">
        Preview changes here before saving. Leaving Appearance discards an unsaved preview.
      </p>
      <div className="appearancePreview" role="group" aria-labelledby="appearance-preview-label">
        <strong id="appearance-preview-label">{previewing ? "Unsaved preview" : "Current palette"}</strong>
        <div className="toolbarActions">
          <span className="appearancePreviewAction">Primary action</span>
          <span className="appearancePreviewFocus">Focus</span>
        </div>
      </div>
      <div className="toolbarActions">
        <button className="primary" type="submit" disabled={busy || !previewing}>Save appearance</button>
        {previewing && <button type="button" disabled={busy} onClick={discardPreview}>Cancel preview</button>}
        <button type="button" disabled={busy || !canReset} onClick={() => save(DEFAULT_APPEARANCE)}>Reset to default</button>
      </div>
      {error && <p className="formError" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
    </form>
  </section>;
}
