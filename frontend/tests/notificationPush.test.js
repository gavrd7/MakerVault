import test from "node:test";
import assert from "node:assert/strict";
import { browserSubscription } from "../src/utils/notificationPush.js";

const key = new Uint8Array([4, 5, 6]);
const sub = { options: { applicationServerKey: key.buffer }, toJSON: () => ({ endpoint: "device" }) };

test("reuse an existing push registration without subscribing again", async () => {
  assert.deepEqual(await browserSubscription({ getSubscription: async () => sub }, key), sub.toJSON());
});

test("do not reuse or delete a subscription belonging to another signing key", async () => {
  await assert.rejects(browserSubscription({ getSubscription: async () => sub }, new Uint8Array([4, 6, 5])),
    /different push key/);
});

test("recover from failed lookup and transient push service failure", async () => {
  let attempts = 0;
  const result = await browserSubscription({
    getSubscription: async () => { throw new Error("lookup failed"); },
    subscribe: async options => {
      assert.deepEqual(options, { userVisibleOnly: true, applicationServerKey: key });
      if (++attempts === 1) throw new DOMException("Error retrieving push subscription.", "AbortError");
      return sub;
    },
  }, key);
  assert.equal(attempts, 2);
  assert.deepEqual(result, sub.toJSON());
});

test("permission failures give guidance without retrying", async () => {
  let attempts = 0;
  await assert.rejects(browserSubscription({
    getSubscription: async () => null,
    subscribe: async () => { attempts++; throw new DOMException("denied", "NotAllowedError"); },
  }, key), /Allow notifications/);
  assert.equal(attempts, 1);
});
