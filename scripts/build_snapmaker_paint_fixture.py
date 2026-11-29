"""Build actual MakerVault split-surface 2/4-colour U1 native 3MF fixtures.

The source is a single authentic closed cube from MakerVault's fixture
generator. Three separate face pairs may carry distinct native paint tools.
No screenshot, simulated G-code, physical printer or duplicate slicer.
"""
import argparse
import io
import json
import zipfile
from xml.etree import ElementTree as ET
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from core.slicer_plate_3mf import NS, _triangles, build_plate_3mf
from core.slicer_native_support_paint import _fingerprint
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
from slicer_worker.three_mf_validation import validate_worker_3mf

PRINTER_ID = "11111111-1111-4111-8111-111111111111"


def mark_official_snapmaker_project(data):
    """Test upstream source-recognized Snapmaker 3MF version metadata.

    Snapmaker/OrcaSlicer v2.4.1 bbs_3mf.cpp imports
    Snapmaker_Orca:3mfVersion. It is not yet established whether this
    discriminator changes facet-paint import or CLI print preparation.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        members = [(name, source.read(name)) for name in source.namelist()]
    ET.register_namespace("", NS)
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, raw in members:
            if name == "3D/3dmodel.model":
                root = ET.fromstring(raw)
                marker = ET.Element("{" + NS + "}metadata",
                                    {"name": "Snapmaker_Orca:3mfVersion"})
                marker.text = "2"
                application = ET.Element("{" + NS + "}metadata",
                                         {"name": "Application"})
                application.text = "Snapmaker_Orca-2.4.1"
                root.insert(0, application)
                root.insert(1, marker)
                raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(name, raw)
    return result.getvalue()



def add_native_project_palette(data, colours):
    """Test-only official-fork project vector hypothesis, NOT worker admission.

    The pinned Snapmaker 3MF importer consumes this same project-settings
    member as other BBS-family slicers. Keep a minimal, constant, fixture-only
    palette to isolate the missing T1..T3 painted G-code problem. The real
    worker must continue rejecting unqualified arbitrary project sidecars.
    """
    if colours not in (2, 4):
        raise ValueError("Unexpected native painted fixture palette.")
    palette = ("#666666", "#FFCC00", "#00AACC", "#EE44AA")[:colours]
    vectors = {
        "printer_settings_id": "Snapmaker U1 (0.4 nozzle)",
        "print_settings_id": "0.20mm Standard @Snapmaker U1 (0.4 nozzle)",
        "filament_settings_id": ["Snapmaker PLA Basic @U1"] * colours,
        "filament_colour": list(palette),
        "filament_type": ["PLA"] * colours,
        "filament_diameter": ["1.75"] * colours,
    }
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        members = [(name, source.read(name)) for name in source.namelist()]
    if len(members) != 4 or any(name == "Metadata/project_settings.config"
                                 for name, _raw in members):
        raise ValueError("Unexpected source-native paint project members.")
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, raw in members:
            target.writestr(name, raw)
        target.writestr("Metadata/project_settings.config",
                        json.dumps(vectors, ensure_ascii=False, separators=(",", ":")))
    return result.getvalue()


def build(colours, *, native_marker=False, project_palette=False, full_face=False):
    if colours not in (2, 4):
        raise ValueError("Only exact two/four native U1 face fixture variants exist.")
    raw = cube_fixture_stl()
    triangles = list(_triangles(raw))
    bounds_low = [min(v[i] for triangle in triangles for v in triangle) for i in range(3)]
    bounds_high = [max(v[i] for triangle in triangles for v in triangle) for i in range(3)]
    origin = ((bounds_low[0] + bounds_high[0]) / 2,
              (bounds_low[1] + bounds_high[1]) / 2, bounds_low[2])
    local = [[tuple(v[i] - origin[i] for i in range(3))
              for v in triangle] for triangle in triangles]
    # Different source wall faces genuinely need independent native tool
    # deposition; interior prime-tower purges cannot satisfy the G-code audit.
    sides = ((4, 5), (6, 7), (8, 9))
    regions = []
    for slot, pair in enumerate(sides[:colours - 1], 1):
        patches = []
        for face_id in pair:
            vertices = local[face_id]
            center = tuple(sum(v[axis] for v in vertices) / 3
                           for axis in range(3))
            # A nearly complete triangle is deliberately nonzero-area and
            # sits strictly inside the face to avoid edge ambiguity.
            polygon = [[center[axis] + (1.0 if full_face else .94) * (vertex[axis] - center[axis])
                        for axis in range(3)] for vertex in vertices]
            patches.append({"face": face_id, "polygon": polygon})
        regions.append({"slot": slot, "patches": patches})
    palette = [{
        "label": f"U1 tool {i}", "color": ("#666666", "#FFCC00", "#00AACC", "#EE44AA")[i],
        "printer_id": PRINTER_ID, "slot_id": f"head-{i}", "slot_index": i,
    } for i in range(colours)]
    item = {
        "instance_id": "one-painted-cube", "x_mm": -35, "y_mm": 0,
        "z_mm": 0, "rotation_deg": 0, "rotation_xyz_deg": [0, 0],
        "scale_percent": 100, "scale_xyz_percent": [100, 100, 100],
        "material_slot": {"printer_id": PRINTER_ID, "slot_id": "head-0", "slot_index": 0},
        "colour_paint": {
            "version": 2, "signature": _fingerprint(local),
            "palette": palette, "regions": regions,
        },
    }
    # This disposable CI fixture already has deterministic and explicit
    # palette/tool bindings. The production material router is tested by the
    # backend suite but imports Django; native-binary smoke runners deliberately
    # do not install the backend stack.
    mapping = ({i: i for i in range(1, colours)},)
    project = build_plate_3mf(
        [(item, raw)], bed_width=220, bed_depth=220,
        native_tool_indices=[0], native_colour_tools=mapping)
    # Validate the ordinary shared MakerVault 3MF before adding any research
    # metadata. Only the official direct CLI diagnostic receives sidecars.
    validate_worker_3mf(project, native_tool_count=colours)
    # Project filament vectors and 3MF generator identity are independent
    # native mechanisms. The generic importer previously sliced geometry
    # successfully but ignored painted T1..T3. Probe the palette with and
    # without a fork application marker to distinguish those failure modes.
    if native_marker:
        project = mark_official_snapmaker_project(project)
    if project_palette:
        project = add_native_project_palette(project, colours)
    return project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--colours", type=int, choices=(2, 4), required=True)
    parser.add_argument("--native-marker", action="store_true",
                        help="Add official source-recognized Snapmaker 3MF version marker")
    parser.add_argument("--full-face", action="store_true",
                        help="Native capability isolation: exact full face rather than partial inset polygon")
    parser.add_argument("--project-palette", action="store_true",
                        help="Research project vectors with optional native marker (direct CLI only)")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Output fixture already exists.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(build(args.colours, native_marker=args.native_marker,
                                     project_palette=args.project_palette,
                                     full_face=args.full_face))
    print(f"MakerVault one-model {args.colours}-tool native colour facet fixture: {args.output}")


if __name__ == "__main__":
    main()
