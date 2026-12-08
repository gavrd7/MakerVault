"""Read exact rectangular XY plate bounds from a resolved native machine preset.

This deliberately rejects shifted, circular and exclusion-zone plates until
they have a verified mapping to MakerVault's centred visual coordinates.
"""
import json
import math
import re
from .slicer_profiles import SlicerProfileError
from .slicer_native_resolution import resolved_native_profile

CREALITY_POINT = re.compile(r"^([+-]?\d+(?:\.\d+)?)x([+-]?\d+(?:\.\d+)?)$")


def trusted_plate_dimensions(profile):
    return _trusted_native_rectangle(profile, independent=False)[:2]


def independent_plate_geometry(profile):
    """Use real bed bounds and their origin only for plain independent projects."""
    return _trusted_native_rectangle(profile, independent=True)


def _trusted_native_rectangle(profile, *, independent):
    if profile.kind != "printer":
        raise SlicerProfileError("A native machine profile is required.")
    raw = resolved_native_profile(profile)
    if profile.engine == "prusaslicer":
        # Prusa native FFF presets are bounded, flattened INI files rather
        # than Orca-compatible JSON. Accept only origin-rectangular beds.
        from .slicer_prusa_plate import prusa_native_bed_dimensions
        return (*prusa_native_bed_dimensions(raw), (0, 0), ())
    record = json.loads(raw)
    values = record.get("printable_area")
    if profile.engine == "crealityprint" and isinstance(values, str):
        points = []
        for raw_point in values.split(","):
            match = CREALITY_POINT.fullmatch(raw_point.strip())
            if not match:
                raise SlicerProfileError("Creality printable polygon is invalid.")
            points.append([float(match.group(1)), float(match.group(2))])
    elif (profile.engine in {"orcaslicer", "bambustudio", "elegooslicer"}
          or independent and profile.engine in {"snapmakerorca", "anycubicslicernext"}) and isinstance(values, list):
        points = []
        for raw_point in values:
            if not isinstance(raw_point, str):
                raise SlicerProfileError("Orca printable polygon is invalid.")
            match = CREALITY_POINT.fullmatch(raw_point.replace(",", "x").strip())
            if not match:
                raise SlicerProfileError("Orca printable polygon is invalid.")
            points.append([float(match.group(1)), float(match.group(2))])
    else:
        raise SlicerProfileError("Native printable geometry is not available.")
    if len(points) not in (4, 5) or any(not all(math.isfinite(v) for v in p) for p in points):
        raise SlicerProfileError("Rectangular native plate required for multi-object slicing.")
    if len(points) == 5 and points[-1] == points[0]:
        points.pop()
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    expected = {(xmin, ymin), (xmin, ymax), (xmax, ymin), (xmax, ymax)}
    if (set(map(tuple, points)) != expected or len(set(map(tuple, points))) != 4
            or not 1 <= xmax - xmin <= 1000 or not 1 <= ymax - ymin <= 1000
            or (not (independent and profile.engine == "snapmakerorca")
                and (abs(xmin) > 0.01 or abs(ymin) > 0.01))
            or min(xmin, ymin) < -0.01 or max(xmax, ymax) > 1000):
        raise SlicerProfileError("Non-origin rectangular plates need a verified mapping.")
    # Bed cut-outs and excluded regions require their own checker.
    exclusion = record.get("bed_exclude_area") or record.get("printable_area_exclude")
    # Orca native parents commonly encode an empty exclusion as ["0x0"],
    # while printer children can encode the identical sentinel as "0x0".
    # Accept these exact empty sentinels, not arbitrary excluded areas.
    empty_exclusion = (
        exclusion is None or exclusion == "" or exclusion == "0" or
        exclusion == "0x0" or exclusion == [] or exclusion == ["0x0"] or
        exclusion == ["0"] or exclusion == ["0", "0"] or exclusion == "0x0,0x0"
    )
    # Bambu's native 3MF CLI retains its printer-specific excluded regions;
    # use a rectangular outer bound for plate placement, without stripping
    # bed_exclude_area from the native printer preset passed to the engine.
    # All final model/bed validation remains the native slicer's responsibility.
    rectangles = ()
    if not empty_exclusion:
        if independent:
            zone = exclusion.split(",") if isinstance(exclusion, str) else exclusion
            coordinates = []
            if isinstance(zone, (list, tuple)):
                for value in zone:
                    match = CREALITY_POINT.fullmatch(value.strip()) if isinstance(value, str) else None
                    if match:
                        coordinates.append(tuple(map(float, match.groups())))
            if len(coordinates) == 5 and coordinates[-1] == coordinates[0]:
                coordinates.pop()
            if len(coordinates) != 4:
                raise SlicerProfileError("Native bed exclusions need one verified rectangle.")
            x1, x2 = sorted({x for x, _ in coordinates}) if len({x for x, _ in coordinates}) == 2 else (0, 0)
            y1, y2 = sorted({y for _, y in coordinates}) if len({y for _, y in coordinates}) == 2 else (0, 0)
            if (set(coordinates) != {(x1, y1), (x2, y1), (x2, y2), (x1, y2)}
                    or not xmin <= x1 < x2 <= xmax or not ymin <= y1 < y2 <= ymax):
                raise SlicerProfileError("Native bed exclusion rectangle does not fit the build area.")
            rectangles = ((x1, y1, x2, y2),)
        elif profile.engine != "bambustudio":
            raise SlicerProfileError(
                "Native printable-area exclusion is non-empty; mapped exclusion zones "
                "are not yet supported for multi-object slicing."
            )
    if independent:
        return float(xmax - xmin), float(ymax - ymin), (xmin, ymin), rectangles
    return float(xmax), float(ymax), (0, 0), ()
