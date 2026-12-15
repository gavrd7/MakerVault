"""Translate external 3MF to reviewable, private MakerVault plate data.

Never run a slicer, fetch an archive relationship, or admit executable settings.
This is deliberately not native project execution or a preset importer.
"""
from collections import Counter, defaultdict
import configparser
import hashlib
import io
import json
import math
import re
import struct
from urllib.parse import unquote
from xml.etree.ElementTree import ParseError

from defusedxml.ElementTree import iterparse
from defusedxml.common import DefusedXmlException

from .slicer_mesh import validate_stl
from .slicer_native_support_paint import _fingerprint

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
MATERIAL = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
ROOT_REL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
UNIT_MM = {"micron": .001, "millimeter": 1, "centimeter": 10, "inch": 25.4,
           "foot": 304.8, "meter": 1000}
IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, 0))
DIALECTS = {
    "orcaslicer": ("orca slicer", "orcaslicer"), "bambustudio": ("bambustudio", "bambu studio"),
    "crealityprint": ("crealityprint", "creality print"),
    "snapmakerorca": ("snapmaker",), "elegooslicer": ("elegoo",),
    "anycubicslicernext": ("anycubic",), "prusaslicer": ("prusaslicer", "prusa slicer"),
    "cura": ("cura",),
}
# Use the shared Workbench names, not native config files. Semantically different
# settings (temperature, start code, material, retraction) are intentionally absent.
BASIC_FIELDS = {
    "layer_height": (.05, .8, False),
    "initial_layer_print_height": (.05, .8, False),
    "wall_loops": (1, 12, True),
    "top_shell_layers": (0, 20, True),
    "bottom_shell_layers": (0, 20, True),
    "sparse_infill_density": (0, 100, False),
}
FIELD_ALIASES = {
    "prusa": dict(zip(BASIC_FIELDS, ("layer_height", "first_layer_height", "perimeters",
                                    "top_solid_layers", "bottom_solid_layers", "fill_density"))),
    "cura": dict(zip(BASIC_FIELDS, ("layer_height", "layer_height_0", "wall_line_count",
                                   "top_layers", "bottom_layers", "infill_sparse_density"))),
    "bbs": {key: key for key in BASIC_FIELDS},
}
_MAX_MODELS = 200
_MAX_TRIS = 500_000
_MAX_IMPORT_PAINT_PATCHES = 10_000
_MAX_META = 1024 * 1024
_SUPPORTED_EXTENSIONS = {CORE, PROD, MATERIAL}
_RGB = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?\Z")
_CORE = "{" + CORE + "}"


def _label(value, limit=80):
    return re.sub(r'[\x00-\x1f\x7f\\/:*?"<>|]', "-", value if isinstance(value, str) else "").strip()[:limit]


def _colour(value):
    return value[:7].lower() if isinstance(value, str) and _RGB.fullmatch(value) else None


def _part_path(path):
    if not isinstance(path, str) or len(path) > 300:
        raise ValueError("Invalid 3MF model relationship.")
    path = unquote(path).removeprefix("/")
    if (not path or any(part in {"", ".", ".."} for part in path.split("/"))
            or any(c in path for c in "\\:%?#") or any(ord(c) < 32 for c in path)):
        raise ValueError("Only internal 3MF package paths can be imported.")
    return path


def _xml(raw, *, model=False):
    try:
        ns = {}
        parser = iterparse(io.BytesIO(raw), events=("start", "start-ns"),
                           forbid_dtd=True, forbid_entities=True, forbid_external=True)
        for event, node in parser:
            if event == "start-ns":
                ns[node[0]] = node[1]
            else:
                if model and (node.tag != _CORE + "model" or any(
                    ns.get(prefix) not in _SUPPORTED_EXTENSIONS
                    for prefix in node.get("requiredextensions", "").split()
                )):
                    raise ValueError("The 3MF requires a geometry extension MakerVault cannot read.")
                break
        for _ in parser:
            pass
        if parser.root is None:
            raise ValueError("The 3MF contains empty XML.")
        return parser.root
    except (DefusedXmlException, ParseError):
        raise ValueError("The 3MF has invalid or unsafe XML.") from None


