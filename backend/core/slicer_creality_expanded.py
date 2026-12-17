"""Version-scoped gates for expanded Creality plain-part slicing evidence."""

from .slicer_creality_bounds import (
    inspect_creality_extrusion_bounds, matches_reviewed_creality_startup,
)
from .slicer_creality_release_gate import (
    CrealityCfsGateError, audit_creality_multicolor_gcode, audit_legacy_k2_purge,
)
from .slicer_creality_qualification import (
    CrealityProfileQualificationError, expanded_creality_policy as qualify_machine,
)
from .slicer_gcode_bounds import GcodeExtrusionBoundsError


def expanded_creality_policy(machine, *, version, count, width, depth):
    try:
        return qualify_machine(machine, version=version, count=count, width=width, depth=depth)
    except CrealityProfileQualificationError as exc:
        raise CrealityCfsGateError(str(exc)) from exc


def audit_expanded_creality_output(raw, machine, *, version, count, width, depth):
    """Check purge and strict extrusion limits; never approve printer submission.

    The model region and loaded-slot mapping must separately be audited.
    Neither the legacy wipe tower nor any first-layer motion can inherit a
    startup exception. Only verified OEM strokes outside the model rectangle
    before the first layer are recognisable.
    """
    policy = expanded_creality_policy(machine, version=version, count=count, width=width, depth=depth)
    purge = (audit_legacy_k2_purge(raw, count=count) if policy.purge_protocol == "legacy"
             else audit_creality_multicolor_gcode(raw))
    try:
        gcode = raw.decode("utf-8")
        bounds = inspect_creality_extrusion_bounds(gcode, width=width, depth=depth)
    except (UnicodeDecodeError, GcodeExtrusionBoundsError) as exc:
        raise CrealityCfsGateError("Expanded Creality extrusion coordinates could not be verified.") from exc
    if bounds["toolpath_outside"]:
        by_role = bounds["toolpath_outside_by_role"]
        if by_role["prime_tower"] == bounds["toolpath_outside"]:
            raise CrealityCfsGateError("The Creality prime tower extrudes beyond the printable area. Move it further inside the plate or make more room for it.")
        if by_role["model"] == bounds["toolpath_outside"]:
            raise CrealityCfsGateError("A Creality model extrudes beyond the printable area. Check part placement and allow room for extrusion and adhesion.")
        raise CrealityCfsGateError("Creality G-code extrudes beyond the printable area. Check the model and prime tower placement.")
    if (bounds["startup_outside"] or policy.prime_signature) and not (
            policy.prime_signature and matches_reviewed_creality_startup(
                gcode, bounds, machine, version=version, width=width, depth=depth)):
        raise CrealityCfsGateError("Expanded Creality startup extrusion did not match the stock prime routine.")
    return purge, bounds


def audit_creality_assigned_parts(raw, sources, tools, *, width, depth):
    """Require actual positive outer-wall extrusion in each labelled source part."""
    import io
    import re

    from .slicer_creality_bounds import _axes, _COMMAND
    from .slicer_creality_plate import audit_creality_plain_object_labels
    from .slicer_prusa_spatial_layers import _bounds

    from .slicer_creality_qualification import expanded_creality_tool_mapping
    if not expanded_creality_tool_mapping(tools, model_count=len(sources)):
        raise CrealityCfsGateError("Expanded Creality output has no validated model-to-tool assignments.")
    audit_creality_plain_object_labels(raw, expected=len(sources))
    bounds = [_bounds(source, width, depth) for source in sources]
    seen = set()
    obj = tool = None
    x = y = z = e = 0.0
    abs_xyz = abs_e = True
    outer = False
    for raw_line in io.BytesIO(raw):
        line = raw_line.decode("utf-8").strip()
        if line.startswith("EXCLUDE_OBJECT_START NAME=Model_"):
            obj = int(line.split("NAME=Model_", 1)[1].split("_", 1)[0]) - 1
            outer = False
        elif line.startswith("EXCLUDE_OBJECT_END "):
            obj = None
        if line.startswith((";TYPE:", ";FEATURE:")):
            outer = line.split(":", 1)[1].strip().lower() == "outer wall"
        code = line.partition(";")[0].strip().upper()
        if match := re.fullmatch(r"T([0-9]{1,2})", code):
            tool = int(match[1])
        if not (match := _COMMAND.match(code)):
            continue
        prefix, number = match.groups()
        command = prefix + str(int(number))
        if command in {"G90", "G91"}:
            abs_xyz = command == "G90"
        elif command in {"M82", "M83"}:
            abs_e = command == "M82"
        elif command == "G92":
            e = _axes(code[match.end():]).get("E", e)
        elif command in {"G0", "G1", "G2", "G3"}:
            axes = _axes(code[match.end():])
            def next_axis(axis, old, absolute):
                return old if axis not in axes else axes[axis] + (0 if absolute else old)
            nx, ny, nz = (next_axis(axis, old, abs_xyz)
                          for axis, old in zip("XYZ", (x, y, z)))
            ne = next_axis("E", e, abs_e)
            if obj is not None and outer and ne > e + 1e-6 and (nx, ny) != (x, y):
                x1, x2, y1, y2, z1, z2 = bounds[obj]
                if tool != tools[obj] or not all(
                        x1 - .4 <= px <= x2 + .4 and y1 - .4 <= py <= y2 + .4
                        and z1 - .3 <= pz <= z2 + .3 for px, py, pz in ((x, y, z), (nx, ny, nz))):
                    raise CrealityCfsGateError(
                        "Creality deposited an assigned wall with the wrong tool or outside its source part.")
                seen.add(obj)
            x, y, z, e = nx, ny, nz, ne
    if len(seen) != len(sources):
        raise CrealityCfsGateError("Creality did not verify deposition on every assigned model.")
