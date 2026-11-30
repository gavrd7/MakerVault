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


def wrap_native_components(data):
    """Test a standards-compliant native component 3MF importer path.

    The official Snapmaker 2.4.1 bbs_3mf.cpp reconstructs split-surface
    facet annotations in its component-volume path and calls
    mmu_segmentation_facets.touch(). The direct mesh path does not call
    touch(). This experiment changes ONLY the 3MF object relationship,
    not the source mesh, paint masks, native CLI or generated G-code.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [(name, archive.read(name)) for name in archive.namelist()]
    original = dict(entries)
    root = ET.fromstring(original["3D/3dmodel.model"])
    resources = root.find("{" + NS + "}resources")
    build = root.find("{" + NS + "}build")
    if resources is None or build is None:
        raise ValueError("Missing native 3MF resources/build.")
    objects = resources.findall("{" + NS + "}object")
    items = build.findall("{" + NS + "}item")
    if (len(objects) != 1 or len(items) != 1 or
            objects[0].get("id") != "1" or items[0].get("objectid") != "1" or
            objects[0].find("{" + NS + "}mesh") is None):
        raise ValueError("Source 3MF cannot be wrapped without geometry changes.")
    outer = ET.SubElement(resources, "{" + NS + "}object",
                          {"id": "2", "type": "model"})
    components = ET.SubElement(outer, "{" + NS + "}components")
    ET.SubElement(components, "{" + NS + "}component",
                  {"objectid": "1", "transform": "1 0 0 0 1 0 0 0 1 0 0 0"})
    items[0].set("objectid", "2")
    original["3D/3dmodel.model"] = ET.tostring(
        root, encoding="utf-8", xml_declaration=True)
    config = ET.fromstring(original["Metadata/model_settings.config"])
    for element in config.findall("object"):
        if element.get("id") != "1":
            raise ValueError("Unexpected source native settings object.")
        element.set("id", "2")
    for metadata in config.iter("metadata"):
        if metadata.get("key") == "object_id" and metadata.get("value") == "1":
            metadata.set("value", "2")
    original["Metadata/model_settings.config"] = ET.tostring(
        config, encoding="utf-8", xml_declaration=True)
    output = io.BytesIO()
    ET.register_namespace("", NS)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, _raw in entries:
            archive.writestr(name, original[name])
    return output.getvalue()


def build(colours, *, native_marker=False, project_palette=False, full_face=False,
          component_wrapper=False, semantic=None, return_source=False):
    if colours not in (2, 4):
        raise ValueError("Only exact two/four native U1 face fixture variants exist.")
    semantic_item = {}
    if semantic:
        from scripts.build_snapmaker_semantic_fixture import make
        _, (semantic_item, raw) = make(semantic, preserve_native_placement=True,
                                       full_facet=True, return_source=True,
                                       seam_face="back" if semantic == "seam" else "front")
    else:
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
    for channel in ("support_paint", "seam_paint", "fuzzy_skin_paint"):
        if channel in semantic_item:
            item[channel] = semantic_item[channel]
    mapping = ({i: i for i in range(1, colours)},)
    project = build_plate_3mf(
        [(item, raw)], bed_width=220, bed_depth=220,
        native_tool_indices=[0], native_colour_tools=mapping)
    # Validate the ordinary shared MakerVault 3MF before adding any research
    # metadata. Only the official direct CLI diagnostic receives sidecars.
    validate_worker_3mf(project, native_tool_count=colours, allow_snapmaker_semantics=bool(semantic))
    # Project filament vectors and 3MF generator identity are independent
    # native mechanisms. The generic importer previously sliced geometry
    # successfully but ignored painted T1..T3. Probe the palette with and
    # without a fork application marker to distinguish those failure modes.
    if component_wrapper:
        project = wrap_native_components(project)
    if native_marker:
        project = mark_official_snapmaker_project(project)
    if project_palette:
        project = add_native_project_palette(project, colours)
    return (project, (item, raw)) if return_source else project


def build_painted_region(kind, *, colours=2, shape="box", semantic=None, with_layers=False, return_sources=False):
    from core.slicer_modifier_3mf import export_modifier_3mf_fixture
    from core.slicer_snapmaker_painted_project import add_snapmaker_painted_components
    _, (model, raw) = build(colours, semantic=semantic, return_source=True)
    sources = [(model, raw)]
    if kind == "group":
        for y in (0, -40, 40, 80):
            for x in (-35, -75, 5, 45):
                if (x, y) != (-35, 0):
                    sources.append(({**model, "instance_id": f"painted-{x}-{y}", "x_mm": x, "y_mm": y}, raw))
        builder = build_plate_3mf
    elif kind == "pair":
        second = {**model, "instance_id": "second-painted-cube", "x_mm": 35}
        sources.append((second, raw))
        builder = build_plate_3mf
    elif kind == "layer_bands":
        from scripts.build_snapmaker_u1_fixture import VARIABLE_LAYER_BANDS
        model["variable_layer_profile"] = {"version": 1, "bands": VARIABLE_LAYER_BANDS}
        builder = build_plate_3mf
    else:
        builder = export_modifier_3mf_fixture
        model["modifier_volumes"] = [{
            "id": "40452d61-45ac-42c8-b5ce-93422f903acf", "shape": shape, "kind": kind,
            "coordinate_space": "world", "x_mm": -35, "y_mm": 0, "z_mm": 10,
            "width_mm": 10, "depth_mm": 10, "height_mm": 10,
            "rotation_xyz_deg": [0, 0, 0], "scale_xyz_percent": [100, 100, 100],
            "settings": {"sparse_infill_density": 80} if kind == "modifier" else {},
        }]
        if kind == "paired_volumes":
            left = model["modifier_volumes"][0]
            left.update(kind="modifier", width_mm=6, x_mm=-40, settings={"sparse_infill_density": 80})
            model["modifier_volumes"].append({
                **left, "id": "33ddb397-7bcc-479a-a9de-f16cb047a6b2", "kind": "negative",
                "x_mm": -30, "settings": {}})
    if with_layers:
        from scripts.build_snapmaker_u1_fixture import VARIABLE_LAYER_BANDS
        model["variable_layer_profile"] = {"version": 1, "bands": VARIABLE_LAYER_BANDS}
    project = builder(
        sources, bed_width=220, bed_depth=220,
        native_tool_indices=[0] * len(sources), native_colour_tools=[{i: i for i in range(1, colours)}] * len(sources))
    filament = b'{"name":"Snapmaker PLA Basic @U1","filament_type":["PLA"],"filament_diameter":["1.75"]}'
    packaged = add_snapmaker_painted_components(
        project, printer=b'{"name":"Snapmaker U1 (0.4 nozzle)","nozzle_diameter":["0.4","0.4","0.4","0.4"]}',
        process=b'{"name":"0.20mm Standard @Snapmaker U1 (0.4 nozzle)"}',
        filaments=[filament] * colours, colours=["#666666", "#FFCC00", "#00AACC", "#EE44AA"][:colours])
    return (packaged, sources) if return_sources else packaged


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--colours", type=int, choices=(2, 4), required=True)
    parser.add_argument("--semantic", choices=("fuzzy", "support", "seam", "support-fuzzy"))
    parser.add_argument("--native-marker", action="store_true",
                        help="Add official source-recognized Snapmaker 3MF version marker")
    parser.add_argument("--component-wrapper", action="store_true",
                        help="Research direct vs component object native facet import (no worker admission)")
    parser.add_argument("--full-face", action="store_true",
                        help="Native capability isolation: exact full face rather than partial inset polygon")
    parser.add_argument("--project-palette", action="store_true",
                        help="Research project vectors with optional native marker (direct CLI only)")
    parser.add_argument("--painted-region", choices=("modifier", "negative", "layer_bands", "pair", "group", "paired_volumes"))
    parser.add_argument("--with-layers", action="store_true")
    parser.add_argument("--shape", choices=("box","cylinder","disc","sphere","cone","torus"), default="box")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Output fixture already exists.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(build_painted_region(args.painted_region, colours=args.colours, shape=args.shape, semantic=args.semantic, with_layers=args.with_layers) if args.painted_region else build(args.colours, native_marker=args.native_marker,
                                     project_palette=args.project_palette,
                                     full_face=args.full_face,
                                     component_wrapper=args.component_wrapper, semantic=args.semantic))
    print(f"MakerVault one-model {args.colours}-tool native colour facet fixture: {args.output}")


if __name__ == "__main__":
    main()
