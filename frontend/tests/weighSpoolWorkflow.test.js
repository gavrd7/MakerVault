import test from "node:test";
import assert from "node:assert/strict";
import { ACTIVE_WEIGH_STATUSES, weighRequestId, weighRequestStatus, weighStationProblem } from "../src/components/weighSpoolWorkflow.js";

const available = { online: true, scopes: ["spools:weight"], capabilities: ["weigh_requests"] };

test("weighing requests only offer active, online, permitted compatible stations", () => {
  assert.equal(weighStationProblem(available), "");
  assert.equal(weighStationProblem({...available, online: false}), "Offline");
  assert.equal(weighStationProblem({...available, revoked_at: "2026-12-14"}), "Unpaired");
  assert.match(weighStationProblem({...available, scopes: ["tags:read"]}), /permission/);
  assert.match(weighStationProblem({...available, capabilities: []}), /firmware/);
  assert.match(weighStationProblem({...available, reported_status: {calibration: "uncalibrated"}}), /Calibration/);
});

test("the weighing modal stops polling terminal request states", () => {
  for (const status of ["pending", "accepted", "ready"]) assert.ok(ACTIVE_WEIGH_STATUSES.has(status));
  for (const status of ["confirmed", "cancelled", "expired", "unavailable"]) {
    assert.equal(ACTIVE_WEIGH_STATUSES.has(status), false);
    assert.notEqual(weighRequestStatus(status), weighRequestStatus("unrecognised"));
  }
});

test("browser retry key is an RFC 4122 version 4 UUID", () => {
  const values = new Set(Array.from({length: 32}, weighRequestId));
  assert.equal(values.size, 32);
  for (const key of values) assert.match(key, /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
});
