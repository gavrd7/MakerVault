"""Bounded positive-E coverage and subtraction checks for native plate volumes.

The pin/version tests separately prove that changing a regional setting changes
real G-code. This per-job safety check ensures every requested modifier actually
overlaps deposited model paths; it does not claim independent print fidelity.
"""
import io
from functools import lru_cache
import math
import logging
import re
import zipfile
from xml.etree import ElementTree as SafeET

from .runner import WorkerError
from .modifier_3mf_validation import NS

logger = logging.getLogger(__name__)

CMD = re.compile(r"^(G0?[01]|G92|M82|M83|G90|G91)\b", re.I)
WORDS = re.compile(r"\b([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)


def _prusa_modifier_bounds(project, *, include_kinds=False, include_meshes=False):
    """Read Prusa's native *contiguous triangle ranges* as typed volumes.

    Unlike the BBS/Creality 3MF dialect, a Prusa object owns all of its
    modifier and cavity mesh faces. This branch is isolated to the Prusa
    engine and leaves the three established engines' existing reader intact.
    """
    from .prusa_3mf_validation import CONFIG
    from .prusa_material_validation import MODEL

    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            model_xml = archive.read(MODEL)
            config_xml = archive.read(CONFIG)
        if any(b"<!" in raw or b"\x00" in raw
               for raw in (model_xml, config_xml)):
            raise WorkerError("Unsafe Prusa native volume XML.")
        root = SafeET.fromstring(model_xml)
        config = SafeET.fromstring(config_xml)
        objects = root.findall(NS + "resources/" + NS + "object")
        settings = config.findall("object")
        if len(objects) != 1 or len(settings) != 1:
            raise WorkerError("Prusa modifier audit requires one printable parent.")
        vertices = objects[0].findall(
            NS + "mesh/" + NS + "vertices/" + NS + "vertex")
        faces = objects[0].findall(
            NS + "mesh/" + NS + "triangles/" + NS + "triangle")
        volumes = settings[0].findall("volume")
        if (not 4 <= len(vertices) <= 1_500_000 or
                not 4 <= len(faces) <= 500_000 or
                not 2 <= len(volumes) <= 49):
            raise WorkerError("Prusa native volume geometry exceeds audited bounds.")
        source_points = []
        for vertex in vertices:
            point = tuple(float(vertex.get(axis)) for axis in ("x", "y", "z"))
            if any(not math.isfinite(value) or abs(value) > 2000
                   for value in point):
                raise WorkerError("Invalid Prusa volume vertex.")
            source_points.append(point)
        kinds, bounds, meshes = [], [], []
        previous = -1
        for index, volume in enumerate(volumes):
            first = int(volume.get("firstid", "-1"))
            last = int(volume.get("lastid", "-1"))
            if first != previous + 1 or not first <= last < len(faces):
                raise WorkerError("Prusa native volume face ranges overlap or have gaps.")
            previous = last
            metadata = {node.get("key"): node.get("value")
                        for node in volume.findall("metadata")}
            if len(metadata) != len(volume.findall("metadata")):
                raise WorkerError("Duplicate Prusa volume metadata.")
            role = metadata.get("volume_type")
            if index == 0:
                if role != "ModelPart":
                    raise WorkerError("Missing primary Prusa printable volume.")
                continue
            if role == "ParameterModifier":
                if (len(metadata) < 2 or
                        not set(metadata) <= {
                            "volume_type", "perimeters", "fill_density",
                            "top_solid_layers", "bottom_solid_layers"}):
                    raise WorkerError("Unqualified Prusa regional process metadata.")
                kinds.append("modifier_part")
            elif role == "NegativeVolume":
                if set(metadata) != {"volume_type"}:
                    raise WorkerError("Negative Prusa volume has process overrides.")
                kinds.append("negative_part")
            else:
                raise WorkerError("Unrecognised Prusa native volume role.")
            triangles = []
            used = set()
            for face in faces[first:last+1]:
                indices = tuple(int(face.get(key))
                                for key in ("v1", "v2", "v3"))
                if any(not 0 <= vertex < len(source_points) for vertex in indices):
                    raise WorkerError("Invalid Prusa native volume triangle index.")
                used.update(indices)
                if include_meshes:
                    triangles.append(tuple(source_points[j] for j in indices))
            if len(used) < 4:
                raise WorkerError("Prusa native modifier has no closed mesh.")
            points = [source_points[j] for j in used]
            bounds.append(tuple(
                (min(p[a] for p in points), max(p[a] for p in points))
                for a in range(3)))
            if include_meshes:
                meshes.append(tuple(triangles))
        if previous != len(faces) - 1 or not bounds:
            raise WorkerError("Prusa native volume coverage is incomplete.")
        if include_meshes:
            return bounds, kinds, meshes
        return (bounds, kinds) if include_kinds else bounds
    except WorkerError:
        raise
    except (ValueError, TypeError, OverflowError, AttributeError, KeyError,
            IndexError, zipfile.BadZipFile, SafeET.ParseError, OSError):
        raise WorkerError("Cannot verify Prusa typed native volume geometry.") from None


def modifier_bounds(project, engine, *, include_kinds=False, include_meshes=False):
    if not isinstance(project, bytes) or len(project) > 32 * 1024 * 1024:
        raise WorkerError("Invalid modifier geometry for G-code audit.")
    if engine == "prusaslicer":
        return _prusa_modifier_bounds(
            project, include_kinds=include_kinds,
            include_meshes=include_meshes)
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            if engine == "crealityprint":
                source = archive.read("3D/Objects/object_1.model")
                start = 1
            else:
                source = archive.read("3D/3dmodel.model")
                start = 2
            if b"<!DOCTYPE" in source.upper() or b"<!ENTITY" in source.upper():
                raise WorkerError("Unsafe modifier geometry XML declaration.")
            root = SafeET.fromstring(source)
        objects = root.findall(NS + "resources/" + NS + "object")
        # Derive non-printing part identities from native settings instead
        # of assuming that every mesh after the first belongs to a modifier.
        # Compound plates can contain several normal printable mesh parts.
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            settings_source = archive.read("Metadata/model_settings.config")
        if b"<!DOCTYPE" in settings_source.upper() or b"<!ENTITY" in settings_source.upper():
            raise WorkerError("Unsafe native modifier metadata declaration.")
        manifest = SafeET.fromstring(settings_source)
        native_objects = manifest.findall("object")
        if len(native_objects) != 1 and not (engine == "snapmakerorca" and
                2 <= len(native_objects) <= 200):
            raise WorkerError("Unexpected native region metadata records.")
        parts = [part for record in native_objects for part in record.findall("part")]
        expected_count = len(objects) - (0 if engine == "crealityprint" else len(native_objects))
        if not 2 <= len(parts) == expected_count <= 2600:
            raise WorkerError("Missing bounded native region part coordinates.")
        bounds = []
        kinds = []
        meshes = []
        for part in parts:
            subtype = part.get("subtype")
            if subtype == "normal_part":
                continue
            if subtype not in ("modifier_part", "negative_part"):
                raise WorkerError("Unknown native non-printing subtype.")
            identifier = part.get("id")
            try:
                object_index = int(identifier) - 1
            except (TypeError, ValueError):
                raise WorkerError("Invalid native region object identity.") from None
            if not (0 if engine == "crealityprint" else 1) <= object_index < len(objects):
                raise WorkerError("Invalid native region mesh mapping.")
            obj = objects[object_index]
            vertices = obj.findall(NS + "mesh/" + NS + "vertices/" + NS + "vertex")
            if not 4 <= len(vertices) <= 500000:
                raise WorkerError("Invalid modifier mesh bounds.")
            points = []
            for point in vertices:
                coords = tuple(float(point.attrib[axis]) for axis in ("x", "y", "z"))
                if any(not math.isfinite(v) or abs(v) > 20000 for v in coords):
                    raise WorkerError("Invalid native modifier coordinate.")
                points.append(coords)
            bounds.append(tuple((min(v[i] for v in points), max(v[i] for v in points))
                                for i in range(3)))
            kinds.append(subtype)
            if include_meshes:
                faces = obj.findall(NS + "mesh/" + NS + "triangles/" + NS + "triangle")
                if not 4 <= len(faces) <= 500000:
                    raise WorkerError("Invalid native region triangle count.")
                triangles = []
                for face in faces:
                    indices = tuple(int(face.attrib[key]) for key in ("v1", "v2", "v3"))
                    if any(index < 0 or index >= len(points) for index in indices):
                        raise WorkerError("Invalid native region triangle index.")
                    triangles.append(tuple(points[index] for index in indices))
                meshes.append(tuple(triangles))
        if not bounds:
            raise WorkerError("No modifier regions available for G-code audit.")
        if include_meshes:
            return bounds, kinds, meshes
        return (bounds, kinds) if include_kinds else bounds
    except WorkerError:
        raise
    except (KeyError, ValueError, OSError, zipfile.BadZipFile,
            SafeET.ParseError, TypeError, AttributeError):
        raise WorkerError("Unable to audit native modifier geometry.") from None


def _section_edges(triangles, z):
    """Intersect the actual triangulated volume with a horizontal plane.

    Half-open edge crossings avoid counting shared triangle vertices twice.
    The tiny upward perturbation resolves planes coincident with mesh faces.
    A torus may yield multiple loops: the even/odd test preserves its hole.
    """
    z += 1e-7
    edges = []
    for triangle in triangles:
        points = []
        for a, b in zip(triangle, triangle[1:] + triangle[:1]):
            if (a[2] <= z < b[2]) or (b[2] <= z < a[2]):
                t = (z - a[2]) / (b[2] - a[2])
                points.append((a[0] + t * (b[0] - a[0]),
                               a[1] + t * (b[1] - a[1])))
        if len(points) == 2 and points[0] != points[1]:
            edges.append(tuple(points))
    return tuple(edges)


def _inside_section(x, y, edges, tolerance=0.15):
    """True only for a point in the section, away from its real contour."""
    inside = False
    for (ax, ay), (bx, by) in edges:
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        if length_sq:
            t = max(0., min(1., ((x - ax) * dx + (y - ay) * dy) / length_sq))
            if (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2 <= tolerance ** 2:
                return False
        if (ay > y) != (by > y):
            if x < ax + (y - ay) * dx / dy:
                inside = not inside
    return inside


def audit_modifier_positive_e(gcode, project, engine, *, translation_xy=(0.0, 0.0)):
    """Require native modifier coverage and strictly empty negative-volume interiors.

    Bambu can prove a whole-assembly XY translation. Official Elegoo can
    supply a bounded *inverse* native carriage-to-nozzle offset from the
    trusted machine preset. Other engines retain their original frame.
    """
    max_bytes = (90 if engine == "snapmakerorca" else 64) * 1024 * 1024
    if not isinstance(gcode, bytes) or not 0 < len(gcode) <= max_bytes:
        raise WorkerError("Invalid modifier G-code output.")
    if (not isinstance(translation_xy, tuple) or len(translation_xy) != 2
            or any(type(value) not in (int, float) or not math.isfinite(value)
                   or abs(value) > 256 for value in translation_xy)
            or (engine == "elegooslicer" and any(abs(v) > 25 for v in translation_xy))
            or (engine not in ("bambustudio", "elegooslicer")
                and translation_xy != (0.0, 0.0))):
        raise WorkerError("Unverified modifier audit coordinate translation.")
    boxes, kinds, meshes = modifier_bounds(project, engine, include_meshes=True)

    @lru_cache(maxsize=64)
    def section(index, layer_z):
        return _section_edges(meshes[index], layer_z)
    x = y = z = e = 0.0
    relative_xyz = relative_e = False
    hits = [0] * len(boxes)
    # Count how much of the rejected deposition lies in the lower, middle or
    # upper third of each actual negative mesh. This diagnoses whether a
    # native importer ignored subtraction, without leaking model coordinates.
    negative_z_bands = [[0, 0, 0] for _ in boxes]
    deposited = 0
    layer_height = 0.0
    for raw in gcode.decode("utf-8", "replace").splitlines():
        # Snapmaker reports nozzle Z at the top of the deposited layer.
        # Its curved perimeter contours are sampled at the layer midpoint.
        if engine == "snapmakerorca" and raw.startswith(";HEIGHT:"):
            try:
                height = float(raw.partition(":")[2])
            except ValueError:
                height = 0.0
            layer_height = height if 0 < height <= 1.0 else 0.0
        command = raw.partition(";")[0].strip().upper()
        matched = CMD.match(command)
        if not matched:
            continue
        opcode = matched.group(1)
        if opcode == "G90":
            relative_xyz = False
            continue
        if opcode == "G91":
            relative_xyz = True
            continue
        if opcode in ("M82", "M83"):
            relative_e = opcode == "M83"
            continue
        fields = {axis: float(value) for axis, value in WORDS.findall(command)}
        if any(not math.isfinite(v) for v in fields.values()):
            raise WorkerError("Non-finite native modifier G-code coordinate.")
        if opcode == "G92":
            x, y, z, e = (fields.get("X", x), fields.get("Y", y),
                           fields.get("Z", z), fields.get("E", e))
            continue
        nx = x + fields["X"] if relative_xyz and "X" in fields else fields.get("X", x)
        ny = y + fields["Y"] if relative_xyz and "Y" in fields else fields.get("Y", y)
        nz = z + fields["Z"] if relative_xyz and "Z" in fields else fields.get("Z", z)
        extrusion = 0.0
        if "E" in fields:
            extrusion = fields["E"] if relative_e else fields["E"] - e
            if not relative_e:
                e = fields["E"]
        if opcode in ("G1", "G01") and extrusion > 0 and (nx != x or ny != y):
            deposited += 1
            # The native regions stay in the source frame. Convert only
            # each G-code sample back into that frame; copying entire meshes
            # would unnecessarily multiply memory for large assemblies.
            midpoint = ((nx + x) / 2 - translation_xy[0],
                        (ny + y) / 2 - translation_xy[1], nz)
            for i, box in enumerate(boxes):
                if kinds[i] == "negative_part":
                    # The pinned Bambu binary can put legitimate new cavity
                    # walls/infill joins within about two millimetres of a
                    # subtractive boundary. Its real-binary acceptance probe
                    # compares the same >=2 mm interior inset; sampling all
                    # near-boundary paths gives false negative-deposition
                    # alarms. Still require ZERO extrusion in the *interior*
                    # and never relax Orca/Creality's existing 0.15 mm check.
                    inset = (min(2.0, min(high - low for low, high in box) / 4)
                             if engine == "bambustudio" else 0.15)
                    inside = (all(low + inset < value < high - inset
                                  for (low, high), value in zip(box, midpoint))
                              and _inside_section(midpoint[0], midpoint[1],
                                                  section(i, nz - layer_height / 2),
                                                  tolerance=inset))
                else:
                    inside = all(low - 0.05 <= value <= high + 0.05
                                 for (low, high), value in zip(box, midpoint))
                if inside:
                    hits[i] += 1
                    if kinds[i] == "negative_part":
                        zlow, zhigh = box[2]
                        band = min(2, max(0, int(3 * (nz - zlow) / (zhigh - zlow))))
                        negative_z_bands[i][band] += 1
        x, y, z = nx, ny, nz
    if deposited < 10 or any(hits[i] == 0 for i,kind in enumerate(kinds)
                            if kind == "modifier_part"):
        raise WorkerError("Requested native modifier has no model deposition in the generated G-code.")
    # Successfully subtracting a negative region may remove ALL material there.
    # This requires zero positive-E paths, unlike a modifier. Comparative
    # pinned-binary fixture acceptance remains an independent prerequisite.
    negative_hits = [(i, hits[i]) for i, kind in enumerate(kinds)
                     if kind == "negative_part" and hits[i] > 0]
    if negative_hits:
        # No model positions or individual G-code lines may enter worker logs.
        if engine == "bambustudio":
            logger.warning(
                "Bambu negative subtraction audit rejected G-code: regions=%d "
                "interior_deposition_paths=%d z_bands=%s",
                len(negative_hits),
                sum(count for _, count in negative_hits),
                tuple(tuple(negative_z_bands[i]) for i, _ in negative_hits),
            )
        raise WorkerError("Generated G-code deposits material inside a requested negative volume.")
    return {"modifier_count": len(boxes), "positive_e_paths": deposited,
            "modifier_region_paths": hits,
            "negative_volume_count": kinds.count("negative_part")}
