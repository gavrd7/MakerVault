"""Backend counterpart to worker's exact-version native feature admission.

The installer owns the engine store; the Django application cannot directly
read its volume. Authenticated status is only advisory until the independent
worker checks the same active executable hash and feature receipt.
"""
import re

from .slicer_engine_installer_client import (
    installer_request, EngineInstallerUnavailable,
)

# Baseline native project support; advanced features are reviewed
# independently instead of forcing every future binary to pass the
# vendor's currently broken painted negative-volume behaviour.
ANYCUBIC_3MF_FEATURES = frozenset((
    "single_material_gcode", "multi_material_gcode",
))
HEX = re.compile(r"[0-9a-f]{64}\Z")
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){3}\Z")


def anycubic_native_3mf_qualified(version, *, status=None, required_features=()):
    """Only legacy explicitly reviewed 2.0.0.7 or a promoted exact runtime.

    Read-only installer status is never proof of physical ACE routing.
    Fail closed on missing, mismatched or inactive binary qualification.
    """
    if (not isinstance(required_features, (tuple, list, frozenset))
            or not set(required_features).issubset({
                "single_material_gcode", "multi_material_gcode", "expanded_material_gcode", "full_material_gcode",
                "colour_painting", "seam_painting", "support_painting", "independent_support_models",
                "fuzzy_painting", "variable_layers", "positive_modifiers",
                "negative_volumes", "combined_features",
                "semantic_paint_combinations", "two_model_painted_semantics",
                "two_model_painted_shared_layers",
                "two_model_painted_independent_layers",
                "painted_negative_region",
                "painted_positive_region", "prime_tower_position",
                "flush_volume_effect", "tower_flush_volume_effect", "printer_submission",
            })
            or not isinstance(version, str) or not VERSION.fullmatch(version)):
        return False
    try:
        data = installer_request("GET", "/status") if status is None else status
    except (EngineInstallerUnavailable, ValueError, TypeError, OSError):
        return False
    if not isinstance(data, dict):
        return False
    inventories = data.get("installed_versions")
    compatibility = data.get("compatibility")
    if not isinstance(inventories, dict) or not isinstance(compatibility, dict):
        return False
    installed = inventories.get("anycubicslicernext")
    if not isinstance(installed, list):
        return False
    active = [row for row in installed if isinstance(row, dict)
              and row.get("active") is True and row.get("version") == version]
    if len(active) != 1 or not isinstance(active[0].get("binary_sha256"), str):
        return False
    digest = active[0]["binary_sha256"]
    if not HEX.fullmatch(digest):
        return False
    engine_receipts = compatibility.get("anycubicslicernext")
    if not isinstance(engine_receipts, dict):
        return False
    receipt = engine_receipts.get(version)
    if (not isinstance(receipt, dict) or receipt.get("engine") != "anycubicslicernext"
            or receipt.get("version") != version
            or receipt.get("binary_sha256") != digest
            or receipt.get("cli_startup") != "passed"):
        return False
    features = receipt.get("features")
    return bool(isinstance(features, dict) and all(
        features.get(name) == "passed"
        for name in ANYCUBIC_3MF_FEATURES | set(required_features)))



def anycubic_expanded_materials_qualified(version, *, status=None):
    """The 5–8 tool correction requires a genuinely reviewed active binary."""
    return anycubic_native_3mf_qualified(
        version, status=status, required_features=("expanded_material_gcode",))


def anycubic_full_materials_qualified(version, *, status=None):
    """Require both the 5–8 and 9–16 tool exact-binary receipts."""
    return anycubic_native_3mf_qualified(
        version, status=status, required_features=("expanded_material_gcode", "full_material_gcode"))


def anycubic_independent_support_qualified(version, *, status=None):
    """Independent two-model support needs its own reviewed A/B native receipt."""
    return anycubic_native_3mf_qualified(
        version, status=status, required_features=("independent_support_models",))


def anycubic_native_prime_tower_qualified(version, *, status=None):
    """Expose a future version's actual tower A/B proof, not its 3MF startup.

    Existing 2.0.0.7 editing behaviour stays unchanged; later versions
    require a reviewed native 3MF suite AND a separate tower-position test.
    """
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return False
    if status is None:
        try:
            status = installer_request("GET", "/status")
        except (EngineInstallerUnavailable, ValueError, TypeError, OSError):
            return False
    if not anycubic_native_3mf_qualified(version, status=status):
        return False
    return (status["compatibility"]["anycubicslicernext"][version]
            ["features"].get("prime_tower_position") == "passed")


