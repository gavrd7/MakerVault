"""Verify the bounded, application-generated Cura UV/PNG pair in both isolated runtimes."""
from math import isqrt
import struct
import zlib

from .slicer_cura_preview_contract import MAX_CURA_BRUSH_FACES, MAX_CURA_BRUSH_PNG, MAX_CURA_BRUSH_UV


class CuraBrushSidecarError(ValueError):
    pass

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_TILE = 4
_FACE_UV = struct.Struct("<6f")
_ALLOWED_BITS = {
    b'{"extruder":[0,4],"support":[5,6]}': "extruder+support",
    b'{"seam":[7,8],"support":[5,6]}': "seam+support",
    b'{"seam":[7,8]}': "seam", b'{"support":[5,6]}': "support", b'{"extruder":[0,4]}': "extruder",
}
_TEXT_PREFIX = b"Description\0"


def _validate_channel_pixels(pixels, stride, mode, *, decoded=None):
    # Decode only bounded RGB rows. Every texel must use the declared bits
    # and each admitted channel must have at least one non-default value.
    previous = bytearray(stride - 1)
    used = 0
    colour = mode.startswith("extruder")
    mixed = mode == "extruder+support"
    for offset in range(0, len(pixels), stride):
        filter_type = pixels[offset]
        row = pixels[offset + 1:offset + stride]
        if any(row[0::3]) or (colour and any(row[1::3])):
            return False
        current = bytearray(len(row))
        for i, byte in enumerate(row):
            if i % 3 == 0 or (colour and i % 3 == 1):
                continue
            left = current[i - 3] if i >= 3 else 0
            up = previous[i]
            upper_left = previous[i - 3] if i >= 3 else 0
            if filter_type == 0:
                predictor = 0
            elif filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = up
            elif filter_type == 3:
                predictor = (left + up) // 2
            else:
                estimate = left + up - upper_left
                dl, du, dc = abs(estimate - left), abs(estimate - up), abs(estimate - upper_left)
                predictor = left if dl <= du and dl <= dc else up if du <= dc else upper_left
            current[i] = (byte + predictor) & 255
        if colour:
            for blue in current[2::3]:
                tool = blue & 31
                support = blue >> 5
                if tool > 1 or support > (2 if mixed else 0):
                    return False
                used |= tool | (int(bool(support)) << 1)
        else:
            for green, blue in zip(current[1::3], current[2::3]):
                seam = (green << 1) | (blue >> 7)
                support = (blue >> 5) & 3
                if (blue & 31 or seam > (0 if mode == "support" else 2)
                        or support > (0 if mode == "seam" else 2)):
                    return False
                used |= int(bool(seam)) | (int(bool(support)) << 1)
        if decoded is not None:
            decoded.append(current[2::3])
        previous = current
    return used == {"extruder": 1, "seam": 1, "support": 2}.get(mode, 3)


