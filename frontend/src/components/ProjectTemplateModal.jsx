import React, {useEffect, useRef, useState} from "react";
import {apiFetch} from "../api";
import {Modal} from "./Common";
import {BomItemModal} from "./ProjectBomSection";
import "./projectTemplateModal.css";

const templatesUrl = "/api/project-templates/";
const emptyProject = {summary: "", description: "", notes: "", tags: [], reference_url: "", priority: null};
const templateUrl = id => `${templatesUrl}${id}/`;

function errorText(error) {
  return Object.values(error.fields || {}).flat().join(" ") || error.message;
}

function Requirements({rows, boards, components, inventory, target, onEdit, onRemove, onAdd}) {
  const boardsById = new Map((boards || []).map(row => [row.id, row.display_name || row.name]));
  const componentsById = new Map((components || []).map(row => [row.id, row.name]));
  return <section className="projectSection full projectTemplateRequirements">
    <h3>Requirements ({rows.length})</h3>
    {!rows.length && <p>No BOM requirements.</p>}
    {rows.map((row, index) => {
      const known = row.board_id || row.component_id;
      const name = row.name || row.custom_name || boardsById.get(row.board_id) || componentsById.get(row.component_id) || "Catalogue item";
      const free = known && (row.unit || "item") === "item" ? (inventory || []).filter(stock =>
        stock.status === "available" && (!stock.project_id || stock.project_id === target?.id) &&
        (row.board_id ? stock.board_id === row.board_id : stock.component_id === row.component_id)
      ).reduce((total, stock) => total + Number(stock.available_quantity ?? 0), 0) : null;
      return <div className="cameraSourceRow" key={index}>
        <div className="cameraSourceIdentity"><strong>{name}</strong>
          <small>{row.quantity} {row.unit}{free !== null ? ` · ${Number(free.toFixed(3))} currently available` : ""}</small>
        </div>
        {onEdit && <div className="cameraSourceActions">
          <button type="button" aria-label={`Edit requirement ${index + 1}`} onClick={() => onEdit(index)}>Edit</button>
          <button type="button" aria-label={`Remove requirement ${index + 1}`} onClick={() => onRemove(index)}>Remove</button>
        </div>}
      </div>;
    })}
    {onAdd && <button type="button" onClick={onAdd}>Add requirement</button>}
  </section>;
}

