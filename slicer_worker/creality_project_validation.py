"""Verify a Creality self-contained native 3MF project without trusting ZIP metadata.

The core model and per-object tool metadata use the existing restricted
MakerVault 3MF validator. Embedded project config is allowlisted separately
and is never interpreted as an executable command.
"""
from hashlib import sha256
import io
import json
import re
import zipfile
from xml.etree import ElementTree as ET

from backend.core.slicer_creality_qualification import (
    EXPANDED_MODEL_LIMIT, EXPANDED_PALETTES, is_expanded_creality_version,
    is_plain_creality_version, reviewed_plain_creality_machine,
)

from .runner import WorkerError
from .resource_budget import model_input_budget, operation_memory_budget
from .three_mf_validation import validate_worker_3mf

PROJECT_SETTINGS = "Metadata/project_settings.config"
CREALITY_META = "Metadata/creality.config"
LAYER_RANGES = "Metadata/layer_config_ranges.xml"
CORE_MEMBERS = {"3D/3dmodel.model", "Metadata/model_settings.config",
                "[Content_Types].xml", "_rels/.rels"}
BLOCKED = {"post_process", "post_process_script", "post_process_scripts",
           "post_processing_script", "upload_host", "upload_url",
           "print_host", "print_host_webui", "printhost_apikey"}


PLAIN_CONTRACT = "plain-v1"
EXPANDED_CONTRACT = "expanded-v1"
IDENTITY = "1 0 0 0 1 0 0 0 1 0 0 0"


_CREALITY_LAYER_BEFORE = ";BEFORE_LAYER_CHANGE\n;[layer_z]\nG92 E0"
_CREALITY_STOCK_START = "f94616654ca5109253301bda26ef11e25e4c000fa0618329e41c958f056534a0"
# Stock filament G-code still runs from the embedded project. Do not
# implicitly admit custom scripts via a verified machine's name or macros.
_EXPANDED_SCRIPT_PROFILE = {
    "Creality K2": (
        _CREALITY_STOCK_START,
        "77ff59a74058d02f887ca8176a75544a0b9345da5b754a0b7221d325fb039eaf",
        _CREALITY_LAYER_BEFORE + "\n", ""),
    "Creality K2 Plus": (
        "442c5d24d05492473fcc5f5b634a70529f3d8eebecbb293f73446fa52ae2fde7",
        "a8586f834aa3fce7475ce7827840f3af2285dfaf6e221c046625c213816398de",
        _CREALITY_LAYER_BEFORE + "\n", ""),
    "Creality Ender-3 V3 Mega": (
        _CREALITY_STOCK_START,
        "05718b1efc5ec3ca8858a7372df00452f1fd45af415cae79e046c23f3f5cfdc5",
        _CREALITY_LAYER_BEFORE, ";AFTER_LAYER_CHANGE\n;[layer_z]"),
}


def _validate_expanded_scripts(project, model, count):
    start, end, before, after = _EXPANDED_SCRIPT_PROFILE[model]
    for field, digest in (("filament_start_gcode", start), ("filament_end_gcode", end)):
        values = project.get(field)
        if (not isinstance(values, list) or len(values) != count or any(
                not isinstance(gcode, str) or sha256(gcode.encode("utf-8")).hexdigest() != digest
                for gcode in values)):
            raise WorkerError("Expanded Creality filament scripts must match the qualified stock scripts.")
    if (project.get("before_layer_change_gcode") != before
            or project.get("layer_change_gcode") != after
            or project.get("machine_pause_gcode") != "PAUSE"):
        raise WorkerError("Expanded Creality auxiliary scripts must match the qualified stock scripts.")
    known_fields = {"machine_start_gcode", "machine_end_gcode", "change_filament_gcode",
                    "filament_start_gcode", "filament_end_gcode", "before_layer_change_gcode",
                    "layer_change_gcode", "machine_pause_gcode", "emit_machine_limits_to_gcode"}
    if any(key.lower().endswith("_gcode") and key not in known_fields and value not in ("", [], None)
           for key, value in project.items()):
        raise WorkerError("Expanded Creality projects cannot add custom G-code scripts.")