def _number(value, limit=1_000_000):
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("3MF contains an invalid numeric value.") from None
    if not math.isfinite(result) or abs(result) > limit:
        raise ValueError("3MF contains an invalid numeric value.")
    return result


def _index(value, *, positive=False):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,10}", value):
        raise ValueError("3MF contains an invalid index.")
    result = int(value)
    if result == 0 and positive:
        raise ValueError("3MF object identifier must be positive.")
    return result


def _transform(text, unit):
    if text is None:
        return IDENTITY
    args = text.split()
    if len(args) != 12:
        raise ValueError("Invalid 3MF component or build transform.")
    numbers = tuple(_number(v) for v in args)
    return (numbers[:3], numbers[3:6], numbers[6:9], tuple(v * unit for v in numbers[9:]))


def _apply(a, point, translate=True):
    return tuple(sum(a[i][j] * point[i] for i in range(3)) + (a[3][j] if translate else 0)
                 for j in range(3))


def _compose(local, parent):
    return tuple(_apply(parent, row, i == 3) for i, row in enumerate(local))


def _reversed(matrix):
    a, b, c = matrix[:3]
    det = (a[0] * (b[1]*c[2] - b[2]*c[1]) - a[1] * (b[0]*c[2] - b[2]*c[0])
           + a[2] * (b[0]*c[1] - b[1]*c[0]))
    if not math.isfinite(det) or not det:
        raise ValueError("3MF contains a singular transform.")
    return det < 0


def _settings(text, dialect):
    if dialect == "bbs":
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("Project settings are not a JSON object.")
        return data
    if dialect == "prusa":
        # Slic3r's export writes a commented header and one key = value per line.
        result = {}
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            key = key.strip()
            if sep and re.fullmatch(r"[a-z_][a-z0-9_]{0,80}", key):
                result[key] = value.strip()
        return result
    return {}


def _values(raw):
    if isinstance(raw, list):
        return raw[:32]
    if isinstance(raw, str):
        return raw.split(";")[:32]
    return []


def _controls(config, dialect):
    result = {}
    for key, alt in FIELD_ALIASES.get(dialect, {}).items():
        value = config.get(alt)
        if isinstance(value, str):
            value = value.strip()
            if key == "sparse_infill_density":
                value = value.removesuffix("%").strip()
        if isinstance(value, bool) or not isinstance(value, (str, float, int)):
            continue
        try:
            num = _number(value)
        except (ValueError, TypeError, OverflowError):
            continue
        lower, upper, integer = BASIC_FIELDS[key]
        if lower <= num <= upper and (not integer or num.is_integer()):
            result[key] = int(num) if integer else round(num, 4)
    return result


def _metadata(node, attr="key"):
    return {item.get(attr): item.get("value", item.text or "") for item in node.findall("metadata")}


def _bed_centre(config):
    # Orca/Bambu printable_area is usually an array of "xXy" values; the
    # Prusa legacy config uses comma-separated xXy pairs.
    raw = config.get("printable_area") or config.get("bed_shape")
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, list) or not 3 <= len(raw) <= 128:
        return None
    try:
        coords = [tuple(_number(v, 4000) for v in re.split("[xX]", pair)) for pair in raw]
        x, y = zip(*coords, strict=True)
        if not (5 <= max(x)-min(x) <= 1000 and 5 <= max(y)-min(y) <= 1000):
            return None
        return min(x), max(x), min(y), max(y)
    except (TypeError, ValueError):
        return None


def _json_tree(raw):
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("Project JSON metadata is invalid.") from None


