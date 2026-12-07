"""Minimum exact-binary feature evidence for an already validated Anycubic 3MF.

A future vendor version can qualify basic multi-material output without
claiming that painted negatives, directional flushing, or 16 ACE channels
work. Detect *actual source semantics*, not browser-supplied feature flags.
The caller must first validate the trusted-source 3MF topology.
"""
import io
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError

FEATURES_BY_FACET = {
    "paint_color": "colour_painting",
    "paint_seam": "seam_painting",
    "paint_supports": "support_painting",
    "paint_fuzzy_skin": "fuzzy_painting",
}
CORE_NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"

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

MAX_XML = 32 * 1024 * 1024


def required_anycubic_native_features(project):
    """Derive version-scoped feature gates from validated project content.

    Nonprinting parts, painted facets, and layer profiles require independent
    native effects; more than one advanced feature needs a combined receipt.
    This function does not approve physical printer/ACE submission.
    """
    if not isinstance(project, bytes) or not 0 < len(project) <= 48 * 1024 * 1024:
        raise WorkerError("Invalid verified Anycubic project for feature qualification.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            names = set(archive.namelist())
            required = {"single_material_gcode", "multi_material_gcode"}
            def read(name):
                info = archive.getinfo(name)
                if not 0 < info.file_size <= MAX_XML:
                    raise WorkerError("Anycubic feature metadata exceeds XML budget.")
                return archive.read(info)
            root = ET.fromstring(read("3D/3dmodel.model"))
            native_objects = list(root.iter(CORE_NS + "object"))
            has_native_parts = False
            manifest_objects = []
            modifier_parts = []
            for triangle in root.iter(CORE_NS + "triangle"):
                for attribute, feature in FEATURES_BY_FACET.items():
                    if triangle.get(attribute) is not None:
                        required.add(feature)
            if "Metadata/layer_config_ranges.xml" in names:
                required.add("variable_layers")
            if "Metadata/model_settings.config" in names:
                manifest = ET.fromstring(read("Metadata/model_settings.config"))
                manifest_objects = manifest.findall("./object")
                has_native_parts = any(obj.findall("./part") for obj in manifest_objects)
                modifier_parts = manifest.findall("./object/part")
                for part in modifier_parts:
                    subtype = part.get("subtype")
                    if subtype == "negative_part":
                        required.add("negative_volumes")
                    elif subtype == "modifier_part":
                        required.add("positive_modifiers")
            advanced = required - {"single_material_gcode", "multi_material_gcode"}
            # Narrow actual four-material A/B: independent seam and fuzzy
            # masks on separate colour-painted models, no support,
            # modifiers or per-object settings. A separate receipt is needed
            # when both sources use the same audited layer schedule.
            two_model_semantics = False
            matching_native_layers = False
            two_source_layer_profiles = False
            two_model_advanced = {"colour_painting", "seam_painting", "fuzzy_painting"}
            has_layers = "Metadata/layer_config_ranges.xml" in names
            if (len(native_objects) == len(manifest_objects) == 2
                    and not has_native_parts
                    and advanced == (two_model_advanced |
                                    ({"variable_layers"} if has_layers else set()))):
                if has_layers:
                    ranges_root = ET.fromstring(read("Metadata/layer_config_ranges.xml"))
                    ranges = list(ranges_root)
                    if (len(ranges) == 2
                            and {entry.get("id") for entry in ranges} ==
                                    {obj.get("id") for obj in native_objects}):
                        import copy
                        left, right = copy.deepcopy(ranges)
                        left.attrib.pop("id", None)
                        right.attrib.pop("id", None)
                        two_source_layer_profiles = True
                        matching_native_layers = ET.tostring(left) == ET.tostring(right)
                first, second = native_objects
                def painted(obj, key):
                    return any(t.get(key) is not None
                               for t in obj.iter(CORE_NS + "triangle"))
                by_id = {o.get("id"): o for o in manifest_objects}
                bare = all((len(list(by_id.get(obj.get("id"), []))) == 1
                            and next(iter(by_id[obj.get("id")])).tag == "metadata"
                            and next(iter(by_id[obj.get("id")])).get("key") == "extruder")
                           for obj in native_objects)
                painted_tools = [
                    {tri.get("paint_color") for tri in obj.iter(CORE_NS + "triangle")
                     if tri.get("paint_color") is not None}
                    for obj in native_objects
                ]
                base_tools = [
                    next(iter(by_id[obj.get("id")])).get("value")
                    for obj in native_objects
                ] if bare else []
                # The reviewed native fixture had two genuinely distinct
                # colour palettes, with one seam-painted and one fuzzy-painted
                # source. Shared paint tokens or identical base tools would
                # not meet its independent four-tool deposition evidence.
                two_model_semantics = (
                    bare and len(set(base_tools)) == 2
                    and all(isinstance(t, str) and t in ("1", "2", "3", "4")
                            for t in base_tools)
                    and all(painted_tools)
                    and not (painted_tools[0] & painted_tools[1])
                    and painted(first, "paint_seam")
                    and not painted(second, "paint_seam")
                    and painted(second, "paint_fuzzy_skin")
                    and not painted(first, "paint_fuzzy_skin")
                    and not any(painted(obj, "paint_supports")
                                for obj in native_objects))
            if len(advanced) > 1:
                if two_model_semantics and not has_layers:
                    required.add("two_model_painted_semantics")
                elif two_model_semantics and matching_native_layers:
                    required.add("two_model_painted_shared_layers")
                elif two_model_semantics and has_layers and two_source_layer_profiles:
                    # The validated 2.0.0.7 native G-code proof only worked
                    # with the tower OFF. The worker verifies the actual
                    # process below, independently of the web request.
                    required.add("two_model_painted_independent_layers")
                elif (len(native_objects) == 1 and len(manifest_objects) == 1
                        and not has_native_parts
                        and frozenset(advanced) in PROVEN_SINGLE_MODEL_SEMANTIC_COMBINATIONS):
                    required.add("semantic_paint_combinations")
                elif (len(native_objects) == 1 and len(manifest_objects) == 1
                      and len(modifier_parts) == 1
                      and frozenset(advanced) in (
                          frozenset(("colour_painting", "negative_volumes")),
                          frozenset(("colour_painting", "positive_modifiers")))):
                    required.add("painted_negative_region"
                                 if "negative_volumes" in advanced
                                 else "painted_positive_region")
                else:
                    required.add("combined_features")
            return frozenset(required)
    except WorkerError:
        raise
    except (ValueError, KeyError, OSError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise WorkerError("Cannot derive Anycubic native feature qualification.") from exc


def validate_anycubic_independent_tower(required, process):
    """Keep the actual native process tower OFF for differing layer bands.

    The reviewed 2.0.0.7 source-local G-code test proved independent height
    schedules only with an explicitly disabled tower. No silent correction
    and no unreviewed extension to future executables is permitted.
    """
    if "two_model_painted_independent_layers" not in required:
        return
    if not isinstance(process, dict):
        raise WorkerError("Invalid native process for independent layer heights.")
    setting = process.get("enable_prime_tower")
    if isinstance(setting, list) and len(setting) == 1:
        setting = setting[0]
    if str(setting) != "0":
        raise WorkerError(
            "Independent Anycubic layer schedules require the "
            "prime tower explicitly disabled in the native process.")


def validate_expanded_plain_project(project):
    """No painted, regional, layer or per-object overrides on expanded tools."""
    if required_anycubic_native_features(project) != frozenset(
            {"single_material_gcode", "multi_material_gcode"}):
        raise WorkerError("Expanded Anycubic tools require plain native projects.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            manifest = ET.fromstring(archive.read("Metadata/model_settings.config"))
            objects = manifest.findall("object")
            if not objects or any(len(list(obj)) != 1 or obj[0].tag != "metadata"
                   or obj[0].get("key") != "extruder" for obj in objects):
                raise WorkerError("Expanded Anycubic tools do not admit per-object overrides.")
    except (KeyError, ValueError, OSError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise WorkerError("Missing expanded Anycubic model assignments.") from exc
