"""Strict, per-feature real-CLI evidence from the Anycubic Kobra X diagnostic.

A green 3MF CLI exit is never evidence that a painted negative cutout,
seam blocker, region modifier or layer schedule took effect. This report is
review evidence only, never an installer receipt or printer approval.
"""
import json
import re

SUITES = {
    "multi_material_gcode": "anycubic-kobra-x-3mf",
    "colour_painting": "anycubic-colour-facets",
    "seam_painting": "anycubic-seam-placement",
    "support_painting": "anycubic-support-masks",
    "fuzzy_painting": "anycubic-fuzzy-placement",
    "variable_layers": "anycubic-variable-layer-z",
    "positive_modifiers": "anycubic-positive-modifier-infill",
    "negative_volumes": "anycubic-painted-negative-cutout",
    "combined_features": "anycubic-combined-spatial-effects",
}
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){3}\Z")


def feature_report(version, **results):
    if (not isinstance(version, str) or not VERSION.fullmatch(version)
            or set(results) != set(SUITES)
            or any(type(value) is not bool for value in results.values())):
        raise ValueError("Invalid Anycubic real-native feature evidence.")
    # A single combined-effects pass cannot coexist with a failed required
    # constituent. In particular, an ignored native negative cutout must
    # never be obscured by successful colour or prime-tower output.
    if results["combined_features"] and not all(
            value for name, value in results.items() if name != "combined_features"):
        raise ValueError("Combined Anycubic proof contradicts a failed native effect.")
    if not results["multi_material_gcode"] and any(results[name] for name in (
            "colour_painting", "combined_features")):
        raise ValueError("Painted material effect lacks a verified multi-tool project.")
    return {"schema": 1, "engine": "anycubicslicernext",
            "version": version, "features": dict(results)}


def parse_feature_report(raw, *, expected_version):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 4096:
        raise ValueError("Invalid Anycubic native feature report size.")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Malformed Anycubic native feature report.") from exc
    if (not isinstance(parsed, dict)
            or set(parsed) != {"schema", "engine", "version", "features"}
            or type(parsed["schema"]) is not int or parsed["schema"] != 1
            or parsed["engine"] != "anycubicslicernext"
            or parsed["version"] != expected_version
            or not isinstance(parsed["features"], dict)):
        raise ValueError("Wrong Anycubic executable/version feature evidence.")
    checked = feature_report(parsed["version"], **parsed["features"])
    if parsed != checked:
        raise ValueError("Noncanonical Anycubic native feature evidence.")
    return {suite: checked["features"][name] for name, suite in SUITES.items()}
