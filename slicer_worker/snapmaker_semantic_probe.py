"""Exact native U1 semantic surface A/B effect probe using MakerVault's worker.

The reference 3MF has IDENTICAL split and welded mesh triangles to the
painted case. Only the requested 3MF paint attribute is removed; a motion
difference therefore cannot be explained by differently tessellated source
geometry. Motion change is a diagnostic, NOT localized semantic proof.
"""
import hashlib
import io
import json
import math
import re
import tempfile
import zipfile
from pathlib import Path

from .orca_runner import run_orca
from .runner import WorkerError
from .three_mf_validation import validate_worker_3mf

ATTRIBUTES = {"support": "paint_supports", "seam": "paint_seam",
              "fuzzy": "paint_fuzzy_skin"}
_MOVE = re.compile(rb"^(?:G0|G1|G2|G3|G00|G01|G02|G03)(?:\s|$)", re.I)


def remove_semantic_attribute(project, kind):
    if kind not in ATTRIBUTES:
        raise WorkerError("Unrecognized native paint semantic mode.")
    validate_worker_3mf(project)
    with zipfile.ZipFile(io.BytesIO(project)) as archive:
        files = [(item.filename, archive.read(item.filename))
                 for item in archive.infolist()]
    output = io.BytesIO()
    removed = 0
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED,
                         allowZip64=False) as archive:
        for name, raw in files:
            if name == "3D/3dmodel.model":
                # Preserve the upstream-compatible 3MF XML byte-for-byte,
                # apart from removing the one native triangle attribute.
                # Re-serialising the entire model changes namespace prefixes
                # and can select a different, failing fork import route.
                attribute = ATTRIBUTES[kind].encode("ascii")
                pattern = re.compile(rb'(?<=\s)' + attribute + rb'="[^"]*"')
                raw, removed = pattern.subn(b"", raw)
                if removed < 2:
                    raise WorkerError("Painted control lacked sufficient native triangles.")
            archive.writestr(name, raw)
    if removed < 2:
        raise WorkerError("Native painted 3MF has no substantial annotated faces.")
    reference = output.getvalue()
    validate_worker_3mf(reference)
    return reference, removed


def motion_summary(raw):
    moves = []
    for line in raw.splitlines():
        code = line.partition(b";")[0].strip().upper()
        if _MOVE.match(code):
            moves.append(code)
    if len(moves) < 50:
        raise WorkerError("Native U1 semantic fixture lacks real motion toolpaths.")
    return {"moves": len(moves),
            "motion_sha256": hashlib.sha256(b"\n".join(moves)).hexdigest()}


def native_support_spatial_evidence(raw):
    """Measure source-native support E under painted RIGHT and plain LEFT ledges.

    Both ledges have identical downward overhangs. A passing native CLI
    import is insufficient: only positive-E support roles placed beneath
    the intended painted ledge can qualify manual support painting.
    """
    word = re.compile(rb"(?:^|\s)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")
    x = y = z = 0.0
    e = 0.0
    absolute_e = absolute_xyz = True
    role = ""
    counts = [0, 0]
    layers = [set(), set()]
    for line in raw.splitlines():
        cmd, _, comment = line.partition(b";")
        comment = comment.strip().lower()
        if comment.startswith((b"feature:", b"type:")):
            role = comment.split(b":", 1)[1].decode("ascii", "replace").strip()
        cmd = cmd.strip().upper()
        if not cmd:
            continue
        op = cmd.split(None, 1)[0]
        if op in (b"G90", b"G91"):
            absolute_xyz = op == b"G90"
            continue
        if op in (b"M82", b"M83"):
            absolute_e = op == b"M82"
            continue
        if op not in (b"G0", b"G00", b"G1", b"G01", b"G92"):
            continue
        values = {k.decode("ascii"): float(v) for k,v in word.findall(cmd)}
        if op == b"G92":
            x, y, z, e = (values.get("X",x), values.get("Y",y),
                          values.get("Z",z), values.get("E",e))
            continue
        nx, ny, nz = (
            values.get("X",0)+ (0 if absolute_xyz else x) if "X" in values else x,
            values.get("Y",0)+ (0 if absolute_xyz else y) if "Y" in values else y,
            values.get("Z",0)+ (0 if absolute_xyz else z) if "Z" in values else z)
        extrusion = (values["E"] - e if absolute_e else values["E"]) if "E" in values else 0.
        if "E" in values:
            e = values["E"] if absolute_e else e+values["E"]
        if (op in (b"G1", b"G01") and extrusion > 1e-6 and
                "support" in role and (nx != x or ny != y) and
                0 <= nz < 14.8 and 101 <= ny <= 119):
            if 119 <= nx <= 131:
                counts[0] += 1
                layers[0].add(round(nz,2))
            elif 89 <= nx <= 101:
                counts[1] += 1
                layers[1].add(round(nz,2))
        x,y,z = nx,ny,nz
    return {"painted_right_support_e_moves": counts[0],
            "plain_left_support_e_moves": counts[1],
            "painted_right_support_layers": len(layers[0]),
            "plain_left_support_layers": len(layers[1])}


