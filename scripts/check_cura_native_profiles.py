"""Qualify an explicit cross-vendor matrix with the officially signed Cura 5.14 worker.

This is offline evidence for exact combinations using each printer's signed
default nozzle. It neither qualifies other nozzle variants nor changes
MakerVault's queue, supported printer list, or printer submission.
"""
import argparse
import base64
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
from unittest.mock import patch

from backend.core.slicer_cura_definitions import resolve_machine_definition
from backend.core.slicer_placed_stl import build_placed_stl
from backend.core.slicer_preview import generated_preview
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_profile_binding import _effective_properties, _lineage, bind_signed_cura_profiles
from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
from slicer_worker.cura_version_store import read_qualified_cura_version
from slicer_worker.runner import WorkerError
from scripts.check_cura_firmware_evidence import firmware_facts

VERSION = "5.14.0"
POSE = {"x_mm": -13, "y_mm": 9, "rotation_deg": 17, "scale_percent": 100}
FIXTURE = Path(__file__).resolve().parents[1] / "slicer_worker/fixtures/tetrahedron.stl"


@dataclass(frozen=True)
class Case:
    machine: str
    quality: str
    material: str
    nozzle: float
    first_layer: float
    regular_layer: float
    nozzle_wait: int
    bed_wait: int | None


# These are fixed regression fixtures, not application compatibility rules.
CASES = (
    Case("anycubic_kobra", "anycubic_kobra/anycubic_kobra_pla", "generic_pla_175", .4, .20, .20, 200, 60),
    Case("anycubic_kobra", "anycubic_kobra/anycubic_kobra_abs", "generic_abs_175", .4, .20, .20, 230, 80),
    Case("snapmaker2_A250", "snapmaker2/snapmaker2_high", "generic_pla_175", .4, .15, .08, 200, 60),
    Case("snapmaker2_A250", "snapmaker2/snapmaker2_fast", "generic_pla_175", .4, .20, .24, 200, 60),
    Case("snapmaker2_A250", "snapmaker2/snapmaker2_fast", "generic_petg_175", .4, .20, .24, 215, 70),
    Case("gmax15plus", "gmax15plus/gmax15plus_global_normal", "generic_pla_175", .5, .28, .20, 200, None),
    Case("gmax15plus", "gmax15plus/gmax15plus_global_thick", "generic_pla_175", .5, .32, .28, 200, None),
    Case("gmax15plus", "gmax15plus/gmax15plus_global_thick", "generic_petg_175", .5, .32, .28, 215, None),
)


def _check(condition, case, witness):
    if not condition:
        raise ValueError(f"{case.machine}/{case.quality}/{case.material}: {witness}")


def _startup_targets(text):
    # A warm-up in an end script or embedded in a comment is not evidence.
    header, boundary, _ = text.partition(";LAYER:0")
    if not boundary:
        raise ValueError("Cura output has no first layer marker.")
    targets = {"M109": set(), "M190": set()}
    for line in header.splitlines():
        fields = line.partition(";")[0].split()
        if not fields or fields[0] not in targets:
            continue
        for field in fields[1:]:
            if match := re.fullmatch(r"[SR](\d{1,3}(?:\.\d+)?)", field):
                targets[fields[0]].add(float(match[1]))
    return targets


def _profile_resources(runtime, index, case):
    resources = runtime / "resources"
    definitions = _lineage(resources, index, case.machine)
    machine = resolve_machine_definition(case.machine, definitions)
    meta = machine["metadata"]
    train = _lineage(resources, index, meta["machine_extruder_trains"]["0"], train=True)
    defaults = _effective_properties(definitions, train, ("machine_nozzle_size", "material_diameter"))
    _check(defaults == {"machine_nozzle_size": case.nozzle, "material_diameter": 1.75},
           case, f"Unexpected signed stock nozzle / material diameter: {defaults}")
    return meta["manufacturer"]


