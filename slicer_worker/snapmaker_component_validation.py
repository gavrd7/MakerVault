"""Strict, Snapmaker-only painted component 3MF admission.

Reconstruct the normal one-object MakerVault 3MF to reuse every existing
geometry, palette, facet and plate-manifest check.  Only the official
source-verified component shape and bounded native material sidecar are
permitted; no custom scripts, native generator markers or arbitrary settings.
"""
import io
import json
import math
import re
import zipfile
from xml.etree import ElementTree as ET

from .three_mf_validation import validate_worker_3mf
from .runner import WorkerError
from .resource_budget import model_input_budget, operation_memory_budget

_NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
_PARTS = {"3D/3dmodel.model", "Metadata/model_settings.config",
          "[Content_Types].xml", "_rels/.rels",
          "Metadata/project_settings.config"}
_HEX = re.compile(r"#[0-9A-Fa-f]{6}\Z")
_IDENTITY = "1 0 0 0 1 0 0 0 1 0 0 0"


def _validate_painted_region(parts, model, objects, tool_count):
    from .modifier_3mf_validation import validate_modifier_fixture_3mf

    if not 2 <= tool_count <= 4 or not 3 <= len(objects) <= 14:
        raise WorkerError("Snapmaker painted regions require one model and a native material palette.")
    manifest = ET.fromstring(parts["Metadata/model_settings.config"])
    assembly = manifest.find("object")
    if assembly is None:
        raise WorkerError("Missing painted native assembly.")
    records = assembly.findall("part")
    if (len(records) != len(objects)-1 or records[0].get("subtype") != "normal_part" or
            any(record.get("subtype") not in {"modifier_part", "negative_part"} for record in records[1:])):
        raise WorkerError("Invalid painted native region parts.")
    assignments = assembly.findall("metadata")
    states = ("4", "8", "0C", "1C")[:tool_count]
    if (len(assignments) != 1 or len(assignments[0]) or assignments[0].attrib not in
            [{"key": "extruder", "value": str(index + 1)} for index in range(tool_count)]):
        raise WorkerError("Invalid painted region base material.")
    base = assignments[0].get("value")
    assembly.remove(assignments[0])
    colours = {states[int(base) - 1]}
    for face in objects[1].iter(_NS + "triangle"):
        for key, values in (("paint_supports", ("4", "8")), ("paint_seam", ("4", "8")), ("paint_fuzzy_skin", ("4",))):
            if key in face.attrib and face.attrib.pop(key) not in values:
                raise WorkerError("Unsupported painted region facet annotation.")
        colour = face.attrib.pop("paint_color", None)
        if colour is not None:
            if colour not in states:
                raise WorkerError("Invalid region facet material.")
            colours.add(colour)
    if colours != set(states):
        raise WorkerError("Painted native region must use all mapped materials on its model.")
    # Pass every remaining byte of geometry and setting through the same
    # bounded region validator as single-material jobs, including the cutter.
    parts["3D/3dmodel.model"] = ET.tostring(model, encoding="utf-8")
    parts["Metadata/model_settings.config"] = ET.tostring(manifest, encoding="utf-8")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            if name != "Metadata/project_settings.config":
                archive.writestr(name, data)
    validate_modifier_fixture_3mf(out.getvalue())