def native_semantic_spatial_evidence(raw):
    """Diagnostic only: localized moving-E outer walls on an unchanged U1 cube.

    Source cube has centre at X/Y=110, dimensions 20 mm, with painted
    source faces 4/5 facing bed Y=100. Only actual deposition counts; tool
    changes, tower paths, comments and retractions cannot qualify a feature.
    """
    import math
    words = re.compile(rb"(?:^|\s)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")
    xyz = {"X": None, "Y": None, "Z": None}
    e, xyz_absolute, e_absolute = 0.0, True, True
    role = ""
    short = [0, 0]
    starts = [0, 0]
    captured = set()
    for line in raw.splitlines():
        code, _, note = line.partition(b";")
        note = note.strip().lower()
        if note.startswith((b"feature:", b"type:")):
            role = note.split(b":", 1)[1].decode("ascii", "replace").strip()
        op = code.strip().upper().split(None, 1)
        if not op:
            continue
        command = op[0]
        if command in (b"G90", b"G91"):
            xyz_absolute = command == b"G90"
            continue
        if command in (b"M82", b"M83"):
            e_absolute = command == b"M82"
            continue
        if command not in (b"G0", b"G00", b"G1", b"G01", b"G92"):
            continue
        values = {k.decode(): float(v) for k, v in words.findall(code.upper())}
        if any(not math.isfinite(v) for v in values.values()):
            raise WorkerError("Invalid native U1 painted path coordinates.")
        if command == b"G92":
            for axis in xyz:
                if axis in values:
                    xyz[axis] = values[axis]
            e = values.get("E", e)
            continue
        old = xyz.copy()
        for axis in xyz:
            if axis in values:
                xyz[axis] = (values[axis] if xyz_absolute or old[axis] is None
                             else old[axis] + values[axis])
        if "E" not in values:
            continue
        delta = values["E"] - e if e_absolute else values["E"]
        e = values["E"] if e_absolute else e + values["E"]
        if (delta <= 1e-6 or command not in (b"G1", b"G01") or
                role not in ("outer wall", "external perimeter") or
                any(old[k] is None or xyz[k] is None for k in xyz)):
            continue
        if (not 2 < xyz["Z"] < 18 or
                not 99 <= xyz["X"] <= 121 or not 99 <= xyz["Y"] <= 121):
            continue
        length = math.hypot(xyz["X"] - old["X"], xyz["Y"] - old["Y"])
        if length <= 1e-6:
            continue
        ymid = (xyz["Y"] + old["Y"]) / 2
        side = 0 if 99 <= ymid < 101.5 else 1 if 118.5 < ymid <= 121 else None
        if side is None:
            continue
        if .01 <= length <= 1.25:
            short[side] += 1
        z = round(xyz["Z"], 3)
        if z not in captured:
            captured.add(z)
            starts[side] += 1
    return {"front_short_outer_e": short[0], "back_short_outer_e": short[1],
            "front_first_outer_layers": starts[0], "back_first_outer_layers": starts[1],
            "sampled_outer_layers": len(captured)}