def _run_prepared(runtime, receipt, fixture, case, pose):
    plate = signed_cura_plate(runtime, VERSION, case.machine, receipt=receipt)
    _check(plate.tools == 1 and not plate.centre_origin, case, "Unverified prepared-plate topology/origin")
    prepared = build_placed_stl([(pose, fixture)], bed_width=plate.width, bed_depth=plate.depth)
    quality = "quality/" + case.quality + ".inst.cfg"
    material = "materials/" + case.material + ".xml.fdm_material"
    wire = {
        "scope": worker.PLACED_SCOPE, "version": VERSION, "machine": case.machine, "receipt": receipt,
        "quality": quality, "material": material, "models": [base64.b64encode(prepared).decode("ascii")],
    }
    selection, digest, models = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
    result = worker._slice(selection, digest, models)
    _check(result.get("preview_only") is True and result.get("scope") == worker.PLACED_SCOPE
           and result.get("receipt") == receipt and result.get("machine") == case.machine
           and result.get("quality") == quality and result.get("material") == material,
           case, "Worker response lost the profile or receipt")
    raw = base64.b64decode(result["gcode"], validate=True)
    gcode_sha256 = hashlib.sha256(raw).hexdigest()
    _check(gcode_sha256 == result.get("gcode_sha256"), case, "Wrong native G-code digest")
    text = raw.decode("utf-8", errors="strict")
    preview = generated_preview(text)
    _check(preview["complete"] and not preview["sampled"] and preview["layer_count"] >= 25,
           case, "Absent, short or sampled native toolpath")
    return plate, quality, material, gcode_sha256, text, preview


def _verify_case(runtime, receipt, index, fixture, case):
    manufacturer = _profile_resources(runtime, index, case)
    plate, quality, material, gcode_sha256, text, preview = _run_prepared(runtime, receipt, fixture, case, POSE)
    layers = preview["layers"]
    _check(len(layers) >= 3 and math.isclose(layers[0], case.first_layer, abs_tol=.001)
           and all(math.isclose(layers[i] - layers[i - 1], case.regular_layer, abs_tol=.001) for i in (1, 2)),
           case, f"Quality did not produce its first and regular layer heights: {layers[:3]}")
    firmware = firmware_facts(text.encode("utf-8"))
    targets = _startup_targets(text)
    _check(case.nozzle_wait in targets["M109"], case, "Signed material's hotend wait is missing")
    _check(case.bed_wait is None or case.bed_wait in targets["M190"],
           case, "Signed material's bed wait is missing")

    cx, cy = plate.width / 2 + POSE["x_mm"], plate.depth / 2 + POSE["y_mm"]
    walls = [seg for seg in preview["segments"] if seg[5] == "WALL-OUTER"]
    located = [seg for seg in walls if all(abs(seg[i] - cx) < 7 for i in (0, 2))
               and all(abs(seg[i] - cy) < 7 for i in (1, 3))]
    # Some printer start scripts prime before the model; only say that native
    # model walls exist at the requested off-centre pose, not that every move
    # (including priming or homing) lies within the fixture envelope.
    _check(len(located) >= 100 and len(located) >= .95 * len(walls), case, "Placed model walls are missing")
    wall_tools = Counter(seg[7] for seg in located)
    _check(set(wall_tools) <= {0, None}, case, "Unexpected native tool on single-tool model")
    bounds = [[round(min(s[i] for s in located for i in axes), 3),
               round(max(s[i] for s in located for i in axes), 3)] for axes in ((0, 2), (1, 3))]
    return {
        "machine": case.machine, "manufacturer": manufacturer,
        "quality_resource": quality, "quality_sha256": index[quality],
        "material_resource": material, "material_sha256": index[material],
        "signed_default_nozzle_mm": case.nozzle, "signed_filament_diameter_mm": 1.75,
        "first_layer_mm": layers[0], "regular_layer_mm": round(layers[1] - layers[0], 4),
        "layers": preview["layer_count"], "hotend_wait_c": sorted(targets["M109"]),
        "bed_wait_c": sorted(targets["M190"]), "placed_model_wall_segments": len(located),
        "placed_model_wall_bounds_mm": bounds, "gcode_sha256": gcode_sha256,
        "firmware_evidence": firmware, "printer_submission_verified": False,
    }


def _cube_fixture():
    """A 20 x 20 mm model makes the outer-wall centreline offset measurable."""
    points = ((0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0),
              (0, 0, 10), (20, 0, 10), (20, 20, 10), (0, 20, 10))
    faces = ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7))
    return (b"MakerVault native nozzle geometry witness".ljust(80, b"\0") + struct.pack("<I", len(faces))
            + b"".join(struct.pack("<12fH", 0, 0, 0, *(value for i in face for value in points[i]), 0)
                       for face in faces))


