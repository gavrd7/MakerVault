export function chooseCuraVersion(candidates, preferred, previous) {
  const available = value => typeof value === "string" && candidates.some(row =>
    row.version === value && row.status === "baseline_qualified" && row.candidate_only === true);
  return available(preferred) ? preferred : available(previous) ? previous : "";
}
