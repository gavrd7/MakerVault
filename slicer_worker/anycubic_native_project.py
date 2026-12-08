"""Validated Anycubic 3MF component adapter for version-qualified worker jobs."""
import io
import json
import re
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError
from .three_mf_validation import validate_worker_3mf


def native_project_settings(printer, process, filaments, *, version):
    """Construct the minimal source-reviewed project metadata from native presets."""
    if (not isinstance(version, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version)
            or not isinstance(filaments, (tuple, list)) or not 1 <= len(filaments) <= 16
            or any(not isinstance(p, dict) for p in (printer, process, *filaments))):
        raise WorkerError("Invalid Anycubic native project profiles.")
    def scalar(value):
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if not isinstance(value, str) or not 0 < len(value) <= 200:
            raise WorkerError("Missing Anycubic native preset value.")
        return value
    def vector(value):
        if not isinstance(value, list) or len(value)>200:
            raise WorkerError("Invalid Anycubic native preset vector.")
        return [scalar(v) for v in value]
    names = [scalar(f.get("name")) for f in filaments]
    # Preserve the exact selected native filament colour. A missing colour
    # must not silently revert to the vendor's unrelated orange sample.
    colours = [scalar(f.get("filament_colour") or f.get("default_filament_colour"))
               for f in filaments]
    if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colours):
        raise WorkerError("Invalid native filament colour.")
    return {
        "printer_settings_id": scalar(printer.get("name")),
        "print_settings_id": scalar(process.get("name")),
        "filament_settings_id": names,
        "printer_model": scalar(printer.get("printer_model")),
        "printable_height": scalar(printer.get("printable_height")),
        "printable_area": vector(printer.get("printable_area")),
        "bed_exclude_area": vector(printer.get("bed_exclude_area", [])),
        "inherits_group": [""]*(len(names)+2),
        "different_settings_to_system": [""]*(len(names)+2),
        "upward_compatible_machine": vector(printer.get("upward_compatible_machine", [])),
        "print_compatible_printers": [scalar(printer.get("name"))],
        "filament_colour": colours,
        "filament_type": [scalar(f.get("filament_type")) for f in filaments],
        "filament_diameter": [scalar(f.get("filament_diameter")) for f in filaments],
        "filament_ids": [scalar(f.get("filament_id")) for f in filaments],
        "nozzle_diameter": vector(printer.get("nozzle_diameter")),
        "printer_technology": "FFF",
        "version": version,
        "filament_map": ["1"],
        "filament_map_mode": "Auto For Flush",
    }


