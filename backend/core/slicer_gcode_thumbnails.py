"""Safe, shared PNG G-code thumbnail fallback for all slicer engines.

Never changes motion commands. Native slicer thumbnails are left untouched.
The fallback visualises deposited G-code paths (not the editable STL mesh).
"""
import base64
from io import BytesIO
import math
import re

from PIL import Image

from .slicer_cura_gcode_metadata import CuraGcodeHeader

THUMBNAIL = re.compile(rb"(?im)^;\s*(?:thumbnail(?:_[A-Z]+)?|png|jpg)\s+begin\b")
FILAMENT_COLOURS = re.compile(r"^;\s*filament_colou?r\s*[:=]\s*(.+)$", re.I)
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
AXIS = re.compile(r"([XYZE])\s*(" + NUMBER + r")", re.I)
TOOL = re.compile(r"^T(\d{1,3})\s*(?:;.*)?$", re.I)
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
FEATURE = re.compile(r"^;\s*TYPE:\s*(.+)$", re.I)
CURA_LAYER = re.compile(r"^;\s*LAYER:\s*-?\d+$", re.I)
NON_MODEL_FEATURES = frozenset({"custom", "skirt/brim", "wipe tower", "prime tower"})
MAX_LINES = 1_000_000
MAX_SEGMENTS = 180_000
MAX_RENDER_SEGMENTS = 180_000
SIZES = (96, 300)


def _rgb(colour):
    if not HEX.fullmatch(colour):
        return (115, 182, 226)
    return tuple(int(colour[pos:pos + 2], 16) for pos in (1, 3, 5))


def _paths(gcode):
    """Sample positive planar extrusion, excluding tagged prime/purge towers.

    Only explicit movement commands are interpreted. Relative XY/Z motion and
    ambiguous extrusion state are ignored, rather than fabricating geometry.
    """
    x = y = z = e = 0.0
    absolute_xy = True
    absolute_e = True
    current_tool = 0
    colours = []
    tagged_objects = "EXCLUDE_OBJECT_START" in gcode
    in_object = False
    feature = None
    cura_header = CuraGcodeHeader()
    cura_layer = False
    segments = []
    observed = 0
    stride = 1
    for number, raw in enumerate(gcode.splitlines()):
        if number >= MAX_LINES:
            break
        if cura_header.active:
            cura_header.feed(raw)
        line = raw.strip()
        if not line:
            continue
        if line.startswith(";"):
            if cura_header.cura and not cura_layer and CURA_LAYER.fullmatch(line):
                cura_layer = True
            feature_match = FEATURE.match(line)
            if feature_match:
                feature = feature_match.group(1).strip().lower()
            match = FILAMENT_COLOURS.match(line)
            if match and not colours:
                colours = [value.strip().strip('"') for value in match.group(1).split(";")]
            continue
        command = line.split(";", 1)[0].strip()
        upper = command.upper()
        if upper.startswith("EXCLUDE_OBJECT_START "):
            in_object = True
            continue
        if upper.startswith("EXCLUDE_OBJECT_END "):
            in_object = False
            continue
        selection = TOOL.fullmatch(command)
        if selection:
            current_tool = int(selection.group(1))
            continue
        code = upper.split(None, 1)[0]
        if code == "G90":
            absolute_xy = True
        elif code == "G91":
            absolute_xy = False
        elif code == "M82":
            absolute_e = True
        elif code == "M83":
            absolute_e = False
        elif code == "G92":
            params = dict((name.upper(), float(value)) for name, value in AXIS.findall(upper[3:]))
            x, y, z, e = (params.get("X", x), params.get("Y", y),
                          params.get("Z", z), params.get("E", e))
        elif code in {"G0", "G00", "G1", "G01"}:
            params = dict((name.upper(), float(value)) for name, value in AXIS.findall(upper[len(code):]))
            nx = params.get("X", x)
            ny = params.get("Y", y)
            nz = params.get("Z", z)
            if not absolute_xy:
                nx, ny, nz = (x + params.get("X", 0), y + params.get("Y", 0),
                              z + params.get("Z", 0))
            ne = params.get("E", e)
            extruded = (ne - e) if absolute_e else params.get("E", 0)
            if all(math.isfinite(val) for val in (x, y, z, nx, ny, nz, extruded)):
                if (absolute_xy and 0.000001 < extruded < 10000 and
                        all(abs(value) <= 10000 for value in (x, y, z, nx, ny, nz)) and
                        ("X" in params or "Y" in params) and
                        (not tagged_objects or in_object) and
                        # The printer still runs the profile's start script,
                        # but untyped Cura extrusion before its first native
                        # layer is not part of the thumbnail.
                        (not cura_header.cura or cura_layer) and
                        feature not in NON_MODEL_FEATURES and
                        abs(nx - x) + abs(ny - y) > 0.001):
                    observed += 1
                    if observed % stride == 0:
                        segments.append((x, y, nx, ny, nz, current_tool))
                    if len(segments) >= MAX_SEGMENTS:
                        # Re-sample the accumulated history and continue
                        # collecting across later layers. A hard first-N cap
                        # otherwise produces thumbnails missing their tops.
                        segments = segments[::2]
                        stride *= 2
            x, y, z = nx, ny, nz
            if "E" in params and absolute_e:
                e = ne
    if not segments:
        return [], []
    # Stable, deterministic overview of the complete toolpath.
    render_stride = max(1, math.ceil(len(segments) / MAX_RENDER_SEGMENTS))
    return segments[::render_stride], colours


