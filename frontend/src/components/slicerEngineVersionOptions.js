const isPrerelease = version => /-(?:alpha|beta|rc)(?:[.-]?\d+)?$/i.test(version);
export function buildEngineVersionOptions(installedVersions, releases, fallbackInstalledVersion) {
  const options = [];
  const installed = new Set();
  const releaseIds = new Set();
  for (const row of installedVersions) {
    if (!row || typeof row.version !== "string" || installed.has(row.version)) continue;
    installed.add(row.version);
    options.push({id:"local:"+row.version,version:row.version,local:true,digest:"",
      source:row.source||"installed",provider:row.provider,active:!!row.active,
      prerelease:isPrerelease(row.version) || row.prerelease===true || releases.some(r=>r?.version===row.version && r.prerelease===true)});
  }
  if (fallbackInstalledVersion && !installed.has(fallbackInstalledVersion)) {
    installed.add(fallbackInstalledVersion);
    options.push({id:"local:"+fallbackInstalledVersion,version:fallbackInstalledVersion,
      local:true,digest:"",source:"installed",active:true,
      prerelease:isPrerelease(fallbackInstalledVersion) || releases.some(r=>r?.version===fallbackInstalledVersion && r.prerelease===true)});
  }
  for (const row of releases) {
    if (!row || typeof row.version !== "string" || typeof row.bundle_sha256 !== "string") continue;
    // The installer cannot replace an installed version in place, even from a different source.
    if (installed.has(row.version)) continue;
    const id="release:"+row.version+":"+row.bundle_sha256;
    if (releaseIds.has(id)) continue;
    releaseIds.add(id);
    options.push({id,version:row.version,local:false,digest:row.bundle_sha256,
      source:row.source||"official",provider:row.provider,active:false,
      build:Number.isSafeInteger(row.build) && row.build>0 ? row.build : undefined,
      prerelease:row.prerelease===true || isPrerelease(row.version)});
  }
  return options.sort((a,b)=>Number(a.prerelease)-Number(b.prerelease) || b.version.localeCompare(a.version,undefined,{numeric:true}) ||
    Number(b.source==="official-anycubic-apt")-Number(a.source==="official-anycubic-apt"));
}

export function chooseEngineVersionOption(options, selection, activeVersion, installed) {
  return options.find(row=>row.id===selection?.id) ||
    // When an install completes, keep that version selected without activating it.
    (selection && !selection.local && options.find(row=>row.local && row.version===selection.version)) ||
    options.find(row=>row.local && row.version===activeVersion) ||
    (installed && options.find(row=>row.local)) || options.find(row=>!row.prerelease);
}