def upper_front_fuzzy_moves(raw):
    """Count native moving positive-E short outer walls on upper T cap front.

    The exact trusted research fixture places its 40x16x5 cap at
    X=90..130, Y=102..118, Z=15..20, with painted front at Y=102.
    This cannot qualify arbitrary model geometry or production requests.
    """
    import math
    word = re.compile(rb"(?:^|\s)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")
    pos = {"X":None,"Y":None,"Z":None}
    e = 0.
    abs_e = abs_xyz = True
    feature = ""
    counted = 0
    for line in raw.splitlines():
        command, _, comment = line.partition(b";")
        note = comment.strip().lower()
        if note.startswith((b"feature:",b"type:")):
            feature = note.split(b":",1)[1].decode("ascii","replace").strip()
        command = command.strip().upper()
        if not command:
            continue
        op = command.split(None,1)[0]
        if op in (b"G90",b"G91"):
            abs_xyz = op==b"G90"
            continue
        if op in (b"M82",b"M83"):
            abs_e = op==b"M82"
            continue
        if op not in (b"G0",b"G00",b"G1",b"G01",b"G92"):
            continue
        values={k.decode():float(v) for k,v in word.findall(command)}
        if op==b"G92":
            pos.update({k:v for k,v in values.items() if k in pos})
            e=values.get("E",e)
            continue
        prev=pos.copy()
        for axis in pos:
            if axis in values:
                pos[axis]=(values[axis] if abs_xyz or prev[axis] is None
                           else prev[axis]+values[axis])
        if "E" not in values:
            continue
        amount=values["E"]-e if abs_e else values["E"]
        e=values["E"] if abs_e else e+values["E"]
        if (op not in (b"G1",b"G01") or amount<=1e-6 or
                feature not in ("outer wall","external perimeter") or
                any(pos[k] is None or prev[k] is None for k in pos)):
            continue
        midpoint=(pos["Y"]+prev["Y"])/2
        travel=math.hypot(pos["X"]-prev["X"],pos["Y"]-prev["Y"])
        if (15.5<=pos["Z"]<=19.5 and 89<=pos["X"]<=131 and
                101<=midpoint<=103.5 and .01<=travel<=1.25):
            counted+=1
    return counted


def probe_combined_support_fuzzy(binary, printer, filament, process):
    """Research both independent source-native tools in one 3MF plate."""
    from scripts.build_snapmaker_semantic_fixture import make
    support = make("support",preserve_native_placement=True)
    combined = make("support-fuzzy",preserve_native_placement=True)
    native=json.loads(process)
    native.update({"enable_support":"1","support_type":"normal(manual)",
                   "fuzzy_skin":"none",
                   "fuzzy_skin_point_distance":"0.5",
                   "fuzzy_skin_thickness":"0.25"})
    measures=[]
    for project in (support,combined):
        with tempfile.TemporaryDirectory(prefix="snapmaker-combined-") as tmp:
            folder=Path(tmp)
            (folder/"input.3mf").write_bytes(project)
            (folder/"printer.json").write_bytes(printer)
            (folder/"filament.json").write_bytes(filament)
            (folder/"process.json").write_text(json.dumps(native,separators=(",",":")))
            result=run_orca(Path(binary),folder,timeout_seconds=180)
            gcode=Path(result["gcode_path"]).read_bytes()
            regions=native_support_spatial_evidence(gcode)
            regions["upper_front_fuzzy_short_e"]=upper_front_fuzzy_moves(gcode)
            measures.append(regions)
    control, painted=measures
    if (control["painted_right_support_e_moves"]<50 or
            painted["painted_right_support_e_moves"]<50 or
            control["plain_left_support_e_moves"]>5 or
            painted["plain_left_support_e_moves"]>5 or
            painted["upper_front_fuzzy_short_e"]<100 or
            painted["upper_front_fuzzy_short_e"]<
                control["upper_front_fuzzy_short_e"]+80):
        raise WorkerError(
            "Official U1 did not independently preserve painted support "
            "and painted fuzzy on disjoint model regions.")
    return {"engine":"snapmakerorca","version":"2.4.1",
            "native_combined_support_fuzzy_effects":True,
            "reference":control,"combined":painted,
            "printer_submission_verified":False}


