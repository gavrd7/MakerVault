import React, {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import SlicerWorkbench from "../../src/components/SlicerWorkbench.jsx";
import GcodeLibraryModal from "../../src/components/GcodeLibraryModal.jsx";
import {apiFetch} from "../../src/api.js";
import "../../src/styles.css";

const printer = {id: "printer", name: "Workbench test printer", model: "Ender-3", is_active: true,
  nozzle_mm: 0.4, build_volume: {x: 235, y: 235, z: 250}};
const catalogue = [
  {id:"ender3", manufacturer:"Creality", name:"Ender-3", display_name:"Creality Ender-3",
    image:"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='1' height='1'/%3E"},
  {id:"k1", manufacturer:"Creality", name:"K1", display_name:"Creality K1", image:"/other-printer.png"},
];
const mesh = {id: "mesh", name: "fixture.stl", filename: "fixture.stl", category: "mesh", url: "/fixture.stl"};
const gcode = {id: "gcode", name: "fixture.gcode", filename: "fixture.gcode", category: "gcode",
  url: "/api/files/gcode/gcode/source/?download=1"};

function Fixture() {
  const [library, setLibrary] = useState(false);
  return library
    ? <GcodeLibraryModal files={[gcode]} onClose={() => setLibrary(false)}/>
    : <SlicerWorkbench initialDraftId={new URLSearchParams(location.search).has("setup") ? null : "draft"} printers={[printer]} printerCatalogueModels={catalogue} files={[mesh]}
        canPrepare canPrint onOpenGcode={() => setLibrary(true)}/>;
}

function LiveFixture({draftId}) {
  const [data, setData] = useState(null);
  const [library, setLibrary] = useState(null);
  const [error, setError] = useState(null);
  const printing = () => apiFetch("/api/printing/?include_filaments=0");
  useEffect(() => { printing().then(setData).catch(setError); }, []);
  if (error) return <p role="alert">{error.message}</p>;
  if (!data) return <p>Loading test data…</p>;
  return library
    ? <GcodeLibraryModal files={library.gcode_files} onClose={() => setLibrary(null)}/>
    : <SlicerWorkbench initialDraftId={draftId} printers={data.printers} printerCatalogueModels={data.printer_catalogue_models} files={data.model_files}
        canPrepare canPrint onOpenGcode={() => printing().then(setLibrary).catch(setError)}/>;
}

createRoot(document.getElementById("root")).render(window.curaLiveFixture
  ? <LiveFixture draftId={window.curaLiveFixture.draftId}/>
  : <Fixture/>);
