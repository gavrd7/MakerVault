import React from "react";
import {createRoot} from "react-dom/client";
import SlicerEngineManager from "../../src/components/SlicerEngineManager.jsx";
import "../../src/styles.css";
createRoot(document.getElementById("root")).render(<SlicerEngineManager engines={[
  {key:"prusaslicer",label:"PrusaSlicer",available:true,installed_version:"2.9.8"}
]}/>);
