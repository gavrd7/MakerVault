"""Operator-only bridge from the installed Cura version store to native slicing.

The public slicer worker, engine registry and printer submission remain
unchanged. This bridge exists to test the actual installed, receipt-bound
runtime instead of a manually selected executable or an arbitrary path.
"""
from pathlib import Path

from .cura_version_store import read_qualified_cura_version
from .cura_acceptance import run_staged_acceptance
from .runner import WorkerError


def run_qualified_cura_offline(store_root, version, scratch_root, *,
                               machine_id=None, layer_height=0.2,
                               extruder_count=1, extra_models=(),
                               infill_density=None, wall_count=None,
                               supports=None, mesh_settings=None,
                               tool_temperatures=None, tool_retractions=None,
                               fuzzy_skin=None, adaptive_layers=None,
                               adaptive_variation=None, adhesion=None,
                               prime_tower=None, prime_tower_xy=None,
                               timeout_seconds=300):
    """Slice a candidate fixture only when the store passes source admission.

    The version is selected by exact installed identity, not a binary path,
    release URL, client-uploaded manifest or untrusted receipt hash. This
    deliberately cannot submit output to printers or enable HTTP slicing.
    """
    runtime, record = read_qualified_cura_version(store_root, version)
    if (record["candidate_only"] is not True
            or record["status"] != "baseline_qualified"):
        raise WorkerError("Cura release has no offline candidate approval.")
    report = run_staged_acceptance(
        runtime, Path(scratch_root), machine_id=machine_id,
        layer_height=layer_height, extruder_count=extruder_count,
        extra_models=extra_models, infill_density=infill_density,
        wall_count=wall_count, supports=supports,
        mesh_settings=mesh_settings,
        tool_temperatures=tool_temperatures,
        tool_retractions=tool_retractions,
        fuzzy_skin=fuzzy_skin, adaptive_layers=adaptive_layers,
        adaptive_variation=adaptive_variation, adhesion=adhesion,
        prime_tower=prime_tower, prime_tower_xy=prime_tower_xy,
        timeout_seconds=timeout_seconds,
    )
    # Re-admit the exact runtime after slicing: fail if any source resource,
    # executable, library, provenance or independent qualification changed.
    checked_runtime, checked_record = read_qualified_cura_version(store_root, version)
    if checked_runtime != runtime or checked_record != record:
        raise WorkerError("Cura installed runtime changed during slicing.")
    if (report.get("version") != version or report.get("status") != "completed"
            or report.get("candidate_only") is not True):
        raise WorkerError("Installed Cura candidate did not complete normally.")
    return {
        **report,
        "engine": "cura",
        "source_receipt_sha256": record["source_receipt_sha256"],
        "candidate_only": True,
    }
