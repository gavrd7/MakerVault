"""Spatially prove each native U1 paint tool deposits on the physical model.

Tool selections and prime-tower extrusion alone are insufficient. This
engine-neutral G-code observation is attached only to Snapmaker's source-
verified component colour path, after the ordinary multi-tool audit.
"""
import io
import math
import re
from .slicer_material_gcode_audit import MaterialGcodeAuditError
from .slicer_prusa_spatial_layers import _bounds

_WORD = re.compile(r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)", re.I)
_TOOL = re.compile(r"T(\d{1,2})\Z",re.I)


def audit_snapmaker_painted_model(gcode, source, *, bed_width, bed_depth, expected_tools):
    return audit_snapmaker_painted_plate(
        gcode, [source], [expected_tools], bed_width=bed_width, bed_depth=bed_depth)[0]


def audit_snapmaker_painted_plate(gcode, sources, tools_by_model, *, bed_width, bed_depth,
                                  max_native_tools=4, require_exclusive_tools=False,
                                  support_columns=None):
    if (type(max_native_tools) is not int or max_native_tools not in (4, 16)
            or type(require_exclusive_tools) is not bool):
        raise MaterialGcodeAuditError("Invalid native source-local tool audit configuration.")
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= 90*1024*1024 or
            not 1 <= len(sources) == len(tools_by_model) <= 200):
        raise MaterialGcodeAuditError("Invalid U1 painted material-deposition request.")
    footprints, counts = [], []
    for source, tools in zip(sources, tools_by_model):
        if (not isinstance(tools, (set, list, tuple)) or not (2 if (source[0].get("colour_paint") or {}).get("regions") else 1) <= len(tools) <= max_native_tools or
                any(type(tool) is not int or not 0 <= tool < max_native_tools for tool in tools)):
            raise MaterialGcodeAuditError("Invalid U1 painted native tools.")
        try:
            bounds = _bounds(source, bed_width, bed_depth)
        except (ValueError, TypeError, OverflowError) as exc:
            raise MaterialGcodeAuditError("Cannot locate the native painted source geometry.") from exc
        xmin, xmax, ymin, ymax, _, _ = bounds
        if not all(map(math.isfinite, bounds)) or xmax-xmin < .1 or ymax-ymin < .1:
            raise MaterialGcodeAuditError("Painted source footprint is invalid.")
        footprints.append(bounds)
        counts.append(dict.fromkeys(tools, 0))
    if support_columns is not None:
        # This mode is only used for the two-model Anycubic manual-support
        # contract. Reject touching/overlapping source footprints; ambiguity
        # must never hide deposition on an unpainted neighbour.
        if len(footprints) != 2 or len(support_columns) != 2 or not any(support_columns):
            raise MaterialGcodeAuditError("Invalid independent support audit configuration.")
        a, b = footprints
        if min(a[1], b[1]) + .5 >= max(a[0], b[0]) and min(a[3], b[3]) + .5 >= max(a[2], b[2]):
            raise MaterialGcodeAuditError("Independent support source footprints overlap.")
    support_counts = [0] * len(footprints)
    support_leaks = 0
    role = ""
    unexpected = 0
    tool = None
    absolute_e = True
    absolute_xyz = True
    xyz={"X":None,"Y":None,"Z":None}
    e_by_tool={}
    try:
        # Stream the byte-limited G-code without materialising millions of
        # decoded lines. Plate complexity must follow native budgeted output
        # size, not a fixed path-count ceiling.
        for raw_line in io.BytesIO(gcode):
            if len(raw_line)>16384:
                raise MaterialGcodeAuditError("U1 native G-code line exceeds source limits.")
            code, _, note = raw_line.decode("utf-8").partition(";")
            if support_columns is not None:
                note = note.strip().lower()
                if note.startswith(("type:", "feature:")):
                    role = note.partition(":")[2].strip()
            line=code.strip().upper()
            if not line:
                continue
            matched=_TOOL.fullmatch(line)
            if matched:
                tool=int(matched.group(1))
                if tool>15:
                    raise MaterialGcodeAuditError("Invalid native tool ID.")
                continue
            command=line.split(None,1)[0]
            if command in ("G90","G91"):
                absolute_xyz=command=="G90"
                continue
            if command in ("M82","M83"):
                absolute_e=command=="M82"
                continue
            if command not in ("G0","G00","G1","G01","G92"):
                continue
            values={k.upper():float(v) for k,v in _WORD.findall(line)}
            if any(not math.isfinite(v) for v in values.values()):
                raise MaterialGcodeAuditError("Nonfinite native deposited position.")
            if command=="G92":
                xyz.update({k:v for k,v in values.items() if k in xyz})
                if tool is not None and "E" in values:
                    e_by_tool[tool]=values["E"]
                continue
            prev=xyz.copy()
            for axis in xyz:
                if axis in values:
                    xyz[axis]=(values[axis] if absolute_xyz or prev[axis] is None
                               else prev[axis]+values[axis])
            if "E" not in values or tool is None:
                continue
            old_e=e_by_tool.get(tool,0.0)
            amount=values["E"]-old_e if absolute_e else values["E"]
            e_by_tool[tool]=values["E"] if absolute_e else old_e+values["E"]
            if (command not in ("G1","G01") or amount<=1e-6
                    or any(xyz[axis] is None or prev[axis] is None for axis in ("X","Y","Z"))):
                continue
            # Both segment endpoints must lie in the actual deposited model
            # bounding region. This excludes far-away prime tower paths.
            matches = []
            for index, (xmin, xmax, ymin, ymax, zmin, zmax) in enumerate(footprints):
                if (xmin-.25 <= prev["X"] <= xmax+.25 and
                        xmin-.25 <= xyz["X"] <= xmax+.25 and
                        ymin-.25 <= prev["Y"] <= ymax+.25 and ymin-.25 <= xyz["Y"] <= ymax+.25 and
                        zmin <= xyz["Z"] <= zmax+.5 and
                        (prev["X"] != xyz["X"] or prev["Y"] != xyz["Y"])):
                    matches.append(index)
            if support_columns is not None and role in (
                    "support", "support interface", "support material", "support material interface"):
                # Account for support separately, never use it to prove a
                # model's wall colours. Other toolpaths keep their strict audit.
                for index in matches:
                    columns = support_columns[index]
                    if not columns:
                        support_leaks += 1
                    elif any(xyz["Z"] < bottom-.05 and
                             all(left-.25 <= point["X"] <= right+.25 and
                                 front-.25 <= point["Y"] <= back+.25
                                 for point in (prev, xyz))
                             for left, right, front, back, bottom, _ in columns):
                        support_counts[index] += 1
                continue
            # Do not credit ambiguous paths between adjacent footprints.
            if len(matches) == 1:
                if tool in counts[matches[0]]:
                    if support_columns is None or role in ("inner wall", "outer wall", "overhang wall", "external perimeter", "perimeter"):
                        counts[matches[0]][tool] += 1
                elif require_exclusive_tools:
                    unexpected += 1
    except UnicodeDecodeError:
        raise MaterialGcodeAuditError("Invalid native U1 painted G-code text.") from None
    # An axis-aligned bounding box is not the object geometry: concave,
    # rotated and vertically separated sources can have overlapping boxes.
    # Count only exclusive positive extrusion evidence, never an ambiguous
    # move inside multiple boxes. Every assigned source/tool must still pass.
    if support_columns is not None and (support_leaks or any(
            columns and hits < 20 for columns, hits in zip(support_columns, support_counts))):
        raise MaterialGcodeAuditError("Native support was missing beneath an enforcer or leaked onto an unpainted model.")
    if require_exclusive_tools and unexpected:
        raise MaterialGcodeAuditError(
            "Native material output deposited a foreign tool inside a source model.")
    if any(hits < 20 for count in counts for hits in count.values()):
        raise MaterialGcodeAuditError(
            "Native U1 painted G-code lacks model-region positive extrusion on every selected tool.")
    return [{"model_region_painted_tools": tuple(sorted(count)),
             "model_positive_e_moves_by_tool": count} for count in counts]
