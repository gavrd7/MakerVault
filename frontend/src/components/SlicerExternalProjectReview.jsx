import React from "react";
import { Modal } from "./Common";

export const externalControlLabels = {
  layer_height: "Layer height (mm)",
  initial_layer_print_height: "First layer height (mm)",
  wall_loops: "Wall loops",
  top_shell_layers: "Top shell layers",
  bottom_shell_layers: "Bottom shell layers",
  sparse_infill_density: "Sparse infill (%)",
};

export default function SlicerExternalProjectReview({
  report, preview, replace, busy, error, onClose, onImport, onSearch, onApply, profileCopy, materialSlots = [], onAssign,
}) {
  const counts = report.plates.map(plate => plate.name + " (" + plate.objects.length + ")");
  const requested = [
    ["printer", "Printer", report.profiles?.printer], ["process", "Print settings", report.profiles?.process],
    ...report.materials.filter(material => material.name)
      .map(material => ["filament", "Filament " + material.number, material.name]),
  ].filter(([, , name]) => name);
  const controls = Object.entries(report.controls || {});
  const [selectedSlots, setSelectedSlots] = React.useState({});
  const sourceModels = report.plates.flatMap(plate => plate.objects);
  const channels = new Set(sourceModels.map(model => model.material).filter(Boolean));
  return <Modal title={preview ? "Review 3MF project import" : "Imported 3MF settings"}
    subtitle={report.project_name + (report.application ? " · " + report.application : "")}
    onClose={busy ? () => {} : onClose} wide mobileForm>
    <div className="formGrid">
      <div className="full">
        <strong>{report.models} model instances · {report.unique_meshes} distinct meshes</strong>
        <p>{counts.join(" · ")}</p>
        {!!report.painted_faces && <p>{report.painted_faces} painted facets detected. Review the imported swatches before slicing.</p>}
        {preview && replace && <p>This replaces the current unsaved plate workspace. Saved drafts are unchanged.</p>}
      </div>
      {controls.length > 0 && <div className="full">
        <h3>Translatable print settings</h3>
        <ul>{controls.map(([key, value]) =>
          <li key={key}>{externalControlLabels[key] || key}: {value}</li>)}</ul>
        <p>Apply them after choosing compatible MakerVault profiles. The source file cannot change your printer settings.</p>
      </div>}
      {report.materials.length > 0 && <div className="full">
        <h3>Source filament colours</h3>
        <ul>{report.materials.map(material => <li key={material.number}>
          {material.colour && <span aria-hidden="true" style={{display: "inline-block", width: ".85em",
            height: ".85em", marginRight: ".4em", backgroundColor: material.colour,
            border: "1px solid currentColor", borderRadius: "50%"}}/>}
          {material.number}. {material.name || "Filament"}{material.colour ? " · " + material.colour : ""}
          {" (" + sourceModels.filter(model => model.material === material.number).length + " models)"}
          {!preview && channels.has(material.number) && materialSlots.length > 0 && <label>
            {"Loaded slot for source filament " + material.number}
            <select disabled={busy} value={selectedSlots[material.number] || ""} onChange={event => {
              const value = event.target.value;
              setSelectedSlots(current => ({...current, [material.number]: value}));
            }}>
              <option value="">Leave unassigned</option>
              {materialSlots.map(slot => <option key={slot.id} value={slot.id}>{slot.label}</option>)}
            </select>
          </label>}
        </li>)}</ul>
        <p>Colours do not assign a physical slot. Imported paint swatches can be mapped separately in the existing filament tools.</p>
        {!preview && materialSlots.length > 0 && Object.values(selectedSlots).some(Boolean) &&
          <button type="button" disabled={busy} onClick={() => onAssign(selectedSlots)}>Assign loaded slots to imported models</button>}
      </div>}
      {requested.length > 0 && <div className="full">
        <h3>Profiles requested by the source project</h3>
        <ul>{requested.map(([kind, label, name], index) => <li key={index}>
          <strong>{label}:</strong> {name}{" "}
          {!preview && <button type="button" disabled={busy} onClick={() => onSearch(kind, name)}>Find in catalogue</button>}
        </li>)}</ul>
        <p>Search uses the selected engine’s official catalogue. Downloads require you to choose a match.</p>
      </div>}
      {report.warnings.length > 0 && <div className="full">
        <h3>Review before slicing</h3>
        <ul>{report.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>
      </div>}
      {error && <p role="alert" className="full">{error}</p>}
      <div className="full settingsActions">
        <button type="button" disabled={busy} onClick={onClose}>{preview ? "Cancel" : "Close"}</button>
        {preview && <button type="button" className="primary" disabled={busy} onClick={onImport}>
          {busy ? "Importing…" : "Import project"}</button>}
        {!preview && onApply && <button type="button" className="primary" disabled={busy} onClick={onApply}>
          {busy ? "Checking…" : profileCopy ? "Save translated settings as a profile" : "Apply compatible settings"}
        </button>}
      </div>
    </div>
  </Modal>;
}
