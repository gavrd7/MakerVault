import test from "node:test";
import assert from "node:assert/strict";
import {chooseCuraVersion, isQualifiedCuraVersion, retainCuraMachineProfiles} from "../src/components/curaVersionSelection.js";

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

test("only exact qualified installed versions suppress downloads", () => {
  const rows = [row("5.14.0"), {...row("5.14.1"),status:"invalid"}, null];
  assert.equal(isQualifiedCuraVersion(rows,"5.14.0"),true);
  assert.equal(isQualifiedCuraVersion(rows,"5.14.1"),false);
  assert.equal(isQualifiedCuraVersion(rows,"5.15.0"),false);
});
test("machine profile choices survive only identical version and definition", () => {
  const printer = {version:"5.14.0",definition_id:"ender3"};
  assert.equal(retainCuraMachineProfiles(printer,{...printer}),true);
  assert.equal(retainCuraMachineProfiles(printer,{...printer,definition_id:"ultimaker_s5"}),false);
  assert.equal(retainCuraMachineProfiles(printer,{...printer,version:"5.14.1"}),false);
  assert.equal(retainCuraMachineProfiles(null,printer),false);
});
