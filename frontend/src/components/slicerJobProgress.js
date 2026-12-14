const engineNames = new Map([
  ["orcaslicer", "OrcaSlicer"],
  ["bambustudio", "Bambu Studio"],
  ["crealityprint", "Creality Print"],
  ["snapmakerorca", "Snapmaker Orca"],
  ["elegooslicer", "Elegoo Slicer"],
  ["anycubicslicernext", "Anycubic Slicer Next"],
  ["prusaslicer", "PrusaSlicer"],
  ["cura", "UltiMaker Cura"],
]);

export function sliceJobNativePercent(job) {
  const value = job.native_progress?.total_percent;
  return job.status === "running" && job.progress_phase?.stage === 3 &&
    Number.isInteger(value) && value >= 0 && value <= 100 ? value : undefined;
}

export function sliceJobProgressLabel(job) {
  if (!["queued", "running"].includes(job.status)) return "";
  const phase = job.progress_phase;
  const message = job.message || (job.status === "queued" ? "Waiting in the slicing queue." : "Slice in progress.");
  const stage = Number.isInteger(phase?.stage) ? `Stage ${phase.stage} of ${phase.stage_count}` : "";
  const seconds = phase?.elapsed_seconds;
  const elapsed = Number.isInteger(seconds) && seconds >= 0
    ? (seconds >= 60 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s elapsed` : `${seconds}s elapsed`)
    : "";
  const native = sliceJobNativePercent(job);
  return [stage, message, native === undefined ? "" : `${engineNames.get(job.engine) || "Slicer engine"} reports ${native}%`, elapsed].filter(Boolean).join(" · ");
}
