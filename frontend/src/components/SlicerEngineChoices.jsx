import React, { useState } from "react";
import { recommendedSlicerEngines } from "./slicerEngineRecommendations";
import orcaSvg from "../assets/slicer-engines/orcaslicer.svg?raw";
import crealitySvg from "../assets/slicer-engines/crealityprint.svg?raw";
import bambuSvg from "../assets/slicer-engines/bambustudio.svg?raw";
import prusaSvg from "../assets/slicer-engines/prusaslicer.svg?raw";
import snapmakerSvg from "../assets/slicer-engines/snapmakerorca.svg?raw";
import elegooSvg from "../assets/slicer-engines/elegooslicer.svg?raw";
import curaSvg from "../assets/slicer-engines/cura.svg?raw";
import anycubicSvg from "../assets/slicer-engines/anycubicslicernext.svg?raw";

/**
 * Bundle logos inside the JS asset, rather than requesting fixed
 * /static/app/slicer-engines paths that may not exist behind a reverse proxy.
 * Vite's ?raw importer produces a stable same-bundle SVG image data URI.
 */
const logoUri = svg => "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
const LOGOS = Object.freeze({
  orcaslicer: logoUri(orcaSvg),
  crealityprint: logoUri(crealitySvg),
  bambustudio: logoUri(bambuSvg),
  prusaslicer: logoUri(prusaSvg),
  snapmakerorca: logoUri(snapmakerSvg),
  elegooslicer: logoUri(elegooSvg),
  cura: logoUri(curaSvg),
  anycubicslicernext: logoUri(anycubicSvg),
});

export function SlicerEngineLogo({ engine, label = "Slicer engine", size = "normal" }) {
  const [failed, setFailed] = useState(false);
  const src = LOGOS[engine];
  const className = "slicerEngineLogo" + (size === "small" ? " slicerEngineLogoSmall" : "");
  if (src && !failed) {
    return <img className={className}
      src={src} width={size === "small" ? 28 : 44} height={size === "small" ? 28 : 44}
      alt="" decoding="async" onError={() => setFailed(true)} />;
  }
  return <span className={className + " slicerEngineLogoFallback"}
    role="img" aria-label={label}>{String(label).trim().slice(0, 2).toUpperCase()}</span>;
}

/** A branded alternative to a native select (which cannot show image options). */
export default function SlicerEngineChoices({
  engines = [], selected = "", onSelect, disabled = false, mode = "select", printer = null,
}) {
  const recommended = recommendedSlicerEngines(printer);
  return <div className="slicerEngineChoices" role={mode === "select" ? "radiogroup" : "list"}
    aria-label={mode === "select" ? "Slicing engine" : "Available slicer engines"}>
    {engines.map(engine => {
      const active = selected === engine.key;
      const verified = engine.available === true || engine.status === "validated";
      const signedCura = engine.key === "cura" && engine.cura_installed_versions?.length > 0;
      const unknown = engine.status === "unknown" || engine.cura_inventory_unavailable;
      const status = signedCura
        ? "Installed · " + (engine.cura_selected_version || engine.cura_installed_versions[0])
        : verified
        ? "Installed · " + (engine.installed_version || "ready")
        : unknown ? "Installation status unavailable" : "Not installed";
      const body = <>
        <SlicerEngineLogo engine={engine.key} label={engine.label} />
        <span className="slicerEngineChoiceText">
          <strong>{engine.label}</strong>
          <small>{status}</small>
          {recommended.includes(engine.key) && <small className="slicerEngineRecommended">Recommended for your printer</small>}
        </span>
      </>;
      return mode === "select"
        ? <label key={engine.key} className={"slicerEngineChoice" + (active ? " isSelected" : "") +
          (disabled ? " isDisabled" : "")}>
          <input type="radio" name="slicer-engine" value={engine.key} checked={active}
            disabled={disabled} onChange={() => onSelect?.(engine.key)} />
          {body}
        </label>
        : <div key={engine.key} role="listitem" className="slicerEngineChoice slicerEngineChoiceInfo">
          {body}
          <small className="slicerEngineInstallHint">{signedCura ? "Choose signed Cura profiles in Workbench" : verified
            ? "Installed and ready for slicing with compatible native profiles"
            : unknown ? "Worker unavailable or not ready — check service configuration" : "Not installed — install from Engine Installations when available"}</small>
        </div>;
    })}
  </div>;
}
