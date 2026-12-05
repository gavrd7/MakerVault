"""Strict admission for bounded composite non-printing native volume projects.

Not enabled by the production slicing request path. No vendor scripts,
arbitrary project settings, extra members or executable paths are accepted.
"""
import io
import math
import re
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError
from .resource_budget import model_input_budget, operation_memory_budget


NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
MEMBERS = frozenset({"3D/3dmodel.model", "Metadata/model_settings.config",
                     "_rels/.rels", "[Content_Types].xml"})
IDENTITY = "1 0 0 0 1 0 0 0 1 0 0 0"
IDENTITY4 = "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"
MAX_MODIFIERS = 12


def _metadata(node, *, permitted):
    result = {}
    for entry in node:
        if (entry.tag != "metadata" or set(entry.attrib) != {"key", "value"}
                or len(entry)):
            raise WorkerError("Unsafe native modifier metadata.")
        key, value = entry.attrib["key"], entry.attrib["value"]
        if key not in permitted or key in result:
            raise WorkerError("Unsupported or duplicate native modifier setting.")
        result[key] = value
    return result


def _settings(metadata, *, allow_names=False):
    accepted = {"wall_loops", "sparse_infill_density"}
    if allow_names:
        accepted |= {"name", "matrix"}
    if set(metadata) - accepted:
        raise WorkerError("Unsafe modifier settings.")
    if "name" in metadata and (not 1 <= len(metadata["name"]) <= 120 or
                                any(ord(ch) < 32 for ch in metadata["name"])):
        raise WorkerError("Invalid native modifier part name.")
    if "matrix" in metadata and metadata["matrix"] != IDENTITY4:
        raise WorkerError("Unsafe native modifier part matrix.")
    if "wall_loops" in metadata:
        value = metadata["wall_loops"]
        if not value.isdecimal() or not 0 <= int(value) <= 20:
            raise WorkerError("Invalid regional wall loops.")
    if "sparse_infill_density" in metadata:
        value = metadata["sparse_infill_density"]
        if not re.fullmatch(r"(?:\d{1,3})(?:\.\d{1,3})?%", value):
            raise WorkerError("Invalid regional infill percentage.")
        if not 0 <= float(value[:-1]) <= 100:
            raise WorkerError("Regional infill percentage out of range.")


def _mesh(obj, *, allow_seam=False, allow_colour=False):
    if obj.attrib.get("type") != "model" or set(obj.attrib) != {"id", "type"}:
        raise WorkerError("Unexpected modifier mesh type.")
    if len(obj) != 1 or obj[0].tag != NS + "mesh":
        raise WorkerError("Only regular mesh parts are permitted.")
    mesh = obj[0]
    if len(mesh) != 2 or [child.tag for child in mesh] != [NS + "vertices", NS + "triangles"]:
        raise WorkerError("Invalid native modifier triangle mesh.")
    verts, faces = mesh
    if not 4 <= len(verts) <= 500000 or not 4 <= len(faces) <= 500000:
        raise WorkerError("Modifier geometry exceeds mesh limits.")
    for vertex in verts:
        if vertex.tag != NS + "vertex" or set(vertex.attrib) != {"x", "y", "z"} or len(vertex):
            raise WorkerError("Unexpected modifier vertex.")
        try:
            numbers = [float(vertex.attrib[k]) for k in ("x", "y", "z")]
        except ValueError:
            raise WorkerError("Invalid modifier vertex.") from None
        if any(not math.isfinite(v) or abs(v) > 20000 for v in numbers):
            raise WorkerError("Unsafe modifier vertex coordinates.")
    for face in faces:
        attributes = set(face.attrib)
        if allow_seam and face.get("paint_seam") in {"4", "8"}:
            attributes.discard("paint_seam")
        if allow_colour and face.get("paint_color") == "8":
            # Isolated Anycubic two-tool research: only tool 1 painted on
            # the printable base; never allow paint on nonprinting parts.
            attributes.discard("paint_color")
        if face.tag != NS + "triangle" or attributes != {"v1", "v2", "v3"} or len(face):
            raise WorkerError("Unsafe modifier triangle.")
        for name in ("v1", "v2", "v3"):
            value = face.attrib[name]
            if not value.isdecimal() or int(value) >= len(verts):
                raise WorkerError("Invalid native modifier triangle index.")
    return len(faces)


