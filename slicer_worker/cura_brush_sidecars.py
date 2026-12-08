"""Verify the bounded, application-generated Cura UV/PNG pair before native use."""
from math import isqrt
import struct
import zlib

from backend.core.slicer_cura_preview_contract import MAX_CURA_BRUSH_PNG, MAX_CURA_BRUSH_UV
from .runner import WorkerError

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_TILE = 4
_FACE_UV = struct.Struct("<6f")
_ALLOWED_BITS = {b'{"seam":[7,8]}': "seam", b'{"support":[5,6]}': "support"}
_TEXT_PREFIX = b"Description\0"


def validate_cura_brush_pair(model, uv, png):
    """Accept only the fixed atlas format from MakerVault, never a supplied file path."""
    if (not isinstance(model, bytes) or len(model) < 84
            or not isinstance(uv, bytes) or not 4 < len(uv) <= MAX_CURA_BRUSH_UV
            or not isinstance(png, bytes) or not 45 <= len(png) <= MAX_CURA_BRUSH_PNG
            or not png.startswith(_PNG_SIGNATURE)):
        raise WorkerError("Invalid Cura brush sidecar size or format.")
    faces = struct.unpack_from("<I", model, 80)[0]
    if (not 1 <= faces <= 100_000 or len(model) != 84 + 50 * faces
            or len(uv) != 4 + _FACE_UV.size * faces or struct.unpack_from("<I", uv)[0] != faces * 3):
        raise WorkerError("Cura brush sidecars do not match the prepared STL.")
    columns = isqrt(faces - 1) + 1
    rows = (faces + columns - 1) // columns
    width, height = columns * _TILE, rows * _TILE
    # Accept only canonical per-facet UV coordinates. No NaN, cross-tile
    # sampling or UV count from an untrusted file can make it to CuraEngine.
    for face in range(faces):
        x, y = face % columns * _TILE, face // columns * _TILE
        a, b = (x + 1) / width, (y + 1) / height
        expected = _FACE_UV.pack(a, b, (x + 3) / width, b, a, (y + 3) / height)
        start = 4 + face * _FACE_UV.size
        if uv[start:start + _FACE_UV.size] != expected:
            raise WorkerError("Cura brush UV coordinates are not canonical.")

    cursor, mode, idat, header = 8, None, [], False
    for _ in range(128):
        if cursor + 12 > len(png):
            break
        size, tag = struct.unpack_from(">I4s", png, cursor)
        end = cursor + 12 + size
        if end > len(png):
            break
        data = png[cursor + 8:end - 4]
        if zlib.crc32(png[cursor + 4:end - 4]) != struct.unpack_from(">I", png, end - 4)[0]:
            break
        if tag == b"IHDR" and not header and cursor == 8:
            if data != struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0):
                break
            header = True
        elif tag == b"tEXt" and header and mode is None and not idat and data.startswith(_TEXT_PREFIX):
            mode = _ALLOWED_BITS.get(data[len(_TEXT_PREFIX):])
            if mode is None:
                break
        elif tag == b"IDAT" and mode and data:
            idat.append(data)
        elif tag == b"IEND" and mode and idat and not data and end == len(png):
            stride = 1 + 3 * width
            limit = height * stride
            codec = zlib.decompressobj()
            try:
                pixels = codec.decompress(b"".join(idat), limit + 1)
            except zlib.error:
                break
            if (len(pixels) == limit and codec.eof and not codec.unconsumed_tail
                    and not codec.unused_data and all(v <= 4 for v in pixels[::stride])):
                return mode
            break
        else:
            break
        cursor = end
    raise WorkerError("Cura brush PNG must be a bounded MakerVault seam or support atlas.")
