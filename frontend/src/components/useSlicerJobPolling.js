import { useEffect, useRef } from "react";
import { apiFetch } from "../api.js";

const endpoint = "/api/printing/slicer/jobs/";
const active = status => status === "queued" || status === "running";

export function activeJobKey(jobs) {
  return [...new Set(jobs.filter(job => active(job.status)).map(job => job.id))]
    .sort().slice(0, 100).join(",");
}

export function mergeJobProgress(current, updates) {
  const map = new Map(updates.map(update => [update.id, update]));
  return current.map(job => {
    const next = map.get(job.id);
    if (!next || !active(job.status) || !active(next.status) ||
        (job.status === "running" && next.status === "queued")) return job;
    return {...job, ...next};
  });
}

export function requiresFullJobRefresh(ids, updates) {
  const tracked = new Map(updates.map(row => [row.id, row.status]));
  return ids.some(id => !active(tracked.get(id)));
}

// Schedule the next poll only after the previous request has settled; rely on
// the full listing for authoritative output assets/permissions on completion.
export function useSlicerJobPolling(jobs, setJobs, onFull) {
  const key = activeJobKey(jobs);
  const currentOnFull = useRef(onFull);
  currentOnFull.current = onFull;

  useEffect(() => {
    if (!key) return undefined;
    const ids = key.split(",");
    const controller = new AbortController();
    let timer;
    const tick = async () => {
      try {
        const delta = await apiFetch(endpoint + "?progress_ids=" + key, {signal: controller.signal});
        if (controller.signal.aborted) return;
        const rows = delta.jobs || [];
        if (requiresFullJobRefresh(ids, rows)) {
          const result = await apiFetch(endpoint, {signal: controller.signal});
          if (!controller.signal.aborted) {
            setJobs(result.jobs || []);
            currentOnFull.current?.(result);
          }
        } else {
          setJobs(current => mergeJobProgress(current, rows));
        }
      } catch {
        // Keep existing drafts and retry on the next tick. Manual Refresh
        // remains available and reports errors in the established UI.
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(tick, 5000);
      }
    };
    timer = window.setTimeout(tick, 5000);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [key, setJobs]);
}
