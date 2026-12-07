"""Translate real, *executed* native acceptance suites into common evidence.

This module is a reporting adapter, not installation or runtime authorization.
Never infer unsupported native effects from a green binary startup. Engines
may add more narrowly scoped suites as their fixture validation matures.
"""
from .engine_compatibility_qualification import (
    FEATURES, qualification_record,
)

# Suite -> (engine, features actually asserted by the suite).
# Each effect-only diagnostic has its own explicitly reported A/B G-code
# result. Passing a broader 3MF suite does not imply tower or flush passed.
SUITE_COVERAGE = {
    "anycubic-kobra-x-worker-stl": (
        "anycubicslicernext", ("single_material_gcode",)),
    # The coarse native 3MF result demonstrates only successful four-tool
    # project slicing. A broad green suite cannot prove every facet effect
    # or a painted negative cutout (which failed on the 2.0.0.7 fixture).
    "anycubic-kobra-x-3mf": (
        "anycubicslicernext", ("multi_material_gcode",)),
    "anycubic-expanded-materials-5-8": (
        "anycubicslicernext", ("expanded_material_gcode",)),
    "anycubic-expanded-materials-9-16": (
        "anycubicslicernext", ("full_material_gcode",)),
    "anycubic-colour-facets": (
        "anycubicslicernext", ("colour_painting",)),
    "anycubic-seam-placement": (
        "anycubicslicernext", ("seam_painting",)),
    "anycubic-support-masks": (
        "anycubicslicernext", ("support_painting",)),
    "anycubic-two-model-support-masks": (
        "anycubicslicernext", ("independent_support_models",)),
    "anycubic-fuzzy-placement": (
        "anycubicslicernext", ("fuzzy_painting",)),
    "anycubic-variable-layer-z": (
        "anycubicslicernext", ("variable_layers",)),
    "anycubic-positive-modifier-infill": (
        "anycubicslicernext", ("positive_modifiers", "painted_positive_region")),
    "anycubic-painted-negative-cutout": (
        "anycubicslicernext", ("negative_volumes", "painted_negative_region")),
    "anycubic-combined-spatial-effects": (
        "anycubicslicernext", ("combined_features",)),
    # Exactly ten native single-object colour/semantic/layer fixture shapes,
    # distinct from independent multi-object prime-tower compatibility.
    "anycubic-semantic-paint-combinations": (
        "anycubicslicernext", ("semantic_paint_combinations",)),
    "anycubic-two-model-painted-seam-fuzzy": (
        "anycubicslicernext", ("two_model_painted_semantics",)),
    "anycubic-two-model-matching-layer-tower": (
        "anycubicslicernext", ("two_model_painted_shared_layers",)),
    "anycubic-two-model-opposing-layers-no-tower": (
        "anycubicslicernext", ("two_model_painted_independent_layers",)),
    # These two effect-only suites run A/B native G-code audits, not
    # merely a configured process option or generated prime tower.
    "anycubic-prime-tower-position": (
        "anycubicslicernext", ("prime_tower_position",)),
    "anycubic-directional-flush": (
        "anycubicslicernext", ("flush_volume_effect",)),
    "anycubic-native-tower-flush": (
        "anycubicslicernext", ("tower_flush_volume_effect",)),
    "prusa-native-extrusion": ("prusaslicer", ("single_material_gcode",)),
    "orca-native-stl": ("orcaslicer", ("single_material_gcode",)),
    "creality-native-stl": ("crealityprint", ("single_material_gcode",)),
    "bambu-native-stl": ("bambustudio", ("single_material_gcode",)),
    "snapmaker-native-stl": ("snapmakerorca", ("single_material_gcode",)),
    "elegoo-native-stl": ("elegooslicer", ("single_material_gcode",)),
}


def native_suite_receipt(engine, version, executable_sha256, results):
    """Build a narrowly scoped review artifact from known suite exit results.

    `results` must come from an actual suite runner after the same immutable
    vendor ELF was exercised. Merely calling this Python API supplies no proof.
    Reports are not merged into the installer store or worker feature gates.
    """
    if not isinstance(results, dict) or not results:
        raise ValueError("No native acceptance suite results.")
    evidence = {name: "not_tested" for name in FEATURES}
    for suite, passed in results.items():
        if suite not in SUITE_COVERAGE or type(passed) is not bool:
            raise ValueError("Unknown or invalid native suite outcome.")
        owner, covered = SUITE_COVERAGE[suite]
        if owner != engine:
            raise ValueError("Native suite cannot qualify a different engine.")
        for name in covered:
            # Failed native proofs must take precedence over successful ones.
            if not passed:
                evidence[name] = "failed"
            elif evidence[name] != "failed":
                evidence[name] = "passed"
    single_material = evidence["single_material_gcode"] == "passed"
    # The existing qualification_record only permits a passed single-material
    # result with an explicit independent real-extrusion boolean.
    return qualification_record(
        engine, version, executable_sha256, cli_passed=True,
        single_material_gcode=single_material,
        feature_results={k: v for k, v in evidence.items()
                         if k != "single_material_gcode" or v == "failed"},
    )
