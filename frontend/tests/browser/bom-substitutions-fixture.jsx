import React from "react";
import {createRoot} from "react-dom/client";
import ProjectBomSection from "../../src/components/ProjectBomSection.jsx";
import "../../src/styles.css";

const project = {id: "build", name: "Radio project", bom: [{
  id: 8, name: "Stock resistor", source_type: "component", quantity: 3, unit: "item",
  allocated_quantity: 0, remaining_quantity: 3, allocation_status: "unallocated", allocations: [],
}]};
createRoot(document.getElementById("root")).render(<ProjectBomSection
  project={project} canEdit boards={[]} components={[]} inventory={[]} config={{currency: "GBP"}}
  onRefresh={() => {document.title = "BOM refreshed";}}
/>);
