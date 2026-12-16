"""Offline Creality move-bound evidence; not an exception to job admission."""

import hashlib
import math
import re

from .slicer_creality_qualification import is_expanded_creality_version
from .slicer_gcode_bounds import GcodeExtrusionBoundsError, MAX_LINES
from .slicer_resource_budget import gcode_transport_budget, memory_budget

# Do not consume the separator at the end of an axis token. A scanner that
# consumes it skips alternating axes in e.g. G1 X150 Y-1 E9.
_WORD = re.compile(r"([A-Z])([+-]?(?:\d+(?:\.\d*)?|\.\d+))")
_COMMAND = re.compile(r"^([GM])0*(\d+)(?![\d.])")
_OUTSIDE_SAMPLE_MAX = 16
# Exact publisher-supplied resolved start macros. The digest is a
# content check, not merely a model-name check or permission to move a printer.
_REVIEWED_STARTUP = {
    "Creality K2 0.4 nozzle": (
        260, 105, 0.8, "1d30c61d6813335b850e815ef18d5287bab69b64928277903541753ee52d80b0"),
    "Creality K2 Plus 0.4 nozzle": (
        350, 150, 1.2, "b9b619b4aae31c2392be087fd78664fc125a61bc6e0be6aed7c5b4b1f41b4ba0"),
}



def _axes(payload):
    result = {}
    i = 0
    while i < len(payload):
        if payload[i].isspace():
            i += 1
            continue
        match = _WORD.match(payload, i)
        if not match:
            raise GcodeExtrusionBoundsError("Invalid native Creality motion word.")
        axis, raw = match.groups()
        value = float(raw)
        if axis in result or not math.isfinite(value):
            raise GcodeExtrusionBoundsError("Ambiguous native Creality motion word.")
        result[axis] = value
        i = match.end()
    return result


def _arc_xy_envelope(x, y, nx, ny, offsets, *, clockwise):
    """Bound the XY sweep using Klipper's relative I/J centre convention.

    Cardinal extrema are included only if traversed. Both native firmware's
    start radius and its rounded final endpoint are enclosed.
    """
    if "R" in offsets or "K" in offsets or not (offsets.get("I", 0) or offsets.get("J", 0)):
        raise GcodeExtrusionBoundsError("Unsupported native Creality extrusion arc.")
    ix, jy = offsets.get("I", 0), offsets.get("J", 0)
    cx, cy = x + ix, y + jy
    start = (-ix, -jy)
    end = (nx - cx, ny - cy)
    rs, re = math.hypot(*start), math.hypot(*end)
    if (not all(math.isfinite(v) for v in (cx, cy, rs, re))
            or not 0 < rs <= 1_000_000
            or abs(rs - re) > 0.02):
        raise GcodeExtrusionBoundsError("Unverified native Creality arc radius.")
    cross = start[0] * end[1] - start[1] * end[0]
    dot = start[0] * end[0] + start[1] * end[1]
    angle = math.atan2(cross, dot)
    if angle < 0:
        angle += math.tau
    if clockwise:
        angle -= math.tau
    if angle == 0 and (x, y) == (nx, ny):
        angle = math.tau  # Closed I/J arc; clockwise already has a full sweep.
    radius = max(rs, re)
    start_angle = math.atan2(start[1], start[0])
    direction = -1 if angle < 0 else 1
    xs, ys = [x, nx], [y, ny]
    for cardinal, ex, ey in (
        (0, cx + radius, cy), (math.pi / 2, cx, cy + radius),
        (math.pi, cx - radius, cy), (3 * math.pi / 2, cx, cy - radius),
    ):
        if (direction * (cardinal - start_angle)) % math.tau <= abs(angle) + 1e-12:
            xs.append(ex)
            ys.append(ey)
    return min(xs), max(xs), min(ys), max(ys)