# Precisely the ten reviewed single-source variants (including colour only,
# which needs no combined receipt). Other mixes, modifiers and multi-object
# plates still require the separate combined-features receipt.
PROVEN_SINGLE_MODEL_SEMANTIC_COMBINATIONS = frozenset(map(frozenset, (
    ("colour_painting", "seam_painting"),
    ("colour_painting", "support_painting"),
    ("colour_painting", "fuzzy_painting"),
    ("colour_painting", "seam_painting", "support_painting", "fuzzy_painting"),
    ("colour_painting", "variable_layers"),
    ("colour_painting", "seam_painting", "variable_layers"),
    ("colour_painting", "support_painting", "variable_layers"),
    ("colour_painting", "fuzzy_painting", "variable_layers"),
    ("colour_painting", "seam_painting", "support_painting",
     "fuzzy_painting", "variable_layers"),
)))

def anycubic_requested_plate_features(objects):
    """Backend preflight counterpart to worker source-3MF capability scanning.

    The worker independently derives authoritative required features from
    validated source triangles and modifier manifest. A browser request
    can never grant an unreviewed native capability.
    """
    if not isinstance(objects, (list, tuple)) or any(
            not isinstance(item, dict) for item in objects):
        raise ValueError("Invalid Anycubic native plate feature inputs.")
    flags = set()
    for obj in objects:
        for field, feature in (
                ("colour_paint", "colour_painting"),
                ("seam_paint", "seam_painting"),
                ("support_paint", "support_painting"),
                ("fuzzy_skin_paint", "fuzzy_painting")):
            data = obj.get(field) or {}
            if isinstance(data, dict) and (data.get("regions") or data.get("faces")):
                flags.add(feature)
        layers = obj.get("variable_layer_profile") or {}
        if isinstance(layers, dict) and layers.get("bands"):
            flags.add("variable_layers")
        for modifier in obj.get("modifier_volumes") or []:
            if not isinstance(modifier, dict):
                raise ValueError("Invalid Anycubic modifier feature.")
            if modifier.get("kind", "modifier") == "negative":
                flags.add("negative_volumes")
            else:
                flags.add("positive_modifiers")
    if len(flags) > 1:
        if (len(objects) == 2
              and frozenset(flags) in (
                  frozenset(("colour_painting", "seam_painting", "fuzzy_painting")),
                  frozenset(("colour_painting", "seam_painting", "fuzzy_painting",
                             "variable_layers")))
              and all((row.get("colour_paint") or {}).get("regions")
                      and not row.get("modifier_volumes")
                      and not row.get("process_overrides")
                      and not (row.get("support_paint") or {}).get("regions")
                      for row in objects)
              and bool((objects[0].get("seam_paint") or {}).get("regions"))
              and not (objects[0].get("fuzzy_skin_paint") or {}).get("regions")
              and bool((objects[1].get("fuzzy_skin_paint") or {}).get("regions"))
              and not (objects[1].get("seam_paint") or {}).get("regions")):
            if "variable_layers" in flags:
                first_bands = (objects[0].get("variable_layer_profile") or {}).get("bands")
                second_bands = (objects[1].get("variable_layer_profile") or {}).get("bands")
                if first_bands and second_bands:
                    flags.add("two_model_painted_shared_layers" if first_bands == second_bands
                              else "two_model_painted_independent_layers")
                else:
                    flags.add("combined_features")
            else:
                flags.add("two_model_painted_semantics")
        elif (len(objects) == 1 and frozenset(flags)
                in PROVEN_SINGLE_MODEL_SEMANTIC_COMBINATIONS):
            flags.add("semantic_paint_combinations")
        elif (len(objects) == 1
              and frozenset(flags) in (
                  frozenset(("colour_painting", "negative_volumes")),
                  frozenset(("colour_painting", "positive_modifiers")))
              and len(objects[0].get("modifier_volumes") or []) == 1):
            # A distinct real G-code volume A/B, not blanket permission for
            # arbitrary painted-modifier/source combinations.
            flags.add("painted_negative_region" if "negative_volumes" in flags
                      else "painted_positive_region")
        else:
            flags.add("combined_features")
    return tuple(sorted(flags))


def anycubic_tower_flush_qualified(version, *, status=None):
    """The alternate native mode never inherits legacy or stock purge evidence."""
    return anycubic_native_3mf_qualified(
        version, status=status, required_features=("tower_flush_volume_effect",))
