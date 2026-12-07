"""Cross-check native Anycubic semantic 3MF facets against CLI process switches.

The backend shares Orca's semantic mode mapper, while the worker validates
the *actual* source 3MF and independently rejects a paint request whose
native settings would disable or redirect its effect. This protects offline
qualification from accidental omission when new engine versions arrive.
"""
import io
import json
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError

CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def validate_anycubic_semantic_process(model_bytes, process_bytes, *, version="2.0.0.7", native_tool_count=None):
    """Require exact Orca-family process modes for any painted source facets.

    Caller must validate the bounded, source-generated 3MF before invocation;
    no arbitrary external project is accepted here. Version-specific
    admission is independently checked by the worker against exact evidence.
    """
    if not isinstance(model_bytes, bytes) or not isinstance(process_bytes, bytes):
        raise WorkerError("Invalid Anycubic semantic native request.")
    try:
        process = json.loads(process_bytes)
        with zipfile.ZipFile(io.BytesIO(model_bytes)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
            names = set(archive.namelist())
            manifest = (ET.fromstring(archive.read("Metadata/model_settings.config"))
                        if "Metadata/model_settings.config" in names else None)
    except (ValueError, KeyError, TypeError, UnicodeError, zipfile.BadZipFile,
            ET.ParseError) as exc:
        raise WorkerError("Invalid native Anycubic semantic source or process.") from exc
    if not isinstance(process, dict):
        raise WorkerError("Invalid Anycubic native process profile.")
    masks = {name: set() for name in ("paint_supports", "paint_seam", "paint_fuzzy_skin")}
    for triangle in root.iter(CORE + "triangle"):
        for key in masks:
            value = triangle.get(key)
            if value is not None:
                masks[key].add(value)

    def selected(key):
        value = process.get(key)
        return value[0] if isinstance(value, list) and len(value) == 1 else value

    independent_support = False
    if masks["paint_supports"]:
        objects = root.findall("./" + CORE + "resources/" + CORE + "object")
        build = root.findall("./" + CORE + "build/" + CORE + "item")
        if len(build) > 1:
            if (len(build) != 2 or len(objects) != 2
                    or native_tool_count != 4 or masks["paint_supports"] != {"4"}
                    or "Metadata/layer_config_ranges.xml" in names or manifest is None
                    or masks["paint_seam"] or masks["paint_fuzzy_skin"]
                    or any(not any(t.get("paint_color") for t in obj.iter(CORE+"triangle"))
                           for obj in objects)
                    or str(selected("support_on_build_plate_only")) != "0"):
                raise WorkerError("Unqualified Anycubic independent two-model support process.")
            independent_support = True
            states = {"4": 1, "8": 2, "0C": 3, "1C": 4}
            by_id = {obj.get("id"): obj for obj in manifest.findall("object")}
            selections = []
            for obj in objects:
                record = by_id.get(obj.get("id"))
                metadata = list(record) if record is not None else []
                if (len(metadata) != 1 or metadata[0].tag != "metadata"
                        or metadata[0].get("key") != "extruder"
                        or metadata[0].get("value") not in ("1", "2", "3", "4")):
                    raise WorkerError("Anycubic independent support requires native base-tool assignments only.")
                tools = {int(metadata[0].get("value"))}
                for triangle in obj.iter(CORE+"triangle"):
                    colour = triangle.get("paint_color")
                    if colour is not None:
                        if colour not in states:
                            raise WorkerError("Invalid Anycubic independent support paint tool.")
                        tools.add(states[colour])
                selections.append(tools)
            if any(len(tools) != 2 for tools in selections) or selections[0] & selections[1]:
                raise WorkerError("Anycubic independent support requires two disjoint tools per model.")
        support_type = ("normal(auto)" if "8" in masks["paint_supports"]
                        else "normal(manual)")
        if (str(selected("enable_support")) not in ("1", "True")
                or selected("support_type") != support_type):
            raise WorkerError(
                "Anycubic support paint requires the matched native support process.")
    if masks["paint_seam"] and selected("seam_position") != "random":
        raise WorkerError(
            "Anycubic seam painting requires the qualified native random seam mode.")
    if masks["paint_fuzzy_skin"] and (
            selected("fuzzy_skin") != "none"
            or str(selected("fuzzy_skin_point_distance")) != "0.5"
            or str(selected("fuzzy_skin_thickness")) != "0.25"):
        raise WorkerError(
            "Anycubic fuzzy painting requires the native painted-only process.")
    return {
        "native_semantic_channels": tuple(
            key for key, present in masks.items() if present),
        "physical_print_qualified": False,
        "independent_support_models": independent_support,
    }