def _validate_expanded_settings(project, count, generator, identity, version):
    from backend.core.slicer_creality_qualification import (
        CrealityProfileQualificationError, expanded_creality_policy,
    )
    area = project.get("printable_area")
    if (project["version"] != version
            or identity.get("AppVersion") != version
            or generator != ["Creality_Print V" + version]
            or not isinstance(area, list) or len(area) != 4
            or any(not isinstance(point, str) for point in area)
            or project.get("exclude_object") != "1"
            or project.get("gcode_label_objects") != "1"
            or project.get("enable_prime_tower") != "1"
            or project.get("filament_map") != ["1"] * count):
        raise WorkerError("Unqualified expanded Creality placement settings.")
    machine = {key: project[key] for key in (
        "printer_model", "nozzle_diameter", "gcode_flavor", "bed_exclude_area",
        "machine_start_gcode", "machine_end_gcode", "change_filament_gcode") if key in project}
    if "multicolor_method" in project:
        machine["multicolor_method"] = project["multicolor_method"]
    machine["name"] = project.get("printer_settings_id")
    machine["printable_area"] = ",".join(area)
    try:
        expanded_creality_policy(machine, version=version, count=count)
    except CrealityProfileQualificationError as exc:
        raise WorkerError(str(exc)) from None
    _validate_expanded_scripts(project, machine["printer_model"], count)
    colours = project.get("filament_colour")
    matrix = project.get("flush_volumes_matrix")
    if (not isinstance(colours, list) or len(colours) != count or any(
            not isinstance(colour, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", colour) is None
            for colour in colours)
            or not isinstance(matrix, list) or len(matrix) != count * count):
        raise WorkerError("Incomplete expanded Creality palette or purge matrix.")


def validate_creality_project(data, *, native_tool_count=2, expected_version=None, expanded=False):
    if not isinstance(data, bytes) or len(data) > model_input_budget():
        raise WorkerError("Invalid Creality native project size.")
    if type(expanded) is not bool or (expanded and (
            type(native_tool_count) is not int or native_tool_count not in EXPANDED_PALETTES
            or not is_expanded_creality_version(expected_version))):
        raise WorkerError("Invalid expanded Creality project mode.")
    if not expanded and (type(native_tool_count) is not int or native_tool_count not in (1, 2)):
        raise WorkerError("Unrecognised Creality native project tool count.")
    plain = native_tool_count == 1
    exact_plain_8 = plain and not expanded and expected_version == "8.0.0"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
            if (len(parts) not in (6, 7) or len({p.filename for p in parts}) != len(parts)
                    or set(p.filename for p in parts) not in (
                    CORE_MEMBERS | {PROJECT_SETTINGS, CREALITY_META},
                    CORE_MEMBERS | {PROJECT_SETTINGS, CREALITY_META, LAYER_RANGES}) or
                    any(p.is_dir() or p.file_size <= 0 or
                        p.file_size > (32768 if p.filename == LAYER_RANGES else
                                       4 * 1024 * 1024 if p.filename in (PROJECT_SETTINGS, CREALITY_META)
                                       else (operation_memory_budget(reserve_bytes=256 * 1024 * 1024, expansion_factor=12) or 80 * 1024 * 1024)) for p in parts) or
                    sum(p.file_size for p in parts) > (operation_memory_budget(reserve_bytes=256 * 1024 * 1024, expansion_factor=10) or 96 * 1024 * 1024)):
                raise WorkerError("Creality native project contains unsupported content.")
            xml = ET.fromstring(archive.read(CREALITY_META))
            if xml.tag != "config":
                raise WorkerError("Invalid Creality native project identification.")
            identity = {row.attrib.get("key"): row.attrib.get("value")
                        for row in xml if row.tag == "metadata" and not len(row)}
            if (identity.get("Application") != "Creality_Print" or
                    (identity.get("AppVersion") != "8.0.0" if exact_plain_8 else
                     not identity.get("AppVersion", "").startswith("7.3."))):
                raise WorkerError("Unrecognised native Creality 3MF identity.")
            # CLI 7.3.x takes the project file version from the model
            # Application metadata, not only from creality.config.
            model_root = ET.fromstring(archive.read("3D/3dmodel.model"))
            ns = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
            if model_root.tag != ns + "model":
                raise WorkerError("Unrecognised native Creality model root.")
            # A colour-painted single model has two *filaments*, not two
            # separate printable objects. The strict lower-level validator
            # still requires extrusion tools 0 and 1 to be represented by
            # actual per-triangle native paint selectors.
            object_count = len(model_root.findall(
                "./" + ns + "resources/" + ns + "object"))
            if plain or expanded:
                build = model_root.findall("./" + ns + "build/" + ns + "item")
                if (not 1 <= object_count <= 200 or (expanded and not native_tool_count <= object_count <= EXPANDED_MODEL_LIMIT)
                        or len(build) != object_count
                        or {item.get("objectid") for item in build} != {str(i + 1) for i in range(object_count)}
                        or any(item.get("transform") != IDENTITY for item in build)
                        or LAYER_RANGES in archive.namelist()):
                    raise WorkerError("Creality plain plate geometry must have separate baked object placements.")
            elif object_count not in (1, 2):
                raise WorkerError("Creality CFS project needs one painted or two plain objects.")
            generator = [
                entry.text or "" for entry in model_root.findall(ns + "metadata")
                if entry.get("name") == "Application"
            ]
            if len(generator) != 1 or not re.fullmatch(
                    r"Creality_Print V8\.0\.0" if exact_plain_8 else r"Creality_Print V7\.3\.[0-9]+", generator[0]):
                raise WorkerError("Creality project model generator version is missing or incompatible.")
            project = json.loads(archive.read(PROJECT_SETTINGS))
            if (not isinstance(project, dict) or len(project) > 4096 or
                    project.get("name") != "project_settings" or
                    project.get("from") != "project" or
                    not isinstance(project.get("version"), str) or
                    (project["version"] != "8.0.0" if exact_plain_8 else not project["version"].startswith("7.3."))):
                raise WorkerError("Creality native project settings are invalid.")
            extra_blocked = {"post_processing", "post_processing_scripts",
                             "printhost_password", "printhost_authorization_type",
                             "printer_agent", "printhost_ssl_ignore_revoke"} if plain or expanded else set()
            if any(key.lower() in BLOCKED | extra_blocked for key in project):
                raise WorkerError("Creality native project contains blocked settings.")
            names = project.get("filament_settings_id")
            if plain and (not is_plain_creality_version(project["version"])
                          or not reviewed_plain_creality_machine(project["version"], project)
                          or (expected_version is not None and project["version"] != expected_version)
                          or identity.get("AppVersion") != project["version"]
                          or generator != ["Creality_Print V" + project["version"]]
                          or project.get("gcode_flavor") != "klipper"
                          or project.get("exclude_object") != "1"
                          or project.get("gcode_label_objects") != "1"
                          or project.get("enable_prime_tower") != "0"
                          or project.get("filament_map") != ["1"]
                          or not isinstance(project.get("nozzle_diameter"), list)
                          or len(project["nozzle_diameter"]) != 1):
                raise WorkerError("Invalid single-material Creality placement settings.")
            if expanded:
                _validate_expanded_settings(project, native_tool_count, generator, identity, expected_version)
            counts = (native_tool_count,) if plain or expanded else (native_tool_count, 4)
            if not isinstance(names, list) or len(names) not in counts or any(
                    not isinstance(name, str) or not 0 < len(name) <= 256 for name in names):
                raise WorkerError("Creality native project filament palette is incomplete.")
            # A four-bay K2 palette may have only two model-assigned tools.
            # Vector and flushing dimensions must stay coherent.
            slots = len(names)
            for key in ("filament_map", "filament_map_2", "filament_colour_type",
                        "filament_volume_map", "filament_nozzle_variant"):
                value = project.get(key)
                if value is not None and (not isinstance(value, list) or len(value) != slots):
                    raise WorkerError("Creality filament palette vector size is invalid.")
            for key, length in (("flush_volumes_matrix", slots * slots),
                                ("flush_volumes_vector", 2 * slots)):
                value = project.get(key)
                if value is not None and (not isinstance(value, list) or len(value) != length):
                    raise WorkerError("Creality purge matrix dimensions are invalid.")
            # Validate native model settings safely, then construct a stripped
            # manifest for the existing, strict worker geometry verifier.
            settings_root = ET.fromstring(archive.read("Metadata/model_settings.config"))
            records = settings_root.findall("object")
            plates = settings_root.findall("plate")
            assemblies = settings_root.findall("assemble")
            if (settings_root.tag != "config" or len(records) != object_count
                    or len(plates) != 1 or len(assemblies) > 1):
                raise WorkerError("Creality native object metadata is inconsistent.")
            clean = ET.Element("config")
            chosen = set()
            for record in records:
                if record.tag != "object" or set(record.attrib) != {"id"}:
                    raise WorkerError("Unexpected Creality object identity.")
                clone = ET.SubElement(clean, "object", dict(record.attrib))
                values = [row for row in record.findall("metadata")
                          if row.get("key") == "extruder"]
                if len(values) != 1:
                    raise WorkerError("Missing Creality object material assignment.")
                selected = values[0].get("value")
                if expanded:
                    if selected not in {str(i + 1) for i in range(native_tool_count)}:
                        raise WorkerError("Expanded Creality part uses a tool outside its palette.")
                    chosen.add(selected)
                if (plain or expanded) and ((plain and selected != "1")
                        or [(row.tag, row.get("key"), row.get("value")) for row in record
                            if row.tag != "part"] != [
                            ("metadata", "extruder", selected),
                            ("metadata", "name", "Model " + record.get("id", ""))]):
                    raise WorkerError("Invalid plain Creality object metadata.")
                ET.SubElement(clone, "metadata", dict(values[0].attrib))
                parts = record.findall("part")
                if len(parts) > 1 or (parts and
                        (parts[0].get("subtype") != "normal_part" or
                         parts[0].get("id") != "1")):
                    raise WorkerError("Unexpected Creality model-part settings.")
                if parts and any(row.get("key") not in ("name", "matrix")
                                 for row in parts[0].findall("metadata")):
                    raise WorkerError("Unsupported native model-part metadata.")
                if (plain or expanded) and (len(parts) != 1 or [row.attrib for row in parts[0]] != [
                        {"key": "name", "value": "Model " + record.get("id", "")},
                        {"key": "matrix", "value": "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"}]):
                    raise WorkerError("Creality plain plate cannot transform model parts.")
            if expanded and chosen != {str(i + 1) for i in range(native_tool_count)}:
                raise WorkerError("Expanded Creality palette contains an unused tool.")
            plate = plates[0]
            clean_plate = ET.SubElement(clean, "plate")
            for row in plate:
                if row.tag == "metadata":
                    if row.get("key") == "plater_id":
                        ET.SubElement(clean_plate, "metadata", dict(row.attrib))
                elif row.tag == "model_instance":
                    clean_plate.append(row)
                else:
                    raise WorkerError("Unsupported Creality plate metadata.")
            if assemblies:
                if len(assemblies[0]) != object_count:
                    raise WorkerError("Creality assembly instances are inconsistent.")
                for item in assemblies[0]:
                    if (item.tag != "assemble_item" or
                            item.get("transform") != "1 0 0 0 1 0 0 0 1 0 0 0" or
                            item.get("offset") != "0 0 0"):
                        raise WorkerError("Creality assembly would modify the prepared positions.")
            # Validate the restrictive core plate using the existing worker
            # validator, not the project's richer vendor parser.
            core = io.BytesIO()
            with zipfile.ZipFile(core, "w", compression=zipfile.ZIP_DEFLATED,
                                 allowZip64=False) as trimmed:
                for name in sorted(CORE_MEMBERS | ({LAYER_RANGES} if LAYER_RANGES in archive.namelist() else set())):
                    trimmed.writestr(name, ET.tostring(clean, encoding="utf-8")
                                     if name == "Metadata/model_settings.config"
                                     else archive.read(name))
        validate_worker_3mf(
            core.getvalue(), native_tool_count=native_tool_count,
            # Painting extensions require a SINGLE object. The plain
            # two-object/two-tool fixture must use strict per-object
            # assignments, not the combined-paint single-mesh validator.
            allow_creality_combined_paint=not plain and object_count == 1,
            allow_creality_layer_ranges=LAYER_RANGES in archive.namelist(),
        )
    except WorkerError:
        raise
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile,
            UnicodeDecodeError, ET.ParseError):
        raise WorkerError("Malformed Creality native project.") from None
    return True