def _nozzle_witness(runtime, receipt, case):
    pose = dict(POSE, rotation_deg=0)
    plate, quality, material, gcode_sha256, _text, preview = _run_prepared(
        runtime, receipt, _cube_fixture(), case, pose,
    )
    cx, cy = plate.width / 2 + pose["x_mm"], plate.depth / 2 + pose["y_mm"]
    z = preview["layers"][4]  # Exclude first-layer expansion and any pre-print moves.
    walls = [seg for seg in preview["segments"] if seg[5] == "WALL-OUTER" and seg[4] == z
             and all(abs(seg[i] - cx) < 10.5 for i in (0, 2))
             and all(abs(seg[i] - cy) < 10.5 for i in (1, 3))]
    _check(len(walls) >= 4, case, "Native cube has no measurable outer shell")
    spans = []
    for indices in ((0, 2), (1, 3)):
        values = [seg[i] for seg in walls for i in indices]
        spans.append(round(max(values) - min(values), 3))
    _check(all(18 <= span <= 20 for span in spans), case, "Unrecognisable native shell dimension")
    # This is geometric inference about outer-wall placement, not a physical
    # bead measurement nor native support for selecting a particular variant.
    widths = [round(20 - span, 3) for span in spans]
    matches = all(math.isclose(v, case.nozzle, abs_tol=.02) for v in widths)
    _check(matches, case, f"Stock {case.nozzle:.2f} mm nozzle shell produced {widths} mm wall geometry")
    return {
        "machine": case.machine, "quality_resource": quality, "material_resource": material,
        "signed_default_nozzle_mm": case.nozzle, "witness_layer_mm": z,
        "outer_wall_centerline_spans_mm": spans, "inferred_outer_wall_width_mm": widths,
        "matches_stock_nozzle": matches,
        "gcode_sha256": gcode_sha256,
    }


def _check_incompatible_selections(runtime):
    kobra, snapmaker = CASES[0], CASES[2]
    checks = [
        ("another_printer_quality", "quality/" + snapmaker.quality + ".inst.cfg", None,
         "not an independent global profile"),
        ("wrong_filament_diameter", "quality/" + kobra.quality + ".inst.cfg",
         {0: "materials/generic_pla.xml.fdm_material"}, "material diameter does not match"),
        ("variant_used_as_quality", "variants/ultimaker_s5_aa0.8.inst.cfg", None,
         "Select an official Cura quality"),
    ]
    observations = []
    for label, quality, materials, reason in checks:
        try:
            bind_signed_cura_profiles(runtime, VERSION, kobra.machine, 1,
                                      quality_path=quality, material_paths=materials)
        except WorkerError as exc:
            if reason not in str(exc):
                raise ValueError(f"{label} was rejected for an unexpected reason: {exc}") from exc
            observations.append({"selection": label, "result": "rejected_before_native_slice"})
        else:
            raise ValueError(f"{label} was accepted on the signed Cura profile path.")
    return observations


def verify(store):
    if store.name != "cura-versions":
        raise ValueError("Choose an isolated qualified cura-versions store.")
    combined_service.block_worker_outbound_connections()
    runtime, record = read_qualified_cura_version(store, VERSION)
    receipt = record["source_receipt_sha256"]
    index = read_cura_resource_manifest(runtime, VERSION)
    fixture = FIXTURE.read_bytes()
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent)):
        results = [_verify_case(runtime, receipt, index, fixture, case) for case in CASES]
        # One stock geometry witness per printer, using its first case.
        first_cases = {}
        for case in CASES:
            first_cases.setdefault(case.machine, case)
        nozzle_witnesses = [_nozzle_witness(runtime, receipt, case) for case in first_cases.values()]
    return {
        "candidate_only": True, "scope": "signed-prepared-plate-single-tool-default-nozzle",
        "version": VERSION, "source_receipt_sha256": receipt, "cases": results,
        "nozzle_geometry_witnesses": nozzle_witnesses,
        "negative_controls": _check_incompatible_selections(runtime),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    print(json.dumps(verify(parser.parse_args().store), indent=2, sort_keys=True))