export default function ProjectTemplateModal({mode, source, kind: initialKind, projects, boards, components, inventory, permissions, currency, onClose, onProjectSaved}) {
  const [rows, setRows] = useState([]);
  const [view, setView] = useState(mode === "manage" ? "list" : mode);
  const [selected, setSelected] = useState(null);
  const [kind, setKind] = useState(initialKind || "project");
  const [name, setName] = useState(source ? `${source.name}${mode === "clone" ? " copy" : ""}`.slice(0, 255) : "");
  const [snapshot, setSnapshot] = useState({bom: []});
  const [targetId, setTargetId] = useState("");
  const [attachments, setAttachments] = useState([]);
  const [copyCover, setCopyCover] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [editLine, setEditLine] = useState(null);
  const pending = useRef(false);

  useEffect(() => {
    if (mode !== "manage") return;
    let active = true;
    apiFetch(templatesUrl).then(data => { if (active) {setRows(data.rows); setLoaded(true);} })
      .catch(err => { if (active) setError(errorText(err)); });
    return () => { active = false; };
  }, [mode]);

  async function execute(callback) {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try { await callback(); }
    catch (err) { setError(errorText(err)); }
    finally { pending.current = false; setBusy(false); }
  }

  function openTemplate(id) {
    execute(async () => {
      const {template} = await apiFetch(templateUrl(id));
      setSelected(template); setKind(template.kind); setSnapshot({ ...template.snapshot, ...(template.kind === "project" ? {project: {...emptyProject, ...template.snapshot.project}} : {}) });
      setName(template.name); setTargetId(""); setView("view");
    });
  }

  function newTemplate(nextKind) {
    setSelected(null); setKind(nextKind); setSnapshot({bom: [], ...(nextKind === "project" ? {project: {...emptyProject}} : {})});
    setName(""); setError(""); setView("edit");
  }

  function goBack() {
    if (busy) return;
    setError("");
    if (view === "edit" && selected) {
      setSnapshot(selected.snapshot); setName(selected.name); setView("view");
    } else { setView("list"); setSelected(null); }
  }

  function save(event) {
    event.preventDefault();
    execute(async () => {
      if (view === "clone") {
        const {project} = await apiFetch(`/api/projects/${source.id}/clone/`, {method: "POST", body: {name, attachment_ids: attachments, copy_cover: copyCover, expected_updated_at: source.updated_at}});
        await onProjectSaved(project, true);
      } else if (view === "capture") {
        await apiFetch(templatesUrl, {method: "POST", body: {name, kind, project_id: source.id}});
        onClose();
      } else if (view === "edit") {
        const {template} = await apiFetch(selected ? templateUrl(selected.id) : templatesUrl, {
          method: selected ? "PATCH" : "POST",
          body: {name, snapshot, ...(selected ? {expected_updated_at: selected.updated_at} : {kind})},
        });
        setRows(current => [...current.filter(item => item.id !== template.id), template].sort((a, b) => a.name.localeCompare(b.name)));
        setSelected(template); setSnapshot(template.snapshot); setView("view");
      } else {
        const {project} = await apiFetch(templateUrl(selected.id) + "apply/", {
          method: "POST", body: {expected_updated_at: selected.updated_at, ...(kind === "project" ? {name} : {project_id: targetId})},
        });
        await onProjectSaved(project, kind === "project");
      }
    });
  }

  function removeTemplate() {
    if (!window.confirm(`Delete “${selected.name}”? Projects already created from it will not change.`)) return;
    execute(async () => {
      await apiFetch(templateUrl(selected.id), {method: "DELETE"});
      setRows(current => current.filter(row => row.id !== selected.id));
      setSelected(null); setView("list");
    });
  }

  const title = view === "clone" ? "Clone project" : view === "capture" ? "Save as template" :
    view === "list" ? "Project and BOM templates" : view === "edit" ? (selected ? "Edit template" : "New template") : "Review template";
  const close = () => { if (!busy) onClose(); };
  if (view === "edit" && editLine !== null) {
    const index = editLine;
    const item = snapshot.bom[index];
    return <BomItemModal item={item && {...item, source_type: item.board_id ? "board" : item.component_id ? "component" : "custom"}}
      boards={boards} components={components} currency={item?.currency || currency || "GBP"}
      onClose={() => setEditLine(null)} onSaved={() => setEditLine(null)}
      onSaveRequirement={body => {
        setSnapshot(current => ({...current, bom: item
          ? current.bom.map((row, i) => i === index ? body : row)
          : [...current.bom, body]}));
      }}/>;
  }
  const projectFields = view === "edit" || view === "view" ? snapshot.project : source;
  const requirements = view === "clone" || view === "capture" ? (source?.bom || []) : snapshot.bom;
  const updateProject = (field, value) => setSnapshot(current => ({...current, project: {...current.project, [field]: value}}));
  const canApply = kind === "project" ? permissions.add_project : permissions.change_project;
  return <Modal title={title} onClose={close} wide mobileForm>
    {error && <p className="formError" role="alert">{error}</p>}
    {view === "list" ? <div className="projectTemplateList">
      <div className="formActions">
        {permissions.add_project && <><button type="button" onClick={() => newTemplate("project")}>New project template</button>
          <button type="button" onClick={() => newTemplate("bom")}>New BOM template</button></>}
      </div>
      {!loaded && !error && <p role="status">Loading templates…</p>}
      {loaded && !rows.length && <p>No saved templates yet.</p>}
      {rows.map(row => <div className="cameraSourceRow" key={row.id}>
        <div className="cameraSourceIdentity"><strong>{row.name}</strong><small>{row.kind === "project" ? "Project template" : "BOM template"}</small></div>
        <button type="button" disabled={busy} onClick={() => openTemplate(row.id)}>Review</button>
      </div>)}
    </div> : <form className="formGrid" onSubmit={save}>
      {(view !== "view" || kind === "project") && <label className="full">{view === "view" || view === "clone" ? "New project name" : "Template name"}
        <input required maxLength={255} value={name} onChange={event => setName(event.target.value)}/>
      </label>}
      {view === "capture" && !initialKind && <label>Template type<select value={kind} onChange={event => setKind(event.target.value)}>
        <option value="project">Project and BOM</option><option value="bom">BOM only</option>
      </select></label>}
      {view === "view" && kind === "bom" && <label className="full">Add requirements to project
        <select required value={targetId} onChange={event => setTargetId(event.target.value)}>
          <option value="">Choose a project…</option>{projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select>
      </label>}
      {view === "edit" && kind === "project" && <>
        <label className="full">Summary<input maxLength={500} value={projectFields.summary} onChange={event => updateProject("summary", event.target.value)}/></label>
        <label className="full">Description<textarea value={projectFields.description} onChange={event => updateProject("description", event.target.value)}/></label>
        <label className="full">Build notes<textarea value={projectFields.notes} onChange={event => updateProject("notes", event.target.value)}/></label>
        <label>Tags<input value={(projectFields.tags || []).join(",")} onChange={event => updateProject("tags", event.target.value.split(","))}/></label>
        <label>Priority<select value={projectFields.priority ?? ""} onChange={event => updateProject("priority", event.target.value ? Number(event.target.value) : null)}>
          <option value="">No priority</option>{[1, 2, 3, 4, 5].map(value => <option key={value} value={value}>P{value}</option>)}
        </select></label>
        <label className="full">Reference URL<input type="url" maxLength={200} value={projectFields.reference_url} onChange={event => updateProject("reference_url", event.target.value)}/></label>
      </>}
      {view !== "edit" && kind === "project" && projectFields && <section className="projectSection full">
        <h3>Project details</h3>
        {projectFields.summary && <p>{projectFields.summary}</p>}
        {projectFields.description && <p className="projectRichText">{projectFields.description}</p>}
        {projectFields.notes && <p className="projectRichText">{projectFields.notes}</p>}
        {!!projectFields.tags?.length && <p>Tags: {projectFields.tags.join(", ")}</p>}
        {projectFields.reference_url && <p>Reference: {projectFields.reference_url}</p>}
        {projectFields.priority && <p>Priority: P{projectFields.priority}</p>}
        <p>New projects start in Planning with no lifecycle dates.</p>
      </section>}
      <Requirements rows={requirements} boards={boards} components={components} inventory={inventory}
        target={projects.find(project => project.id === targetId)}
        onEdit={view === "edit" ? setEditLine : null}
        onRemove={view === "edit" ? index => setSnapshot(current => ({...current, bom: current.bom.filter((_, i) => i !== index)})) : null}
        onAdd={view === "edit" ? () => setEditLine(snapshot.bom.length) : null}/>
      {view === "clone" && permissions.add_file && <fieldset className="full projectTemplateAttachments">
        <legend>Copy attachments (optional)</legend>
        <p>Nothing is selected by default. Copies use your storage quota and do not include file version history or generated G-code.</p>
        {source.cover_image && <label className="projectTemplateAttachment"><input type="checkbox" checked={copyCover} onChange={event => setCopyCover(event.target.checked)}/><span>Project cover</span></label>}
        {[...(source.gallery || []), ...(source.files || [])].filter(file => file.category !== "gcode").map(file =>
          <label className="projectTemplateAttachment" key={file.id}><input type="checkbox" checked={attachments.includes(file.id)} onChange={event =>
            setAttachments(current => event.target.checked ? [...current, file.id] : current.filter(id => id !== file.id))}/><span>{file.name}</span></label>)}
      </fieldset>}
      <p className="full">Inventory and stock allocations are not copied or changed.</p>
      <div className="formActions full">
        {mode === "manage" ? <button type="button" disabled={busy} onClick={goBack}>Back</button> :
          <button type="button" disabled={busy} onClick={close}>Cancel</button>}
        {view === "view" && permissions.change_project && <button type="button" disabled={busy} onClick={() => {setName(selected.name); setView("edit");}}>Edit template</button>}
        {view === "view" && permissions.delete_project && <button type="button" disabled={busy} onClick={removeTemplate}>Delete template</button>}
        {(view !== "view" || canApply) && <button className="primary" disabled={busy}>{busy ? "Working…" :
          view === "clone" ? "Clone project" : view === "edit" || view === "capture" ? "Save template" :
            kind === "project" ? "Create project" : "Add BOM requirements"}</button>}
      </div>
    </form>}
  </Modal>;
}