def _cura_settings(read, names, warnings):
    def ini(path):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string(read(path, _MAX_META).decode("utf-8-sig"))
        except (configparser.Error, UnicodeError):
            warnings.add("Some Cura stack settings could not be read.")
            return configparser.ConfigParser(interpolation=None)
        return parser

    def ref(containers, index):
        ident = containers.get(str(index), "")
        if not ident or "/" in ident or "\\" in ident or len(ident) > 220:
            return None
        path = f"Cura/{ident}.inst.cfg"
        return ini(path) if path in names else None

    config = {}
    globals_ = [name for name in names if re.fullmatch(r"Cura/[^/]+\.global\.cfg", name)]
    if len(globals_) == 1:
        stack = ini(globals_[0])
        config["printer_settings_id"] = stack.get("general", "name", fallback="")
        if stack.has_section("containers"):
            containers = stack["containers"]
            # CuraContainerStack orders UserChanges, QualityChanges, Quality,
            # Material, Variant, DefinitionChanges, Definition.
            for idx, expected in ((2, "quality"), (1, "quality_changes"), (0, "user")):
                preset = ref(containers, idx)
                if preset is None or preset.get("metadata", "type", fallback="") != expected:
                    continue
                if idx != 0:
                    config["print_settings_id"] = preset.get("general", "name", fallback="")
                if preset.has_section("values"):
                    config.update({key: preset["values"][key] for key in FIELD_ALIASES["cura"].values()
                                   if key in preset["values"]})

            filament_names = [""] * 32
            for path in sorted(name for name in names if re.fullmatch(r"Cura/[^/]+\.extruder\.cfg", name))[:32]:
                extruder = ini(path)
                raw = extruder.get("metadata", "position", fallback="")
                if not re.fullmatch(r"[0-9]{1,2}", raw) or not extruder.has_section("containers"):
                    continue
                position = int(raw)
                if position < 32:
                    filament_names[position] = extruder["containers"].get("3", "")
            while filament_names and not filament_names[-1]:
                filament_names.pop()
            config["filament_settings_id"] = filament_names
    if "Cura/user-settings.json" in names:
        data = _json_tree(read("Cura/user-settings.json", _MAX_META))
        # UCP exports explicitly selected global and per-extruder groups.
        if isinstance(data, dict) and isinstance(data.get("global"), dict):
            config.update({key: data["global"][key] for key in FIELD_ALIASES["cura"].values() if key in data["global"]})
    if not _controls(config, "cura"):
        warnings.add("Cura’s files did not include translatable global print settings; choose installed Cura profiles.")
    return config


