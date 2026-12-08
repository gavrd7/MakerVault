"""Only accept bounded core 3MF plate packages produced by MakerVault.

No arbitrary vendor projects, scripts, remote relationships or extra archive
members are permitted through this execution path.
"""
import io
import json
import re
import math
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError
from .resource_budget import model_input_budget, operation_memory_budget

CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
ALLOWED = {"3D/3dmodel.model", "_rels/.rels", "[Content_Types].xml"}
PLATE_MANIFEST = "Metadata/model_settings.config"
BAMBU_SETTINGS = "Metadata/project_settings.config"
LAYER_RANGES = "Metadata/layer_config_ranges.xml"
# Keep the worker aligned with the validated STL and server-side 3MF builder.
# Expanded XML, compressed archive and model upload bounds remain separate.
MAX_TRIANGLES = 500_000
# Match the backend plate exporter while retaining the per-model STL cap.
MAX_PLATE_TRIANGLES = 1_500_000
MAX_VERTICES_PER_OBJECT = 1_500_000

# Only native, script-free process metadata used by the per-object
# verification fixture can be admitted through the isolated 3MF channel.
# Do not allow arbitrary project options (particularly G-code hooks).
OBJECT_SETTINGS = {
    "wall_loops": (0, 20, False),
    "sparse_infill_density": (0, 100, True),
    "infill_wall_overlap": (0, 100, True),
    "enable_support": (0, 1, False),
}
MAX_OBJECT_SETTINGS = 16
BAMBU_VARIANT_OPTIONS = {
    "filament_flow_ratio": (0.5, 1.5),
    "nozzle_temperature": (100, 400),
    "nozzle_temperature_initial_layer": (100, 400),
    "filament_max_volumetric_speed": (0.1, 100),
    "filament_retraction_length": (0, 30),
}




def validate_layer_ranges(layer_ranges, object_id):
    if len(layer_ranges) > 32768:
        raise WorkerError("Native layer range metadata is oversized.")
    try:
        layer_root = ET.fromstring(layer_ranges)
    except ET.ParseError:
        raise WorkerError("Malformed native variable layer configuration.") from None
    allowed_ids = {object_id} if isinstance(object_id, str) else set(object_id)
    if (layer_root.tag != "objects" or layer_root.attrib or
            not 1 <= len(layer_root) <= len(allowed_ids)):
        raise WorkerError("Unexpected native variable layer structure.")
    for layer_object in layer_root:
        selected = layer_object.get("id")
        if selected not in allowed_ids:
            raise WorkerError("Variable layer object does not match native mesh.")
        allowed_ids.remove(selected)
        _validate_object_bands(layer_object, selected)


def _validate_object_bands(layer_object, object_id):
    if (layer_object.tag != "object" or
            layer_object.attrib != {"id": object_id}):
        raise WorkerError("Variable layer object does not match native mesh.")
    if not 1 <= len(layer_object) <= 80:
        raise WorkerError("Invalid native variable layer band count.")
    previous_max = 0.0
    for band in layer_object:
        if (band.tag != "range" or set(band.attrib) != {"min_z", "max_z"}
                or len(band) != 1):
            raise WorkerError("Unsupported native layer range.")
        option = band[0]
        if (option.tag != "option" or option.attrib != {"opt_key": "layer_height"}
                or len(option) or option.text is None):
            raise WorkerError("Unsupported native layer range setting.")
        try:
            lower = float(band.attrib["min_z"])
            upper = float(band.attrib["max_z"])
            height = float(option.text)
        except ValueError:
            raise WorkerError("Invalid native layer range value.") from None
        if (not all(math.isfinite(value) for value in (lower, upper, height))
                or not 0 <= lower < upper <= 1000
                or not .05 <= height <= .5
                or lower < previous_max):
            raise WorkerError("Unsafe native variable layer range.")
        previous_max = upper