def validate_modifier_fixture_3mf(data, *, allow_base_seam=False, allow_base_colour=False,
                                  allow_painted_negative_probe=False):
    """Validate one composed build object with printable and non-printing siblings."""
    if allow_painted_negative_probe and not allow_base_colour:
        raise WorkerError("Painted negative diagnostic requires the isolated colour contract.")
    if not isinstance(data, bytes) or not 0 < len(data) <= model_input_budget():
        raise WorkerError("Native modifier fixture exceeds upload limits.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            info = package.infolist()
            if (len(info) != 4 or {part.filename for part in info} != MEMBERS
                    or any(part.is_dir() or part.file_size <= 0
                           or part.file_size > (operation_memory_budget(reserve_bytes=256 * 1024 * 1024, expansion_factor=12) or 80 * 1024 * 1024) for part in info)
                    or sum(part.file_size for part in info) > (operation_memory_budget(reserve_bytes=256 * 1024 * 1024, expansion_factor=10) or 96 * 1024 * 1024)
                    or package.getinfo("Metadata/model_settings.config").file_size > 32768):
                raise WorkerError("Unsafe native modifier fixture members.")
            root = ET.fromstring(package.read("3D/3dmodel.model"))
            manifest = ET.fromstring(package.read("Metadata/model_settings.config"))
    except WorkerError:
        raise
    except (zipfile.BadZipFile, ET.ParseError, OSError, ValueError):
        raise WorkerError("Invalid native modifier fixture.") from None
    if root.tag != NS + "model" or root.attrib.get("unit") != "millimeter":
        raise WorkerError("Invalid native modifier model namespace.")
    resources = root.find(NS + "resources")
    build = root.find(NS + "build")
    if resources is None or build is None or len(root) != 2 or len(build) != 1:
        raise WorkerError("Native region project must contain one bounded assembly build item.")
    objs = list(resources)
    if not 3 <= len(objs) <= 61:
        raise WorkerError("Native region assembly part count is invalid.")
    ids = [obj.attrib.get("id") for obj in objs]
    if ids != [str(i) for i in range(1, len(objs) + 1)]:
        raise WorkerError("Unexpected native region resource identities.")
    parent = objs[0]
    if (parent.attrib != {"id": "1", "type": "model"}
            or len(parent) != 1 or parent[0].tag != NS + "components"):
        raise WorkerError("Native region assembly parent must only contain components.")
    components = parent[0]
    expected = [str(i) for i in range(2, len(objs) + 1)]
    if (len(components) != len(expected)
            or [c.attrib.get("objectid") for c in components] != expected
            or any(c.tag != NS + "component" or
                   c.attrib != {"objectid": expected[i], "transform": IDENTITY}
                   or len(c) for i, c in enumerate(components))):
        raise WorkerError("Unsafe native region component graph.")
    if build[0].tag != NS + "item" or build[0].attrib != {
        "objectid": "1", "transform": IDENTITY
    } or len(build[0]):
        raise WorkerError("Non-printing volumes cannot enter the native build.")
    triangles = sum(_mesh(obj, allow_seam=allow_base_seam and i == 0,
                          allow_colour=allow_base_colour and i == 0)
                    for i, obj in enumerate(objs[1:]))
    if allow_base_colour and not any(face.get("paint_color") == "8" for face in
            objs[1].findall(NS + "mesh/" + NS + "triangles/" + NS + "triangle")):
        raise WorkerError("Anycubic modifier-colour research requires painted printable facets.")
    if triangles > 500000:
        raise WorkerError("Native region triangle budget exceeded.")
    if manifest.tag != "config" or manifest.attrib or len(manifest) != 2:
        raise WorkerError("Unsafe native region settings manifest.")
    native, plate = manifest
    if native.tag != "object" or native.attrib != {"id": "1"}:
        raise WorkerError("Native region settings must target the built assembly.")
    parts = [n for n in native if n.tag == "part"]
    parent_meta = [n for n in native if n.tag == "metadata"]
    if len(parent_meta) + len(parts) != len(native) or len(parts) != len(expected):
        raise WorkerError("Invalid native region part-to-component mapping.")
    # The shared MakerVault two-colour exporter retains its explicit base
    # extruder in the owner object. The native Anycubic *research-only*
    # coloured-modifier converter requires base T0 and paint T1. Admit only
    # that exact metadata when the caller explicitly enables colour research;
    # arbitrary extrusion remaps or plain modifier transports stay rejected.
    parent_fields = {"wall_loops", "sparse_infill_density"}
    if allow_base_colour:
        parent_fields.add("extruder")
    parent_settings = _metadata_list(parent_meta, parent_fields)
    if "extruder" in parent_settings:
        if parent_settings.pop("extruder") != "1":
            raise WorkerError("Anycubic painted modifier requires base extruder 1.")
    _settings(parent_settings)
    printable_count, regional_count = 0, 0
    seen_region = False
    for number, part in enumerate(parts):
        expected_id = expected[number]
        if set(part.attrib) != {"id", "subtype"} or part.get("id") != expected_id:
            raise WorkerError("Invalid native region part identity.")
        subtype = part.get("subtype")
        if subtype == "normal_part":
            if seen_region:
                raise WorkerError("Printable parts may not follow non-printing volumes.")
            printable_count += 1
        elif subtype in ("modifier_part", "negative_part"):
            seen_region = True
            regional_count += 1
        else:
            raise WorkerError("Unapproved native region subtype.")
        metadata = _metadata(part, permitted={
            "name", "matrix", "wall_loops", "sparse_infill_density"})
        _settings(metadata, allow_names=True)
        if "name" not in metadata or metadata.get("matrix") != IDENTITY4:
            raise WorkerError("Native region identity metadata missing.")
        overrides = set(metadata) & {"wall_loops", "sparse_infill_density"}
        if subtype == "modifier_part" and not overrides:
            raise WorkerError("Modifier part requires regional settings.")
        if subtype == "negative_part" and overrides:
            raise WorkerError("Negative volumes cannot have process settings.")
        if subtype == "normal_part" and overrides:
            raise WorkerError("Unexpected printable-part process override.")
    if not 1 <= printable_count <= 12 or not 1 <= regional_count <= 48:
        raise WorkerError("Native region model and modifier counts exceed the limits.")
    if allow_base_colour:
        # Production remains limited to the observed positive infill A/B.
        # A separate research-only switch permits exactly one unconfigured
        # negative cutter to reach the *native* Orca-fork CLI, whose actual
        # G-code void must then be measured. It cannot be selected by
        # an ordinary user slicing request.
        kinds = [part.get("subtype") for part in parts]
        negative_probe = allow_painted_negative_probe and kinds == [
            "normal_part", "negative_part"]
        if (printable_count != 1 or regional_count != 1
                or (not negative_probe and kinds != ["normal_part", "modifier_part"])):
            raise WorkerError(
                "Anycubic painted modifier research permits one positive region only.")
        region_settings = _metadata(parts[1], permitted={
            "name", "matrix", "wall_loops", "sparse_infill_density"})
        if not negative_probe and (
                "sparse_infill_density" not in region_settings
                or "wall_loops" in region_settings):
            raise WorkerError(
                "Anycubic painted modifier research requires positive infill density.")
    if plate.tag != "plate" or plate.attrib or len(plate) != 2:
        raise WorkerError("Native region project must contain one plate mapping.")
    marker, instance = plate
    if (marker.tag != "metadata" or marker.attrib != {"key": "plater_id", "value": "1"}
            or instance.tag != "model_instance" or instance.attrib or len(instance) != 3
            or _metadata(instance, permitted={"object_id", "instance_id", "identify_id"}) != {
                "object_id": "1", "instance_id": "0", "identify_id": "1"
            }):
        raise WorkerError("Unsafe native region plate membership.")
    return True


def _metadata_list(nodes, permitted):
    temporary = ET.Element("metadata_group")
    temporary.extend(nodes)
    return _metadata(temporary, permitted=permitted)


def validate_elegoo_seam_modifier_3mf(data):
    """Only one printable seam-painted mesh and one positive nonprinting modifier."""
    validate_modifier_fixture_3mf(data, allow_base_seam=True)
    import io
    import zipfile
    from xml.etree import ElementTree as ET
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        root = ET.fromstring(archive.read("3D/3dmodel.model"))
    parts = manifest.find("object").findall("part")
    if (len(parts) != 2 or [part.get("subtype") for part in parts]
            != ["normal_part", "modifier_part"]):
        raise WorkerError("Elegoo painted modifier requires one positive region.")
    objects = root.findall(NS + "resources/" + NS + "object")
    if len(objects) != 3:
        raise WorkerError("Elegoo painted modifier has unexpected components.")
    base_faces = objects[1].find(NS + "mesh/" + NS + "triangles")
    modifier_faces = objects[2].find(NS + "mesh/" + NS + "triangles")
    if (base_faces is None or modifier_faces is None
            or not any(face.get("paint_seam") == "4" for face in base_faces)
            or any(face.get("paint_seam") for face in modifier_faces)):
        raise WorkerError("Elegoo positive modifier requires original base seam facets.")


def validate_elegoo_seam_negative_3mf(data):
    """One seam-painted printable mesh plus exactly one negative part.

    The native source may still relocate the seam for some cutters; post-slice
    negative-region and painted-original-seam auditors must both pass.
    """
    validate_modifier_fixture_3mf(data, allow_base_seam=True)
    import io
    import zipfile
    from xml.etree import ElementTree as ET
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
        root = ET.fromstring(archive.read("3D/3dmodel.model"))
    owner = manifest.find("object")
    if owner is None:
        raise WorkerError("Elegoo seam-negative manifest has no owner.")
    parts = owner.findall("part")
    if (len(parts) != 2 or [part.get("subtype") for part in parts]
            != ["normal_part", "negative_part"]):
        raise WorkerError("Elegoo seam-negative requires exactly one negative part.")
    objs = root.findall(NS + "resources/" + NS + "object")
    if len(objs) != 3:
        raise WorkerError("Elegoo seam-negative has unexpected mesh components.")
    normal = objs[1].find(NS + "mesh/" + NS + "triangles")
    negative = objs[2].find(NS + "mesh/" + NS + "triangles")
    if (normal is None or negative is None
            or not any(face.get("paint_seam") == "4" for face in normal)
            or any(face.get("paint_seam") is not None for face in negative)):
        raise WorkerError("Elegoo negative volume must preserve original seam facets.")


def validate_anycubic_seam_region_3mf(data):
    """Exact admitted common assembly: seam annotations on printable mesh only.

    Reject a forged request flag with no painted source mesh. The ordinary
    native region validator already excludes arbitrary settings and painted
    annotations on negative or modifier volumes.
    """
    validate_modifier_fixture_3mf(data, allow_base_seam=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        model = ET.fromstring(archive.read("3D/3dmodel.model"))
        manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
    root = manifest.find("object")
    printable_ids = {part.get("id") for part in root.findall("part")
                     if part.get("subtype") == "normal_part"}
    for obj in model.findall(NS + "resources/" + NS + "object"):
        if obj.get("id") not in printable_ids:
            continue
        if any(triangle.get("paint_seam") in ("4", "8")
               for triangle in obj.findall(NS + "mesh/" + NS + "triangles/" + NS + "triangle")):
            return True
    raise WorkerError("Anycubic seam/region requires painted printable facets.")
