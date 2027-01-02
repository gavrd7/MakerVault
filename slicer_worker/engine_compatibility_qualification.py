"""Shared, version-and-binary-bound evidence ledger for native slicer updates.

Evidence is descriptive, NOT authorization to execute experimental jobs.
Only engine-specific worker/backend feature gates can admit native features.
Installer CLI startup never counts as a G-code, printer or parity test.
"""
import json
import os
import stat
from pathlib import Path
import re

from .engine_registry import SUPPORTED

SCHEMA_VERSION = 1
FILENAME = "native-compatibility.json"
FEATURES = (
    "single_material_gcode",
    "multi_material_gcode",
    "expanded_material_gcode",
    "full_material_gcode",
    "colour_painting",
    "seam_painting",
    "support_painting",
    "independent_support_models",
    "fuzzy_painting",
    "variable_layers",
    "positive_modifiers",
    "negative_volumes",
    "prime_tower_position",
    "flush_volume_effect",
    "tower_flush_volume_effect",
    "combined_features",
    "semantic_paint_combinations",
    "two_model_painted_semantics",
    "two_model_painted_shared_layers",
    "two_model_painted_independent_layers",
    "painted_negative_region",
    "painted_positive_region",
    "printer_submission",
)
STATES = frozenset(("passed", "failed", "not_tested", "not_applicable"))
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,79}\Z")


def qualification_record(engine, version, binary_sha256, *,
                         cli_passed, single_material_gcode=False,
                         feature_results=None):
    """Record exactly the evidence the current installer actually produced.

    All categories appear, even when the vendor has no fixture yet.
    A separately passed native G-code fixture must be explicitly supplied.
    """
    if (engine not in SUPPORTED or not isinstance(version, str)
            or not _VERSION.fullmatch(version) or version in (".", "..")
            or not isinstance(binary_sha256, str)
            or not _SHA256.fullmatch(binary_sha256)
            or type(cli_passed) is not bool
            or type(single_material_gcode) is not bool
            or not cli_passed):
        raise ValueError("Unverified native engine qualification identity.")
    if not isinstance(feature_results, (dict, type(None))):
        raise ValueError("Invalid native qualification evidence.")
    checks = {feature: "not_tested" for feature in FEATURES}
    checks["single_material_gcode"] = (
        "passed" if single_material_gcode else "not_tested")
    if feature_results:
        if set(feature_results) - set(FEATURES):
            raise ValueError("Unknown native qualification feature.")
        for key, state in feature_results.items():
            if state not in STATES or not isinstance(state, str):
                raise ValueError("Invalid native feature result.")
            if key == "single_material_gcode" and (
                    (state == "passed" and not single_material_gcode)
                    or (single_material_gcode and state != "passed")
                    or (not single_material_gcode and state not in ("failed", "not_tested"))):
                raise ValueError("Cannot substitute feature metadata for actual G-code proof.")
            checks[key] = state
    return {
        "schema_version": SCHEMA_VERSION,
        "engine": engine,
        "version": version,
        "binary_sha256": binary_sha256,
        "cli_startup": "passed",
        "features": checks,
        # All MakerVault features includes printer submission. An offline
        # slice/painting receipt must never claim full end-to-end parity.
        "complete_feature_parity": all(
            checks[feature] == "passed" for feature in FEATURES),
    }


