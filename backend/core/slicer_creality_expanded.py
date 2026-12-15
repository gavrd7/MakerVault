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
    purge = (audit_legacy_k2_purge(raw) if policy.purge_protocol == "legacy"
             else audit_creality_multicolor_gcode(raw))
    try:
        gcode = raw.decode("utf-8")
        bounds = inspect_creality_extrusion_bounds(gcode, width=width, depth=depth)
    except (UnicodeDecodeError, GcodeExtrusionBoundsError) as exc:
        raise CrealityCfsGateError("Expanded Creality extrusion coordinates could not be verified.") from exc
    if bounds["toolpath_outside"]:
        raise CrealityCfsGateError("Expanded Creality model or purge tower extrudes beyond the printable area.")
    if (bounds["startup_outside"] or policy.prime_signature) and not (
            policy.prime_signature and matches_reviewed_creality_startup(
                gcode, bounds, machine, version=version, width=width, depth=depth)):
        raise CrealityCfsGateError("Expanded Creality startup extrusion did not match the stock prime routine.")
    return purge, bounds
