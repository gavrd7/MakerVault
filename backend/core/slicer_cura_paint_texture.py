"""Bounded Cura 5.14 paint metadata and whole-face STL sidecar encoding.

The Cura frontend sends mesh UV coordinates and a PNG over Arcus. CuraEngine
5.14 also reads local <name>.uv and <name>.png sidecars for a binary STL in
its working directory. See CuraEngine's MeshGroup.cpp and TextureDataProvider.
The encoder preserves only whole-face assignments. Sub-face brush regions
require a separate rasterizer; this helper does not enable Workbench painting.
"""
from dataclasses import dataclass
from io import BytesIO
import json
from math import isqrt
import struct

from PIL import Image, ImageDraw, PngImagePlugin, UnidentifiedImageError

from .slicer_cura_preview_contract import MAX_CURA_BRUSH_FACES as _MAX_STL_FACES

MAX_TEXTURE_BYTES = 8 * 1024 * 1024
MAX_TEXTURE_PIXELS = 4096 * 4096
_FACE_BITS = {"extruder": (0, 4), "support": (5, 6), "seam": (7, 8)}
_MODES = frozenset(_FACE_BITS)
_MAX_TOOLS = 16
_STL_HEADER_BYTES = 84
_STL_FACE_BYTES = 50
_TILE_SIZE = 4
_FACE_UV = struct.Struct("<6f")


class CuraPaintError(ValueError):
    pass


@dataclass(frozen=True)
class CuraPaintTexturePreview:
    width: int
    height: int
    mapping: dict
    present_modes: tuple


def inspect_cura_paint_texture(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_TEXTURE_BYTES:
        raise CuraPaintError("Cura paint texture size is invalid.")
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format != "PNG":
                raise CuraPaintError("Cura native paint texture must be PNG.")
            if image.width < 1 or image.height < 1 or image.width * image.height > MAX_TEXTURE_PIXELS:
                raise CuraPaintError("Cura paint texture dimensions exceed the limit.")
            description = image.info.get("Description")
            if not isinstance(description, str) or len(description) > 1024:
                raise CuraPaintError("Cura native paint mapping is missing or oversized.")
            mapping = json.loads(description)
            if not isinstance(mapping, dict) or not mapping or set(mapping) - _MODES:
                raise CuraPaintError("Unknown Cura native paint channels.")
            intervals = []
            for key, value in mapping.items():
                if (not isinstance(value, (list, tuple)) or len(value) != 2
                        or any(type(v) is not int for v in value)
                        or not 0 <= value[0] <= value[1] <= 31):
                    raise CuraPaintError("Invalid Cura native paint bit interval.")
                if key == "extruder" and value[1] - value[0] > 4:
                    raise CuraPaintError("Cura native extruder paint channel is too wide.")
                intervals.append((value[0], value[1]))
            for index, (left, right) in enumerate(intervals):
                for other_left, other_right in intervals[index + 1:]:
                    if max(left, other_left) <= min(right, other_right):
                        raise CuraPaintError("Overlapping Cura native paint intervals.")
            image.load()
            return CuraPaintTexturePreview(
                width=image.width,
                height=image.height,
                mapping={key: tuple(values) for key, values in mapping.items()},
                present_modes=tuple(sorted(mapping)),
            )
    except (OSError, UnidentifiedImageError, json.JSONDecodeError,
            Image.DecompressionBombError) as exc:
        raise CuraPaintError("Malformed Cura native paint texture.") from exc


@dataclass(frozen=True)
class CuraFacePaintSidecars:
    uv: bytes
    png: bytes


def encode_cura_face_paint(binary_stl, *, tool_count, base_tool, by_mode):
    """Encode normalized, zero-based whole-face settings in exact STL order.

    Each supplied channel is a mapping of triangle index to a native integer:
    extruder indices are zero-based, support and seam use 0 (automatic),
    1 (preferred/enforced), 2 (avoided/blocked). An unpainted extruder texel
    uses the model's base tool, never implicit T0. The UV data matches the
    x86_64 little-endian CuraEngine CLI sidecar, including its corner count.
    """
    if (not isinstance(binary_stl, bytes) or len(binary_stl) < _STL_HEADER_BYTES
            or binary_stl[:80].lstrip()[:5].lower() == b"solid"):
        raise CuraPaintError("Cura face paint needs a binary STL with a non-ASCII header.")
    face_count = struct.unpack_from("<I", binary_stl, 80)[0]
    if (not 1 <= face_count <= _MAX_STL_FACES
            or len(binary_stl) != _STL_HEADER_BYTES + _STL_FACE_BYTES * face_count):
        raise CuraPaintError("Cura face paint STL does not match its bounded triangle count.")
    if (type(tool_count) is not int or not 1 <= tool_count <= _MAX_TOOLS
            or type(base_tool) is not int or not 0 <= base_tool < tool_count):
        raise CuraPaintError("Invalid Cura face paint tool configuration.")
    if not isinstance(by_mode, dict) or not by_mode or set(by_mode) - _MODES:
        raise CuraPaintError("Unknown Cura native paint channels.")
    modes = {}
    for mode, faces in by_mode.items():
        limit = tool_count if mode == "extruder" else 3
        if (not isinstance(faces, dict) or not 0 < len(faces) <= face_count
                or any(type(face) is not int or not 0 <= face < face_count
                       or type(value) is not int or not 0 <= value < limit
                       for face, value in faces.items())):
            raise CuraPaintError("Cura paint face index or native value is invalid.")
        modes[mode] = _FACE_BITS[mode]

    # The three UV corners stay strictly inside their own constant-colour
    # tile, so interpolation within one mesh face cannot mix neighbouring
    # faces' settings. CuraEngine addresses PNG pixels from top-left (u,v).
    columns = isqrt(face_count - 1) + 1
    rows = (face_count + columns - 1) // columns
    width, height = columns * _TILE_SIZE, rows * _TILE_SIZE
    default = base_tool if "extruder" in modes else 0
    with Image.new("RGB", (width, height), (0, 0, default)) as image:
        draw = ImageDraw.Draw(image)
        uv = bytearray(struct.pack("<I", face_count * 3))
        for face in range(face_count):
            x, y = face % columns * _TILE_SIZE, face // columns * _TILE_SIZE
            a, b = (x + 1) / width, (y + 1) / height
            uv.extend(_FACE_UV.pack(a, b, (x + 3) / width, b, a, (y + 3) / height))
            pixel = 0
            for mode, bits in modes.items():
                value = by_mode[mode].get(face, base_tool if mode == "extruder" else 0)
                pixel |= value << bits[0]
            if pixel != default:
                draw.rectangle((x, y, x + 3, y + 3), fill=(0, pixel >> 8, pixel & 255))

        info = PngImagePlugin.PngInfo()
        info.add_text("Description", json.dumps(modes, sort_keys=True, separators=(",", ":")))
        output = BytesIO()
        image.save(output, format="PNG", pnginfo=info)
    png = output.getvalue()
    if len(png) > MAX_TEXTURE_BYTES:
        raise CuraPaintError("Cura face paint texture exceeds the sidecar byte budget.")
    return CuraFacePaintSidecars(bytes(uv), png)