def _native_cube_seam_starts(gcode):
    """Count the *first moving positive-E external wall* in each cube layer.

    The trusted fixture's source cube occupies X/Y=100..120, Z=0..20.
    The nearest bounding face is determined from the actual G-code segment,
    not from annotations, tool changes or comments alone.
    """
    words = re.compile(rb"(?:^|\s)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)")
    xyz = {"X":None,"Y":None,"Z":None}
    e = 0.
    abs_xyz = abs_e = True
    feature = ""
    layers = {}
    for line in gcode.splitlines():
        code,_,note = line.partition(b";")
        note = note.strip().lower()
        if note.startswith((b"feature:",b"type:")):
            feature = note.partition(b":")[2].decode("ascii","replace").strip()
        code = code.strip().upper()
        if not code:
            continue
        op = code.split(None,1)[0]
        if op in (b"G90",b"G91"):
            abs_xyz = op == b"G90"
            continue
        if op in (b"M82",b"M83"):
            abs_e = op == b"M82"
            continue
        if op not in (b"G0",b"G00",b"G1",b"G01",b"G92"):
            continue
        values = {k.decode("ascii"):float(v) for k,v in words.findall(code)}
        if op == b"G92":
            xyz.update({k:v for k,v in values.items() if k in xyz})
            e = values.get("E",e)
            continue
        prev = xyz.copy()
        for axis in xyz:
            if axis in values:
                xyz[axis] = values[axis] if abs_xyz or prev[axis] is None else prev[axis]+values[axis]
        if "E" not in values:
            continue
        delta = values["E"] - e if abs_e else values["E"]
        e = values["E"] if abs_e else e+values["E"]
        if (op not in (b"G1",b"G01") or delta<=1e-6 or
                feature not in ("outer wall","external perimeter") or
                any(prev[k] is None or xyz[k] is None for k in xyz)):
            continue
        if not (1 < xyz["Z"] < 19 and
                99 <= xyz["X"] <= 121 and 99 <= xyz["Y"] <= 121):
            continue
        distance=math.hypot(xyz["X"]-prev["X"],xyz["Y"]-prev["Y"])
        if distance<.001:
            continue
        layer=round(xyz["Z"],3)
        if layer in layers:
            continue
        px=(prev["X"]+xyz["X"])/2
        py=(prev["Y"]+xyz["Y"])/2
        nearest=min((("front",abs(py-100)),("back",abs(py-120)),
                     ("left",abs(px-100)),("right",abs(px-120))),
                    key=lambda pair:pair[1])
        layers[layer]=nearest[0]
    return {direction:sum(v==direction for v in layers.values())
            for direction in ("front","back","left","right")} | {"layers":len(layers)}


def probe_native_seam_faces(binary, printer, filament, process, *, directions=("back","left","right"), blocker=False):
    """Official 2.4.1 source-identical painted vs control seam-direction tests."""
    import math
    from scripts.build_snapmaker_semantic_fixture import make
    if any(face not in ("front","back","left","right") for face in directions):
        raise WorkerError("Invalid native U1 seam face selection.")
    native=json.loads(process)
    native["seam_position"]="random"
    outcome={}
    for face in directions:
        painted, source = make("seam", preserve_native_placement=True,
                               full_facet=True, seam_face=face, return_source=True, seam_blocker=blocker)
        control,_=remove_semantic_attribute(painted,"seam")
        sides=[]
        for blob in (control,painted):
            with tempfile.TemporaryDirectory(prefix="snapmaker-u1-seam-face-") as tmp:
                directory=Path(tmp)
                (directory/"input.3mf").write_bytes(blob)
                (directory/"printer.json").write_bytes(printer)
                (directory/"filament.json").write_bytes(filament)
                (directory/"process.json").write_text(
                    json.dumps(native,separators=(",",":")),encoding="utf-8")
                result=run_orca(Path(binary),directory,timeout_seconds=180)
                gcode=Path(result["gcode_path"]).read_bytes()
                if blob is painted:
                    from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
                    audit_snapmaker_seam(gcode, source, bed_width=220, bed_depth=220)
                sides.append(_native_cube_seam_starts(gcode))
        initial,final=sides
        if blocker:
            candidate = (final["layers"] >= 35 and final[face] <= final["layers"] * .20
                         and initial[face] >= final[face] + math.ceil(final["layers"] * .05))
        else:
            candidate = (final["layers"] >= 35 and final[face] >= math.ceil(final["layers"] * .80)
                         and final[face] >= initial[face] + math.ceil(final["layers"] * .15))
        outcome[face]={"reference":initial,"painted":final,
                       "localization_candidate":candidate}
    if not all(item["localization_candidate"] for item in outcome.values()):
        raise WorkerError("One or more native U1 seam directions did not pass spatial deposition research.")
    return {"engine":"snapmakerorca","version":"2.4.1",
            "native_seam_face_research":outcome,
            "printer_submission_hardware_verified":False}


