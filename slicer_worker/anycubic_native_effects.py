"""Strict machine-readable native-effect probe results for official Anycubic.

Only consumed as review evidence; never from uploaded slicer projects or
browser inputs, and never as authorization for printer submission.
"""
import json
import re

EFFECT_SUITE_NAMES = {
    "prime_tower_position": "anycubic-prime-tower-position",
    "flush_volume_effect": "anycubic-directional-flush",
}
_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){3}\Z")


def effect_report(version, *, prime_tower_position, flush_volume_effect):
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ValueError("Invalid official native effect version.")
    if type(prime_tower_position) is not bool or type(flush_volume_effect) is not bool:
        raise ValueError("Native effect proofs must be genuine boolean results.")
    return {
        "schema": 1, "engine": "anycubicslicernext",
        "version": version,
        "effects": {
            "prime_tower_position": prime_tower_position,
            "flush_volume_effect": flush_volume_effect,
        },
    }


def parse_effect_report(raw, *, expected_version):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 4096:
        raise ValueError("Invalid native effect report size.")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Unparseable native effect report.") from exc
    if (not isinstance(obj, dict) or set(obj) != {"schema", "engine", "version", "effects"}
            or obj["schema"] != 1 or type(obj["schema"]) is not int
            or obj["engine"] != "anycubicslicernext" or obj["version"] != expected_version
            or not isinstance(obj["effects"], dict)
            or set(obj["effects"]) != set(EFFECT_SUITE_NAMES)):
        raise ValueError("Native effect report does not match qualified slicer/version.")
    validated = effect_report(
        obj["version"], **obj["effects"])
    if obj != validated:
        raise ValueError("Invalid native effect report.")
    return {suite: validated["effects"][feature]
            for feature, suite in EFFECT_SUITE_NAMES.items()}
