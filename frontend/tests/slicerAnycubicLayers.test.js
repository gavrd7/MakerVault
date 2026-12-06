import test from "node:test";
import assert from "node:assert/strict";
import {anycubicIndependentLayerSchedules} from "../src/components/slicerAnycubicLayers.js";

const model = bands => ({variable_layer_profile:{version:1,bands}});

test("matching semantic Anycubic layer bands are independent of array order", () => {
  const first = [
    {from_mm:0,to_mm:5,layer_mm:0.1},
    {from_mm:5,to_mm:10,layer_mm:0.3},
  ];
  const reversed = [
    {from_mm:"5",to_mm:"10",layer_mm:"0.300"},
    {from_mm:"0",to_mm:"5",layer_mm:"0.100"},
  ];
  assert.equal(anycubicIndependentLayerSchedules([model(first),model(reversed)]), false);
});

test("different two-model native Z schedules require explicit tower-off", () => {
  assert.equal(anycubicIndependentLayerSchedules([
    model([{from_mm:0,to_mm:8,layer_mm:0.1}]),
    model([{from_mm:0,to_mm:8,layer_mm:0.3}]),
  ]), true);
  assert.equal(anycubicIndependentLayerSchedules([model([]),model([])]), false);
  assert.equal(anycubicIndependentLayerSchedules([model([])]), false);
});

test("malformed schedule is not misidentified as an identical safe schedule", () => {
  assert.equal(anycubicIndependentLayerSchedules([
    model([{from_mm:0,to_mm:8,layer_mm:"invalid"}]),model([]),
  ]), true);
  assert.equal(anycubicIndependentLayerSchedules([
    model([{from_mm:0,to_mm:8,layer_mm:null}]),model([]),
  ]), true);
});
