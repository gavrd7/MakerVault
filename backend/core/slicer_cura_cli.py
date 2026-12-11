"""Non-executable CuraEngine CLI planning for an isolated, validated worker.

This does NOT launch CuraEngine or resolve Cura setting stacks. All paths must
be validated against an already isolated worker root by the eventual runner.
Unsupported mesh modifiers and painting are explicitly rejected at this layer.
"""
from dataclasses import dataclass
import re

_SETTING = re.compile(r"^[a-z][a-z0-9_]{0,119}$")
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.stl$")
_OUTPUT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.gcode$")
_DEFINITION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.def\.json$")


class CuraCLIError(ValueError):
    """Unsafe or as-yet-unverified CuraEngine CLI input."""


@dataclass(frozen=True)
class CuraMesh:
    filename: str
    extruder: int = 0
    settings: dict | None = None


def _basename(value, expression, label):
    if not isinstance(value, str) or not expression.fullmatch(value):
        raise CuraCLIError("Invalid " + label + " basename.")
    return value


def _setting_flags(settings):
    if not isinstance(settings, dict) or len(settings) > 512:
        raise CuraCLIError("Invalid Cura settings map.")
    flags = []
    for key, value in sorted(settings.items()):
        if not isinstance(key, str) or not _SETTING.fullmatch(key):
            raise CuraCLIError("Invalid Cura setting name.")
        if isinstance(value, bool):
            literal = "true" if value else "false"
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            import math
            if not math.isfinite(value):
                raise CuraCLIError("Non-finite Cura setting.")
            literal = str(value)
        elif isinstance(value, str):
            literal = value
        else:
            raise CuraCLIError("Invalid Cura setting type.")
        if len(literal) > 256 or any(char in literal for char in "\r\n\x00"):
            raise CuraCLIError("Unsafe Cura setting literal.")
        # These are already-resolved scalar values from a verified profile
        # stack. No expressions or machine scripts may enter via overrides.
        if key in {"machine_start_gcode", "machine_end_gcode"}:
            raise CuraCLIError("Machine scripts require a separate reviewed path.")
        flags.extend(("-s", key + "=" + literal))
    return flags


def build_cura_cli_plan(*, definition, meshes, output, settings=None, extruder_count=1, extruder_settings=None):
    """Return argv without executable or paths, for a bounded simple-mesh slice.

    The worker must prepend its verified binary, resolve basenames only beneath
    owned job/resource directories, enforce time/memory limits and inspect G-code.
    """
    _basename(definition, _DEFINITION, "definition")
    _basename(output, _OUTPUT, "output")
    if not isinstance(extruder_count, int) or isinstance(extruder_count, bool) or not 1 <= extruder_count <= 16:
        raise CuraCLIError("Unsupported Cura extruder count.")
    if not isinstance(meshes, (list, tuple)) or not 1 <= len(meshes) <= 128:
        raise CuraCLIError("Cura slice needs 1-128 approved meshes.")
    if extruder_settings is None:
        extruder_settings = {}
    if not isinstance(extruder_settings, dict) or len(extruder_settings) > extruder_count:
        raise CuraCLIError("Invalid Cura extruder settings.")
    # -s applies to the most recent global, extruder, or mesh focus.
    argv = ["slice", "--force-read-parent", "-j", "definitions/" + definition]
    argv.extend(_setting_flags(settings or {}))
    if any(type(idx) is not int or not 0 <= idx < extruder_count for idx in extruder_settings):
        raise CuraCLIError("Invalid Cura extruder setting index.")
    for idx in sorted(extruder_settings):
        argv.append("-e" + str(idx))
        argv.extend(_setting_flags(extruder_settings[idx]))
    for mesh in meshes:
        if not isinstance(mesh, CuraMesh):
            raise CuraCLIError("Cura mesh must be validated.")
        _basename(mesh.filename, _MODEL, "mesh")
        if not isinstance(mesh.extruder, int) or isinstance(mesh.extruder, bool) or not 0 <= mesh.extruder < extruder_count:
            raise CuraCLIError("Cura mesh extruder is out of range.")
        argv.extend(("-e" + str(mesh.extruder), "-l", "models/" + mesh.filename))
        argv.extend(_setting_flags(mesh.settings or {}))
    argv.extend(("-o", "output/" + output))
    return tuple(argv)
