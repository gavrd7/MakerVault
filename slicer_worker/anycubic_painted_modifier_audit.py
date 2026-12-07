"""Bounded source-local two-tool proof for isolated painted positive modifiers.

The worker has already validated the source 3MF's signed modifier graph.
A T1 selection or purge tower alone cannot qualify a painted source: require
actual positive-E XY lines from T0 and T1 inside the *printable* part, never
inside a nonprinting modifier or elsewhere on the plate. This proves offline
material deposition, not precise facet boundaries or regional infill change.
"""
import io
import math
import re
import zipfile
from xml.etree import ElementTree as ET

from .modifier_3mf_validation import NS
from .runner import WorkerError

_WORD = re.compile(r"(?<!\S)([XYZE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)


def audit_anycubic_painted_modifier_model(gcode, project):
    if (not isinstance(gcode, bytes) or not 0 < len(gcode) <= 64 * 1024 * 1024
            or not isinstance(project, bytes) or not 0 < len(project) <= 32 * 1024 * 1024):
        raise WorkerError("Invalid Anycubic painted-modifier audit source.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as package:
            info = package.getinfo("3D/3dmodel.model")
            if not 0 < info.file_size <= 32 * 1024 * 1024:
                raise WorkerError("Anycubic painted source XML exceeds audit budget.")
            raw = package.read(info)
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise WorkerError("Unsafe native Anycubic source geometry.")
        root = ET.fromstring(raw)
        objects = root.findall(NS + "resources/" + NS + "object")
        if len(objects) != 3:
            raise WorkerError("Anycubic painted-modifier source must have one printable volume.")
        vertices = objects[1].findall(NS + "mesh/" + NS + "vertices/" + NS + "vertex")
        if not 4 <= len(vertices) <= 500000:
            raise WorkerError("Invalid Anycubic painted source vertices.")
        points = [tuple(float(node.get(axis)) for axis in "xyz") for node in vertices]
        if any(not all(math.isfinite(v) and abs(v) <= 20000 for v in p)
               for p in points):
            raise WorkerError("Nonfinite Anycubic painted source geometry.")
        bounds = tuple((min(p[i] for p in points), max(p[i] for p in points))
                       for i in range(3))
        if any(hi - lo < .5 for lo, hi in bounds):
            raise WorkerError("Anycubic painted source is too small for a spatial audit.")
    except WorkerError:
        raise
    except (OSError, KeyError, ValueError, TypeError, OverflowError,
            zipfile.BadZipFile, ET.ParseError) as exc:
        raise WorkerError("Cannot resolve Anycubic painted source bounds.") from exc

    xyz = {"X": None, "Y": None, "Z": None}
    absolute_xyz = absolute_e = True
    active = None
    last_e = {}
    counted = {0: 0, 1: 0}
    try:
        for number, raw_line in enumerate(io.BytesIO(gcode)):
            if number >= 2_000_000 or len(raw_line) > 16384:
                raise WorkerError("Anycubic painted-modifier G-code exceeds audit bounds.")
            command = raw_line.decode("utf-8").partition(";")[0].strip().upper()
            if not command:
                continue
            op = command.split(None, 1)[0]
            if op.startswith("T") and op[1:].isdigit():
                active = int(op[1:])
                continue
            if op in ("G90", "G91"):
                absolute_xyz = op == "G90"
                continue
            if op in ("M82", "M83"):
                absolute_e = op == "M82"
                continue
            if op not in ("G0", "G00", "G1", "G01", "G92"):
                continue
            values = {key.upper(): float(value) for key, value in _WORD.findall(command)}
            if any(not math.isfinite(value) or abs(value) > 1e9
                   for value in values.values()):
                raise WorkerError("Invalid Anycubic painted-modifier G-code coordinates.")
            old = xyz.copy()
            if op == "G92":
                for axis in xyz:
                    if axis in values:
                        xyz[axis] = values[axis]
                if "E" in values and active is not None:
                    last_e[active] = values["E"]
                continue
            for axis in xyz:
                if axis in values:
                    xyz[axis] = (values[axis] if absolute_xyz or old[axis] is None
                                 else old[axis] + values[axis])
            if active is None or "E" not in values:
                continue
            previous = last_e.get(active, 0.)
            delta = values["E"] - previous if absolute_e else values["E"]
            last_e[active] = values["E"] if absolute_e else previous + values["E"]
            # The global material checker requires the requested tools but
            # does not reject additional depositing tools. Extra-tool purge
            # outside the model or stationary extrusion is still unsafe on
            # a two-material candidate (and must not imply ACE routing).
            if delta > 1e-6 and active not in counted:
                raise WorkerError(
                    "Unexpected native tool deposited during painted modifier slicing.")
            if (op not in ("G1", "G01") or delta <= 1e-6
                    or any(old[k] is None or xyz[k] is None for k in xyz)
                    or old["X"] == xyz["X"] and old["Y"] == xyz["Y"]):
                continue
            # Both endpoints must belong to the original printed mesh, not
            # merely intersect its wide bounding box from a purge tower.
            if all(bounds[i][0] - .15 <= point[axis] <= bounds[i][1] + .15
                   for point in (old, xyz)
                   for i, axis in enumerate("XYZ")):
                if active not in counted:
                    raise WorkerError("Unexpected native tool deposited inside painted source.")
                counted[active] += 1
    except UnicodeDecodeError as exc:
        raise WorkerError("Anycubic painted-modifier G-code is not UTF-8.") from exc
    if min(counted.values()) < 10:
        raise WorkerError(
            "Both Anycubic painted source tools must deposit inside the printable model.")
    return {"source_positive_e_moves_by_tool": counted,
            "modifier_effect_qualified": False,
            "physical_ace_mapping_verified": False}