def validate_cura_brush_pair(model, uv, png, *, colour=False, require_single_semantic=False,
                             require_semantic=False, allow_support_companion=False, _support_faces=None):
    """Accept only the fixed atlas format from MakerVault, never a supplied file path."""
    if (not isinstance(model, bytes) or len(model) < 84
            or not isinstance(uv, bytes) or not 4 < len(uv) <= MAX_CURA_BRUSH_UV
            or not isinstance(png, bytes) or not 45 <= len(png) <= MAX_CURA_BRUSH_PNG
            or not png.startswith(_PNG_SIGNATURE)):
        raise CuraBrushSidecarError("Invalid Cura brush sidecar size or format.")
    faces = struct.unpack_from("<I", model, 80)[0]
    if (not 1 <= faces <= MAX_CURA_BRUSH_FACES or len(model) != 84 + 50 * faces
            or len(uv) != 4 + _FACE_UV.size * faces or struct.unpack_from("<I", uv)[0] != faces * 3):
        raise CuraBrushSidecarError("Cura brush sidecars do not match the prepared STL.")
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
            raise CuraBrushSidecarError("Cura brush UV coordinates are not canonical.")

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
            companion = colour and allow_support_companion and mode == "support"
            if (mode is None or (mode.startswith("extruder") != colour and not companion)
                    or (require_single_semantic and mode not in ("seam", "support"))
                    or (require_semantic and mode not in ("seam", "support", "seam+support"))):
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
            if _support_faces is not None and mode != "support":
                break
            decoded = [] if _support_faces is not None else None
            if (len(pixels) == limit and codec.eof and not codec.unconsumed_tail
                    and not codec.unused_data and all(v <= 4 for v in pixels[::stride])
                    and ((_support_faces is None and not companion and not require_single_semantic and not require_semantic and mode not in ("extruder", "extruder+support", "seam+support"))
                         or _validate_channel_pixels(pixels, stride, mode, decoded=decoded))):
                if decoded is not None:
                    # Each tile has one literal value; callers check the aggregate polarity.
                    for face in range(faces):
                        x, y = (face % columns * _TILE, face // columns * _TILE)
                        value = decoded[y][x]
                        if value not in (0, 32, 64) or any(
                                row[x:x + _TILE] != bytes([value]) * _TILE
                                for row in decoded[y:y + _TILE]):
                            raise CuraBrushSidecarError("Cura needs a canonical support paint atlas.")
                        if value:
                            _support_faces.append((face, value))
                return mode
            break
        else:
            break
        cursor = end
    raise CuraBrushSidecarError("Cura brush PNG is not a supported MakerVault atlas for this preview.")


def validate_manual_support_atlas(model, uv, png):
    faces = []
    try:
        validate_cura_brush_pair(model, uv, png, _support_faces=faces)
    except CuraBrushSidecarError as exc:
        raise ValueError("Cura needs manual support enforcers without blockers for this plate.") from exc
    if {bit for _, bit in faces} != {32}:
        raise ValueError("Cura needs manual support enforcers without blockers for this plate.")


SUPPORT_CUTTER_CAPABILITIES = {
    "support": "manual_support_cutter",
    "auto_blocker": "auto_blocker_cutter",
    "auto_enforcer": "auto_enforcer_cutter",
}
AUTOMATIC_CUTTER_MODES = ("auto_blocker", "auto_enforcer")


def validate_support_cutter(model, uv, png, cutter, *, automatic=False, expected_mode=None):
    """Classify the actual signed-scope atlas and check the disjoint cutter.

    STL and cutter are already baked into the same build-plate frame. A
    conservative AABB test deliberately does not infer native support paths
    for a cutter in a painted column. All components repeat this check on
    the same prepared bytes; neither job metadata nor the UI is trusted.
    """
    painted_faces = []
    paint = ("automatic support enforcers or blockers, not both" if automatic
             else "manual support enforcers without blockers")
    try:
        validate_cura_brush_pair(model, uv, png, _support_faces=painted_faces)
    except CuraBrushSidecarError as exc:
        raise ValueError(f"Cura needs {paint} for this cutter.") from exc
    polarities = {bit for _, bit in painted_faces}
    if polarities == {32}:
        mode = "auto_enforcer" if automatic else "support"
    elif automatic and polarities == {64}:
        mode = "auto_blocker"
    else:
        raise ValueError(f"Cura needs {paint} for this cutter.")
    if expected_mode is not None and mode != expected_mode:
        raise ValueError("The Cura support atlas does not match the saved cutter scope.")
    # The shared box is 12 facets and the stock 24-sided cylinder is 96.
    # The app creates the selected primitive; the worker repeats the bounds check
    # over every facet. Other shape families are not qualified in this scope.
    faces = struct.unpack_from("<I", cutter, 80)[0] if len(cutter) >= 84 else 0
    if faces not in (12, 96) or len(cutter) != 84 + faces * 50:
        raise ValueError("Cura support paint needs one negative box or cylinder.")
    from math import isfinite

    def vertices(data, index):
        return struct.unpack_from("<9f", data, 84 + index * 50 + 12)

    coords = [vertices(cutter, index) for index in range(faces)]
    xs = [x for triangle in coords for x in triangle[::3]]
    ys = [y for triangle in coords for y in triangle[1::3]]
    if not all(map(isfinite, (*xs, *ys))):
        raise ValueError("Cura cutter placement is invalid.")
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    for index, _ in painted_faces:
        triangle = vertices(model, index)
        x, y = triangle[::3], triangle[1::3]
        if (not all(map(isfinite, (*x, *y))) or
                not (max(x) < min_x or min(x) > max_x or max(y) < min_y or min(y) > max_y)):
            raise ValueError("Move the Cura negative cutter clear of the painted support area, including below it.")
    return mode
