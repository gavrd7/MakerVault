"""Strict component-by-component proof for multi-model painted Snapmaker regions.

Each assembly is independently checked by the existing modifier worker contract;
the flattened original meshes and extruder assignments are then checked by the
ordinary native multi-tool 3MF validator.  No source triangle, script, material
identity or optional member escapes the existing worker gates.
"""
import copy
import io
import zipfile
from xml.etree import ElementTree as ET
from .runner import WorkerError
from .three_mf_validation import validate_worker_3mf
from .modifier_3mf_validation import validate_modifier_fixture_3mf

NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
IDENTITY = "1 0 0 0 1 0 0 0 1 0 0 0"
MEMBERS = ("3D/3dmodel.model", "Metadata/model_settings.config",
           "[Content_Types].xml", "_rels/.rels")


def _archive(parts):
    with io.BytesIO() as result:
        with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED,
                             allowZip64=False) as archive:
            for name in MEMBERS:
                archive.writestr(name, parts[name])
            if "Metadata/layer_config_ranges.xml" in parts:
                archive.writestr("Metadata/layer_config_ranges.xml",
                                 parts["Metadata/layer_config_ranges.xml"])
        return result.getvalue()


def validate_multi_painted_regions(parts, model, tool_count):
    resources = model.find(NS+"resources")
    build = model.find(NS+"build")
    if resources is None or build is None:
        raise WorkerError("Missing native U1 regional build.")
    items = list(build)
    if not 2 <= len(items) <= 200:
        raise WorkerError("Native U1 regional plate exceeds the qualified component budget.")
    count = len(items)
    objects = list(resources)
    lookup = {obj.get("id"): obj for obj in objects}
    # Parent count is the shared plate limit; every parent has at most one
    # printable child and twelve validated regional children. The archive's
    # expanded XML and geometric budgets constrain the physical allocation.
    if len(lookup) != len(objects) or len(objects) > count*14:
        raise WorkerError("Invalid U1 regional part identities.")
    manifest = ET.fromstring(parts["Metadata/model_settings.config"])
    records = list(manifest.findall("object"))
    if (manifest.tag != "config" or manifest.attrib or
            len(records) != count or len(manifest) != count+1 or
            manifest[-1].tag != "plate"):
        raise WorkerError("Invalid native U1 regional settings manifest.")
    seen_children = set()
    flattened = copy.deepcopy(model)
    flat_resources = flattened.find(NS+"resources")
    flat_lookup = {obj.get("id"): obj for obj in flat_resources}
    flat_manifest = copy.deepcopy(manifest)
    regions = 0
    for index, (item, record) in enumerate(zip(items, records), start=1):
        ident = str(index)
        parent = lookup.get(ident)
        plain = flat_lookup.get(ident)
        flat_record = flat_manifest[index-1]
        if (item.tag != NS+"item" or item.get("objectid") != ident or
                parent is None or plain is None or record.attrib != {"id":ident} or
                set(item.attrib) != {"objectid","transform"} or
                item.get("transform") != IDENTITY):
            raise WorkerError("Invalid native U1 regional model placement.")
        wrapper = parent.find(NS+"components")
        if wrapper is None:
            if parent.find(NS+"mesh") is None or record.findall("part"):
                raise WorkerError("Unqualified native U1 regional source.")
            continue
        refs = list(wrapper)
        part_nodes = record.findall("part")
        if (len(parent) != 1 or not 1 <= len(refs) <= 13 or
                len(part_nodes) != len(refs) or
                part_nodes[0].get("subtype") != "normal_part"):
            raise WorkerError("Unsafe native U1 nested component count.")
        ids = []
        for pos, (component, part) in enumerate(zip(refs, part_nodes)):
            child_id = component.get("objectid")
            if (component.tag != NS+"component" or component.attrib != {
                    "objectid":child_id, "transform":IDENTITY} or len(component)
                    or not child_id or child_id in seen_children or
                    child_id in {str(i) for i in range(1,count+1)} or
                    child_id not in lookup or part.get("id") != child_id or
                    set(part.attrib) != {"id","subtype"}):
                raise WorkerError("Invalid native U1 nested component graph.")
            if pos and part.get("subtype") not in ("modifier_part","negative_part"):
                raise WorkerError("Unqualified U1 regional part type.")
            ids.append(child_id)
            seen_children.add(child_id)
        regions += len(refs)-1
        # Reuse the unchanged strict regional validation on a one-parent
        # projection. Paint tags are removed from this temporary proof only;
        # the actual tagged source is validated below in the full plate.
        root = ET.Element(NS+"model", dict(model.attrib))
        mini_resources = ET.SubElement(root, NS+"resources")
        mini_parent = copy.deepcopy(parent)
        mini_parent.set("id","1")
        mini_resources.append(mini_parent)
        for new_id, old_id in enumerate(ids, start=2):
            node = copy.deepcopy(lookup[old_id])
            node.set("id",str(new_id))
            mini_resources.append(node)
            mini_parent.find(NS+"components")[new_id-2].set("objectid",str(new_id))
            if new_id == 2:
                for triangle in node.iter(NS+"triangle"):
                    for tag in ("paint_color","paint_supports","paint_seam","paint_fuzzy_skin"):
                        triangle.attrib.pop(tag,None)
        mini_build = ET.SubElement(root, NS+"build")
        ET.SubElement(mini_build, NS+"item",{"objectid":"1","transform":IDENTITY})
        mini_manifest = ET.Element("config")
        mini_record = copy.deepcopy(record)
        mini_record.set("id","1")
        for node in list(mini_record):
            if node.tag == "metadata":
                mini_record.remove(node)
        for new_id, node in enumerate(mini_record.findall("part"), start=2):
            node.set("id",str(new_id))
        mini_manifest.append(mini_record)
        plate = ET.SubElement(mini_manifest,"plate")
        ET.SubElement(plate,"metadata",{"key":"plater_id","value":"1"})
        instance = ET.SubElement(plate,"model_instance")
        for key,value in (("object_id","1"),("instance_id","0"),("identify_id","1")):
            ET.SubElement(instance,"metadata",{"key":key,"value":value})
        mini_parts = dict(parts)
        mini_parts["3D/3dmodel.model"] = ET.tostring(root,encoding="utf-8")
        mini_parts["Metadata/model_settings.config"] = ET.tostring(mini_manifest,encoding="utf-8")
        mini_parts.pop("Metadata/layer_config_ranges.xml",None)
        if len(refs) > 1:
            validate_modifier_fixture_3mf(_archive(mini_parts))
        # Flatten all actual annotated printable meshes only after the
        # independent strict regional validator accepts the nested geometry.
        for child in list(plain):
            plain.remove(child)
        plain.append(copy.deepcopy(lookup[ids[0]].find(NS+"mesh")))
        for node in flat_record.findall("part"):
            flat_record.remove(node)
    if regions < 1 or seen_children != set(lookup) - {str(i) for i in range(1,count+1)}:
        raise WorkerError("Native painted modifiers were lost or left unattached.")
    for child_id in seen_children:
        flat_resources.remove(flat_lookup[child_id])
    verified = dict(parts)
    verified["3D/3dmodel.model"] = ET.tostring(flattened,encoding="utf-8")
    verified["Metadata/model_settings.config"] = ET.tostring(flat_manifest,encoding="utf-8")
    validate_worker_3mf(_archive(verified),native_tool_count=tool_count,
                        allow_snapmaker_semantics=True)
    return "painted_multi_region"
