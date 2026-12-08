"""Creality 7.3.1 verified single-material, multi-model placed STL adapter.

Distinct from its CFS and native modifier project paths.
"""
from .slicer_placed_stl import build_placed_stl


def build_creality_single_filament_plate(objects_with_stl, *, bed_width, bed_depth):
    return build_placed_stl(
        objects_with_stl, bed_width=bed_width, bed_depth=bed_depth)



def build_creality_plain_native_project(objects_with_stl, *, printer, process,
                                       filament, version, bed_width, bed_depth):
    """Package plain models separately; never send the combined STL arranger."""
    from .slicer_creality_project import build_creality_project_candidate
    from .slicer_plate_3mf import build_plate_3mf

    geometry = build_plate_3mf(
        objects_with_stl, bed_width=bed_width, bed_depth=bed_depth,
        native_tool_indices=[0] * len(objects_with_stl))
    return build_creality_project_candidate(
        geometry, printer=printer, process=process, filaments=[filament],
        version=version, bed_width=bed_width, bed_depth=bed_depth, plain_plate=True)


def audit_creality_plain_object_labels(gcode, *, expected):
    """Require a native name and matched print section for each prepared model."""
    import io
    import re
    from .slicer_profiles import SlicerProfileError

    defined, printed = {}, set()
    active = None
    for line in io.BytesIO(gcode):
        if not line.startswith(b"EXCLUDE_OBJECT_"):
            continue
        action, _, rest = line.strip().partition(b" ")
        name = rest.split(b" ", 1)[0]
        model = re.fullmatch(rb"NAME=Model_([1-9][0-9]{0,2})_id_[0-9]{1,4}_copy_0", name)
        if not model:
            raise SlicerProfileError("Creality G-code has an unexpected exclusion object.")
        index = int(model[1])
        if not 1 <= index <= expected:
            raise SlicerProfileError("Creality G-code has an unexpected exclusion object.")
        if action == b"EXCLUDE_OBJECT_DEFINE" and index not in defined:
            defined[index] = name
        elif action == b"EXCLUDE_OBJECT_START" and active is None and defined.get(index) == name:
            active = name
        elif action == b"EXCLUDE_OBJECT_END" and active == name:
            active = None
            printed.add(index)
        else:
            raise SlicerProfileError("Creality G-code has inconsistent exclusion sections.")
    if active is not None or len(defined) != expected or len(printed) != expected:
        raise SlicerProfileError("Creality G-code lost one or more individual print objects.")
