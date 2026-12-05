"""Exact offline merge-readiness evidence, separate from runtime promotion.

The shared ledger summarizes expanded-tool coverage; retain every individual
leg and the flush-multiplier result for review without granting capabilities.
"""
import json

from .anycubic_feature_suite_report import SUITES, VERSION
from .anycubic_native_effects import EFFECT_SUITE_NAMES

CAPACITY_LEGS = frozenset((count, disabled) for count in range(5, 17)
                          for disabled in (False, True))
CAPACITY_KEYS = frozenset(
    f"{count}-tools-tower-{'off' if disabled else 'on'}"
    for count, disabled in CAPACITY_LEGS)


TOWER_FLUSH_RESEARCH_KEYS = frozenset(("directional", "multiplier", "low_volume", "source_local_contract"))


def extended_report(version, *, capacity, flush_multiplier, independent_support,
                    tower_flush_research):
    if (not isinstance(version, str) or not VERSION.fullmatch(version)
            or not isinstance(capacity, dict) or set(capacity) != CAPACITY_LEGS
            or any(type(value) is not bool for value in capacity.values())
            or type(flush_multiplier) is not bool or type(independent_support) is not bool
            or not isinstance(tower_flush_research, dict) or set(tower_flush_research) != TOWER_FLUSH_RESEARCH_KEYS
            or any(type(value) is not bool for value in tower_flush_research.values())):
        raise ValueError("Invalid Anycubic extended native evidence.")
    return {
        "schema": 3, "engine": "anycubicslicernext", "version": version,
        "capacity": {f"{count}-tools-tower-{'off' if disabled else 'on'}": passed
                     for (count, disabled), passed in sorted(capacity.items())},
        "flush_multiplier": flush_multiplier,
        "independent_support": independent_support,
        "tower_flush_research": tower_flush_research.copy(),
    }


def parse_extended_report(raw, *, expected_version):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 4096:
        raise ValueError("Invalid Anycubic extended evidence size.")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Malformed Anycubic extended evidence.") from exc
    if (not isinstance(result, dict)
            or set(result) != {"schema", "engine", "version", "capacity", "flush_multiplier", "independent_support", "tower_flush_research"}
            or type(result["schema"]) is not int or result["schema"] != 3
            or result["engine"] != "anycubicslicernext"
            or result["version"] != expected_version
            or not isinstance(expected_version, str) or not VERSION.fullmatch(expected_version)
            or not isinstance(result["capacity"], dict)
            or set(result["capacity"]) != CAPACITY_KEYS
            or any(type(value) is not bool for value in result["capacity"].values())
            or type(result["flush_multiplier"]) is not bool
            or type(result["independent_support"]) is not bool
            or not isinstance(result["tower_flush_research"], dict)
            or set(result["tower_flush_research"]) != TOWER_FLUSH_RESEARCH_KEYS
            or any(type(value) is not bool for value in result["tower_flush_research"].values())):
        raise ValueError("Invalid Anycubic extended native evidence.")
    return result


def full_offline_readiness(*, baseline, feature_suites, effect_suites, extended):
    """No missing/failed leg is a pass; no hardware authorization is implied."""
    return (
        baseline is True
        and isinstance(feature_suites, dict)
        and set(feature_suites) == set(SUITES.values())
        and all(value is True for value in feature_suites.values())
        and isinstance(effect_suites, dict)
        and set(effect_suites) == set(EFFECT_SUITE_NAMES.values())
        and all(value is True for value in effect_suites.values())
        and isinstance(extended, dict)
        and isinstance(extended.get("capacity"), dict)
        and set(extended["capacity"]) == CAPACITY_KEYS
        and all(value is True for value in extended["capacity"].values())
        and extended.get("flush_multiplier") is True
        and extended.get("independent_support") is True
        and isinstance(extended.get("tower_flush_research"), dict)
        and all(extended["tower_flush_research"].get(key) is True
                for key in ("directional", "multiplier", "source_local_contract"))
    )
