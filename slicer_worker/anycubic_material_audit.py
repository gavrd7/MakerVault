"""Strict offline source-local four-tool Kobra X G-code acceptance.

Only for a fixed, separated native test plate. Positive XY extrusion by
T0-T3 must occur at the corresponding source model footprint. This makes no
claims about ACE feeder IDs, colour accuracy or physical printer submission.
"""
import re
import math

from .runner import WorkerError

TOOL = re.compile(r"^T([0-9]{1,2})(?:\s|$)", re.I)
MOVE = re.compile(r"^G0?[01](?:\s|$)", re.I)
AXIS = re.compile(r"(?<!\S)([XYE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
FOOTPRINTS = ((54.0, 76.0), (94.0, 116.0),
              (134.0, 156.0), (174.0, 196.0))


def audit_kobra_x_four_object_deposition(raw, *, min_moves=5, grid_rows=1, tool_count=None):
    """Require each fixture model's nozzle moves to use its expected tool."""
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024
            or type(min_moves) is not int or not 1 <= min_moves <= 1000
            or type(grid_rows) is not int or grid_rows not in (1, 2, 3, 4)):
        raise WorkerError("Invalid bounded Anycubic four-object G-code.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise WorkerError("Anycubic material G-code is not valid UTF-8.") from None
    if len(lines) > 1_500_000:
        raise WorkerError("Anycubic material G-code has too many lines.")
    tool = None
    absolute_xyz = True
    absolute_e = True
    coords = {"X": 0.0, "Y": 0.0}
    prior_e = {}
    total = 4 * grid_rows if tool_count is None else tool_count
    if type(total) is not int or not 1 <= total <= 4 * grid_rows:
        raise WorkerError("Invalid Anycubic fixture virtual tool count.")
    hits = [0] * total
    incorrect = [0] * total
    for rawline in lines:
        line = rawline.partition(";")[0].strip().upper()
        if not line:
            continue
        selected = TOOL.fullmatch(line)
        if selected:
            tool = int(selected.group(1))
            continue
        instruction = line.split(None, 1)[0]
        if instruction == "G90":
            absolute_xyz = True
        elif instruction == "G91":
            absolute_xyz = False
        elif instruction == "M82":
            absolute_e = True
        elif instruction == "M83":
            absolute_e = False
        elif instruction in {"G0", "G00", "G1", "G01", "G92"}:
            values = {name: float(value) for name, value in AXIS.findall(line)}
            if instruction == "G92":
                for name in ("X", "Y"):
                    if name in values:
                        coords[name] = values[name]
                if "E" in values and tool is not None:
                    prior_e[tool] = values["E"]
                continue
            if "X" not in values and "Y" not in values:
                if "E" in values and tool is not None and absolute_e:
                    prior_e[tool] = values["E"]
                continue
            before = (coords["X"], coords["Y"])
            if "X" in values:
                coords["X"] = values["X"] if absolute_xyz else coords["X"] + values["X"]
            if "Y" in values:
                coords["Y"] = values["Y"] if absolute_xyz else coords["Y"] + values["Y"]
            if tool is None or "E" not in values:
                continue
            previous = prior_e.get(tool, 0.0)
            amount = values["E"]
            if absolute_e:
                prior_e[tool] = amount
            depositing = (amount > previous + 1e-6 if absolute_e else amount > 1e-6)
            if not depositing or before == (coords["X"], coords["Y"]):
                continue
            for row in range(grid_rows):
                for column, (lower, upper) in enumerate(FOOTPRINTS):
                    index = row * 4 + column
                    if (index < total and lower <= coords["X"] <= upper and
                            (100, 160, 220, 40)[row] - 10 <= coords["Y"] <= (100, 160, 220, 40)[row] + 10):
                        if tool == index:
                            hits[index] += 1
                        else:
                            incorrect[index] += 1
                        break
    if min(hits) < min_moves or any(incorrect):
        raise WorkerError("Kobra X native model footprints lack correct, exclusive virtual-tool extrusion.")
    return {
        "model_tool_positive_moves": tuple(hits),
        "incorrect_tool_moves": tuple(incorrect),
        "hardware_mapping_verified": False,
    }


def deposited_segments(raw):
    """Yield actual linear positive-extrusion segments, including Z, not comments."""
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024:
        raise WorkerError("Invalid Anycubic fixture G-code.")
    axes = re.compile(r"(?<!\S)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
    position = dict.fromkeys("XYZ", 0.0)
    absolute_xyz = absolute_e = True
    e = 0.0
    for line in raw.decode("utf-8").splitlines():
        code = line.partition(";")[0].strip().upper()
        op = code.split(None, 1)[0] if code else ""
        if op == "G90":
            absolute_xyz = True
        elif op == "G91":
            absolute_xyz = False
        elif op == "M82":
            absolute_e = True
        elif op == "M83":
            absolute_e = False
        elif op in ("G92", "G0", "G00", "G1", "G01"):
            vals = {k: float(v) for k, v in axes.findall(code)}
            before = tuple(position[k] for k in "XYZ")
            for k in "XYZ":
                if k in vals:
                    position[k] = vals[k] if absolute_xyz or op == "G92" else position[k] + vals[k]
            delta = 0.0
            if "E" in vals:
                delta = vals["E"] - e if absolute_e else vals["E"]
                e = vals["E"] if absolute_e or op == "G92" else e + vals["E"]
            after = tuple(position[k] for k in "XYZ")
            if op != "G92" and delta > 1e-6 and before[:2] != after[:2]:
                yield before, after, delta


def audit_variable_layer_cube(raw, *, x_offset=0, reversed_bands=False):
    """Measure deposited layer spacings inside the 20mm fixture, not Z hops."""
    levels = sorted({round(b[2], 4) for a, b, _ in deposited_segments(raw)
                     if abs(a[2]-b[2]) < 1e-5
                     and all(65 + x_offset <= p[0] <= 85 + x_offset and 100 <= p[1] <= 120 for p in (a,b))
                     and 0 < b[2] <= 20.01})
    lower = [round(b-a, 3) for a,b in zip(levels,levels[1:]) if 1 <= a < b <= 8.5]
    upper = [round(b-a, 3) for a,b in zip(levels,levels[1:]) if 10 <= a < b <= 19.5]
    report = {"deposited_levels": len(levels), "lower_0.10": lower.count(.1),
              "upper_0.30": upper.count(.3), "lower_total": len(lower), "upper_total": len(upper)}
    expected_lower, expected_upper = (.3, .1) if reversed_bands else (.1, .3)
    report["expected_lower"] = expected_lower
    report["expected_upper"] = expected_upper
    if len(lower)<20 or len(upper)<10 or lower.count(expected_lower)<.8*len(lower) or upper.count(expected_upper)<.8*len(upper):
        raise WorkerError("Anycubic deposited layer bands differ from requested heights: "+str(report))
    return report


def audit_region_cube(raw, *, negative, contained=False):
    """Count extrusion in the native fixture's actual cutter volume.

    The contained painted-negative diagnostic deliberately leaves a solid
    2 mm top/bottom cap. Those layers MUST print and cannot be counted as
    failed cutout material merely because their XY coordinates overlap the
    cutter. The original through-cut (uncontained) audit is unchanged.
    """
    import math
    inside = outside = 0.0
    for a,b,_ in deposited_segments(raw):
        if not 1 <= b[2] <= 19 or abs(a[2]-b[2]) > 1e-5:
            continue
        if all(65 <= p[0] <= 85 and 100 <= p[1] <= 120 for p in (a,b)):
            length = math.dist(a[:2],b[:2])
            outside += length
            # Clip each segment to the interior, so a line traversing the
            # hole is not missed merely because its endpoints are outside.
            lo, hi = 0.0, 1.0
            for axis, low, high in ((0,72,78),(1,107,113)):
                d = b[axis]-a[axis]
                if abs(d)<1e-9:
                    if not low <= a[axis] <= high:
                        lo,hi=1,0
                        break
                else:
                    t,u=sorted(((low-a[axis])/d,(high-a[axis])/d))
                    lo,hi=max(lo,t),min(hi,u)
            # Contained source volume spans Z=2..18. Sample well inside
            # its vertical walls, excluding top/bottom caps and interface
            # deposition which are legitimately solid in the source model.
            if not contained or 2.25 <= b[2] <= 17.75:
                inside += max(0,hi-lo)*length
    if type(contained) is not bool:
        raise WorkerError("Invalid Anycubic regional cutter geometry mode.")
    if outside < 100 or (negative and inside > 0.1):
        raise WorkerError("Anycubic region deposition did not satisfy fixture geometry.")
    return {"interior_mm":round(inside,3),"model_mm":round(outside,3)}


def audit_wipe_tower_footprint(raw, *, x, y, radius=25):
    """Measure deposited extrusion near a requested native wipe-tower position.

    The reference Kobra X tetrahedra occupy Y=90..110; neither test tower
    target (Y=30 or Y=210) overlaps a printable model. This checks deposited
    geometry, not G-code comments, T commands, or a source preset value.
    """
    import math
    if not (0 <= x <= 260 and 0 <= y <= 260 and 10 <= radius <= 35):
        raise WorkerError("Invalid Anycubic tower audit target.")
    moves = 0
    length = 0.0
    positive_e = 0.0
    z_levels = set()
    for before, after, delta in deposited_segments(raw):
        if (1 < after[2] < 20 and abs(before[2] - after[2]) < 1e-5
                and x-radius <= before[0] <= x+radius
                and y-radius <= before[1] <= y+radius
                and x-radius <= after[0] <= x+radius
                and y-radius <= after[1] <= y+radius):
            moves += 1
            length += math.dist(before[:2], after[:2])
            positive_e += delta
            z_levels.add(round(after[2], 2))
    return {"positive_moves": moves, "extrusion_length_mm": round(length, 2),
            "deposited_layers": len(z_levels),
            "tower_positive_e_mm": round(positive_e, 3)}


def audit_stationary_flush_extrusion(raw):
    """Quantify positive E-only commands, commonly used by purge macros.

    This complements tower XY deposition; it never interprets machine macros
    as verified physical flush paths. The tool-change and extrusion totals
    are strictly offline evidence from bounded, unchanged native G-code.
    """
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024:
        raise WorkerError("Invalid native flushing fixture G-code.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise WorkerError("Invalid native flushing G-code encoding.") from None
    if len(lines) > 1_500_000:
        raise WorkerError("Native flushing G-code exceeds audit line limit.")
    axes = re.compile(r"(?<!\S)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
    relative_e = False
    prev_e = 0.0
    tool = None
    totals = {}
    stationary_commands = 0
    changes = 0
    for line in lines:
        code = line.partition(";")[0].strip().upper()
        if not code:
            continue
        selected = TOOL.fullmatch(code)
        if selected:
            next_tool = int(selected.group(1))
            if tool is not None and next_tool != tool:
                changes += 1
            tool = next_tool
            continue
        op = code.split(None,1)[0]
        if op == "M82":
            relative_e = False
        elif op == "M83":
            relative_e = True
        elif op in ("G92", "G0", "G00", "G1", "G01"):
            coords = {axis:float(value) for axis,value in axes.findall(code)}
            if "E" not in coords:
                continue
            amount = coords["E"]
            if op == "G92":
                prev_e = amount
                continue
            diff = amount if relative_e else amount-prev_e
            prev_e = amount if not relative_e else prev_e + amount
            if ("X" not in coords and "Y" not in coords
                    and 0 < diff < 10000):
                stationary_commands += 1
                totals[tool] = totals.get(tool,0.0)+diff
    return {
        "stationary_positive_e_mm": round(sum(totals.values()),3),
        "stationary_positive_e_commands": stationary_commands,
        "toolchanges": changes,
        "per_tool_mm": {str(k):round(v,3) for k,v in sorted(
            totals.items(), key=lambda pair:str(pair[0]))},
    }


def audit_four_colour_painted_cube(raw, *, min_moves=10):
    """Require T0–T3 to deposit within the source cube, not merely the tower.

    This verifies actual logical-tool presence and local deposition, not face
    boundary accuracy or the physical feeder mapping. The fixed fixture cube
    occupies X=65..85, Y=100..120, Z=0..20.
    """
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024
            or type(min_moves) is not int or not 1 <= min_moves <= 1000):
        raise WorkerError("Invalid four-colour Anycubic native G-code.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise WorkerError("Anycubic four-colour output is not UTF-8.") from exc
    if len(lines) > 1_500_000:
        raise WorkerError("Anycubic four-colour output exceeds line limit.")
    active = None
    absolute_xy = absolute_e = True
    x = y = 0.0
    last_e = {}
    hits = {tool: 0 for tool in range(4)}
    unexpected_model_tool_moves = 0
    for rawline in lines:
        code = rawline.partition(";")[0].strip().upper()
        selected = TOOL.fullmatch(code)
        if selected:
            active = int(selected.group(1))
            continue
        command = code.split(None, 1)[0] if code else ""
        if command == "G90":
            absolute_xy = True
        elif command == "G91":
            absolute_xy = False
        elif command == "M82":
            absolute_e = True
        elif command == "M83":
            absolute_e = False
        elif command in ("G92", "G0", "G00", "G1", "G01"):
            axes = {name: float(value) for name, value in AXIS.findall(code)}
            if any(not math.isfinite(value) for value in axes.values()):
                raise WorkerError("Anycubic four-colour coordinates are invalid.")
            if command == "G92":
                x, y = axes.get("X", x), axes.get("Y", y)
                if "E" in axes and active is not None:
                    last_e[active] = axes["E"]
                continue
            before_x, before_y = x, y
            if "X" in axes:
                x = axes["X"] if absolute_xy else x + axes["X"]
            if "Y" in axes:
                y = axes["Y"] if absolute_xy else y + axes["Y"]
            if active is None or "E" not in axes:
                continue
            extrusion = axes["E"]
            previous = last_e.get(active, 0.0)
            if absolute_e:
                last_e[active] = extrusion
            delta = extrusion - previous if absolute_e else extrusion
            if (0 < delta < 1000
                    and abs(x-before_x) + abs(y-before_y) >= 0.01
                    and all(65 <= px <= 85 for px in (x, before_x))
                    and all(100 <= py <= 120 for py in (y, before_y))):
                if active in hits:
                    hits[active] += 1
                else:
                    # A surprise T4/T5+ inside the model is not harmless:
                    # correct T0..T3 extrusion does not erase a fifth material.
                    unexpected_model_tool_moves += 1
    if unexpected_model_tool_moves:
        raise WorkerError(
            "Anycubic native four-colour output contains an unexpected model material.")
    if any(moves < min_moves for moves in hits.values()):
        raise WorkerError(
            "Anycubic native four-colour G-code lacks all four source-local deposits.")
    return {"source_cube_positive_xy_moves_by_tool": hits,
            "physical_ace_mapping_verified": False,
            "facet_boundary_quality_verified": False}

def audit_multi_painted_cubes(raw, *, min_moves=10, exclude_support_paths=False):
    """Require each model's own colours on deposited non-support toolpaths.

    In the independent two-model support experiment, Orca may assign the
    support material from a *different* tool to a painted model. Those
    tagged support paths must be measured by the support-specific spatial
    auditor, not counted as a wrong wall colour. Strict default behaviour
    for previously validated colour-only fixtures remains unchanged.
    """
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024
            or type(min_moves) is not int or not 1 <= min_moves <= 1000
            or type(exclude_support_paths) is not bool):
        raise WorkerError("Invalid native multi-painted fixture.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise WorkerError("Invalid native multi-painted G-code encoding.") from exc
    if len(lines) > 1_500_000:
        raise WorkerError("Native multi-painted G-code exceeds line limit.")
    active = None
    absolute_xy = absolute_e = True
    x = y = e = 0.0
    role = ""
    hits = [{0: 0, 1: 0}, {2: 0, 3: 0}]
    for line in lines:
        unmarked, _, note = line.partition(";")
        if exclude_support_paths:
            note = note.strip().lower()
            if note.startswith(("feature:", "type:")):
                role = note.partition(":")[2].strip()
        code = unmarked.strip().upper()
        selected = TOOL.fullmatch(code)
        if selected:
            active = int(selected.group(1))
            continue
        op = code.split(None, 1)[0] if code else ""
        if op == "G90":
            absolute_xy = True
        elif op == "G91":
            absolute_xy = False
        elif op == "M82":
            absolute_e = True
        elif op == "M83":
            absolute_e = False
        elif op in ("G92", "G0", "G00", "G1", "G01"):
            vals = {key: float(value) for key, value in AXIS.findall(code)}
            if any(not math.isfinite(v) for v in vals.values()):
                raise WorkerError("Invalid native multi-painted coordinates.")
            before = (x, y)
            if "X" in vals:
                x = vals["X"] if absolute_xy or op == "G92" else x + vals["X"]
            if "Y" in vals:
                y = vals["Y"] if absolute_xy or op == "G92" else y + vals["Y"]
            delta = 0.0
            if "E" in vals:
                delta = vals["E"] - e if absolute_e else vals["E"]
                e = vals["E"] if absolute_e or op == "G92" else e + vals["E"]
            if op == "G92" or not 0 < delta < 1000 or math.dist(before, (x,y)) < .01:
                continue
            if exclude_support_paths and "support" in role:
                # Support colour ownership is independently checked by
                # the support-specific A/B below the painted underside.
                continue
            for i, (lo, hi) in enumerate(((65,85),(155,175))):
                if all(lo <= px <= hi and 100 <= py <= 120 for px,py in (before,(x,y))):
                    if active not in hits[i]:
                        raise WorkerError("Unexpected logical material in painted model footprint.")
                    hits[i][active] += 1
    if any(count < min_moves for group in hits for count in group.values()):
        raise WorkerError("Missing native painted model-local material deposition.")
    return {"model_tool_positive_moves": hits, "physical_ace_mapping_verified": False}


def audit_anycubic_cube_seam_starts(raw):
    """Research-only source-local external-wall seam starts by deposited layer.

    Counts the actual start of the first positive-E outer wall stroke, not
    facet tags, G-code size, travel moves or purge tower extrusion.
    Never promotes seam blocker approval without a comparative native A/B.
    """
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024:
        raise WorkerError("Invalid Anycubic seam research G-code.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise WorkerError("Invalid Anycubic seam research encoding.") from exc
    if len(lines) > 1_500_000:
        raise WorkerError("Anycubic seam research G-code exceeds line limit.")
    xyz = {"X": 0.0, "Y": 0.0, "Z": 0.0}
    e = 0.0
    absolute_xyz = absolute_e = True
    role = ""
    starts = {}
    axes = re.compile(r"(?<!\S)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
    for rawline in lines:
        instruction, _, comment = rawline.partition(";")
        comment = comment.strip().lower()
        if comment.startswith(("feature:", "type:")):
            role = comment.partition(":")[2].strip()
        command = instruction.strip().upper()
        op = command.split(None, 1)[0] if command else ""
        if op == "G90":
            absolute_xyz = True
        elif op == "G91":
            absolute_xyz = False
        elif op == "M82":
            absolute_e = True
        elif op == "M83":
            absolute_e = False
        elif op in ("G92", "G0", "G00", "G1", "G01"):
            values = {key: float(value) for key, value in axes.findall(command)}
            if any(not math.isfinite(value) for value in values.values()):
                raise WorkerError("Nonfinite Anycubic seam research coordinates.")
            before = xyz.copy()
            for axis in xyz:
                if axis in values:
                    xyz[axis] = (values[axis] if absolute_xyz or op == "G92"
                                 else xyz[axis] + values[axis])
            delta = 0.0
            if "E" in values:
                delta = values["E"] - e if absolute_e else values["E"]
                e = values["E"] if absolute_e or op == "G92" else e + values["E"]
            if (op not in ("G1", "G01") or role not in ("outer wall", "external perimeter")
                    or not 0 < delta < 1000
                    or abs(before["Z"] - xyz["Z"]) > .00001
                    or not 1 < xyz["Z"] < 19
                    or math.hypot(xyz["X"]-before["X"], xyz["Y"]-before["Y"]) < .01
                    or not all(64 <= position["X"] <= 86 and
                               99 <= position["Y"] <= 121
                               for position in (before, xyz))):
                continue
            starts.setdefault(round(xyz["Z"], 3), (before["X"], before["Y"]))
    if len(starts) < 10:
        raise WorkerError("Anycubic seam fixture lacks enough external-wall starts.")
    right = sum(abs(x - 85) <= 1.5 for x, y in starts.values())
    left = sum(abs(x - 65) <= 1.5 for x, y in starts.values())
    return {"sampled_layers": len(starts), "right_face_starts": right,
            "left_face_starts": left, "physical_seam_fidelity_verified": False}



def audit_directional_fixture_purge_samples(raw, *, x=30, y=30, radius=25, tower_only=False,
                                            model_exclusions=None, max_z=20):
    """Measure executable tower/stationary E by actual ordered T transition.

    The fixed Kobra X fixture's models lie outside the tower box. Count
    only moves within the native print-height window and before the next
    tool change. Comments and custom firmware commands are not extrusion.
    """
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024:
        raise WorkerError("Invalid directional Anycubic fixture G-code.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise WorkerError("Invalid directional Anycubic G-code encoding.") from exc
    if len(lines) > 1_500_000:
        raise WorkerError("Directional Anycubic fixture exceeds audit line limit.")
    axes = re.compile(r"(?<!\S)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
    pos = dict.fromkeys("XYZ", 0.0)
    absolute_xyz = absolute_e = True
    e = 0.0
    tool = pair = None
    totals = {}
    role = ""
    for line in lines:
        command, _, comment = line.partition(";")
        if comment.strip().lower().startswith(("type:", "feature:")):
            role = comment.partition(":")[2].strip().lower()
        code = command.strip().upper()
        selected = TOOL.fullmatch(code)
        if selected:
            next_tool = int(selected.group(1))
            if tool is not None and next_tool != tool:
                pair = (tool, next_tool) if 1 < pos["Z"] < max_z else None
                if pair is not None:
                    totals.setdefault(pair, []).append(0.0)
            tool = next_tool
            continue
        op = code.split(None, 1)[0] if code else ""
        if op == "G90":
            absolute_xyz = True
        elif op == "G91":
            absolute_xyz = False
        elif op == "M82":
            absolute_e = True
        elif op == "M83":
            absolute_e = False
        elif op in ("G92", "G0", "G00", "G1", "G01"):
            values = {key: float(value) for key, value in axes.findall(code)}
            if any(not math.isfinite(value) for value in values.values()):
                raise WorkerError("Invalid directional purge coordinates.")
            old = tuple(pos[k] for k in "XYZ")
            for key in "XYZ":
                if key in values:
                    pos[key] = values[key] if absolute_xyz or op == "G92" else pos[key] + values[key]
            delta = 0.0
            if "E" in values:
                delta = values["E"] - e if absolute_e else values["E"]
                e = values["E"] if absolute_e or op == "G92" else e + values["E"]
            if pair is None or op == "G92" or not 0 < delta < 10000 or not 1 < pos["Z"] < max_z:
                continue
            new = tuple(pos[k] for k in "XYZ")
            tower = (old[:2] != new[:2] and abs(old[2] - new[2]) < 1e-5
                     and all(x-radius <= p[0] <= x+radius and y-radius <= p[1] <= y+radius
                             for p in (old, new)))
            if model_exclusions is not None:
                # A conservative segment/box overlap rejects both endpoints
                # inside a model and lines that cross its footprint.
                tower = old[:2] != new[:2] and abs(old[2] - new[2]) < 1e-5
                if tower and role == "prime tower":
                    if (not all(0 <= p[0] <= 260 and 0 <= p[1] <= 260 for p in (old, new))
                            or any(min(old[0],new[0]) <= hi_x and max(old[0],new[0]) >= lo_x
                                   and min(old[1],new[1]) <= hi_y and max(old[1],new[1]) >= lo_y
                                   for lo_x,hi_x,lo_y,hi_y in model_exclusions)):
                        raise WorkerError("Native tower extrusion overlaps a model or leaves the bed.")
            stationary = ("X" not in values and "Y" not in values
                          and not (54 <= pos["X"] <= 196 and 90 <= pos["Y"] <= 110))
            if (tower and (not tower_only or role == "prime tower")) or (stationary and not tower_only):
                totals[pair][-1] += delta
    return {pair: tuple(value) for pair, value in totals.items()}


def audit_directional_fixture_purge(raw, *, x=30, y=30, radius=25):
    """Aggregate per-transition measurements for the original stock-mode A/B."""
    samples = audit_directional_fixture_purge_samples(raw, x=x, y=y, radius=radius)
    return {pair: (len(values), sum(values)) for pair, values in samples.items()}
