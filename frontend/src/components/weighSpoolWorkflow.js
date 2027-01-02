export const WEIGH_REQUESTS_URL = "/api/account/weigh-requests/";
export const ACTIVE_WEIGH_STATUSES = new Set(["pending", "accepted", "ready"]);

export function weighStationProblem(device) {
  if (device.revoked_at) return "Unpaired";
  if (!device.online) return "Offline";
  if (!device.scopes?.includes("spools:weight")) return "Spool weight permission required";
  if (!device.capabilities?.includes("weigh_requests")) return "Browser requests not supported by this firmware";
  if (device.reported_status?.calibration === "uncalibrated") return "Calibration required";
  return "";
}

export function weighRequestStatus(status) {
  return ({
    pending: "Waiting for the station to accept the request…",
    accepted: "Station accepted. Place this spool on its platform and submit a stable reading.",
    ready: "Measurement ready to review. Inventory has not changed.",
    confirmed: "Measurement saved to spool inventory.",
    cancelled: "Request cancelled. Nothing was saved.",
    expired: "Request expired. Start a new request to weigh this spool.",
    unavailable: "Station unavailable. Reconnect it before starting a new request.",
  })[status] || "Waiting for an update…";
}

export function weighRequestId() {
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function storedWeighRequest(key, value) {
  try {
    if (value === undefined) {
      const id = globalThis.sessionStorage.getItem(key);
      return /^[0-9a-f-]{36}$/.test(id || "") ? id : "";
    }
    if (value) globalThis.sessionStorage.setItem(key, value);
    else globalThis.sessionStorage.removeItem(key);
  } catch {
    // Browsers with storage disabled still support the full workflow in this dialog.
  }
  return "";
}