def _render_png(segments, colours, size):
    """Render a transparent, supersampled isometric preview of deposited paths.

    The printer gets the original requested pixel dimensions. Drawing at a
    higher resolution first improves curved edges and thin mechanical details,
    especially on the 96-pixel file-browser preview. No bed/background pixels
    are baked in: the printer UI supplies its own background.
    """
    projected = []
    for x1, y1, x2, y2, z, tool in segments:
        projected.append(((x1 - y1) * 0.866, (x1 + y1) * 0.44 - z * 1.4,
                          (x2 - y2) * 0.866, (x2 + y2) * 0.44 - z * 1.4,
                          tool, z))
    minx = min(min(p[0], p[2]) for p in projected)
    maxx = max(max(p[0], p[2]) for p in projected)
    miny = min(min(p[1], p[3]) for p in projected)
    maxy = max(max(p[1], p[3]) for p in projected)
    # Size-independent framing avoids clipping tall or very flat parts.
    scale = (size * 0.84) / max(maxx - minx, maxy - miny, 0.01)
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2

    supersample = 3 if size <= 96 else 2
    canvas_size = size * supersample
    # Rasterise opaque rounded deposition capsules with per-pixel depth.
    # Work is bounded by the sampled toolpath and fixed image dimensions.
    from array import array
    depth_buffer = array("f", [float("-inf")]) * (canvas_size * canvas_size)
    pixels = bytearray(canvas_size * canvas_size * 4)
    radius = max(0.9, 0.25 * scale * supersample)
    radius = min(radius, 5.0)
    factor = scale * supersample
    for x1, y1, x2, y2, tool, z in projected:
        ax = canvas_size / 2 + (x1 - cx) * factor
        ay = canvas_size / 2 + (y1 - cy) * factor
        bx = canvas_size / 2 + (x2 - cx) * factor
        by = canvas_size / 2 + (y2 - cy) * factor
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        # Depth is interpolated along the entire bead, not its midpoint.
        # Camera above the bed sees the low X+Y side of the object.
        da = (-((y1 + z * 1.4) / 0.44) + z * (0.88 / 1.4)) * factor
        db = (-((y2 + z * 1.4) / 0.44) + z * (0.88 / 1.4)) * factor
        colour = _rgb(colours[tool]) if tool < len(colours) else _rgb("")
        steps = max(1, math.ceil(math.sqrt(length2) / max(radius, 1)))
        for step in range(steps):
            t0, t1 = step / steps, (step + 1) / steps
            lx, ly = ax + dx * t0, ay + dy * t0
            rx, ry = ax + dx * t1, ay + dy * t1
            for py in range(max(0, int(min(ly, ry) - radius)),
                            min(canvas_size, math.ceil(max(ly, ry) + radius) + 1)):
                for px in range(max(0, int(min(lx, rx) - radius)),
                                min(canvas_size, math.ceil(max(lx, rx) + radius) + 1)):
                    t = min(1., max(0., ((px-ax)*dx + (py-ay)*dy) / length2)) if length2 else 0.
                    ox, oy = px - ax - t*dx, py - ay - t*dy
                    rr = (ox*ox + oy*oy) / (radius*radius)
                    if rr > 1:
                        continue
                    front = math.sqrt(1-rr)
                    value = da + (db-da)*t + radius*front
                    index = py*canvas_size + px
                    if value <= depth_buffer[index]:
                        continue
                    depth_buffer[index] = value
                    light = max(0.45, min(1., 0.72 + 0.22*front - 0.13*oy/radius))
                    pixels[index*4:index*4+4] = bytes((*(
                        round(c*light) for c in colour), 255))
    im = Image.frombytes("RGBA", (canvas_size, canvas_size), bytes(pixels))
    im = im.resize((size, size), Image.Resampling.LANCZOS)
    output = BytesIO()
    im.save(output, format="PNG", optimize=True)
    return output.getvalue()

