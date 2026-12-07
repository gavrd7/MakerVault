"""Bounded, read-only inspection of native Cura decorative bed geometry.

No archive members are extracted. Inspection does not prove printability, a
build-volume fit or safe rendering; it only checks a few structural hazards
before an authenticated 3MF/OBJ/STL asset may be offered to the renderer.
"""
from io import BytesIO
import math
import re
from zipfile import ZipFile, BadZipFile

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from .slicer_mesh import MeshInspectionError, inspect_stl

MAX_BED_ASSET_BYTES = 4 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 16 * 1024 * 1024
MAX_MODEL_XML_BYTES = 8 * 1024 * 1024
MAX_MEMBERS = 128
MAX_GEOMETRY_ELEMENTS = 500_000
_NUM = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def _finite_number(raw):
    if not isinstance(raw, str) or not _NUM.fullmatch(raw):
        raise MeshInspectionError("Invalid Cura bed vertex coordinate.")
    number = float(raw)
    if not math.isfinite(number) or abs(number) > 1_000_000:
        raise MeshInspectionError("Extreme Cura bed vertex coordinate.")
    return number


def _obj(raw):
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeError:
        raise MeshInspectionError("Malformed Cura OBJ geometry.") from None
    vertices = 0
    faces = 0
    for line in lines:
        if len(line) > 4096:
            raise MeshInspectionError("Oversized Cura OBJ line.")
        clean = line.strip()
        if clean.startswith("v "):
            fields = clean.split()
            if len(fields) not in (4, 5):
                raise MeshInspectionError("Invalid Cura OBJ vertex.")
            for value in fields[1:4]:
                _finite_number(value)
            vertices += 1
        elif clean.startswith("f "):
            fields = clean.split()[1:]
            if not 3 <= len(fields) <= 256:
                raise MeshInspectionError("Invalid Cura OBJ face.")
            for value in fields:
                index = value.split("/", 1)[0]
                if not re.fullmatch(r"-?[1-9]\d*", index):
                    raise MeshInspectionError("Unsafe Cura OBJ face index.")
                target = int(index)
                if not vertices or abs(target) > vertices:
                    raise MeshInspectionError("Cura OBJ references nonexistent vertex.")
            faces += 1
        if vertices > MAX_GEOMETRY_ELEMENTS or faces > MAX_GEOMETRY_ELEMENTS:
            raise MeshInspectionError("Cura OBJ geometry is too complex.")
    if not vertices or not faces:
        raise MeshInspectionError("Cura OBJ has no face geometry.")
    return {"format": "obj", "vertices": vertices, "faces": faces}


def _three_mf(raw):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            infos = archive.infolist()
            if not 1 <= len(infos) <= MAX_MEMBERS:
                raise MeshInspectionError("Cura bed 3MF has too many members.")
            total = 0
            models = []
            seen = set()
            for info in infos:
                name = info.filename
                if (not isinstance(name, str) or not name or name in seen
                        or name.startswith("/") or "\\" in name or
                        any(part in ("", ".", "..") for part in name.rstrip("/").split("/"))
                        or info.flag_bits & 1):
                    raise MeshInspectionError("Unsafe Cura bed 3MF member.")
                seen.add(name)
                total += info.file_size
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise MeshInspectionError("Cura bed 3MF expands beyond limit.")
                if info.file_size > max(1, info.compress_size) * 200:
                    raise MeshInspectionError("Cura bed 3MF compression ratio too high.")
                if name.lower().startswith("3d/") and name.lower().endswith(".model"):
                    if info.file_size > MAX_MODEL_XML_BYTES:
                        raise MeshInspectionError("Cura bed 3MF model is too large.")
                    models.append(info)
            if len(models) != 1:
                raise MeshInspectionError("Cura bed 3MF requires one model part.")
            model = archive.read(models[0], pwd=None)
    except (BadZipFile, OSError, RuntimeError):
        raise MeshInspectionError("Malformed Cura bed 3MF archive.") from None
    try:
        root = ET.fromstring(model)
    except (ET.ParseError, DefusedXmlException):
        raise MeshInspectionError("Invalid Cura bed 3MF model XML.") from None
    if root.tag != _CORE + "model":
        raise MeshInspectionError("Unsupported Cura bed 3MF model namespace.")
    vertices = 0
    faces = 0
    for mesh in root.iter(_CORE + "mesh"):
        vertex_block = mesh.find(_CORE + "vertices")
        triangle_block = mesh.find(_CORE + "triangles")
        if vertex_block is None or triangle_block is None:
            raise MeshInspectionError("Cura bed 3MF mesh is incomplete.")
        local_vertices = 0
        for vertex in vertex_block.findall(_CORE + "vertex"):
            for axis in ("x", "y", "z"):
                _finite_number(vertex.get(axis))
            local_vertices += 1
            vertices += 1
            if vertices > MAX_GEOMETRY_ELEMENTS:
                raise MeshInspectionError("Cura bed 3MF has too many vertices.")
        local_faces = 0
        for triangle in triangle_block.findall(_CORE + "triangle"):
            for key in ("v1", "v2", "v3"):
                val = triangle.get(key)
                if (not isinstance(val, str) or
                        not re.fullmatch(r"[0-9]{1,8}", val) or
                        int(val) >= local_vertices):
                    raise MeshInspectionError("Cura bed 3MF triangle index invalid.")
            faces += 1
            local_faces += 1
            if faces > MAX_GEOMETRY_ELEMENTS:
                raise MeshInspectionError("Cura bed 3MF has too many triangles.")
        if not local_vertices or not local_faces:
            raise MeshInspectionError("Cura bed 3MF mesh contains no triangle geometry.")
    if not vertices or not faces:
        raise MeshInspectionError("Cura bed 3MF has no triangle geometry.")
    return {"format": "3mf", "vertices": vertices, "faces": faces}


def inspect_cura_bed_mesh(filename, raw):
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BED_ASSET_BYTES
            or not isinstance(filename, str)):
        raise MeshInspectionError("Cura bed mesh input invalid.")
    extension = filename.rsplit(".", 1)[-1].lower()
    if extension == "obj":
        return _obj(raw)
    if extension == "3mf":
        return _three_mf(raw)
    if extension == "stl":
        result = inspect_stl(raw)
        return {"format": "stl", "faces": result["triangles"]}
    raise MeshInspectionError("Unsupported Cura bed geometry extension.")
