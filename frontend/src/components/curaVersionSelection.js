export function chooseCuraVersion(candidates, preferred, previous) {
  const available = value => isQualifiedCuraVersion(candidates, value);
  return available(preferred) ? preferred : available(previous) ? previous : "";
}

export function isQualifiedCuraVersion(candidates, version) {
  return typeof version === "string" && candidates.some(row =>
    row?.version === version && row.status === "baseline_qualified" && row.candidate_only === true);
}
export function retainCuraMachineProfiles(previous, next) {
  return !!previous && !!next && previous.version === next.version &&
    previous.definition_id === next.definition_id;
}
