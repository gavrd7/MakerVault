import React from "react";
import {createRoot} from "react-dom/client";
import ProjectsPage from "../../src/components/ProjectsPage.jsx";
import ProjectTemplateModal from "../../src/components/ProjectTemplateModal.jsx";
import "../../src/styles.css";

const project = {id: "existing", name: "Original", updated_at: "current", summary: "A useful jig",
  bom: [{name: "Screws", quantity: 3, unit: "item"}, {name: "Washers", quantity: 3, unit: "item"}], files: [{id: "guide", name: "Build guide"}], gallery: []};
const mode = new URLSearchParams(location.search).get("mode") || "manage";
const config = {permissions: {add_project: true, change_project: true, delete_project: true, add_printedpart: true, add_wiringdiagram: true}};
createRoot(document.getElementById("root")).render(mode === "workspace" ? <ProjectsPage
  projects={[project]} openProjectId={project.id} config={config}
  inventory={[]} boards={[]} components={[]}
/> : <ProjectTemplateModal
  mode={mode} source={mode === "clone" ? project : undefined} projects={[project]}
  inventory={[]} boards={[]} components={[]} currency="GBP"
  permissions={{add_project: true, change_project: true, delete_project: true, add_file: true}}
  onClose={() => {document.title = "Closed";}}
  onProjectSaved={value => {document.title = value.name;}}
/>);
