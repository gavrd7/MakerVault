"""Strict machine-readable native-effect probe results for official Anycubic.

Only consumed as review evidence; never from uploaded slicer projects or
browser inputs, and never as authorization for printer submission.
"""
import json
import re
import math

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



def native_directional_flush_effect(measurements):
    """Prove real measured A/B purge changes, never mere CLI setting acceptance.

    Both runs must emit finite nonnegative tower/stationary positive-E filament lengths
    for otherwise identical native projects. Unmeasured conditions fail shut.
    """
    if not isinstance(measurements, dict) or set(measurements) != {80, 260}:
        raise ValueError("The directional purge A/B requires two native results.")
    values = {}
    for request, result in measurements.items():
        if not isinstance(result, dict):
            raise ValueError("Invalid native directional purge measurement.")
        pairs = []
        for key in ("tower_positive_e_mm", "stationary_positive_e_mm"):
            value = result.get(key)
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or value < 0 or value > 10_000_000):
                raise ValueError("Nonfinite or missing native purge extrusion.")
            pairs.append(float(value))
        values[request] = pairs
    # Increasing the requested volume must increase total measured purge
    # deposition, not merely move extrusion between observation channels or
    # perversely reduce it. This is still a diagnostic, not a per-pair audit.
    return sum(values[260]) - sum(values[80]) >= 20


def native_pair_flush_effect(before, after, *, pair, requested_delta_mm3,
                             filament_diameter=1.75):
    """A changed matrix cell must affect its ordered pair, not other pairs.

    Require identical observed transition counts and a measured filament
    volume differential near the requested delta. This is a fixture A/B,
    not a physical-purge or per-user job authorization.
    """
    if (not isinstance(before, dict) or not isinstance(after, dict)
            or set(before) != set(after) or pair not in before
            or (pair[1], pair[0]) not in before
            or not math.isfinite(requested_delta_mm3) or requested_delta_mm3 <= 0
            or not math.isfinite(filament_diameter) or filament_diameter <= 0):
        return False
    area = math.pi * (filament_diameter / 2) ** 2
    for transition, first in before.items():
        second = after[transition]
        if (not isinstance(first, (tuple, list)) or len(first) != 2
                or not isinstance(second, (tuple, list)) or len(second) != 2):
            return False
        count, old = first
        new_count, new = second
        if (type(count) is not int or count <= 0 or type(new_count) is not int
                or count != new_count or any(type(value) not in (int, float)
                or not math.isfinite(value) or value < 0 for value in (old, new))):
            return False
        delta = (new - old) * area / count
        expected = requested_delta_mm3 if transition == pair else 0
        # Native extrusion includes small prime and retraction differences;
        # do not qualify arbitrary change, reverse-pair leakage, or mere
        # metadata. ±10% (minimum 5 mm³) is a fixture tolerance.
        if abs(delta - expected) > max(5, expected * .10):
            return False
    return before[pair][0] >= 2

def native_pair_flush_samples_match(samples, *, requested, filament_diameter=1.75):
    """Every observed ordered transition must meet its requested effective mm³.

    This fixed two-tool fixture compares actual positive E, not the footer.
    Averages cannot hide individual toolchanges with too little purge.
    """
    if (not isinstance(samples, dict) or not isinstance(requested, dict)
            or set(samples) != {(0, 1), (1, 0)} or set(requested) != set(samples)
            or not math.isfinite(filament_diameter) or filament_diameter <= 0):
        return False
    area = math.pi * (filament_diameter / 2) ** 2
    for pair, values in samples.items():
        wanted = requested[pair]
        if (type(wanted) not in (float, int) or not math.isfinite(wanted) or wanted <= 0
                or not isinstance(values, (tuple, list)) or len(values) < 2
                or any(type(value) not in (float, int) or not math.isfinite(value)
                       or value < 0 or abs(value * area - wanted) > max(5, wanted * .1)
                       for value in values)):
            return False
    return True
