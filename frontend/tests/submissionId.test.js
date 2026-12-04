import test from "node:test";
import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { createSubmissionId } from "../src/utils/submissionId.js";

const uuidV4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

test("uses native UUID generation when available", () => {
  const value = "12345678-1234-4234-8234-123456789abc";
  assert.equal(createSubmissionId({ randomUUID: () => value }), value);
});

test("HTTP LAN browser without randomUUID generates unique valid IDs", () => {
  const insecureOriginCrypto = { getRandomValues: bytes => webcrypto.getRandomValues(bytes) };
  const ids = Array.from({length: 128}, () => createSubmissionId(insecureOriginCrypto));
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ids) assert.match(id, uuidV4);
});

test("fallback explicitly sets UUID version and variant bits", () => {
  assert.equal(createSubmissionId({getRandomValues: bytes => bytes.fill(255)}),
    "ffffffff-ffff-4fff-bfff-ffffffffffff");
});

test("unavailable crypto fails before dispatch", () => {
  assert.throws(() => createSubmissionId({}), /No print request was sent/);
});