def expanded_tool_process(printer, process, tool_count):
    """Resize the Kobra X native default matrix; never implement manual purge.

    Its four-tool native default is a square matrix with 280 mm³ off the
    diagonal (confirmed in vendor PrintConfig and native G-code). Leaving the
    4x4 default in a five-plus-tool CLI job causes a native out-of-bounds
    crash. Preserve the original process and emit a private, exact-size copy.
    The caller separately verifies exact-runtime expanded-tool qualification.
    """
    if (type(tool_count) is not int or not 5 <= tool_count <= 16
            or not isinstance(printer, dict) or not isinstance(process, dict)
            or printer.get("printer_model") != "Anycubic Kobra X"
            or printer.get("nozzle_diameter") != ["0.4"]
            or str(printer.get("single_extruder_multi_material")) != "1"):
        raise WorkerError("Expanded Anycubic tools require the reviewed Kobra X profile.")
    # Never replace a selected non-default native matrix silently.
    matrix = process.get("flush_volumes_matrix")
    if matrix is not None:
        if not isinstance(matrix, list) or len(matrix) not in (16, tool_count ** 2):
            raise WorkerError("Invalid expanded Anycubic native flush matrix.")
        side = 4 if len(matrix) == 16 else tool_count
        if any(type(v) not in (int, float, str) or
               str(v) not in (("0", "0.0") if i // side == i % side else ("280", "280.0"))
               for i, v in enumerate(matrix)):
            raise WorkerError("Expanded Anycubic tools do not admit custom flushing.")
    return {**process, "flush_volumes_matrix": [
        str(0 if i == j else 280)
        for i in range(tool_count) for j in range(tool_count)]}


def expanded_tool_filaments(filaments):
    """Prevent CLI name-based collapse of repeated PLA preset identities."""
    if (not isinstance(filaments, (list, tuple)) or not 5 <= len(filaments) <= 16
            or any(not isinstance(f, dict) or not isinstance(f.get("name"), str)
                   or not 0 < len(f["name"]) <= 200 for f in filaments)):
        raise WorkerError("Invalid expanded Anycubic filament identities.")
    # Name is a native preset label, not a hardware feeder or material ID.
    # Always give each private copy a unique stable suffix. Preserve all
    # other profile values, including the requested colour and filament ID.
    return [{**f, "name": f["name"][:175] + f" [MV logical T{i}]",
             "filament_colour": f.get("filament_colour") or f.get("default_filament_colour")}
            for i, f in enumerate(filaments)]


NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def pack_anycubic_project(source, printer, process, filaments, *, version, semantic_research=False, modifier_research=False, region_seam_research=False, flush_matrix_research=False, modifier_colour_research=False, painted_negative_probe=False,
                          independent_objects=None):
    """Convert a validated common mesh project for a qualified native version.
    Never accepts a vendor archive or arbitrary project settings.
    """
    if painted_negative_probe and not modifier_colour_research:
        raise WorkerError("Painted negative research requires isolated modifier colour mode.")
    if region_seam_research and not modifier_research:
        raise WorkerError("Anycubic region seam research requires a region project.")
    if modifier_colour_research and (not modifier_research or semantic_research
            or region_seam_research or flush_matrix_research or len(filaments) != 2):
        raise WorkerError("Invalid isolated Anycubic modifier-colour research combination.")
    if modifier_research:
        if semantic_research or len(filaments) != (2 if modifier_colour_research else 1):
            raise WorkerError("Anycubic modifier research requires its verified research palette.")
        from .modifier_3mf_validation import validate_modifier_fixture_3mf
        validate_modifier_fixture_3mf(
            source, allow_base_seam=region_seam_research,
            allow_base_colour=modifier_colour_research,
            allow_painted_negative_probe=painted_negative_probe)
    else:
        validate_worker_3mf(source, native_tool_count=len(filaments) if len(filaments)>1 else None,
                            allow_anycubic_semantics=semantic_research,
                            independent_objects=independent_objects)
    settings = native_project_settings(printer, process, filaments, version=version)
    if flush_matrix_research:
        # Diagnostic only: compare process-only with project-settings matrix
        # placement in the unmodified vendor executable. Production does not
        # enable this until *actual* directional purge effect is verified.
        # These values are validated, not forwarded as arbitrary CLI flags.
        import math
        count = len(filaments)
        matrix = process.get("flush_volumes_matrix")
        if (modifier_research or not 2 <= count <= 4
                or not isinstance(matrix, list) or len(matrix) != count * count):
            raise WorkerError("Invalid isolated Anycubic flush matrix experiment.")
        volumes = []
        for index, value in enumerate(matrix):
            if type(value) not in (str, int, float):
                raise WorkerError("Invalid native directional purge value.")
            try:
                numeric = float(value)
            except (ValueError, OverflowError) as exc:
                raise WorkerError("Invalid native directional purge value.") from exc
            if (not math.isfinite(numeric) or not 0 <= numeric <= 800
                    or (index // count == index % count and numeric != 0)):
                raise WorkerError("Invalid native directional purge value.")
            volumes.append(numeric)
        settings["flush_volumes_matrix"] = volumes
    with zipfile.ZipFile(io.BytesIO(source)) as original:
        root = ET.fromstring(original.read("3D/3dmodel.model"))
        ranges = (original.read("Metadata/layer_config_ranges.xml")
                  if "Metadata/layer_config_ranges.xml" in original.namelist() else None)
        if ranges is not None and not semantic_research:
            raise WorkerError("Anycubic variable layers are not qualified.")
        manifest = (ET.fromstring(original.read("Metadata/model_settings.config"))
                    if "Metadata/model_settings.config" in original.namelist() else ET.Element("config"))
    meshes = {obj.get("id"): obj for obj in root.findall("./{"+NS+"}resources/{"+NS+"}object")}
    options_by_id = {obj.get("id"): obj for obj in manifest.findall("object")}
    items = root.findall("./{"+NS+"}build/{"+NS+"}item")
    if not modifier_research and len({item.get("objectid") for item in items}) != len(meshes):
        raise WorkerError("Anycubic requires unique model instances.")
    from io import BytesIO
    from uuid import uuid5, NAMESPACE_URL
    production = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
    relationships = "http://schemas.openxmlformats.org/package/2006/relationships"
    relationship_type = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
    ET.register_namespace("", NS)
    ET.register_namespace("p", production)
    def uid(label):
        return str(uuid5(NAMESPACE_URL, "makervault-anycubic-fixture/" + label))
    def model_root():
        root = ET.Element(f"{{{NS}}}model", {
            "unit": "millimeter", "requiredextensions": "p",
            "xmlns:BambuStudio": "http://schemas.bambulab.com/package/2021",
            "{http://www.w3.org/XML/1998/namespace}lang": "en-US",
        })
        ET.SubElement(root, f"{{{NS}}}metadata", {
            "name": "BambuStudio:3mfVersion"}).text = "1"
        return root
    def metadata(node, key, value):
        ET.SubElement(node, "metadata", {"key": key, "value": str(value)})
    model = model_root()
    ET.SubElement(model, f"{{{NS}}}metadata", {
        "name": "Application"}).text = "BambuStudio-" + version
    resources = ET.SubElement(model, f"{{{NS}}}resources")
    build = ET.SubElement(model, f"{{{NS}}}build", {f"{{{production}}}UUID": uid("build")})
    configuration = ET.Element("config")
    plate = ET.Element("plate")
    for key, value in (("plater_id", "1"), ("plater_name", ""), ("locked", "false"),
                       ("filament_map_mode", "Auto For Flush"), ("filament_maps", "1"),
                       ("gcode_file", "")):
        metadata(plate, key, value)
    rels = ET.Element("Relationships", {"xmlns": relationships})
    members = {}
    identity = "1 0 0 0 1 0 0 0 1 0 0 0"
    next_id = 1
    for index, item in enumerate(items, 1):
        original_options = options_by_id.get(item.get("objectid"))
        if modifier_research:
            source_parts = [(meshes[p.get("id")], p) for p in original_options.findall("part")]
        else:
            source_parts = [(meshes[item.get("objectid")], None)]
        object_id = str(next_id + len(source_parts))
        next_id = int(object_id) + 1
        name = "model-%s.stl" % index
        wrapper = ET.SubElement(resources, f"{{{NS}}}object", {
            "id": object_id, "type": "model", f"{{{production}}}UUID": uid("object-" + object_id)})
        components = ET.SubElement(wrapper, f"{{{NS}}}components")
        ET.SubElement(build, f"{{{NS}}}item", {
            "objectid": object_id, "transform": item.attrib["transform"],
            "printable": "1", f"{{{production}}}UUID": uid("item-" + object_id)})
        options = ET.SubElement(configuration, "object", {"id": object_id})
        metadata(options, "name", name)
        if original_options is not None:
            for prop in original_options.findall("metadata"):
                metadata(options, prop.attrib["key"], prop.attrib["value"])
        if options.find("metadata[@key='extruder']") is None:
            metadata(options, "extruder", 1)
        for offset, (source_object, source_part) in enumerate(source_parts):
            # The real Anycubic CLI rejects modifiers whose source mesh
            # crosses below Z=0 (native exit 156), while an otherwise
            # identical in-bed modifier slices successfully. The common
            # single-assembly fixture has identity part/build transforms,
            # enforced by validate_modifier_fixture_3mf above. Do not
            # silently translate the user's modifier or alter their model.
            if modifier_research and source_part is not None and source_part.get("subtype") == "modifier_part":
                source_mesh = source_object.find(f"{{{NS}}}mesh")
                if source_mesh is None or any(
                    float(vertex.attrib["z"]) < -1e-5
                    for vertex in source_mesh.findall(f"./{{{NS}}}vertices/{{{NS}}}vertex")
                ):
                    raise WorkerError("Anycubic modifier volume extends below build plate.")
            part_id = str(int(object_id) - len(source_parts) + offset)
            part_name = "model-%s.stl" % part_id
            member = "3D/Objects/%s.model" % part_name
            child = model_root()
            child_resources = ET.SubElement(child, f"{{{NS}}}resources")
            part_uuid = uid("part-" + part_id)
            native_obj = ET.SubElement(child_resources, f"{{{NS}}}object", {
                "id": part_id, "type": "model", f"{{{production}}}UUID": part_uuid})
            source_mesh = source_object.find(f"{{{NS}}}mesh")
            if source_mesh is None:
                raise WorkerError("Missing Anycubic source mesh.")
            mesh = ET.SubElement(native_obj, f"{{{NS}}}mesh")
            vertices = ET.SubElement(mesh, f"{{{NS}}}vertices")
            for vertex in source_mesh.findall(f"./{{{NS}}}vertices/{{{NS}}}vertex"):
                ET.SubElement(vertices, f"{{{NS}}}vertex", {key: vertex.attrib[key] for key in ("x","y","z")})
            triangles = ET.SubElement(mesh, f"{{{NS}}}triangles")
            for face in source_mesh.findall(f"./{{{NS}}}triangles/{{{NS}}}triangle"):
                attrs = dict(face.attrib)
                if any(not attrs[key].isascii() or not attrs[key].isdecimal()
                       or int(attrs[key]) >= len(vertices) for key in ("v1","v2","v3")):
                    raise WorkerError("Invalid Anycubic triangle index.")
                ET.SubElement(triangles, f"{{{NS}}}triangle", attrs)
            ET.SubElement(child, f"{{{NS}}}build")
            members[member] = ET.tostring(child, encoding="utf-8", xml_declaration=True)
            ET.SubElement(rels, "Relationship", {
                "Target": "/" + member, "Id": "rel-" + part_id, "Type": relationship_type})
            ET.SubElement(components, f"{{{NS}}}component", {
                f"{{{production}}}path": "/" + member, "objectid": part_id,
                f"{{{production}}}UUID": part_uuid, "transform": identity})
            subtype = source_part.get("subtype") if source_part is not None else "normal_part"
            part = ET.SubElement(options, "part", {"id": part_id, "subtype": subtype})
            for key, value in (("name", part_name), ("matrix", "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"),
                               ("source_file", part_name), ("source_object_id", "0"),
                               ("source_volume_id", "0"), ("source_offset_x", "0"),
                               ("source_offset_y", "0"), ("source_offset_z", "0")):
                metadata(part, key, value)
            if source_part is not None:
                for prop in source_part.findall("metadata"):
                    if prop.get("key") in ("wall_loops", "sparse_infill_density"):
                        metadata(part, prop.get("key"), prop.get("value"))
            ET.SubElement(part, "mesh_stat", {key: "0" for key in (
                "edges_fixed", "degenerate_facets", "facets_removed", "facets_reversed", "backwards_edges")})
        instance = ET.SubElement(plate, "model_instance")
        for key, value in (("object_id", object_id), ("instance_id", "0"),
                           ("identify_id", str(index))):
            metadata(instance, key, value)
    if ranges is not None:
        layer_root = ET.fromstring(ranges)
        # Anycubic upstream importer indexes ranges by one-based model order,
        # rather than the external component's resource identifier.
        object_ids = {item.get("objectid"): str(index) for index, item in enumerate(items, 1)}
        for layer in layer_root:
            layer.set("id", object_ids[layer.get("id")])
        ranges = ET.tostring(layer_root)
    configuration.append(plate)
    ET.SubElement(configuration, "assemble")
    archive_bytes = BytesIO()
    with zipfile.ZipFile(archive_bytes, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for member, data in members.items():
            archive.writestr(member, data)
        archive.writestr("3D/3dmodel.model", ET.tostring(model, encoding="utf-8", xml_declaration=True))
        archive.writestr("3D/_rels/3dmodel.model.rels", ET.tostring(rels, encoding="utf-8", xml_declaration=True))
        archive.writestr("Metadata/model_settings.config", ET.tostring(configuration))
        if ranges is not None:
            archive.writestr("Metadata/layer_config_ranges.xml", ranges)
        archive.writestr("Metadata/project_settings.config", json.dumps(settings, separators=(",", ":")))
        archive.writestr("[Content_Types].xml",
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
                         '<Default Extension="config" ContentType="application/octet-stream"/>'
                         '</Types>')
        archive.writestr("_rels/.rels",
                         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
                         'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
                         '</Relationships>')
    return archive_bytes.getvalue()