def inspect_creality_extrusion_bounds(gcode, *, width, depth, tolerance=0.05):
    """Report strict XY extrusion violations, including the first-layer boundary.

    Reports only bounded coordinate samples, not G-code text. A startup
    classification does not authorise out-of-rectangle priming. Extruding
    arcs using relative I/J centres use the actual directed sweep.
    """
    if (not isinstance(gcode, str) or len(gcode.encode("utf-8")) > gcode_transport_budget()
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       and math.isfinite(v) for v in (width, depth, tolerance))
            or not 1 <= width <= 1000 or not 1 <= depth <= 1000 or not 0 <= tolerance <= 0.1):
        raise GcodeExtrusionBoundsError("Cannot establish trusted native Creality bounds.")
    x = y = e = 0.0
    xy_absolute = e_absolute = True
    xy_arc_plane = True
    before_layer = True
    checked = before = after = 0
    active_model = False
    tower_marker = False
    tower_feature = False
    toolpath_outside_by_role = {"prime_tower": 0, "model": 0, "other": 0}
    samples = []
    line_budget = memory_budget(reserve_bytes=256 * 1024 * 1024, expansion_factor=128)
    limit = MAX_LINES if line_budget is None else min(MAX_LINES, line_budget)
    for number, line in enumerate(gcode.splitlines(), 1):
        if number > limit:
            raise GcodeExtrusionBoundsError("Native Creality bounds evidence exceeds line limit.")
        label = line.strip()
        if label.upper() == ";LAYER_CHANGE":
            before_layer = False
            active_model = tower_marker = tower_feature = False
        elif label.startswith("EXCLUDE_OBJECT_START "):
            before_layer = False
            active_model = True
            tower_feature = False
        elif label.startswith("EXCLUDE_OBJECT_END "):
            active_model = False
        elif label == "; WIPE_TOWER_START":
            tower_marker = True
        elif label == "; WIPE_TOWER_END":
            tower_marker = tower_feature = False
        elif label.startswith((";TYPE:", ";FEATURE:")):
            tower_feature = label.split(":", 1)[1].strip().lower() in {"prime tower", "wipe tower"}
        command = line.partition(";")[0].strip().upper()
        if command.startswith(("G90.1", "G91.1")):
            raise GcodeExtrusionBoundsError("Unsupported native Creality arc centre mode.")
        if not (match := _COMMAND.match(command)):
            continue
        op, raw_number = match.groups()
        if len(raw_number) > 5:
            raise GcodeExtrusionBoundsError("Invalid native Creality command number.")
        code = (op, int(raw_number))
        if code in (("G", 17), ("G", 18), ("G", 19)):
            xy_arc_plane = code == ("G", 17)
            continue
        if code == ("G", 20):
            raise GcodeExtrusionBoundsError("Unsupported native Creality coordinate units.")
        if code in (("G", 90), ("G", 91)):
            xy_absolute = code == ("G", 90)
            continue
        if code in (("M", 82), ("M", 83)):
            e_absolute = code == ("M", 82)
            continue
        if code not in (("G", 0), ("G", 1), ("G", 2), ("G", 3), ("G", 92)):
            continue
        values = _axes(command[match.end():])
        if code == ("G", 92):
            if "X" in values or "Y" in values:
                raise GcodeExtrusionBoundsError("Unsupported native Creality XY origin reset.")
            e = values.get("E", e)
            continue
        nx = (values["X"] + (0 if xy_absolute else x)) if "X" in values else x
        ny = (values["Y"] + (0 if xy_absolute else y)) if "Y" in values else y
        ne = (values["E"] + (0 if e_absolute else e)) if "E" in values else e
        if not all(math.isfinite(v) for v in (nx, ny, ne)):
            raise GcodeExtrusionBoundsError("Non-finite native Creality motion position.")
        moving_arc = code in (("G", 2), ("G", 3))
        if "E" in values and ne > e + 1e-6 and ((nx, ny) != (x, y) or moving_arc):
            xlo, xhi = sorted((x, nx))
            ylo, yhi = sorted((y, ny))
            if moving_arc:
                if not xy_absolute or not xy_arc_plane:
                    raise GcodeExtrusionBoundsError("Unsupported native Creality arc coordinate mode.")
                xlo, xhi, ylo, yhi = _arc_xy_envelope(
                    x, y, nx, ny, values, clockwise=code == ("G", 2))
            checked += 1
            if xlo < -tolerance or ylo < -tolerance or xhi > width + tolerance or yhi > depth + tolerance:
                before += int(before_layer)
                after += int(not before_layer)
                if not before_layer:
                    role = "prime_tower" if tower_marker or tower_feature else ("model" if active_model else "other")
                    toolpath_outside_by_role[role] += 1
                if len(samples) < _OUTSIDE_SAMPLE_MAX:
                    samples.append((number, before_layer, xlo, xhi, ylo, yhi))
        x, y, e = nx, ny, ne
    if not checked:
        raise GcodeExtrusionBoundsError("No native Creality XY extrusion moves found.")
    return {"extrusion_moves_checked": checked, "startup_outside": before,
            "toolpath_outside": after, "outside_samples": tuple(samples),
            "toolpath_outside_by_role": toolpath_outside_by_role}


def matches_reviewed_creality_startup(gcode, report, machine, *, version, width, depth):
    """Match only the exact original K2-family prime signature in offline evidence.

    This identifies the six manufacturer strokes independently of the model
    and tower audit. It deliberately does not mark the full output as safe,
    even if the signature is present.
    """
    if not is_expanded_creality_version(version) or not isinstance(machine, dict):
        return False
    name = machine.get("name")
    if not isinstance(name, str) or name not in _REVIEWED_STARTUP:
        return False
    size, anchor, initial_e, sha = _REVIEWED_STARTUP[name]
    macro = machine.get("machine_start_gcode")
    if (width != size or depth != size or not isinstance(macro, str)
            or hashlib.sha256(macro.encode("utf-8")).hexdigest() != sha
            or report["startup_outside"] != 6):
        return False
    rows = [row for row in report["outside_samples"] if row[1]]
    if len(rows) != 6:
        return False
    first = rows[0][0]
    expected_x = [anchor, anchor + 25, anchor + 30, anchor + 35,
                  anchor + 40, anchor + 45, anchor + 50]
    if rows != [(first + i, True, left, right, -1.0, -1.0)
                for i, (left, right) in enumerate(zip(expected_x, expected_x[1:]))]:
        return False
    # Exact move/setting sequence, independently of comments and spacing.
    lines = gcode.splitlines()
    block = [" ".join(line.partition(";")[0].upper().split())
             for line in lines[first - 4:first + 5]]
    expected = [f"G1 X{anchor} Y-1 F30000", f"G1 E{initial_e} F300",
                "G1 Z0.3 F1200", f"G1 X{anchor + 25} E9 F840"]
    expected.extend(f"G1 X{x} E.3742 F{feed}" for x, feed in
                    zip(expected_x[2:], (1400, 5600, 1400, 5600, 1400)))
    return block == expected
