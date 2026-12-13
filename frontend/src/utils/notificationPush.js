const workerURL = "/api/account/notifications/worker.js";

async function activeRegistration() {
  const registration = await navigator.serviceWorker.register(workerURL);
  if (registration.active?.state === "activated") return registration;
  const worker = registration.active || registration.installing || registration.waiting;
  if (!worker) throw new Error("Push worker unavailable. Reload MakerVault and try again.");
  await new Promise((resolve, reject) => {
    function finish(error) {
      clearTimeout(timer);
      worker.removeEventListener("statechange", check);
      if (error) reject(error);
      else resolve();
    }
    function check() {
      if (worker.state === "activated") finish();
      if (worker.state === "redundant") finish(new Error("Push worker replaced. Reload MakerVault."));
    }
    const timer = setTimeout(() => finish(new Error("Push worker activation timed out.")), 15000);
    worker.addEventListener("statechange", check);
    check();
  });
  return registration;
}

export async function browserSubscription(manager, key) {
  // A failed lookup does not necessarily prevent subscribe from returning the current subscription.
  let existing;
  try {
    existing = await manager.getSubscription();
  } catch {
    existing = null;
  }
  if (existing && (!existing.expirationTime || existing.expirationTime > Date.now())) {
    const savedKey = existing.options?.applicationServerKey;
    if (!savedKey || (savedKey.byteLength === key.length &&
        new Uint8Array(savedKey).every((byte, index) => byte === key[index]))) {
      return existing.toJSON();
    }
    throw new Error("This browser uses a different push key. Reset site notification permissions and reconnect push.");
  }
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const sub = await manager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
      return sub.toJSON();
    } catch (error) {
      if (error.name === "NotAllowedError") throw new Error("Allow notifications for MakerVault in your browser settings.");
      if (error.name === "InvalidStateError") throw new Error("Check the site's saved push subscription and reload MakerVault.");
      if (attempt || !["AbortError", "NetworkError"].includes(error.name)) {
        throw new Error("Browser push registration failed (" + error.name +
          "). Check push is enabled, use a regular browsing window and check access to your browser’s push service.");
      }
      await new Promise(resolve => setTimeout(resolve, 500));
    }
  }
}

export async function subscribe(publicKey) {
  if (!window.isSecureContext || !navigator.serviceWorker || !window.PushManager || !window.Notification) {
    throw new Error("Push requires HTTPS and a supported browser. On iPhone or iPad, open MakerVault from the Home Screen.");
  }
  if (await Notification.requestPermission() !== "granted") throw new Error("Notifications are blocked on this device.");
  const key = Uint8Array.from(atob(publicKey.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
  if (key.length !== 65 || key[0] !== 4) throw new Error("Check the configured browser push public key.");
  const registration = await activeRegistration();
  return browserSubscription(registration.pushManager, key);
}