def validate_snapmaker_painted_components(project, *, printer, process, filaments):
    if (not isinstance(project, bytes) or not 0<len(project)<=model_input_budget()
            or not isinstance(filaments,(list,tuple)) or not 2<=len(filaments)<=4):
        raise WorkerError("Invalid native Snapmaker painted project request.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            parts_info=archive.infolist()
            names=[entry.filename for entry in parts_info]
            expansion_limit=operation_memory_budget(
                reserve_bytes=256*1024*1024,expansion_factor=4)
            if expansion_limit is None:
                expansion_limit=model_input_budget()*4
            optional_ranges = {"Metadata/layer_config_ranges.xml"}
            if (len(set(names)) != len(names) or set(names) not in (_PARTS, _PARTS | optional_ranges) or
                    any(entry.file_size>expansion_limit or entry.file_size==0
                        or entry.is_dir() for entry in parts_info) or
                    sum(entry.file_size for entry in parts_info)>expansion_limit):
                raise WorkerError("Unsupported Snapmaker painted 3MF members.")
            parts={name:archive.read(name) for name in names}
        if len(parts["Metadata/project_settings.config"])>16384:
            raise WorkerError("Snapmaker native material vector exceeds limit.")
        vectors=json.loads(parts["Metadata/project_settings.config"])
        if (not isinstance(vectors,dict) or set(vectors)!={
                "printer_settings_id","print_settings_id","filament_settings_id",
                "filament_colour","filament_type","filament_diameter"}):
            raise WorkerError("Unsafe Snapmaker project material metadata.")
        machine, native_process = json.loads(printer), json.loads(process)
        palette=[json.loads(blob) for blob in filaments]
        n=len(palette)
        if (not isinstance(machine,dict) or not isinstance(native_process,dict)
                or any(not isinstance(p,dict) for p in palette)
                or vectors["printer_settings_id"]!=machine.get("name")
                or vectors["print_settings_id"]!=native_process.get("name")):
            raise WorkerError("Snapmaker project material identity does not match native presets.")
        def single(value):
            return value[0] if isinstance(value,list) and len(value)==1 else None
        expected={
            "filament_settings_id":[p.get("name") for p in palette],
            "filament_type":[single(p.get("filament_type")) if isinstance(p.get("filament_type"),list)
                             else p.get("filament_type") for p in palette],
            "filament_diameter":[str(single(p.get("filament_diameter"))) for p in palette],
        }
        for key, values in expected.items():
            if (not isinstance(vectors[key],list) or len(vectors[key])!=n
                    or vectors[key]!=values or
                    any(type(value) is not str or not value or len(value)>200 for value in values)):
                raise WorkerError("Snapmaker project filament vectors differ from native palette.")
        colours=vectors["filament_colour"]
        if (not isinstance(colours,list) or len(colours)!=n or
                any(type(c) is not str or not _HEX.fullmatch(c) for c in colours)):
            raise WorkerError("Invalid Snapmaker native tool colours.")
        for value in vectors["filament_diameter"]:
            if not 1<=float(value)<=3.5 or not math.isfinite(float(value)):
                raise WorkerError("Unsafe native filament diameter.")
        nozzle=machine.get("nozzle_diameter")
        if (not isinstance(nozzle,list) or len(nozzle)<n or len(nozzle)>16
                or str(machine.get("single_extruder_multi_material","0")) not in ("0","false","False")):
            raise WorkerError("Snapmaker painted project requires independently declared native nozzles.")
        model=ET.fromstring(parts["3D/3dmodel.model"])
        if model.tag!=_NS+"model" or any(node.tag==_NS+"metadata"
                                          for node in model):
            raise WorkerError("Snapmaker painter requires generic native 3MF, not a forged project.")
        resources, build=model.find(_NS+"resources"),model.find(_NS+"build")
        if resources is None or build is None:
            raise WorkerError("Snapmaker painted 3MF has no native mesh and build.")
        objects=resources.findall(_NS+"object")
        if len(objects) >= 3 and objects[0].find(_NS + "components") is not None:
            if len(build.findall(_NS+"item")) > 1:
                from .snapmaker_multi_region_validation import validate_multi_painted_regions
                return validate_multi_painted_regions(parts, model, n)
            if "Metadata/layer_config_ranges.xml" in parts:
                from .three_mf_validation import validate_layer_ranges
                validate_layer_ranges(parts.pop("Metadata/layer_config_ranges.xml"), "1")
            _validate_painted_region(parts, model, objects, n)
            return "painted_region"
        items=build.findall(_NS+"item")
        count = len(items)
        manifest = ET.fromstring(parts["Metadata/model_settings.config"])
        records = manifest.findall("object")
        if (not 1 <= count <= 200 or len(objects) != count * 2 or len(records) != count or
                not any("paint_color" in tri.attrib for obj in objects[:count] for tri in obj.iter(_NS + "triangle"))):
            raise WorkerError("Invalid Snapmaker painted component wrapper count.")
        ids = {}
        for index, (mesh, parent, item, record) in enumerate(
                zip(objects[:count], objects[count:], items, records), 1):
            source_id, parent_id = str(index), str(index + count)
            if (mesh.get("id") != source_id or len(mesh) != 1 or mesh[0].tag != _NS + "mesh" or
                    parent.attrib != {"id": parent_id, "type": "model"} or
                    len(parent) != 1 or parent[0].tag != _NS + "components" or len(parent[0]) != 1 or
                    parent[0][0].tag != _NS + "component" or len(parent[0][0]) or
                    parent[0][0].attrib != {"objectid": source_id, "transform": _IDENTITY} or
                    item.get("objectid") != parent_id or record.get("id") != parent_id):
                raise WorkerError("Unverified Snapmaker native component placement.")
            record.set("id", source_id)
            item.set("objectid", source_id)
            resources.remove(parent)
            ids[parent_id] = source_id
        for prop in manifest.iter("metadata"):
            if prop.get("key") == "object_id":
                prop.set("value", ids[prop.get("value")])
        parts["3D/3dmodel.model"]=ET.tostring(model,encoding="utf-8")
        parts["Metadata/model_settings.config"]=ET.tostring(manifest,encoding="utf-8")
        with io.BytesIO() as unwrapped:
            with zipfile.ZipFile(unwrapped,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                for name, data in parts.items():
                    if name != "Metadata/project_settings.config":
                        archive.writestr(name, data)
            validate_worker_3mf(unwrapped.getvalue(), native_tool_count=n, allow_snapmaker_semantics=True)
    except WorkerError:
        raise
    except (ValueError,TypeError,KeyError,AttributeError,ET.ParseError,
            zipfile.BadZipFile,UnicodeDecodeError,OverflowError) as exc:
        raise WorkerError("Malformed Snapmaker painted 3MF or native presets.") from exc
    return True