def inspect_external_3mf(archive, project_name, *, source_budget, xml_budget, materialise=False):
    names = set(archive.namelist())
    warnings = set()
    expanded = 0

    def read(path, limit):
        nonlocal expanded
        if path not in names:
            raise ValueError("A required 3MF package part is missing.")
        info = archive.getinfo(path)
        if not 0 < info.file_size <= limit or expanded + info.file_size > xml_budget:
            raise ValueError("Expanded 3MF metadata and geometry exceed the safe import limit.")
        expanded += info.file_size
        with archive.open(info) as stream:
            raw = stream.read(info.file_size + 1)
        if len(raw) != info.file_size:
            raise ValueError("An expanded 3MF package part has an invalid size.")
        return raw

    rels = _xml(read("_rels/.rels", _MAX_META))
    roots = [r for r in rels if r.get("Type") == ROOT_REL]
    if len(roots) != 1 or roots[0].get("TargetMode", "").lower() == "external":
        raise ValueError("3MF must identify exactly one internal root model.")
    root_path = _part_path(roots[0].get("Target"))
    if not root_path.lower().endswith(".model"):
        raise ValueError("3MF root relationship does not point to a model.")

    loaded = {}
    total_vertices = total_faces = 0
    props = {}
    bbs = "Metadata/project_settings.config" in names
    prusa = "Metadata/Slic3r_PE.config" in names
    cura = any(n in names for n in ("Cura/version.ini", "Cura/user-settings.json", "Cura/preferences.cfg"))
    dialect = "bbs" if bbs else "prusa" if prusa else "cura" if cura else "core"

    def load(path):
        if path in loaded:
            return loaded[path]
        if len(loaded) >= 200 or not path.lower().endswith(".model"):
            raise ValueError("Too many or invalid 3MF model parts.")
        root = _xml(read(path, xml_budget), model=True)
        unit = UNIT_MM.get(root.get("unit", "millimeter"))
        resources = root.find(_CORE + "resources")
        if unit is None or resources is None:
            raise ValueError("3MF contains unsupported units or missing resources.")
        objects = {}
        ids = set()
        for elem in resources:
            if elem.tag not in (_CORE + "object", _CORE + "basematerials", "{" + MATERIAL + "}colorgroup"):
                continue
            ident = _index(elem.get("id"), positive=True)
            if ident in ids:
                raise ValueError("3MF reuses a resource identifier.")
            ids.add(ident)
            if elem.tag == _CORE + "object":
                objects[ident] = elem
            else:
                props[path, ident] = [
                    _colour(child.get("displaycolor", child.get("color")))
                    for child in elem
                ]
        loaded[path] = root, unit, objects
        return loaded[path]

    root, _, _ = load(root_path)
    app = next((item.text or "" for item in root.findall(_CORE + "metadata")
                if item.get("name") in {"Application", "application"}), "")
    app = _label(app, 100)
    source = next((key for key, names_ in DIALECTS.items() if any(
        stem in app.lower() for stem in names_)), None)
    if "Metadata/creality.config" in names and dialect == "bbs":
        source = "crealityprint"
    source = source or {"prusa": "prusaslicer", "cura": "cura"}.get(dialect)
    config, object_meta, assignments, plate_names = {}, {}, {}, {}
    if dialect in ("bbs", "prusa"):
        config_path = "Metadata/project_settings.config" if bbs else "Metadata/Slic3r_PE.config"
        meta_path = "Metadata/model_settings.config" if bbs else "Metadata/Slic3r_PE_model.config"
        try:
            config = _settings(read(config_path, _MAX_META).decode("utf-8-sig"), dialect)
        except (ValueError, UnicodeError, RecursionError):
            warnings.add("Project process settings could not be read.")
        if meta_path in names:
            meta = _xml(read(meta_path, 2 * _MAX_META))
            if meta.tag != "config":
                raise ValueError("Unrecognised 3MF model settings structure.")
            for elem in meta.findall("object"):
                ident = _index(elem.get("id"), positive=True)
                if ident in object_meta:
                    raise ValueError("Duplicate 3MF model settings.")
                object_meta[ident] = elem
            for elem in meta.findall("plate") if bbs else ():
                info = _metadata(elem)
                pid = _index(info.get("plater_id"), positive=True)
                if pid > 8 or pid in plate_names:
                    raise ValueError("MakerVault supports up to eight uniquely numbered project plates.")
                plate_names[pid] = _label(info.get("plater_name"), 64) or f"Plate {pid}"
                for item in elem.findall("model_instance"):
                    fields = _metadata(item)
                    ident = (_index(fields.get("object_id"), positive=True),
                             _index(fields.get("instance_id")))
                    if ident in assignments:
                        raise ValueError("A 3MF model instance is assigned to multiple plates.")
                    assignments[ident] = pid
    elif dialect == "cura":
        config = _cura_settings(read, names, warnings)

    profile_names = {
        "printer": _label(config.get("printer_settings_id"), 100),
        "process": _label(config.get("print_settings_id"), 100),
    }
    colours = [_colour(value) for value in _values(config.get("filament_colour") or config.get("filament_color"))]
    filaments = [_label(value.strip('"'), 100) if isinstance(value, str) else ""
                 for value in _values(config.get("filament_settings_id"))]
    materials = [{"number": i+1, "name": filaments[i] if i < len(filaments) else "",
                  "colour": colours[i] if i < len(colours) else None}
                 for i in range(max(len(colours), len(filaments)))]
    missing_paints = False
    meshes = {}
    total_stl = 0
    output_triangles = 0
    vertex_cache = {}
    plates = defaultdict(list)
    by_object = Counter()
    assigned_seen = set()
    material_assignments = 0
    visits = 0
    paint_patches = 0

    def swatch(raw, fallback=None):
        if raw in (None, "", "0"):
            return fallback
        n = _index(raw, positive=True)
        if n > 32:
            warnings.add("A source material number exceeded MakerVault’s import limit.")
            return None
        return n

    def shape(path, ident, node, unit):
        nonlocal total_vertices, total_faces
        key = path, ident
        if key in vertex_cache:
            return vertex_cache[key]
        mesh = node.find(_CORE + "mesh")
        if mesh is None or mesh.find(_CORE + "vertices") is None or mesh.find(_CORE + "triangles") is None:
            raise ValueError("3MF mesh is missing its vertices or faces.")
        vertex_nodes, triangle_nodes = mesh.find(_CORE + "vertices"), mesh.find(_CORE + "triangles")
        total_vertices += len(vertex_nodes)
        total_faces += len(triangle_nodes)
        if total_vertices > _MAX_TRIS * 3 or total_faces > _MAX_TRIS:
            raise ValueError("3MF source geometry exceeds the safe triangle count.")
        vertices = [tuple(_number(v.get(axis)) * unit for axis in "xyz") for v in vertex_nodes]
        tris = [tuple(_index(t.get(k)) for k in ("v1", "v2", "v3")) for t in triangle_nodes]
        if not vertices or not tris or any(max(t) >= len(vertices) for t in tris):
            raise ValueError("3MF mesh contains missing or invalid triangle vertices.")
        vertex_cache[key] = vertices, tris, triangle_nodes
        return vertex_cache[key]

    def mesh_colours(path, node, faces):
        def prop(pid, index):
            choices = props.get((path, _index(pid, positive=True)), [])
            pos = _index(index)
            return choices[pos] if pos < len(choices) else None
        default_pid, default_index = node.get("pid"), node.get("pindex")
        default = prop(default_pid, default_index) if default_pid is not None and default_index is not None else None
        for t in faces:
            pid, p1 = t.get("pid", default_pid), t.get("p1")
            if pid is None and p1 is None:
                yield default
                continue
            if pid is None or p1 is None:
                yield default
                continue
            found = {prop(pid, t.get(k, p1)) for k in ("p1", "p2", "p3")}
            if len(found) != 1 or None in found:
                warnings.add("Gradients, textures and unsupported 3MF face materials were not translated.")
                yield default
            else:
                yield found.pop()

    def native_swatch(t):
        nonlocal missing_paints
        values = {key.rsplit("}", 1)[-1]: val for key, val in t.attrib.items()}
        if any(values.get(key) not in {None, "", "0"} for key in (
                "paint_supports", "paint_seam", "custom_supports", "custom_seam", "fuzzy_skin", "paint_fuzzy_skin")):
            missing_paints = True
        tag = values.get("mmu_segmentation") if dialect == "prusa" else values.get("paint_color")
        if not tag or tag == "0":
            return None
        # Inverse of MakerVault's audited TriangleSelector leaf encoder.
        # Do not misinterpret recursive subdivision state as an extruder.
        if tag == "4":
            channel = 1
        elif tag == "8":
            channel = 2
        elif re.fullmatch(r"[0-9A-D]C", tag):
            channel = int(tag[0], 16) + 3
        else:
            missing_paints = True
            return None
        if channel > len(colours) or colours[channel-1] is None:
            missing_paints = True
            return None
        return channel

    def facet_paint(raw, states, base):
        nonlocal paint_patches
        palette, regions, ids = [], [], {}
        faces = None
        for index, state in enumerate(states):
            if not state:
                continue
            colour, native = state
            if colour == base and native is None:
                continue
            if paint_patches >= _MAX_IMPORT_PAINT_PATCHES:
                raise ValueError("Too many painted 3MF facets for a safe import; simplify the source painting first.")
            paint_patches += 1
            if not materialise:
                continue
            if faces is None:
                faces = list(struct.iter_unpack("<12fH", memoryview(raw)[84:]))
            face = faces[index]
            polygon = [list(face[3:6]), list(face[6:9]), list(face[9:12])]
            ab = [polygon[1][i]-polygon[0][i] for i in range(3)]
            ac = [polygon[2][i]-polygon[0][i] for i in range(3)]
            if sum((ab[(i+1)%3]*ac[(i+2)%3]-ab[(i+2)%3]*ac[(i+1)%3])**2 for i in range(3)) <= 1e-20:
                warnings.add("Degenerate painted triangles were not translated.")
                continue
            if state not in ids:
                ids[state] = len(palette)
                if len(palette) >= 64:
                    raise ValueError("An imported painted model exceeds 64 distinct colours.")
                name = filaments[native-1] if native and native <= len(filaments) else ""
                palette.append({"color": colour, "label": name or (f"Filament {native}" if native else colour)})
                regions.append({"slot": ids[state], "patches": []})
            regions[ids[state]]["patches"].append({"face": index, "polygon": polygon})
        if not regions:
            return None
        signature = _fingerprint([(face[3:6], face[6:9], face[9:12]) for face in faces])
        return {"version": 2, "signature": signature, "palette": palette, "regions": regions}

    def leaf(path, ident, node, matrix, unit, labels, tool, assembly, output, ranges=None):
        nonlocal missing_paints, total_stl, output_triangles, material_assignments
        vertices, triangles, faces = shape(path, ident, node, unit)
        mirror = _reversed(matrix)
        for first, last, name, channel in ranges or [(0, len(triangles)-1, labels, tool)]:
            if not 0 <= first <= last < len(triangles):
                raise ValueError("3MF volume does not match its triangle range.")
            count = last - first + 1
            output_triangles += count
            if output_triangles > _MAX_TRIS or len(output) >= _MAX_MODELS:
                raise ValueError("3MF project exceeds the model or triangle import limit.")
            points = {}
            lower, upper = [math.inf]*3, [-math.inf]*3
            for tri in triangles[first:last+1]:
                for index in tri:
                    if index in points:
                        continue
                    point = _apply(matrix, vertices[index])
                    if any(not math.isfinite(v) or abs(v) > 1_000_000 for v in point):
                        raise ValueError("3MF contains invalid placed coordinates.")
                    points[index] = point
                    for d, value in enumerate(point):
                        lower[d] = min(lower[d], value)
                        upper[d] = max(upper[d], value)
            # Re-centre before Float32 conversion. This keeps separate instance
            # placings editable and dedupes identical geometry at new offsets.
            # Avoid subtracting a huge world translation from a rounded STL.
            origin = [(lower[0]+upper[0])/2, (lower[1]+upper[1])/2, lower[2]]
            size = 84 + count * 50
            buf = bytearray(size)
            struct.pack_into("<I", buf, 80, count)
            for i, tri in enumerate(triangles[first:last+1]):
                if mirror:
                    tri = tri[0], tri[2], tri[1]
                coords = tuple(points[j][d] - origin[d] for j in tri for d in range(3))
                struct.pack_into("<9f", buf, 96 + i*50, *coords)
            data = bytes(buf)
            digest = hashlib.sha256(data).hexdigest()
            if digest not in meshes:
                total_stl += size
                if total_stl > source_budget:
                    raise ValueError("Converted 3MF geometry exceeds available preparation memory.")
                validate_stl(data)
                meshes[digest] = (_label(name, 90) or "Imported part", data if materialise else None)
            face_list = faces[first:last+1]
            generic = list(mesh_colours(path, node, face_list))
            native = [native_swatch(t) for t in face_list] if dialect in {"bbs", "prusa"} else [None]*count
            base = colours[channel-1] if channel and channel <= len(colours) else None
            if not base:
                base = next((colour for colour in generic if colour), None)
            states = [(colours[slot-1], slot) if slot else (colour, None) if colour else None
                      for slot, colour in zip(native, generic, strict=True)]
            paint = facet_paint(data, states, base) if any(states) else None
            if channel is not None:
                material_assignments += 1
            output.append({"source": digest, "name": _label(name, 90) or "Imported part",
                           "colour": base, "material": channel, "assembly": assembly,
                           "bounds": [lower, upper], "origin": origin,
                           **({"colour_paint": paint} if paint else {})})

    def walk(path, ident, matrix, name, tool, output, assembly, stack=(), part=None, root_meta=None):
        nonlocal visits
        visits += 1
        if visits > 1600:
            raise ValueError("3MF component expansion exceeds the import limit.")
        key = path, ident
        if len(stack) >= 16 or key in stack:
            raise ValueError("3MF component tree is too deep or cyclic.")
        _, unit, objects = load(path)
        node = objects.get(ident)
        if node is None:
            raise ValueError("3MF references a missing object.")
        role = part.get("subtype") if part is not None else None
        part_meta = _metadata(part) if part is not None else {}
        role = role or part_meta.get("type")
        if node.get("type", "model") != "model" or (role and role not in ("normal_part", "ModelPart", "model_part")):
            warnings.add("Support, modifier, negative or non-printable volumes were not imported as solid models.")
            return
        name = part_meta.get("name") or node.get("name") or name
        tool = swatch(part_meta.get("extruder"), tool)
        if dialect == "cura":
            cura_keys = {"extruder_nr", "anti_overhang_mesh", "cutting_mesh", "infill_mesh", "support_mesh"}
            curaset = {m.get("name", "").removeprefix("cura:"): (m.text or "").strip()
                       for m in node.findall(f"./{_CORE}metadatagroup/{_CORE}metadata")
                       if m.get("name", "").startswith("cura:")}
            if any(curaset.get(key, "").lower() in {"true", "1"} for key in cura_keys - {"extruder_nr"}):
                warnings.add("Support, modifier, negative or non-printable volumes were not imported as solid models.")
                return
            if "extruder_nr" in curaset:
                channel = _index(curaset["extruder_nr"]) + 1
                tool = swatch(str(channel), tool)
        components = node.find(_CORE + "components")
        if components is not None:
            if node.find(_CORE + "mesh") is not None:
                raise ValueError("A 3MF object cannot be both a component group and a mesh.")
            parts = {}
            for entry in root_meta.findall("part") if root_meta is not None and bbs else ():
                part_id = _index(entry.get("id"), positive=True)
                if part_id in parts:
                    raise ValueError("Ambiguous source part settings.")
                parts[part_id] = entry
            for i, component in enumerate(components.findall(_CORE + "component"), 1):
                child_id = _index(component.get("objectid"), positive=True)
                child_path = _part_path(component.get("{" + PROD + "}path", path))
                pose = _compose(_transform(component.get("transform"), unit), matrix)
                walk(child_path, child_id, pose, f"{name} part {i}" if len(components) > 1 else name,
                     tool, output, assembly, (*stack, key), parts.get(child_id))
            return
        ranges = []
        if root_meta is not None and dialect == "prusa":
            occupied = set()
            for volume in root_meta.findall("volume"):
                data = _metadata(volume)
                start, end = _index(volume.get("firstid")), _index(volume.get("lastid"))
                if end < start or end >= _MAX_TRIS or any(start <= high and end >= low for low, high in occupied):
                    raise ValueError("Source Prusa volume face ranges are invalid or overlap.")
                occupied.add((start, end))
                if data.get("modifier") == "1" or data.get("volume_type", "ModelPart") not in {"ModelPart", "model_part"}:
                    warnings.add("Support, modifier, negative or non-printable volumes were not imported as solid models.")
                    continue
                ranges.append((start, end, data.get("name") or name, swatch(data.get("extruder"), tool)))
            if occupied and not ranges:
                return
        leaf(path, ident, node, matrix, unit, name, tool, assembly, output, ranges)

    build = root.find(_CORE + "build")
    if build is None or not 1 <= len(build) <= _MAX_MODELS:
        raise ValueError("3MF project needs between 1 and 200 build items.")
    for idx, item in enumerate(build.findall(_CORE + "item"), 1):
        ident = _index(item.get("objectid"), positive=True)
        ref = _part_path(item.get("{" + PROD + "}path", root_path))
        instance = ident, by_object[ident]
        by_object[ident] += 1
        if instance in assignments and ref == root_path:
            assigned_seen.add(instance)
        if item.get("printable", "").lower() in {"0", "false"}:
            warnings.add("Non-printable build items were skipped.")
            continue
        if assignments and instance not in assignments:
            warnings.add("Unassigned build items were placed on a separate review plate.")
        pid = assignments.get(instance, 0 if assignments else 1)
        obj = object_meta.get(ident) if ref == root_path else None
        meta = _metadata(obj) if obj is not None else {}
        tool = swatch(meta.get("extruder"), 1 if materials else None)
        name = meta.get("name") or f"Model {idx}"
        before = len(plates[pid])
        walk(ref, ident, _transform(item.get("transform"), loaded[root_path][1]), name,
             tool, plates[pid], idx, root_meta=obj)
        if len(plates[pid]) == before + 1:
            plates[pid][-1]["assembly"] = None

    if assigned_seen != set(assignments):
        raise ValueError("The 3MF plate assignments refer to missing instances.")
    if not meshes or sum(len(rows) for rows in plates.values()) > _MAX_MODELS or len(plates) > 8:
        raise ValueError("3MF has no printable geometry or exceeds MakerVault project limits.")
    if missing_paints:
        warnings.add("Subdivided or unresolved native facet paint, painted supports and seams were not translated.")
    if any(name.lower().endswith((".gcode", ".gcode.md5", ".bgcode")) for name in names):
        warnings.add("Embedded G-code was ignored. Import never queues a print.")
    if dialect != "core":
        warnings.add("Only listed process settings can be applied; machine settings, custom G-code and native profile stacks are not imported.")
    max_channel = max((row["material"] or 0 for rows in plates.values() for row in rows), default=0)
    while len(materials) < max_channel:
        materials.append({"number": len(materials) + 1, "name": "", "colour": None})
    if material_assignments:
        warnings.add("Source material numbers and colours are advisory; map materials to verified filaments or printer bays before slicing.")

    bed = _bed_centre(config)
    result_plates = []
    for pid, rows in sorted(plates.items(), key=lambda pair: (not bool(pair[0]), pair[0])):
        if not rows:
            continue
        left = min(row["bounds"][0][0] for row in rows)
        right = max(row["bounds"][1][0] for row in rows)
        front = min(row["bounds"][0][1] for row in rows)
        back = max(row["bounds"][1][1] for row in rows)
        bottom = min(row["bounds"][0][2] for row in rows)
        if bed and pid == 1 and left >= bed[0]-.05 and right <= bed[1]+.05 and front >= bed[2]-.05 and back <= bed[3]+.05:
            x, y = (bed[0]+bed[1])/2, (bed[2]+bed[3])/2
        else:
            x, y = (left+right)/2, (front+back)/2
            warnings.add("Plates without a verified source origin were centred as a group; relative placement is retained.")
        if bottom < -.001:
            raise ValueError("A source model intersects the plate from below; lift it in the source slicer before importing.")
        for row in rows:
            ox, oy, oz = row.pop("origin")
            del row["bounds"]
            row.update(x_mm=round(ox-x, 3), y_mm=round(oy-y, 3), z_mm=max(0, round(oz, 3)))
            if abs(row["x_mm"]) > 10000 or abs(row["y_mm"]) > 10000 or row["z_mm"] > 1000:
                raise ValueError("3MF layout exceeds the editable plate coordinate range.")
        result_plates.append({"id": f"plate-{pid}" if pid else "plate-review",
                              "name": plate_names.get(pid, f"Plate {pid}" if pid else "Unassigned models"),
                              "objects": rows})

    report = {"application": app, "source_engine": source, "dialect": dialect,
              "project_name": _label(project_name) or "Imported project",
              "plates": result_plates, "models": sum(len(plate["objects"]) for plate in result_plates),
              "unique_meshes": len(meshes), "triangles": output_triangles,
              "profiles": profile_names, "materials": materials,
              "controls": _controls(config, dialect), "painted_faces": paint_patches, "warnings": sorted(warnings)}
    return report, meshes, total_stl
