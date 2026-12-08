import React, {useState} from "react";
import {createRoot} from "react-dom/client";
import SlicerWorkbench from "../../src/components/SlicerWorkbench.jsx";
import GcodeLibraryModal from "../../src/components/GcodeLibraryModal.jsx";
import "../../src/styles.css";

const printer = {id: "printer", name: "Workbench test printer", model: "Ender-3", is_active: true,
  nozzle_mm: 0.4, build_volume: {x: 235, y: 235, z: 250}};
const mesh = {id: "mesh", name: "fixture.stl", filename: "fixture.stl", category: "mesh", url: "/fixture.stl"};
const gcode = {id: "gcode", name: "fixture.gcode", filename: "fixture.gcode", category: "gcode",
  url: "/api/files/gcode/gcode/source/?download=1"};

function Fixture() {
  const [library, setLibrary] = useState(false);
  return library
    ? <GcodeLibraryModal files={[gcode]} onClose={() => setLibrary(false)}/>
    : <SlicerWorkbench initialDraftId="draft" printers={[printer]} files={[mesh]}
        canPrepare canPrint onOpenGcode={() => setLibrary(true)}/>;
}

createRoot(document.getElementById("root")).render(<Fixture/>);