def probe_native_support_blocker(binary, printer, filament, process):
    """Native 2.4.1 left-overhang blocking vs identical automatic supports."""
    from scripts.build_snapmaker_semantic_fixture import make
    painted=make("support",preserve_native_placement=True,
                 support_blocker=True,full_facet=True)
    control,_=remove_semantic_attribute(painted,"support")
    native=json.loads(process)
    native.update({"enable_support":"1","support_type":"normal(auto)"})
    outputs=[]
    for project in (control,painted):
        with tempfile.TemporaryDirectory(prefix="snapmaker-support-blocker-") as tmp:
            folder=Path(tmp)
            (folder/"input.3mf").write_bytes(project)
            (folder/"printer.json").write_bytes(printer)
            (folder/"filament.json").write_bytes(filament)
            (folder/"process.json").write_text(
                json.dumps(native,separators=(",",":")),encoding="utf-8")
            result=run_orca(Path(binary),folder,timeout_seconds=180)
            raw=Path(result["gcode_path"]).read_bytes()
            outputs.append(native_support_spatial_evidence(raw))
    baseline,blocked=outputs
    left0=baseline["plain_left_support_e_moves"]
    left1=blocked["plain_left_support_e_moves"]
    right0=baseline["painted_right_support_e_moves"]
    right1=blocked["painted_right_support_e_moves"]
    if not (left0>=40 and right0>=40 and right1>=30 and
            left1<=left0*.2 and
            abs(right1-right0)<=max(30,right0*.25)):
        raise WorkerError(
            "Official native U1 support blocker did not selectively suppress "
            "left underside extrusion while retaining right-side supports.")
    return {
        "native_support_blocker_effect":True,
        "reference":baseline,"blocked":blocked,
        "official_snapmaker_version":"2.4.1",
        "printer_hardware_verified":False,
    }


def probe_semantic_effect(binary, model, printer, filament, process, kind,
                          *, seam_random=False):
    reference, annotated = remove_semantic_attribute(model, kind)
    if not all(isinstance(value, bytes)
               for value in (printer, filament, process)):
        raise WorkerError("Invalid pinned native semantic profiles.")
    original = json.loads(process)
    if not isinstance(original, dict):
        raise WorkerError("Invalid native U1 process.")
    if kind == "fuzzy":
        original.update({"fuzzy_skin": "none",
                         "fuzzy_skin_point_distance": "0.5",
                         "fuzzy_skin_thickness": "0.25"})
    elif kind == "seam" and seam_random:
        original["seam_position"] = "random"
    elif kind == "support":
        original.update({"enable_support": "1",
                         "support_type": "normal(manual)"})
    summaries = []
    spatial = []
    for blob in (reference, model):
        with tempfile.TemporaryDirectory(prefix="snapmaker-u1-semantic-") as tmp:
            directory = Path(tmp)
            (directory / "input.3mf").write_bytes(blob)
            (directory / "printer.json").write_bytes(printer)
            (directory / "filament.json").write_bytes(filament)
            (directory / "process.json").write_bytes(
                json.dumps(original, separators=(",", ":")).encode())
            result = run_orca(Path(binary), directory, timeout_seconds=180)
            output = Path(result["gcode_path"]).read_bytes()
            summaries.append(motion_summary(output))
            spatial.append(native_support_spatial_evidence(output) if kind == "support"
                           else native_semantic_spatial_evidence(output))
    print(json.dumps({"snapmaker_semantic_spatial_reference": spatial[0],
                      "snapmaker_semantic_spatial_painted": spatial[1],
                      "native_semantic_mode": kind}, sort_keys=True), flush=True)
    changed = summaries[0]["motion_sha256"] != summaries[1]["motion_sha256"]
    if not changed:
        raise WorkerError("Native U1 did not change motion commands in response to " +
                          kind + " facet painting.")
    return {"engine": "snapmakerorca", "native_semantic_mode": kind,
            "native_seam_random": bool(seam_random),
            "annotated_facets": annotated, "source_geometry_controlled": True,
            "reference_moving_commands": summaries[0]["moves"],
            "painted_moving_commands": summaries[1]["moves"],
            "native_motion_changed": True,
            "reference_spatial_evidence": spatial[0],
            "painted_spatial_evidence": spatial[1],
            "localized_effect_verified": False,
            "printer_submission_verified": False}
