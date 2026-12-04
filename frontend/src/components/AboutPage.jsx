import React, { useEffect, useMemo, useState } from "react";
import { apiFetch } from "../api";
import { LoadingBlock } from "./Common";

const slicerCredits = [
  [
    "OrcaSlicer",
    "OrcaSlicer/OrcaSlicer",
    "AGPL-3.0",
    "40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19/LICENSE.txt"
  ],
  [
    "Creality Print",
    "CrealityOfficial/CrealityPrint",
    "AGPL-3.0",
    "6262848e302b8c0d593f2b341cd01310aa2f58a1/LICENSE.txt"
  ],
  [
    "Bambu Studio",
    "bambulab/BambuStudio",
    "AGPL-3.0",
    "23a33758933e712c6041e1f8f135f7d6b50004aa/LICENSE"
  ],
  [
    "PrusaSlicer",
    "prusa3d/PrusaSlicer",
    "AGPL-3.0",
    "version_2.9.7/LICENSE"
  ],
  [
    "Snapmaker Orca",
    "Snapmaker/OrcaSlicer",
    "AGPL-3.0",
    "v2.4.1/LICENSE.txt"
  ],
  [
    "ElegooSlicer",
    "elegooofficial/ElegooSlicer",
    "AGPL-3.0",
    "v1.5.3.5/LICENSE.txt"
  ],
  [
    "Anycubic Slicer Next",
    "ANYCUBIC-3D/AnycubicSlicerNext",
    "AGPL-3.0",
    "main/LICENSE.txt",
    "Planned"
  ],
  [
    "UltiMaker Cura",
    "Ultimaker/Cura",
    "LGPL-3.0",
    "main/LICENSE",
    "Planned"
  ]
];

export default function AboutPage({ config }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    apiFetch("/api/attributions/").then(setData).catch(err => setError(err.message));
  }, []);

  const groups = useMemo(() => {
    const out = {};
    for (const row of data?.rows || []) {
      const key = row.provider || "External source";
      (out[key] ||= []).push(row);
    }
    return out;
  }, [data]);

  return <div className="aboutStack">
    <section className="panel legalHero">
      <span className="eyebrow">Open source</span>
      <h2>MakerVault {config?.version || ""}</h2>
      <p>MakerVault software is licensed under <strong>{config?.license || "AGPL-3.0-or-later"}</strong>. Third-party catalogue media keeps its own licence and attribution.</p>
      <div className="legalActions">
        <a className="buttonLink primary" href={config?.source_url} target="_blank" rel="noreferrer">Source code ↗</a>
        <a className="buttonLink" href={config?.license_url || "/legal/license/"} target="_blank" rel="noreferrer">View AGPL licence</a>
        <a className="buttonLink" href={config?.third_party_notices_url || "/legal/third-party-notices/"} target="_blank" rel="noreferrer">Third-party notices</a>
      </div>
      <p className="legalFine">MakerVault is provided without warranty, as described in the GNU Affero General Public License.</p>
    </section>

    <section className="panel legalPolicy">
      <h3>Slicer acknowledgements</h3>
      <p>MakerVault integrates independently developed slicers and their native profiles. Thank you to the upstream maintainers and contributors, including the Slic3r, PrusaSlicer, Bambu Studio and OrcaSlicer communities. Names identify their respective projects; no endorsement is implied.</p>
      <ul>{slicerCredits.map(([name, repo, license, licensePath, status]) => <li key={repo}><a href={`https://github.com/${repo}`} target="_blank" rel="noreferrer">{name}</a> — <a href={`https://github.com/${repo}/blob/${licensePath}`} target="_blank" rel="noreferrer">{license}</a>{status ? ` · ${status}` : " · Integrated"}</li>)}</ul>
      <p>Reviewed MakerVault OrcaSlicer builds include a cut-retraction validation correction. See <a href="https://github.com/gavrd7/MakerVault/blob/main/docs/development/orca-corresponding-source.md" target="_blank" rel="noreferrer">exact source and build information</a> and <a href={config?.third_party_notices_url || "/legal/third-party-notices/"} target="_blank" rel="noreferrer">third-party licence notices</a>.</p>
    </section>

    <section className="panel">
      <div className="panelHead"><div><h3>Media attribution</h3><p>Credits recorded for catalogue images cached by this MakerVault instance.</p></div>{data && <span className="attributionCount">{data.summary.total} records</span>}</div>
      {error && <div className="inlineError">{error}</div>}
      {!data && !error ? <LoadingBlock label="Loading attribution records…" /> : <>
        {data?.summary?.needs_review > 0 && <div className="licenceWarning">{data.summary.needs_review} cached/source-linked item(s) do not have licence metadata recorded. Review their source terms before redistribution or commercial use.</div>}
        <div className="attributionGroups">
          {Object.entries(groups).map(([provider, rows]) => <section key={provider} className="attributionGroup">
            <h4>{provider} <span>{rows.length}</span></h4>
            <div className="attributionTable">
              {rows.map(row => <div className="attributionRow" key={`${row.kind}-${row.id}`}>
                <div><strong>{row.name}</strong><small>{row.kind}</small></div>
                <div><span>{row.author || "Author not recorded"}</span><small>{row.license || "Licence not recorded"}</small></div>
                <div>{row.source_page ? <a href={row.source_page} target="_blank" rel="noreferrer">Source ↗</a> : "—"}</div>
              </div>)}
            </div>
          </section>)}
          {data && data.rows.length === 0 && <div className="noRows">No third-party catalogue image attributions have been recorded yet.</div>}
        </div>
      </>}
    </section>

    <section className="panel legalPolicy">
      <h3>Automatic image policy</h3>
      <p>MakerVault's default automatic image source is Wikimedia Commons, restricted to raster media reported as CC0/Public Domain, CC BY or CC BY-SA. NonCommercial and NoDerivatives licences are excluded from the default automatic path.</p>
      <p>ESPBoards board illustrations are offered under CC BY-NC 4.0. Automatic ESPBoards image caching is therefore disabled by default; users may opt in for an appropriate non-commercial deployment after reviewing the source terms.</p>
    </section>
  </div>;
}
