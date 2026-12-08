import test from "node:test";
import assert from "node:assert/strict";
import {chooseCuraVersion} from "../src/components/curaVersionSelection.js";

const row = version => ({version, status:"baseline_qualified", candidate_only:true});
test("removed selected version never falls back to another runtime", () => {
  assert.equal(chooseCuraVersion([row("5.14.1")], null, "5.14.0"), "");
});
test("explicit qualified selection takes precedence", () => {
  assert.equal(chooseCuraVersion([row("5.14.0"),row("5.14.1")], "5.14.1", "5.14.0"), "5.14.1");
});
test("unselected removal preserves valid browser selection", () => {
  assert.equal(chooseCuraVersion([row("5.14.0")], null, "5.14.0"), "5.14.0");
});
test("invalid and noncandidate versions are excluded", () => {
  assert.equal(chooseCuraVersion([{...row("5.14.0"),status:"invalid"},{...row("5.14.1"),candidate_only:false}], "5.14.0", "5.14.1"), "");
});