def validate_worker_3mf(data, *, native_tool_count=None, allow_creality_combined_paint=False,
                        allow_creality_layer_ranges=False, allow_bambu_project=False,
                        allow_bambu_combined_paint=False, allow_bambu_layer_ranges=False,
                        allow_native_modifier_fixture=False, allow_snapmaker_semantics=False,
                        snapmaker_single_material=False,
                        allow_elegoo_research_colour_support=False,
                        allow_elegoo_research_fuzzy_object=False,
                        allow_elegoo_colour_layer_ranges=False,
                         elegoo_research_colour_semantic=None, allow_anycubic_semantics=False,
                         independent_objects=None):
    if independent_objects is not None and (
            type(independent_objects) is not int or not 1 <= independent_objects <= 200
            or native_tool_count is not None or allow_native_modifier_fixture):
        raise WorkerError("Invalid independent 3MF object count.")
    if allow_anycubic_semantics and (allow_native_modifier_fixture or allow_bambu_project or allow_snapmaker_semantics or allow_creality_combined_paint):
        raise WorkerError("Anycubic semantic research cannot combine engine-specific admission modes.")
    if allow_elegoo_colour_layer_ranges and (
            native_tool_count not in (2, 4) or allow_native_modifier_fixture
            or allow_snapmaker_semantics or snapmaker_single_material
            or allow_elegoo_research_colour_support
            or allow_elegoo_research_fuzzy_object
            or elegoo_research_colour_semantic is not None
            or allow_bambu_project or allow_bambu_combined_paint
            or allow_bambu_layer_ranges or allow_creality_layer_ranges
            or allow_creality_combined_paint):
        raise WorkerError("Unverified Elegoo two-colour variable-layer project.")
    if elegoo_research_colour_semantic is not None:
        if (elegoo_research_colour_semantic not in ("paint_seam", "paint_fuzzy_skin")
                or native_tool_count not in (2, 4) or allow_elegoo_research_colour_support
                or allow_elegoo_research_fuzzy_object or allow_snapmaker_semantics
                or allow_creality_combined_paint or allow_bambu_combined_paint
                or allow_native_modifier_fixture):
            raise WorkerError("Invalid isolated Elegoo CANVAS semantic research mode.")
    if allow_elegoo_research_colour_support:
        if (native_tool_count not in (2, 4) or allow_snapmaker_semantics
                or allow_creality_combined_paint or allow_bambu_combined_paint
                or allow_native_modifier_fixture or allow_elegoo_research_fuzzy_object):
            raise WorkerError("Elegoo colour/support research requires two or four independent native materials.")
    if allow_elegoo_research_fuzzy_object:
        if (native_tool_count is not None or allow_snapmaker_semantics
                or allow_native_modifier_fixture or allow_bambu_project
                or allow_elegoo_research_colour_support):
            raise WorkerError("Elegoo fuzzy object research requires an isolated single-filament model.")
    if allow_snapmaker_semantics and (native_tool_count not in (2, 3, 4) or allow_native_modifier_fixture):
        raise WorkerError("Snapmaker colour and semantic paint requires a native U1 palette.")
    if allow_native_modifier_fixture:
        if (native_tool_count is not None or allow_creality_combined_paint
                or allow_creality_layer_ranges or allow_bambu_project
                or allow_bambu_combined_paint or allow_bambu_layer_ranges):
            raise WorkerError("Modifier fixtures cannot activate other native project extensions.")
        # Explicit offline fixture switch only. Normal untrusted /v1/slice
        # calls do not supply this flag and remain fail-closed.
        from .modifier_3mf_validation import validate_modifier_fixture_3mf
        return validate_modifier_fixture_3mf(data, allow_base_seam=snapmaker_single_material)
    if native_tool_count is not None and (isinstance(native_tool_count, bool) or
            not isinstance(native_tool_count, int) or not 1 <= native_tool_count <= 16):
        raise WorkerError("Invalid native filament tool count.")
    # These extensions apply only to Creality's reviewed single-object CFS
    # project. The ordinary Orca validator remains fail-closed.
    if (allow_creality_combined_paint or allow_creality_layer_ranges) and native_tool_count != 2:
        raise WorkerError("Creality painting extensions need exactly two native tools.")
    if allow_bambu_combined_paint and (not allow_bambu_project or native_tool_count is None):
        raise WorkerError("Bambu combined painting needs an exact native project palette.")
    if allow_bambu_layer_ranges and not (
            allow_bambu_project and allow_bambu_combined_paint
            and native_tool_count is not None):
        raise WorkerError("Bambu variable layers require an exact native palette.")
    if not isinstance(data, bytes) or not data or len(data) > model_input_budget():
        raise WorkerError("3MF input exceeds worker limits.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            info = package.infolist()
            names = {part.filename for part in info}
            approved = (ALLOWED, ALLOWED | {PLATE_MANIFEST},
                        ALLOWED | {PLATE_MANIFEST, LAYER_RANGES})
            if allow_bambu_project:
                approved += tuple(items | {BAMBU_SETTINGS} for items in approved)
            if len(info) not in (3, 4, 5, 6) or names not in approved:
                raise WorkerError("Unsupported 3MF package members.")
            if LAYER_RANGES in names and package.getinfo(LAYER_RANGES).file_size > 32768:
                raise WorkerError("Native layer range metadata is oversized.")
            if PLATE_MANIFEST in names and package.getinfo(PLATE_MANIFEST).file_size > 65536:
                raise WorkerError("3MF plate metadata is oversized.")
            if any(part.file_size <= 0 or part.file_size > (operation_memory_budget(
                           reserve_bytes=256 * 1024 * 1024,
                           expansion_factor=12) or 80 * 1024 * 1024)
                   or part.is_dir() for part in info):
                raise WorkerError("3MF package contents are not bounded.")
            if sum(part.file_size for part in info) > (operation_memory_budget(
                    reserve_bytes=256 * 1024 * 1024,
                    expansion_factor=10) or 96 * 1024 * 1024):
                raise WorkerError("3MF archive expansion exceeds the limit.")
            raw = package.read("3D/3dmodel.model")
            manifest = package.read(PLATE_MANIFEST) if PLATE_MANIFEST in names else None
            layer_ranges = package.read(LAYER_RANGES) if LAYER_RANGES in names else None
            bambu_settings = package.read(BAMBU_SETTINGS) if BAMBU_SETTINGS in names else None
            if allow_bambu_project and native_tool_count is not None and bambu_settings is None:
                raise WorkerError("Bambu multi-material 3MF requires native project settings.")
        if bambu_settings is not None:
            if len(bambu_settings) > 16384 or native_tool_count is None:
                raise WorkerError("Bambu project settings require a bounded native palette.")
            settings = json.loads(bambu_settings)
            permitted = {"printer_settings_id", "print_settings_id",
                         "filament_settings_id", "filament_colour",
                         "filament_type", "filament_diameter", "nozzle_diameter",
                         "printable_height", "filament_ids",
                         "filament_self_index", "filament_extruder_variant",
                         "filament_is_support"} | set(BAMBU_VARIANT_OPTIONS)
            if not isinstance(settings, dict) or not settings or set(settings) - permitted:
                raise WorkerError("Unsafe Bambu project setting keys.")
            for label in ("printer_settings_id", "print_settings_id"):
                value = settings.get(label)
                if not isinstance(value, str) or not 1 <= len(value) <= 200:
                    raise WorkerError("Missing Bambu native preset identity.")
            height = settings.get("printable_height")
            if (not isinstance(height, str) or
                    not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,3})?", height) or
                    not 1 <= float(height) <= 2000):
                raise WorkerError("Bambu project is missing a valid printable height.")
            for key in ("filament_settings_id", "filament_colour",
                        "filament_type", "filament_diameter"):
                values = settings.get(key)
                if (not isinstance(values, list)
                        or len(values) != native_tool_count
                        or any(not isinstance(v, str) or not 1 <= len(v) <= 200
                               for v in values)):
                    raise WorkerError("Bambu project palette does not match the native tool count.")
            support_flags = settings.get("filament_is_support")
            if (not isinstance(support_flags, list)
                    or len(support_flags) != native_tool_count
                    or any(type(v) is not str or v not in ("0", "1")
                           for v in support_flags)):
                raise WorkerError("Bambu filament support vector does not match the palette.")
            ids_vector = settings.get("filament_ids")
            self_vector = settings.get("filament_self_index")
            variant_vector = settings.get("filament_extruder_variant")
            if (not isinstance(ids_vector, list)
                    or len(ids_vector) != native_tool_count
                    or any(not isinstance(value, str) or not re.fullmatch(
                        r"[A-Za-z0-9_-]{1,32}", value) for value in ids_vector)):
                raise WorkerError("Invalid Bambu native filament IDs.")
            if (not isinstance(self_vector, list)
                    or not isinstance(variant_vector, list)
                    or not native_tool_count <= len(self_vector) <= native_tool_count * 4
                    or len(self_vector) != len(variant_vector)
                    or any(not isinstance(value, str) or not re.fullmatch(
                        r"[A-Za-z0-9 -]{1,64}", value) for value in variant_vector)):
                raise WorkerError("Invalid Bambu filament extruder variants.")
            observed = []
            for self_index in self_vector:
                if not isinstance(self_index, str) or not self_index.isdecimal():
                    raise WorkerError("Invalid Bambu filament self-index.")
                observed.append(int(self_index))
            if (observed != sorted(observed)
                    or set(observed) != set(range(1, native_tool_count + 1))
                    or any(len(set(variant_vector[pos] for pos, tool in enumerate(observed)
                                    if tool == index)) != observed.count(index)
                           for index in range(1, native_tool_count + 1))):
                raise WorkerError("Bambu filament variant mapping is inconsistent.")
            for key, (lower, upper) in BAMBU_VARIANT_OPTIONS.items():
                values = settings.get(key)
                if not isinstance(values, list) or len(values) != len(variant_vector):
                    raise WorkerError("Bambu native material vector does not match variants.")
                for value in values:
                    if key == "filament_retraction_length" and value == "nil":
                        continue
                    if (not isinstance(value, str) or
                            not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,4})?", value)
                            or not lower <= float(value) <= upper):
                        raise WorkerError("Unsafe Bambu native material vector.")
            if any(not re.fullmatch(r"#[0-9A-Fa-f]{6}", v)
                   for v in settings["filament_colour"]):
                raise WorkerError("Invalid Bambu project filament colour.")
            if (not isinstance(settings.get("nozzle_diameter"), list)
                    or not 1 <= len(settings["nozzle_diameter"]) <= 16
                    or any(not isinstance(v, str) or not re.fullmatch(r"(?:0\.[1-9][0-9]?|[12](?:\.[0-9]{1,2})?)", v)
                           for v in settings["nozzle_diameter"])):
                raise WorkerError("Invalid Bambu project nozzle diameter.")
        root = ET.fromstring(raw)
    except WorkerError:
        raise
    except (ValueError, zipfile.BadZipFile, ET.ParseError, OSError):
        raise WorkerError("Invalid 3MF project geometry.") from None
    if root.tag != "{%s}model" % CORE_NS:
        raise WorkerError("Unexpected 3MF namespace.")
    objects = root.findall("./{%s}resources/{%s}object" % (CORE_NS, CORE_NS))
    items = root.findall("./{%s}build/{%s}item" % (CORE_NS, CORE_NS))
    if not 1 <= len(objects) <= 200 or len(items) != len(objects):
        raise WorkerError("3MF build must contain one to 200 objects.")
    ids = {obj.attrib.get("id") for obj in objects}
    if len(ids) != len(objects) or any(item.attrib.get("objectid") not in ids for item in items):
        raise WorkerError("3MF build references unknown objects.")
    # Accept only simple, bounded per-object layer heights, never script keys.
    if layer_ranges is not None:
        if (len(objects) != 1 and not (snapmaker_single_material or allow_snapmaker_semantics or allow_anycubic_semantics)) or (native_tool_count is not None and not (
                allow_creality_layer_ranges or allow_bambu_layer_ranges or
                allow_snapmaker_semantics or allow_elegoo_colour_layer_ranges or allow_anycubic_semantics)):
            raise WorkerError("Native variable layer test requires an approved single object.")
        validate_layer_ranges(layer_ranges, ids)
    if independent_objects is not None and (
            len(objects) != independent_objects or layer_ranges is not None
            or manifest is None or any(item.get("transform") != "1 0 0 0 1 0 0 0 1 0 0 0"
                                       for item in items)):
        raise WorkerError("Independent 3MF must contain the requested baked object identities.")
    count = 0
    used_native_paint_channels = set()
    painted_native_tools = set()
    for obj in objects:
        vertices = obj.findall("./{%s}mesh/{%s}vertices/{%s}vertex" % (CORE_NS, CORE_NS, CORE_NS))
        triangles = obj.findall("./{%s}mesh/{%s}triangles/{%s}triangle" % (CORE_NS, CORE_NS, CORE_NS))
        if not vertices or not triangles:
            raise WorkerError("3MF build contains empty objects.")
        # A core 3MF object can be a compound mesh made from many already-
        # inspected STLs. Applying the single-source STL triangle cap here
        # would reject normal multi-model slicing after backend 3MF packing.
        # Bound the actual worker input by the total plate budget instead.
        count += len(triangles)
        for triangle in triangles:
            attributes = set(triangle.attrib)
            if independent_objects is not None and attributes != {"v1", "v2", "v3"}:
                raise WorkerError("Independent plain plates cannot contain paint attributes.")
            paint_attrs = attributes & {"paint_supports", "paint_seam", "paint_fuzzy_skin"}
            colour = triangle.attrib.get("paint_color")
            if not {"v1", "v2", "v3"} <= attributes or (
                    attributes - {"v1", "v2", "v3", "paint_supports", "paint_seam",
                                  "paint_fuzzy_skin", "paint_color"}):
                raise WorkerError("Unsupported native 3MF triangle attributes.")
            combined = (allow_creality_combined_paint or allow_bambu_combined_paint or
                        allow_snapmaker_semantics or allow_elegoo_research_colour_support
                        or elegoo_research_colour_semantic is not None or allow_anycubic_semantics)
            if paint_attrs:
                # Semantic paint remains independently constrained to a
                # single filament until joint material/tool verification.
                group_semantics = (allow_anycubic_semantics or allow_snapmaker_semantics or allow_elegoo_research_colour_support
                                   or allow_elegoo_research_fuzzy_object
                                   or (snapmaker_single_material and native_tool_count is None))
                if allow_elegoo_research_fuzzy_object and (
                        len(objects) != 1 or paint_attrs != {"paint_fuzzy_skin"}
                        or colour is not None):
                    raise WorkerError("Elegoo object-fuzzy research permits one semantic channel only.")
                if elegoo_research_colour_semantic is not None and (
                        len(objects) != 1 or paint_attrs != {elegoo_research_colour_semantic}):
                    raise WorkerError("Unexpected Elegoo CANVAS semantic research facets.")
                if allow_elegoo_research_colour_support and (
                        len(objects) != 1 or paint_attrs != {"paint_supports"}
                        or colour is not None):
                    raise WorkerError("Elegoo research permits disjoint support and colour facets only.")
                if ((len(objects) != 1 and not (group_semantics and len(objects) <= 200))
                        or (native_tool_count is not None and not combined)):
                    raise WorkerError("Unsupported native painted facet annotation.")
                for channel in paint_attrs:
                    used_native_paint_channels.add(channel)
                    expected_states = ("4",) if channel == "paint_fuzzy_skin" else ("4", "8")
                    if triangle.attrib[channel] not in expected_states:
                        raise WorkerError("Unsupported native painted facet annotation.")
            if colour is not None:
                # One unsplit TriangleSelector leaf per generated triangle.
                # No arbitrary nibble streams or unverified colour→tool
                # remapping are permitted. The server clips exact polygons.
                if native_tool_count is None or native_tool_count == 1 or (paint_attrs and not combined):
                    raise WorkerError("Colour painting requires verified native multi-tool slicing.")
                native_states = ("4", "8") + tuple(
                    format(tool - 2, "X") + "C" for tool in range(2, native_tool_count))
                if colour not in native_states:
                    raise WorkerError("Painted colour refers to an unavailable native filament.")
                used_native_paint_channels.add("paint_color")
                painted_native_tools.add(native_states.index(colour))
        if count > (operation_memory_budget(
                reserve_bytes=256 * 1024 * 1024,
                expansion_factor=1200) or MAX_PLATE_TRIANGLES):
            raise WorkerError("3MF triangle count exceeds worker limit.")
        if len(vertices) > (operation_memory_budget(
                reserve_bytes=256 * 1024 * 1024,
                expansion_factor=400) or MAX_VERTICES_PER_OBJECT):
            raise WorkerError("3MF vertex count exceeds worker limit.")
        for vertex in vertices:
            try:
                values = [float(vertex.attrib[key]) for key in ("x", "y", "z")]
            except (KeyError, ValueError):
                raise WorkerError("3MF vertex coordinates are invalid.") from None
            if any(not math.isfinite(value) or abs(value) > 10000 for value in values):
                raise WorkerError("3MF contains unsafe geometry.")
    if allow_elegoo_colour_layer_ranges and (
            layer_ranges is None or len(objects) != 1
            or used_native_paint_channels != {"paint_color"}
            or (native_tool_count == 4 and painted_native_tools != {1, 2, 3})):
        raise WorkerError("Elegoo colour layers require original colour paint, complete native painted tools, and layer bands.")
    if elegoo_research_colour_semantic is not None and (
            used_native_paint_channels != {"paint_color", elegoo_research_colour_semantic}):
        raise WorkerError("Elegoo CANVAS research requires both selected paint channels.")
    if allow_elegoo_research_colour_support:
        if used_native_paint_channels != {"paint_supports", "paint_color"}:
            raise WorkerError("Elegoo research requires both native colour and support facets.")
    if allow_elegoo_research_fuzzy_object:
        if used_native_paint_channels != {"paint_fuzzy_skin"}:
            raise WorkerError("Elegoo fuzzy object research requires a painted source mask.")
    if allow_creality_combined_paint and len(objects) != 1:
        raise WorkerError("Creality multi-channel painting needs a single object.")
    # Native object records are explicitly allowlisted. A 3MF project must
    # never pass arbitrary slicer options, file references, scripts or network
    # settings into Orca via model_settings.config.
    if len(items) > 1 and manifest is None:
        raise WorkerError("Multi-object 3MF requires explicit native plate membership.")
    if manifest is not None:
        try:
            manifest_root = ET.fromstring(manifest)
        except ET.ParseError:
            raise WorkerError("Malformed native 3MF plate manifest.") from None
        if manifest_root.tag != "config" or manifest_root.attrib:
            raise WorkerError("Unsupported native 3MF plate manifest.")
        object_ids = set()
        mapped_extruders = {}
        plate_nodes = []
        for node in manifest_root:
            if node.tag == "object":
                obj_id = node.attrib.get("id")
                if set(node.attrib) != {"id"} or obj_id not in ids or obj_id in object_ids:
                    raise WorkerError("Invalid per-object 3MF settings identity.")
                object_ids.add(obj_id)
                if independent_objects is not None and len(node):
                    raise WorkerError("Independent plain plates cannot contain per-object overrides.")
                if len(node) > MAX_OBJECT_SETTINGS or (
                        independent_objects is None and not len(node) and ((len(items) != 1 and not (snapmaker_single_material and len(items) <= 200)) or
                                           native_tool_count is not None)):
                    # A single, non-multimaterial native object may have an
                    # inert identity-only record to preserve verified 3MF
                    # placement without fabricating an object process value.
                    # Multi-model and tool-routed contracts still require
                    # actual allowlisted native metadata.
                    raise WorkerError("Invalid per-object settings count.")
                used_keys = set()
                for entry in node:
                    if (entry.tag != "metadata" or len(entry) or
                            set(entry.attrib) != {"key", "value"}):
                        raise WorkerError("Unsafe per-object 3MF metadata.")
                    key, value = entry.attrib["key"], entry.attrib["value"]
                    if key == "extruder" and native_tool_count is not None:
                        if not value.isdecimal() or not 1 <= int(value) <= native_tool_count:
                            raise WorkerError("Invalid native object extruder.")
                        if key in used_keys:
                            raise WorkerError("Duplicate native extruder assignment.")
                        mapped_extruders[obj_id] = int(value)
                        used_keys.add(key)
                        continue
                    if (allow_elegoo_research_fuzzy_object and key == "fuzzy_skin"
                            and value in ("none", "external") and native_tool_count is None
                            and len(objects) == 1 and key not in used_keys):
                        used_keys.add(key)
                        continue
                    if key not in OBJECT_SETTINGS or key in used_keys:
                        raise WorkerError("Unsupported per-object slicer setting.")
                    used_keys.add(key)
                    low, high, percentage = OBJECT_SETTINGS[key]
                    if percentage:
                        if not value.endswith("%"):
                            raise WorkerError("Native object percent unit is missing.")
                        value = value[:-1]
                    try:
                        number = float(value)
                    except ValueError:
                        raise WorkerError("Invalid native object value.") from None
                    if not math.isfinite(number) or not low <= number <= high:
                        raise WorkerError("Unsafe native object value.")
                    if key in ("wall_loops", "enable_support") and not number.is_integer():
                        raise WorkerError("Native object integer value required.")
            elif node.tag == "plate":
                plate_nodes.append(node)
            else:
                raise WorkerError("Unknown native 3MF metadata.")
        if native_tool_count is not None:
            mapped = {value - 1 for value in mapped_extruders.values()}
            if set(mapped_extruders) != ids or len(mapped | painted_native_tools) < min(2, native_tool_count):
                raise WorkerError(
                    "Every native object must select a tool and two native tools must be used.")
        if independent_objects is not None and object_ids != ids:
            raise WorkerError("Independent 3MF object metadata is incomplete.")
        if len(plate_nodes) != 1 or manifest_root[-1] is not plate_nodes[0]:
            raise WorkerError("Exactly one final native plate mapping is required.")
        plate = plate_nodes[0]
        if plate.attrib or len(plate) != len(items) + 1:
            raise WorkerError("Unexpected 3MF plate mapping.")
        marker = plate[0]
        if (marker.tag != "metadata" or marker.attrib != {"key": "plater_id", "value": "1"}
                or len(marker)):
            raise WorkerError("3MF does not target exactly one plate.")
        instance_ids = []
        for entry in plate[1:]:
            if entry.tag != "model_instance" or entry.attrib or len(entry) != 3:
                raise WorkerError("Invalid 3MF native plate instance.")
            props = {}
            for child in entry:
                if (child.tag != "metadata" or len(child) or set(child.attrib) != {"key", "value"}
                        or child.attrib["key"] in props):
                    raise WorkerError("Unsafe 3MF plate metadata.")
                props[child.attrib["key"]] = child.attrib["value"]
            if (set(props) != {"object_id", "instance_id", "identify_id"}
                    or props["instance_id"] != "0"
                    or props["identify_id"] != props["object_id"]):
                raise WorkerError("Invalid native plate instance identity.")
            instance_ids.append(props["object_id"])
        if len(instance_ids) != len(set(instance_ids)) or set(instance_ids) != ids:
            raise WorkerError("3MF plate membership does not match mesh objects.")
    if native_tool_count is not None and manifest is None:
        raise WorkerError("Multi-filament 3MF requires native object assignments.")
    for item in items:
        try:
            values = [float(v) for v in item.attrib["transform"].split()]
        except (KeyError, ValueError):
            raise WorkerError("3MF transform is missing or invalid.") from None
        if len(values) != 12 or any(not math.isfinite(v) or abs(v) > 10000 for v in values):
            raise WorkerError("3MF transform is unsafe.")
    return True