def write_qualification(stage, record):
    """Write bounded installer-controlled evidence inside the staged version."""
    root = Path(stage)
    target = root / FILENAME
    if not root.is_dir() or root.is_symlink() or target.exists() or target.is_symlink():
        raise ValueError("Unsafe native qualification stage.")
    raw = json.dumps(record, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(raw) > 8192:
        raise ValueError("Native qualification evidence is oversized.")
    target.write_bytes(raw)


def read_qualification(store, engine, version, binary_sha256):
    """Return trustworthy *reporting* evidence only for the exact installed ELF.

    A missing legacy record reports unknown rather than granting implicit
    capability. Invalid/tampered receipts are ignored, never promoted.
    """
    if (engine not in SUPPORTED or not isinstance(version, str)
            or not _VERSION.fullmatch(version)
            or not isinstance(binary_sha256, str)
            or not _SHA256.fullmatch(binary_sha256)):
        return None
    base = Path(store) / "versions" / engine / version
    path = base / FILENAME
    parents = (Path(store), Path(store) / "versions", base.parent, base)
    try:
        # Inventory and receipt reads are not one atomic snapshot: a version
        # can be removed, renamed or replaced between status polling and a
        # lifecycle operation. Treat missing evidence as unknown, not a 500.
        if (any(p.is_symlink() for p in (*parents, path)) or not path.is_file()):
            return None
        # The actual open descriptor owns the bounds and regular-file check.
        # O_NOFOLLOW rejects a swapped symlink; O_NONBLOCK avoids waiting on
        # a FIFO substituted between the directory checks and the open.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as receipt:
            opened = os.fstat(receipt.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > 8192:
                return None
            raw = receipt.read(8193)
            closed = os.fstat(receipt.fileno())
            current = path.stat(follow_symlinks=False)
        def identity(st):
            return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if (len(raw) > 8192 or len(raw) != opened.st_size
                or not stat.S_ISREG(current.st_mode)
                or identity(opened) != identity(closed)
                or identity(opened) != identity(current)
                or any(p.is_symlink() for p in parents)):
            return None
        data = json.loads(raw.decode("utf-8"))
        if (not isinstance(data, dict) or set(data) != {
                "schema_version", "engine", "version", "binary_sha256",
                "cli_startup", "features", "complete_feature_parity"}
                or data["schema_version"] != SCHEMA_VERSION
                or data["engine"] != engine or data["version"] != version
                or data["binary_sha256"] != binary_sha256
                or data["cli_startup"] != "passed"):
            return None
        features = data["features"]
        if (not isinstance(features, dict) or (set(features) - set(FEATURES)
                    or set(FEATURES) - set(features) - {"expanded_material_gcode", "full_material_gcode", "independent_support_models", "tower_flush_volume_effect", "semantic_paint_combinations", "painted_negative_region", "painted_positive_region", "two_model_painted_semantics", "two_model_painted_shared_layers", "two_model_painted_independent_layers"})
                or any(type(state) is not str or state not in STATES
                       for state in features.values())
                or type(data["complete_feature_parity"]) is not bool
                or data["complete_feature_parity"] != all(
                    features[feature] == "passed" for feature in features)):
            return None
        for name in ("expanded_material_gcode", "full_material_gcode", "independent_support_models", "tower_flush_volume_effect", "semantic_paint_combinations", "painted_negative_region", "painted_positive_region", "two_model_painted_semantics", "two_model_painted_shared_layers", "two_model_painted_independent_layers"):
            if name not in features:
                features[name] = "not_tested"
                data["complete_feature_parity"] = False
        return data
    except (OSError, UnicodeError, ValueError, TypeError):
        return None


def installed_qualification_reports(store, versions):
    """Match evidence against the version+hash in the shared installed list."""
    return {
        engine: {
            row["version"]: read_qualification(
                store, engine, row["version"], row["binary_sha256"])
            for row in rows
        }
        for engine, rows in versions.items()
    }


# Minimal reviewed transport baseline: a future official release may
# support two-tool native slicing without supporting painted negative cuts.
# Worker admission separately inspects *source* 3MF facets and modifiers and
# requires individual effects before executing those advanced combinations.
ANYCUBIC_REVIEWED_NATIVE_3MF = frozenset((
    "single_material_gcode", "multi_material_gcode",
))


def installed_native_features_pass(store, configured, engine, version, required):
    """Worker-side approval: feature evidence matches its exact active binary.

    `configured` must be the worker's independently SHA-verified engine
    registry, never a client payload. Installer-controlled per-version
    receipts cannot relax the worker's separate project input validators.
    """
    if (not isinstance(configured, dict) or engine not in SUPPORTED
            or not isinstance(version, str)
            or not isinstance(required, (tuple, list, frozenset))
            or not required or not set(required).issubset(FEATURES)):
        return False
    active = configured.get(engine)
    if not isinstance(active, dict) or active.get("version") != version:
        return False
    digest = active.get("binary_sha256")
    receipt = read_qualification(store, engine, version, digest)
    return bool(receipt and all(
        receipt["features"].get(feature) == "passed" for feature in required))
