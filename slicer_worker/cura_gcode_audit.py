"""Bounded structural audit for CuraEngine offline G-code fixtures.

This is not a physical-printer admission test. Printer bounds, G-code flavour,
material/tool deposition, thermal safety and execution permission are separate
checks that must be applied by the normal MakerVault print pipeline.
"""
import math
from pathlib import Path
import re

from .runner import MAX_GCODE_BYTES, WorkerError

_MOVE = re.compile(rb"^\s*G0?[01](?=\s|$)", re.I)
_AXIS = re.compile(rb"(?:^|\s)([XYE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)", re.I)
_MAX_LINE = 128 * 1024


def audit_cura_offline_gcode(path):
    """Require bounded, plain-text, nonempty motion and apparent deposition."""
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise WorkerError("CuraEngine offline output is missing or unsafe.")
    length = source.stat().st_size
    if not 0 < length <= MAX_GCODE_BYTES:
        raise WorkerError("CuraEngine offline output exceeds its byte limit.")
    motions = 0
    candidate_extrusions = 0
    with source.open("rb") as stream:
        for raw in stream:
            if len(raw) > _MAX_LINE or b"\x00" in raw:
                raise WorkerError("CuraEngine offline G-code contains invalid bytes.")
            command = raw.split(b";", 1)[0].strip()
            if not _MOVE.match(command):
                continue
            motions += 1
            axes = {}
            for match in _AXIS.finditer(command):
                value = float(match.group(2))
                if not math.isfinite(value):
                    raise WorkerError("CuraEngine offline G-code contains nonfinite motion.")
                axes[match.group(1).upper()] = value
            if b"E" in axes and axes[b"E"] > 0 and any(axis in axes for axis in (b"X", b"Y")):
                candidate_extrusions += 1
    if not motions or not candidate_extrusions:
        raise WorkerError("CuraEngine offline G-code contains no candidate extrusion moves.")
    return {"motion_lines": motions, "candidate_extrusions": candidate_extrusions}
