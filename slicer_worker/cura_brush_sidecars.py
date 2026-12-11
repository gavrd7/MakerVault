"""Expose the shared Cura atlas validator through the worker error contract."""
from backend.core.slicer_cura_brush_sidecars import (
    AUTOMATIC_CUTTER_MODES,
    SUPPORT_CUTTER_CAPABILITIES,
    CuraBrushSidecarError,
    validate_cura_brush_pair as _validate_cura_brush_pair,
    validate_manual_support_atlas,
    validate_support_cutter,
)
from .runner import WorkerError


def validate_cura_brush_pair(*args, **kwargs):
    try:
        return _validate_cura_brush_pair(*args, **kwargs)
    except CuraBrushSidecarError as exc:
        raise WorkerError(str(exc)) from exc
