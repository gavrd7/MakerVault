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


def parse_gcode(lines, *, tool_e="shared", require_layer_marker=True):
    """Parse linear deposition; no command execution, no firmware macro inference.

    Absolute E may be shared (default) or per-tool as selected by the caller
    according to the firmware dialect. G90/G91 control XYZ independently of
    explicit M82/M83. Extruding arcs and volumetric E require linear/mm input and
    deliberately fail rather than silently undercounting. Retraction debt is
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
        if command == "M200" and (args.get("D", 0) > 0 or args.get("S",0) > 0):
            raise ValueError(f"Volumetric E unsupported at line {n}")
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


def summarize(segments, *, region=None, diameter=1.75):
    layers = defaultdict(list)
    for seg in segments:
        if region is not None:
            # Entire segment must be in region; avoids attributing boundary
            # crossings to the wrong coupon. Regions are bed coordinates.
            if not all(region[0] <= x <= region[2] and region[1] <= y <= region[3]
                       for x,y in (seg.start,seg.end)):
                continue
        layers[seg.z].append(seg)
    if not layers:
        raise ValueError("No deposition inside selected region")
    result = []
    area = math.pi * (diameter/2)**2
    for z, layer in sorted(layers.items()):
        features = defaultdict(float)
        tools = defaultdict(float)
        for seg in layer:
            features[seg.feature]+=seg.extrusion
            tools[str(seg.tool)]+=seg.extrusion
        total = sum(features.values())
        result.append({"z_mm":z,"deposited_filament_mm":round(total,5),
                       "deposited_volume_mm3":round(total*area,5),
                       "feature_filament_mm":{k:round(v,5) for k,v in sorted(features.items())},
                       "tool_filament_mm":{k:round(v,5) for k,v in sorted(tools.items())},
                       **overlap_report(layer)})
    # Interior local spike signal, not assertion: topology changes, skins and
    # layer thickness can legitimately change extrusion.
    for i,row in enumerate(result):
        if 1 <= i < len(result)-1:
            neighbors = [result[i-1]["deposited_filament_mm"],result[i+1]["deposited_filament_mm"]]
            baseline = statistics.median(neighbors)
            if baseline > EPS and row["deposited_filament_mm"] > baseline*1.25:
                row["local_extrusion_spike_ratio"] = round(row["deposited_filament_mm"]/baseline,4)
    return {"layers":result,"deposition_plane_count":len(result),
            "model_labelled_plane_count":sum(any(k in row["feature_filament_mm"] for k in ("wall","solid","infill","other_model")) for row in result),
            "layer_count":len(result), # Actual deposition planes, including identified non-model moves.
            "deposited_filament_mm":round(sum(row["deposited_filament_mm"] for row in result),5),
            "deposited_volume_mm3":round(sum(row["deposited_volume_mm3"] for row in result),5)}


def audit(path, *, engine, version, profile, mode, region=None, diameter=1.75, tool_e="shared",
          require_layer_marker=True, fixture_sha256=None, profile_sha256=None):
    for name,digest in (("fixture",fixture_sha256),("profile",profile_sha256)):
        if digest is not None and not re.fullmatch(r"[0-9a-f]{64}",digest):
            raise ValueError(f"Invalid {name} SHA-256")
    if engine not in ENGINES:
        raise ValueError("Unknown engine identity")
    if not math.isfinite(diameter) or diameter <= 0:
        raise ValueError("Invalid filament diameter")
    if region and (len(region)!=4 or not all(math.isfinite(x) for x in region)
                   or region[0]>=region[2] or region[1]>=region[3]):
        raise ValueError("Region must be xmin ymin xmax ymax")
    path = Path(path)
    with path.open("rb") as handle:
        raw = handle.read(MAX_GCODE_BYTES+1)
    if not raw or len(raw)>MAX_GCODE_BYTES:
        raise ValueError("Missing or oversized G-code")
    lines = raw.decode("utf-8").splitlines()
    segments,warnings = parse_gcode(lines, tool_e=tool_e, require_layer_marker=require_layer_marker)
    # Report metadata strings without substituting vendor estimates for
    # measured deposition; purge/skirt/retract can make totals differ.
    metadata = [line.strip() for line in lines if re.match(
        r"\s*;\s*(?:filament used|total filament (?:used|length|volume|weight)|filament_usage)",line,re.I)][:30]
    report = summarize(segments, region=region, diameter=diameter)
    # Known metadata forms only. Multi-tool comma-separated mm entries are
    # summed; unknown formats and conflicting repeated values remain raw.
    lengths = set()
    for line in metadata:
        m = re.fullmatch(r";\s*(?:filament used|total filament length)\s*\[mm\]\s*[=:]\s*([0-9., ]+)",line,re.I)
        if m:
            try:
                lengths.add(sum(float(part.strip()) for part in m[1].split(",")))
            except ValueError:
                continue
        m = re.fullmatch(r";\s*Filament used:\s*(\d+(?:\.\d+)?)m",line,re.I)
        if m:
            lengths.add(1000*float(m[1]))
    if len(lengths)==1 and region is None:
        estimate = lengths.pop()
        if math.isfinite(estimate) and estimate > 0:
            report["reported_filament_mm"] = estimate
            report["deposited_to_reported_ratio"] = round(report["deposited_filament_mm"]/estimate,5)
            report["deposited_minus_reported_mm"] = round(report["deposited_filament_mm"]-estimate,5)
    return {"schema":1,"engine":engine,"version":version,"profile":profile,"mode":mode,
            "gcode_sha256":hashlib.sha256(raw).hexdigest(),"region_mm":region,
            "fixture_sha256":fixture_sha256,"profile_sha256":profile_sha256,
            "filament_diameter_mm":diameter,"absolute_e_coordinate":tool_e,
            "require_layer_marker":require_layer_marker,"warnings":warnings,
            "reported_material_metadata":metadata,
            **report}


def compare(baseline, candidate):
    # Cross-engine or mismatched-profile quantities are not valid comparisons.
    for key in ("engine","profile","filament_diameter_mm","region_mm",
                "absolute_e_coordinate","require_layer_marker","fixture_sha256","profile_sha256"):
        if baseline[key] != candidate[key]:
            raise ValueError(f"Comparison requires matching {key}")
    old = {row["z_mm"]:row for row in baseline["layers"]}
    new = {row["z_mm"]:row for row in candidate["layers"]}
    if old.keys()!=new.keys():
        raise ValueError("Layer heights differ; regenerate matched-profile output")
    rows = []
    for z in sorted(old):
        a,b=old[z],new[z]
        rows.append({"z_mm":z,
            "deposited_filament_delta_mm":round(b["deposited_filament_mm"]-a["deposited_filament_mm"],5),
            "wall_filament_delta_mm":round(b["feature_filament_mm"].get("wall",0)-a["feature_filament_mm"].get("wall",0),5),
            "solid_filament_delta_mm":round(b["feature_filament_mm"].get("solid",0)-a["feature_filament_mm"].get("solid",0),5),
            "old_pair_overlap_length_mm":a["pair_overlap_length_mm"],
            "new_pair_overlap_length_mm":b["pair_overlap_length_mm"]})
    return {"engine":baseline["engine"],"profile":baseline["profile"],
            "baseline_version":baseline["version"],"candidate_version":candidate["version"],
            "baseline_mode":baseline["mode"],"candidate_mode":candidate["mode"],
            "layers":rows,"diagnostic_only":True,
            "total_deposited_filament_delta_mm":round(candidate["deposited_filament_mm"]-
                                                       baseline["deposited_filament_mm"],5)}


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
    report.add_argument("--diameter",type=float,default=1.75)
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
        result=audit(args.gcode,engine=args.engine,version=args.version,profile=args.profile,
                     mode=args.mode,region=args.region,diameter=args.diameter,
                     tool_e=args.tool_e,require_layer_marker=not args.allow_unmarked_layers,
                     fixture_sha256=args.fixture_sha256,profile_sha256=args.profile_sha256)
    else:
        result=compare(json.loads(args.baseline.read_text()),json.loads(args.candidate.read_text()))
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__=="__main__":
    main()