# Match only complete, bounded comment blocks. Do not strip unknown vendor
# formats or incomplete blocks because that could affect printer-side parsing.
NATIVE_BLOCK = re.compile(
    rb"(?im)^;\s*(thumbnail(?:_(?:PNG|JPG|QOI))?|png|jpg)\s+begin\s+"
    rb"(\d{1,4})x(\d{1,4})\s+(\d{1,9})\s*\r?\n"
    rb"((?:;[^\r\n]*\r?\n){1,70000})"
    rb"^;\s*\1\s+end[^\r\n]*\r?\n")


def _native_thumbnail_replacement(raw):
    """Return stripped bytes only if *all* recognized thumbnails are corrupt.

    Existing good native output takes priority over generated geometry. QOI
    thumbnails are deliberately opaque because Pillow doesn't decode QOI.
    """
    if not THUMBNAIL.search(raw):
        return raw
    blocks = list(NATIVE_BLOCK.finditer(raw))
    if not blocks:
        return raw
    import base64 as _base64
    for block in blocks:
        kind, width, height, declared, body = block.groups()
        if b"QOI" in kind.upper():
            return raw
        width, height, declared = int(width), int(height), int(declared)
        if not (1 <= width <= 4096 and 1 <= height <= 4096
                and 10 <= declared <= 3_000_000):
            continue
        data = b"".join(line.lstrip(b"; ").strip()
                        for line in body.splitlines())
        if len(data) != declared:
            continue
        try:
            payload = _base64.b64decode(data, validate=True)
            if len(payload) > 2_250_000:
                continue
            with Image.open(BytesIO(payload)) as image:
                if image.size == (width, height) and image.format in ("PNG", "JPEG"):
                    image.verify()
                    return raw
        except (ValueError, OSError, Image.DecompressionBombError):
            pass
    # A recognized but corrupt native image must not block a correct mesh
    # thumbnail. Remove comments only, preserving all printer commands.
    for block in reversed(blocks):
        raw = raw[:block.start()] + raw[block.end():]
    return raw


def add_gcode_thumbnails(raw, *, mesh_pngs=None, allow_path_fallback=True):
    """Return (updated_bytes, sizes), preserving all printer commands exactly.

    Refuse binary/invalid text, unsupported G-code, already-thumbnailed files,
    and inputs for which no deposition could be visualised.
    """
    if not isinstance(raw, bytes) or not raw or b"\x00" in raw:
        return raw, ()
    if THUMBNAIL.search(raw):
        # Preserve good or unrecognised native formats. Only repair clearly
        # identified corrupt blocks when prepared source geometry is present.
        if not mesh_pngs:
            return raw, ()
        repaired = _native_thumbnail_replacement(raw)
        if repaired == raw:
            return raw, ()
        raw = repaired
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw, ()
    if not mesh_pngs:
        if not allow_path_fallback:
            return raw, ()
        segments, colours = _paths(text)
        if not segments:
            return raw, ()
    blocks = []
    for size in SIZES:
        data = base64.b64encode(mesh_pngs[size] if mesh_pngs else _render_png(segments, colours, size)).decode("ascii")
        lines = [data[index:index + 76] for index in range(0, len(data), 76)]
        blocks.append(("; thumbnail begin %dx%d %d\n" % (size, size, len(data))
                       + "".join("; " + line + "\n" for line in lines)
                       + "; thumbnail end\n").encode("ascii"))
    payload = b"\n" + b"\n".join(blocks) + b"\n"
    # Preserve the Creality HEAD_BLOCK_START at the beginning of the file,
    # inserting *after* its header instead of before it.
    match = re.search(rb"(?m)^; HEADER_BLOCK_END\r?\n", raw[:16_384])
    if match:
        return raw[:match.end()] + payload + raw[match.end():], SIZES
    return payload + raw, SIZES
