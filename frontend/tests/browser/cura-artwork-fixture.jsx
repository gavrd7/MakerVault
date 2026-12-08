import React from "react";
import {createRoot} from "react-dom/client";
import SlicerPlateEditor from "../../src/components/SlicerPlateEditor.jsx";

const empty = Object.freeze([]);
const machine = new URLSearchParams(location.search).get("machine");
const sizes = {ultimaker_s5: [330, 240], ankermake_m5c: [220, 220], creality_ender3: [235, 235]};
const plate = {size_mm: sizes[machine], artwork_source: "Official signed Cura 5.14.0",
  artwork_url: "/api/printing/slicer/official-cura-artwork/?version=5.14.0&machine=" + encodeURIComponent(machine)};

createRoot(document.getElementById("fixture")).render(
  <div style={{width: "100%", minHeight: 650}}>
    <SlicerPlateEditor plate={plate} printerLabel={machine} allowBundledArtwork={false}
      files={empty} objects={empty} localAssets={empty} selectedInstanceIds={empty} />
  </div>,
);
