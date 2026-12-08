"""Worker-local contract for independently positioned plain projects."""

import re

from .runner import WorkerError

ENGINES = frozenset({
    "orcaslicer", "bambustudio", "elegooslicer", "snapmakerorca",
    "anycubicslicernext", "prusaslicer",
})


def object_count(workdir):
    marker = workdir / "independent-plate.marker"
    if marker.is_symlink() or (marker.exists() and not marker.is_file()):
        raise WorkerError("Invalid independent plate marker.")
    if not marker.exists():
        return None
    if marker.stat().st_size > 3:
        raise WorkerError("Invalid independent plate marker.")
    data = marker.read_bytes()
    if not re.fullmatch(rb"[1-9][0-9]{0,2}", data) or int(data) > 200:
        raise WorkerError("Invalid independent plate marker.")
    return int(data)
