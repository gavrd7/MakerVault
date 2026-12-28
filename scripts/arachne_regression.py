"""Offline Arachne regression fixture and G-code diagnostics (never printer commands).

The model is original to MakerVault. Reports are diagnostic observations, not
qualification receipts. Compare one engine/version/profile at a time with only
the wall generator changed. No engine settings are modified by this script.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import struct

EPS = 1e-7
MAX_GCODE_BYTES = 64 * 1024 * 1024
ENGINES = ("crealityprint", "orcaslicer", "bambustudio", "prusaslicer",
           "snapmakerorca", "elegooslicer", "anycubicslicernext", "cura")


def _extrude_triangles(triangles, height=4.0):
    """Extrude a consistently CCW planar tessellation, sharing internal edges."""
    faces, edges = [], {}
    for a, b, c in triangles:
        low = [(x, y, 0.) for x, y in (a, b, c)]
        high = [(x, y, height) for x, y in (a, b, c)]
        faces.extend((tuple(reversed(low)), tuple(high)))
        for p, q in ((a, b), (b, c), (c, a)):
            if (q, p) in edges:
                del edges[q, p]
            elif (p, q) in edges:
                raise ValueError("Duplicate oriented mesh edge")
            else:
                edges[p, q] = True
    for p, q in edges:
        a, b = (*p, 0.), (*q, 0.)
        c, d = (*q, height), (*p, height)
        faces.extend(((a, b, c), (a, c, d)))
    return faces


def fixture_faces():
    """Return three separated, independently closed feature groups (mm)."""
    # Straight and variable-width ribs joining a rectangular spine: thin
    # walls 0.4, 0.8, 1.2 and 1.6 mm; tapered rib 0.4 -> 1.6 mm.
    ribs = []
    xs = [0., 1.6, 2., 4., 4.8, 7., 8.2, 10., 11.6, 14., 14.4, 16.]
    def quad(a, b, c, d):
        ribs.extend(((a, b, c), (a, c, d)))
    for a, b in zip(xs, xs[1:]):
        quad((a, 0.), (b, 0.), (b, 1.6), (a, 1.6))
    for a, b in ((1.6, 2.), (4., 4.8), (7., 8.2), (10., 11.6), (14., 14.4)):
        top_b = 15.6 if a == 14. else b
        quad((a, 1.6), (b, 1.6), (top_b, 11.6), (a, 11.6))
    faces = _extrude_triangles(ribs)

    # Two crossing ribs with narrow intersections. A variable-width grid
    # deliberately gives different wall-fit conditions within one specimen.
    xx, yy = [20., 26., 26.8, 32.8], [0., 5., 6.2, 11.6]
    cross = []
    for i in range(3):
        for j in range(3):
            if i == 1 or j == 1:
                a, b = (xx[i], yy[j]), (xx[i+1], yy[j])
                c, d = (xx[i+1], yy[j+1]), (xx[i], yy[j+1])
                cross.extend(((a, b, c), (a, c, d)))
    faces += _extrude_triangles(cross)

    # Hexagonal holes cut along triangular lattice edges (not overlapping
    # shells). Multiple two-wall-width webs and 120-degree intersections.
    def xy(p):
        q, r = p
        return (36. + .44 * (q + .5*r), .44 * math.sqrt(3)/2*r)
    centers = ((8, 8), (20, 8), (8, 20), (20, 20))
    def inside_hex(vertices, center):
        q0, r0 = center
        return all(max(abs(q-q0), abs(r-r0), abs(q-q0+r-r0)) <= 5
                   for q, r in vertices)
    honey = []
    for q in range(28):
        for r in range(28):
            for tri in (((q,r), (q+1,r), (q,r+1)),
                        ((q+1,r), (q+1,r+1), (q,r+1))):
                if not any(inside_hex(tri, center) for center in centers):
                    honey.append(tuple(map(xy, tri)))
    faces += _extrude_triangles(honey)
    return faces


def fixture_bytes():
    faces = fixture_faces()
    result = bytearray(b"MakerVault original Arachne thin-wall regression v1".ljust(80, b"\0"))
    result.extend(struct.pack("<I", len(faces)))
    for a,b,c in faces:
        u, v = tuple(y-x for x,y in zip(a,b)), tuple(y-x for x,y in zip(a,c))
        normal = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
        length = math.sqrt(sum(x*x for x in normal))
        result.extend(struct.pack("<12fH", *(x/length for x in normal), *a, *b, *c, 0))
    return bytes(result)


@dataclass(frozen=True)
class Segment:
    start: tuple[float, float]
    end: tuple[float, float]
    z: float
    tool: int
    feature: str
    extrusion: float

    @property
    def length(self):
        return math.dist(self.start, self.end)


def classify_feature(label):
    label = label.strip().casefold().replace("_", " ").replace("-", " ")
    if label in {"wall inner", "wall outer", "inner wall", "outer wall",
                 "perimeter", "external perimeter", "overhang wall", "overhang perimeter"}:
        return "wall"
    if "solid infill" in label or label in {"skin","top surface","bottom surface"}:
        return "solid"
    if label in {"fill","sparse infill","internal infill","infill"}:
        # Cura FILL cannot always distinguish sparse from solid.
        return "infill"
    if label in {"gap fill","gap infill","bridge","bridge infill","internal bridge"}:
        return "other_model"
    if any(word in label for word in ("skirt","brim","support","tower","wipe","purge","custom","raft")):
        return "non_model"
    return "unknown"


COMMAND = re.compile(r"^([GMT])\s*(\d+)\s*", re.I)
PARAM = re.compile(r"([A-Z])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)


def parse_gcode(lines, *, tool_e="shared", require_layer_marker=True, extrusion_units="filament-mm"):
    """Parse linear deposition; no command execution, no firmware macro inference.

    Absolute E may be shared (default) or per-tool as selected by the caller
    according to the firmware dialect. G90/G91 control XYZ independently of
    explicit M82/M83. E uses one declared unit throughout; unit-changing M200
    commands and extruding arcs deliberately fail. Retraction debt is
    per physical tool, including resets of the logical E coordinate.
    """
    xyz = dict.fromkeys("XYZ", 0.)
    offsets = dict.fromkeys("XYZ", 0.)
    abs_xyz = abs_e = True
    tool, feature, in_layer = 0, "unknown", not require_layer_marker
    e_positions, debt = defaultdict(float), defaultdict(float)
    warnings, segments = set(), []
    for n, raw in enumerate(lines, 1):
        code, _, comment = raw.partition(";")
        c = comment.strip()
        if re.match(r"^(?:LAYER_CHANGE|CHANGE_LAYER|LAYER:\s*\d+|LAYER\s+\d+)", c, re.I):
            in_layer = True
            feature = "unknown"
        elif c.upper().startswith(("TYPE:", "FEATURE:")):
            feature = classify_feature(c.split(":",1)[1])
        code = code.strip().upper()
        if re.match(r"^N\d+",code):
            raise ValueError(f"Line-numbered G-code unsupported at line {n}")
        match = COMMAND.match(code)
        if not match:
            continue
        command = match[1] + str(int(match[2]))
        rest = code[match.end():]
        args = {key.upper():float(value) for key,value in PARAM.findall(rest)}
        if not all(math.isfinite(value) for value in args.values()):
            raise ValueError(f"Nonfinite parameter at line {n}")
        e_key = tool if tool_e == "per-tool" else 0
        if command == "G20":
            raise ValueError(f"Inch units unsupported at line {n}")
        if command == "M200":
            declarations = {args[key] > 0 for key in ("D","S") if key in args}
            if any(args[key] < 0 for key in ("D","S") if key in args):
                raise ValueError(f"Invalid M200 value at line {n}")
            if len(declarations) > 1 or (declarations and
                    declarations != {extrusion_units == "volume-mm3"}):
                raise ValueError(f"Mixed or mismatched extrusion units at line {n}")
            # Treat M200 only as a consistency check. Its diameter is not
            # a trusted source for per-tool effective material settings.
        if command in {"G2","G3"} and "E" in args:
            raise ValueError(f"Extruding arc moves unsupported at line {n}; disable arc fitting")
        if command in {"G10","G11"}:
            warnings.add("Firmware retract commands present; implicit material moves not counted")
        if command == "G90":
            abs_xyz = True
        elif command == "G91":
            abs_xyz = False
        elif command == "M82":
            abs_e = True
        elif command == "M83":
            abs_e = False
        elif command.startswith("T"):
            tool = int(command[1:])
        elif command == "G92":
            for axis in "XYZ":
                if axis in args:
                    offsets[axis] = xyz[axis] - args[axis]
            if "E" in args:
                e_positions[e_key] = args["E"]
        elif command in {"G0","G1","G2","G3"}:
            before = (xyz["X"], xyz["Y"])
            for axis in "XYZ":
                if axis in args:
                    xyz[axis] = (args[axis]+offsets[axis] if abs_xyz
                                 else xyz[axis]+args[axis])
            end = (xyz["X"], xyz["Y"])
            if "E" not in args:
                continue
            e_delta = args["E"] - e_positions[e_key] if abs_e else args["E"]
            e_positions[e_key] = (args["E"] if abs_e else e_positions[e_key]+e_delta)
            if e_delta <= 0:
                debt[tool] -= e_delta
                continue
            recovered = min(debt[tool], e_delta)
            debt[tool] -= recovered
            deposited = e_delta-recovered
            if deposited > EPS and math.dist(before,end) > EPS and in_layer:
                # If unretraction and deposition share one move, keep only the
                # deposited tail; don't treat the recovered material as print.
                fraction = recovered/e_delta
                start = tuple(a+(b-a)*fraction for a,b in zip(before,end))
                segments.append(Segment(start,end,round(xyz["Z"],4),tool,feature,deposited))
    if not segments:
        raise ValueError("No positive XY deposition found; wrong layer marker/dialect?")
    if not any(s.feature in {"wall","solid","infill"} for s in segments):
        warnings.add("No recognised model feature labels; overlap measurement unavailable")
    elif not any(s.feature=="solid" for s in segments):
        warnings.add("No solid-infill feature labels; overlap measurement may be unavailable")
    if any(s.feature=="unknown" for s in segments):
        warnings.add("Some deposited paths lack recognised feature labels")
    return segments, sorted(warnings)


def coincident_length(a, b, tolerance=.055, angle_degrees=3.):
    """Conservative near-parallel centreline coincidence, not bead overlap area."""
    ax,ay = (y-x for x,y in zip(a.start,a.end))
    bx,by = (y-x for x,y in zip(b.start,b.end))
    al,bl = a.length,b.length
    if not al or not bl or abs(ax*by-ay*bx)/(al*bl) > math.sin(math.radians(angle_degrees)):
        return 0.
    ux,uy = ax/al, ay/al
    distances, projected = [], []
    for x,y in (b.start,b.end):
        x,y = x-a.start[0],y-a.start[1]
        distances.append(abs(x*uy-y*ux))
        projected.append(x*ux+y*uy)
    if max(distances) > tolerance:
        return 0.
    length = min(al,max(projected))-max(0.,min(projected))
    return length if length >= .3 and length >= .5*min(al,bl) else 0.


def _cells(segment, tolerance=.055, cell=2.):
    # Interpolate along the segment instead of scanning its entire bounding
    # rectangle. Neighbor cells preserve boundary detection.
    count = max(1, math.ceil(segment.length/cell))
    if count > 2000:
        raise ValueError("Unreasonable fixture movement extent")
    visited = set()
    for i in range(count+1):
        x,y = (a+(b-a)*i/count for a,b in zip(segment.start,segment.end))
        ix,iy = math.floor(x/cell),math.floor(y/cell)
        visited.update((ix+dx,iy+dy) for dx in (-1,0,1) for dy in (-1,0,1))
    return visited


def overlap_report(segments):
    walls, solids = [s for s in segments if s.feature=="wall"], [s for s in segments if s.feature=="solid"]
    index = defaultdict(list)
    for i, seg in enumerate(walls):
        for cell in _cells(seg):
            index[cell].append(i)
    pairs, length = 0, 0.
    for seg in solids:
        candidates = {i for cell in _cells(seg) for i in index[cell]}
        for i in candidates:
            overlap = coincident_length(walls[i], seg)
            if overlap:
                pairs += 1
                length += overlap
    return {"near_coincident_wall_solid_pairs":pairs,"pair_overlap_length_mm":round(length,5)}


def _diameters(diameter, tool_diameters):
    if diameter is not None and tool_diameters:
        raise ValueError("Use either a common diameter or explicit tool diameters")
    if diameter is not None and (not math.isfinite(diameter) or diameter <= 0):
        raise ValueError("Invalid filament diameter")
    tool_diameters = {} if tool_diameters is None else dict(tool_diameters)
    if any(type(tool) is not int or tool < 0 or not math.isfinite(value) or value <= 0
           for tool,value in tool_diameters.items()):
        raise ValueError("Invalid tool filament diameter")
    return {str(tool):value for tool,value in sorted(tool_diameters.items())}


def _area(tool, diameter, tool_diameters):
    actual = tool_diameters.get(str(tool), diameter)
    return math.pi * (actual/2)**2 if actual is not None else None


def _quantities(raw, tool, extrusion_units, diameter, tool_diameters):
    area = _area(tool, diameter, tool_diameters)
    if extrusion_units == "filament-mm":
        return raw, raw*area if area is not None else None
    return raw/area if area is not None else None, raw


def _sum_known(values):
    values = list(values)
    if any(v is None for v in values):
        return None
    return sum(values)


def _round_known(value):
    return round(value,5) if value is not None else None


def _amounts(rows, key):
    return _sum_known(row[key] for row in rows)


def summarize(segments, *, region=None, diameter=None, tool_diameters=None,
              extrusion_units="filament-mm"):
    if extrusion_units not in {"filament-mm","volume-mm3"}:
        raise ValueError("Unsupported extrusion units")
    diameters = _diameters(diameter, tool_diameters)
    layers = defaultdict(list)
    for seg in segments:
        if region is not None:
            if not all(region[0] <= x <= region[2] and region[1] <= y <= region[3]
                       for x,y in (seg.start,seg.end)):
                continue
        layers[seg.z].append(seg)
    if not layers:
        raise ValueError("No deposition inside selected region")
    result = []
    for z, layer in sorted(layers.items()):
        features = defaultdict(list)
        tools = defaultdict(list)
        for seg in layer:
            filament, volume = _quantities(seg.extrusion,seg.tool,extrusion_units,diameter,diameters)
            entry = {"e":seg.extrusion,"filament":filament,"volume":volume}
            features[seg.feature].append(entry)
            tools[str(seg.tool)].append(entry)
        items = [entry for group in features.values() for entry in group]
        def group_amounts(groups,quantity):
            return {key:_round_known(_amounts(values,quantity)) for key,values in sorted(groups.items())}
        result.append({"z_mm":z,"deposited_e":round(_amounts(items,"e"),5),
                       "deposited_filament_mm":_round_known(_amounts(items,"filament")),
                       "deposited_volume_mm3":_round_known(_amounts(items,"volume")),
                       "feature_e":group_amounts(features,"e"),
                       "feature_filament_mm":group_amounts(features,"filament"),
                       "feature_volume_mm3":group_amounts(features,"volume"),
                       "tool_e":group_amounts(tools,"e"),
                       "tool_filament_mm":group_amounts(tools,"filament"),
                       "tool_volume_mm3":group_amounts(tools,"volume"),
                       **overlap_report(layer)})
    # Native E is only directly comparable between matching unit/settings
    # reports. Prefer volume when known on all planes; otherwise use raw E.
    spike_key = ("deposited_volume_mm3" if all(row["deposited_volume_mm3"] is not None for row in result)
                 else "deposited_e")
    for i,row in enumerate(result):
        if 1 <= i < len(result)-1:
            neighbors = [result[i-1][spike_key],result[i+1][spike_key]]
            baseline = statistics.median(neighbors)
            if baseline > EPS and row[spike_key] > baseline*1.25:
                row["local_extrusion_spike_ratio"] = round(row[spike_key]/baseline,4)
    return {"layers":result,"deposition_plane_count":len(result),
            "model_labelled_plane_count":sum(any(k in row["feature_e"] for k in ("wall","solid","infill","other_model")) for row in result),
            "layer_count":len(result),
            "spike_measure":spike_key,
            "deposited_e":_round_known(_amounts(result,"deposited_e")),
            "deposited_filament_mm":_round_known(_amounts(result,"deposited_filament_mm")),
            "deposited_volume_mm3":_round_known(_amounts(result,"deposited_volume_mm3"))}


def resolve_e_units(lines, requested):
    # Cura's tagged exporter uses volumetric E for Marlin(Volumetric) /
    # UltiGCode. Header volume/length estimates alone do not determine motion
    # units. Common other slicers omit FLAVOR; require explicit declaration.
    known = set()
    for line in lines:
        match = re.match(r"^\s*;\s*FLAVOR:\s*(.*?)\s*$",line,re.I)
        if not match:
            continue
        flavor = re.sub(r"\s+","",match[1].casefold())
        if flavor in {"marlin(volumetric)","reprap(volumetric)","ultigcode"}:
            known.add("volume-mm3")
        elif flavor in {"marlin","reprap","griffin","cheetah","repetier"}:
            known.add("filament-mm")
    if len(known)>1:
        raise ValueError("Conflicting FLAVOR extrusion units")
    if requested is not None and requested not in {"filament-mm","volume-mm3"}:
        raise ValueError("Unsupported extrusion units")
    if requested and known and requested not in known:
        raise ValueError("Explicit extrusion units conflict with FLAVOR")
    if known:
        return known.pop()
    if requested:
        return requested
    raise ValueError("Extrusion units unknown: specify --extrusion-units after verifying effective settings")


def _reported_quantities(metadata, diameter, diameters):
    # Preserve vector positions (unused tool == 0), and distinguish metres of
    # filament from mm³. Header quantities are estimates, not E-axis evidence.
    declarations = {"filament-mm":set(),"volume-mm3":set()}
    aggregate_lengths = set()
    number = r"(?:\d+(?:\.\d*)?|\.\d+)"
    for line in metadata:
        match = re.fullmatch(r";\s*(filament used|total filament length)\s*\[mm\]\s*[=:]\s*([0-9., ]+)",line,re.I)
        if match:
            try:
                values = tuple(float(piece.strip()) for piece in match[2].split(","))
            except ValueError:
                continue
            if all(math.isfinite(v) and v >= 0 for v in values):
                if match[1].casefold()=="total filament length":
                    # Bambu's aggregate does not identify tool consumption.
                    # Never multiply it by a single selected tool diameter.
                    aggregate_lengths.add(sum(values))
                else:
                    declarations["filament-mm"].add(values)
            continue
        match = re.fullmatch(r";\s*Filament used:\s*(.+)",line,re.I)
        if not match:
            continue
        pieces = [re.fullmatch(rf"({number})\s*(mm3|m)",piece.strip(),re.I)
                  for piece in match[1].split(",")]
        if not pieces or any(piece is None for piece in pieces):
            continue
        units = {piece[2].lower() for piece in pieces}
        if len(units)!=1:
            raise ValueError("Mixed material metadata units")
        unit = units.pop()
        values = tuple(float(piece[1])*(1000 if unit=="m" else 1) for piece in pieces)
        if all(math.isfinite(v) for v in values):
            declarations["filament-mm" if unit=="m" else "volume-mm3"].add(values)
    if len(aggregate_lengths)>1 or any(len(variants)>1 for variants in declarations.values()):
        raise ValueError("Conflicting reported material declarations")
    report={}
    for units,variants in declarations.items():
        if not variants:
            continue
        values = variants.pop()
        report["reported_tool_" + ("filament_mm" if units=="filament-mm" else "volume_mm3")] = list(values)
        quantities = [_quantities(amount,tool,units,diameter,diameters) if amount else (0.,0.)
                      for tool,amount in enumerate(values)]
        for i,key in enumerate(("reported_filament_mm","reported_volume_mm3")):
            quantity = _sum_known(pair[i] for pair in quantities)
            if quantity is None:
                continue
            # Different display units are rounded independently. Avoid
            # inferring an exact equality; reject materially discrepant totals.
            if key in report and not math.isclose(report[key],quantity,rel_tol=.01,abs_tol=.1):
                raise ValueError("Conflicting reported material totals")
            report[key] = _round_known(quantity)
    if aggregate_lengths:
        length = aggregate_lengths.pop()
        if "reported_filament_mm" in report and not math.isclose(
                report["reported_filament_mm"],length,rel_tol=.01,abs_tol=.1):
            raise ValueError("Conflicting reported material totals")
        report["reported_filament_mm"] = _round_known(length)
        if diameter is not None:
            report["reported_volume_mm3"] = _round_known(length*_area(0,diameter,diameters))
    return report


def audit(path, *, engine, version, profile, mode, region=None, diameter=None,
          tool_diameters=None, extrusion_units=None, tool_e="shared",
          require_layer_marker=True, fixture_sha256=None, profile_sha256=None):
    for name,digest in (("fixture",fixture_sha256),("profile",profile_sha256)):
        if digest is not None and not re.fullmatch(r"[0-9a-f]{64}",digest):
            raise ValueError(f"Invalid {name} SHA-256")
    if engine not in ENGINES:
        raise ValueError("Unknown engine identity")
    diameters = _diameters(diameter,tool_diameters)
    if region and (len(region)!=4 or not all(math.isfinite(x) for x in region)
                   or region[0]>=region[2] or region[1]>=region[3]):
        raise ValueError("Region must be xmin ymin xmax ymax")
    path = Path(path)
    with path.open("rb") as handle:
        raw = handle.read(MAX_GCODE_BYTES+1)
    if not raw or len(raw)>MAX_GCODE_BYTES:
        raise ValueError("Missing or oversized G-code")
    lines = raw.decode("utf-8").splitlines()
    units = resolve_e_units(lines,extrusion_units)
    segments,warnings = parse_gcode(lines,tool_e=tool_e,require_layer_marker=require_layer_marker,
                                    extrusion_units=units)
    metadata = [line.strip() for line in lines if re.match(
        r"\s*;\s*(?:filament used|total filament (?:used|length|volume|weight)|filament_usage)",line,re.I)][:30]
    report = summarize(segments,region=region,diameter=diameter,tool_diameters=tool_diameters,
                       extrusion_units=units)
    if report["deposited_filament_mm"] is None or report["deposited_volume_mm3"] is None:
        warnings.append("Effective filament diameter unknown for one or more depositing tools; conversion omitted")
    if region is None:
        report.update(_reported_quantities(metadata,diameter,diameters))
        for suffix in ("filament_mm","volume_mm3"):
            estimate = report.get("reported_"+suffix)
            actual = report["deposited_"+suffix]
            if estimate is not None and estimate>0 and actual is not None:
                report["deposited_to_reported_"+suffix+"_ratio"] = round(actual/estimate,5)
                report["deposited_minus_reported_"+suffix] = round(actual-estimate,5)
                if suffix=="filament_mm":
                    report["deposited_to_reported_ratio"] = round(actual/estimate,5)
                    report["deposited_minus_reported_mm"] = round(actual-estimate,5)
    return {"schema":2,"engine":engine,"version":version,"profile":profile,"mode":mode,
            "gcode_sha256":hashlib.sha256(raw).hexdigest(),"region_mm":region,
            "fixture_sha256":fixture_sha256,"profile_sha256":profile_sha256,
            "filament_diameter_mm":diameter,"tool_filament_diameters_mm":diameters,
            "extrusion_units":units,"absolute_e_coordinate":tool_e,
            "require_layer_marker":require_layer_marker,"warnings":warnings,
            "reported_material_metadata":metadata,**report}


def _delta(before,after):
    return round(after-before,5) if before is not None and after is not None else None


def compare(baseline, candidate):
    if baseline.get("schema")!=2 or candidate.get("schema")!=2:
        raise ValueError("Regenerate both audits with the current extrusion-unit schema")
    for key in ("engine","profile","filament_diameter_mm","tool_filament_diameters_mm",
                "extrusion_units","region_mm","absolute_e_coordinate","require_layer_marker",
                "fixture_sha256","profile_sha256"):
        if baseline[key] != candidate[key]:
            raise ValueError(f"Comparison requires matching {key}")
    old = {row["z_mm"]:row for row in baseline["layers"]}
    new = {row["z_mm"]:row for row in candidate["layers"]}
    if old.keys()!=new.keys():
        raise ValueError("Layer heights differ; regenerate matched-profile output")
    rows = []
    for z in sorted(old):
        a,b=old[z],new[z]
        row={"z_mm":z,"old_pair_overlap_length_mm":a["pair_overlap_length_mm"],
             "new_pair_overlap_length_mm":b["pair_overlap_length_mm"]}
        for quantity,suffix in (("e","e"),("filament_mm","filament_delta_mm"),
                                ("volume_mm3","volume_delta_mm3")):
            ending = "e_delta" if quantity=="e" else suffix
            row["deposited_"+ending]=_delta(a["deposited_"+quantity],b["deposited_"+quantity])
            for feature in ("wall","solid"):
                row[feature+"_"+ending]=_delta(a["feature_"+quantity].get(feature,0),
                                               b["feature_"+quantity].get(feature,0))
        rows.append(row)
    return {"engine":baseline["engine"],"profile":baseline["profile"],
            "extrusion_units":baseline["extrusion_units"],
            "baseline_version":baseline["version"],"candidate_version":candidate["version"],
            "baseline_mode":baseline["mode"],"candidate_mode":candidate["mode"],
            "layers":rows,"diagnostic_only":True,
            "total_deposited_e_delta":_delta(baseline["deposited_e"],candidate["deposited_e"]),
            "total_deposited_filament_delta_mm":_delta(baseline["deposited_filament_mm"],candidate["deposited_filament_mm"]),
            "total_deposited_volume_delta_mm3":_delta(baseline["deposited_volume_mm3"],candidate["deposited_volume_mm3"])}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="action", required=True)
    fixture=commands.add_parser("fixture")
    fixture.add_argument("stl",type=Path)
    report=commands.add_parser("audit")
    report.add_argument("gcode",type=Path)
    report.add_argument("--engine",choices=ENGINES,required=True)
    report.add_argument("--version",required=True)
    report.add_argument("--profile",required=True,help="Identity of matching settings supplied to both slices")
    report.add_argument("--fixture-sha256",help="Verified input fixture identity")
    report.add_argument("--profile-sha256",help="Hash of matching flattened settings excluding wall-generator mode")
    report.add_argument("--mode",choices=("arachne","classic","fixed","unknown"),required=True)
    report.add_argument("--region",nargs=4,type=float)
    report.add_argument("--diameter",type=float,help="Verified common filament diameter for every used tool")
    report.add_argument("--tool-diameter",nargs=2,action="append",metavar=("TOOL","MM"),default=[],
                        help="Verified per-tool diameter; repeat for each tool")
    report.add_argument("--extrusion-units",choices=("filament-mm","volume-mm3"),
                        help="E units; required when no recognised FLAVOR header")
    report.add_argument("--tool-e",choices=("shared","per-tool"),default="shared")
    report.add_argument("--allow-unmarked-layers",action="store_true")
    pair=commands.add_parser("compare")
    pair.add_argument("baseline",type=Path)
    pair.add_argument("candidate",type=Path)
    args=parser.parse_args(argv)
    if args.action=="fixture":
        data=fixture_bytes()
        with args.stl.open("xb") as handle:
            handle.write(data)
        result={"stl":str(args.stl),"sha256":hashlib.sha256(data).hexdigest(),
                "triangles":(len(data)-84)//50}
    elif args.action=="audit":
        tool_diameters = {}
        for raw_tool,raw_diameter in args.tool_diameter:
            tool = int(raw_tool)
            if tool in tool_diameters:
                parser.error("Duplicate tool diameter")
            tool_diameters[tool] = float(raw_diameter)
        result=audit(args.gcode,engine=args.engine,version=args.version,profile=args.profile,
                     mode=args.mode,region=args.region,diameter=args.diameter,
                     tool_diameters=tool_diameters,extrusion_units=args.extrusion_units,
                     tool_e=args.tool_e,require_layer_marker=not args.allow_unmarked_layers,
                     fixture_sha256=args.fixture_sha256,profile_sha256=args.profile_sha256)
    else:
        result=compare(json.loads(args.baseline.read_text()),json.loads(args.candidate.read_text()))
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__=="__main__":
    main()
