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
    # The pinned 2.0.0.7 source contract retains its legacy eligibility;
    # later versions need exact binary receipts for every feature requested.
    if version == "2.0.0.7":
        return True
    if (not isinstance(required_features, (tuple, list, frozenset))
            or not set(required_features).issubset({
                "single_material_gcode", "multi_material_gcode",
                "colour_painting", "seam_painting", "support_painting",
                "fuzzy_painting", "variable_layers", "positive_modifiers",
                "negative_volumes", "combined_features", "prime_tower_position",
                "flush_volume_effect", "printer_submission",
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



def anycubic_native_prime_tower_qualified(version, *, status=None):
    """Expose a future version's actual tower A/B proof, not its 3MF startup.

    Existing 2.0.0.7 editing behaviour stays unchanged; later versions
    require a reviewed native 3MF suite AND a separate tower-position test.
    """
    if version == "2.0.0.7":
        return True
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
