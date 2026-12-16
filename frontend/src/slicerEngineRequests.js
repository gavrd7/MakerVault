import {apiFetch} from "./api.js";

export const engineOperationsUrl = "/api/printing/slicer/engines/operations/";
export const engineStatusUrl = engineOperationsUrl + "?view=status";

// Abort only the browser's wait. A mutation may have reached the installer;
// callers reconcile via GET rather than automatically resubmitting it.
export async function engineRequest(url, {timeout = 10000, signal, ...options} = {}) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (signal?.aborted) abort();
  else signal?.addEventListener("abort", abort, {once:true});
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; abort(); }, timeout);
  try {
    const result = await apiFetch(url, {...options, signal:controller.signal});
    // apiFetch treats any unreadable JSON body as empty, including an abort.
    if (controller.signal.aborted) throw new Error("Engine request cancelled.");
    return result;
  } catch (error) {
    if (timedOut) throw new Error("The engine installer took too long to respond.");
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", abort);
  }
}
