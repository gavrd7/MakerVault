import React, {useState} from "react";
import {createRoot} from "react-dom/client";
import SlicerPlateEditor from "../../src/components/SlicerPlateEditor.jsx";

const plate = {size_mm: [250, 250]};
const files = ["a", "b"].map(id => ({id, category: "mesh", filename: id + ".stl", url: "/mesh/" + id + ".stl"}));
const empty = Object.freeze([]);
function Fixture() {
  const [objects, setObjects] = useState(empty);
  const [issues, setIssues] = useState(null);
  return <div style={{width: "100%", minHeight: 680}}>
    <SlicerPlateEditor plate={plate} files={files} localAssets={empty} allowBundledArtwork={false}
      objects={objects} onChange={setObjects} canEdit onPlateIssuesChange={setIssues} selectedInstanceIds={empty} />
    <output id="fixture-state">{JSON.stringify({count: objects.length, issues: issues?.issues})}</output>
  </div>;
}
createRoot(document.getElementById("fixture")).render(<Fixture />);
