"""Native Anycubic tower purge mapping and source-local acceptance contract.

The native stock firmware purge route does not honour manual matrix changes.
This alternate route uses vendor preset keys, not modified firmware macros.
A successful mapping is not a qualification receipt or print authorization.
"""
import io
import math
import zipfile
from xml.etree import ElementTree as ET

from .anycubic_native_feature_admission import validate_expanded_plain_project, CORE_NS
from .anycubic_material_audit import audit_directional_fixture_purge_samples
from .anycubic_native_effects import native_pair_flush_samples_match
from .material_gcode_audit import expected_native_tools
from .runner import WorkerError
from .three_mf_validation import validate_worker_3mf


def _number(value):
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if type(value) not in (str, int, float):
        raise WorkerError("Invalid native tower purge number.")
    try:
        result = float(value)
    except (ValueError, OverflowError) as exc:
        raise WorkerError("Invalid native tower purge number.") from exc
    if not math.isfinite(result):
        raise WorkerError("Invalid native tower purge number.")
    return result


def map_native_tower_flush(printer, process, filaments, *, forward, reverse, multiplier):
    """Build private preset copies; retain geometry, placement and machine macros."""
    if (not isinstance(printer, dict) or not isinstance(process, dict)
            or printer.get("printer_model") != "Anycubic Kobra X"
            or printer.get("nozzle_diameter") != ["0.4"]
            or str(printer.get("single_extruder_multi_material")) != "1"
            or not isinstance(filaments, (list, tuple)) or len(filaments) != 2
            or any(not isinstance(f, dict) or _number(f.get("filament_diameter")) != 1.75
                   for f in filaments)):
        raise WorkerError("Native tower purge requires the reviewed Kobra X two-material profile.")
    if (type(multiplier) not in (int, float) or not .1 <= _number(multiplier) <= 3
            or any(type(v) not in (int, float) or not 0 < _number(v) <= 20000
                   for v in (forward, reverse))):
        raise WorkerError("Invalid native tower purge request.")
    if (_number(process.get("enable_prime_tower")) != 1
            or _number(process.get("prime_tower_width")) != 60
            or any(_number(process.get(key, "0")) != 0 for key in
                   ("flush_into_support", "flush_into_infill", "flush_into_objects"))):
        raise WorkerError("Native tower purge needs an enabled 60 mm tower and no model/support purge.")
    return (
        {**printer, "purge_in_prime_tower": "1", "printer_flush_multiplier": str(multiplier)},
        {**process, "flush_multiplier": str(multiplier),
         "flush_volumes_matrix": ["0", str(forward), str(reverse), "0"]},
    )


def validate_tower_flush_request(request):
    """The independently measured two-direction range; no clamping or rounding."""
    if (not isinstance(request, dict) or set(request) != {"forward", "reverse", "multiplier"}
            or any(type(v) not in (int, float) or not 0 < v <= 20000 for v in request.values())
            or not .1 <= request["multiplier"] <= 3
            or any(not 80 <= request[key] * request["multiplier"] <= 260
                   for key in ("forward", "reverse"))):
        raise WorkerError("Native tower purge requires effective directional volumes of 80–260 mm³.")
    return request.copy()


def source_tower_exclusions(project):
    """Return transformed full model footprints and top Z of two plain sources."""
    # Reuse the existing bounded source parser, including archive/XML
    # declaration, transforms and palette validation. The worker runs
    # without Django/backend-only XML dependencies.
    validate_worker_3mf(project, native_tool_count=2)
    validate_expanded_plain_project(project)
    if expected_native_tools(project) != {0, 1}:
        raise WorkerError("Native tower purge requires two independently assigned materials.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
        ns = CORE_NS
        objects = {obj.get("id"): obj for obj in root.findall(
            f"./{ns}resources/{ns}object")}
        items = root.findall(f"./{ns}build/{ns}item")
        if len(items) != 2 or len(objects) != 2 or len({i.get("objectid") for i in items}) != 2:
            raise WorkerError("Native tower purge requires exactly two plain models.")
        bounds = []
        top = 0.0
        for item in items:
            vertices = objects[item.get("objectid")].findall(
                f"./{ns}mesh/{ns}vertices/{ns}vertex")
            m = tuple(_number(v) for v in item.get("transform", "").split())
            if len(m) != 12 or not vertices:
                raise WorkerError("Invalid native tower purge source geometry.")
            lo, hi = [math.inf] * 3, [-math.inf] * 3
            for vertex in vertices:
                xyz = [_number(vertex.get(axis)) for axis in "xyz"]
                for axis in range(3):
                    value = sum(xyz[j] * m[j*3+axis] for j in range(3)) + m[9+axis]
                    if not math.isfinite(value):
                        raise WorkerError("Invalid native tower purge source geometry.")
                    lo[axis], hi[axis] = min(lo[axis], value), max(hi[axis], value)
            if any(a >= b for a, b in zip(lo, hi)):
                raise WorkerError("Invalid native tower purge source geometry.")
            bounds.append((lo[0]-1, hi[0]+1, lo[1]-1, hi[1]+1))
            top = max(top, hi[2])
        if top <= 1:
            raise WorkerError("No measurable mature-print native purge transitions.")
        return tuple(bounds), top + 1
    except (ValueError, KeyError, OSError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise WorkerError("Invalid native tower purge source geometry.") from exc


def audit_native_tower_flush(raw, project, *, forward, reverse, multiplier):
    """Require every mature-print tool transition to match the requested mm³.

    Model-local extrusion, stationary feed, and comments cannot satisfy this
    contract. Start/first-layer/end firmware purge is not qualified by it.
    """
    bounds, top = source_tower_exclusions(project)
    samples = audit_directional_fixture_purge_samples(
        raw, tower_only=True, model_exclusions=bounds, max_z=top)
    requested = {(0, 1): _number(forward) * _number(multiplier),
                 (1, 0): _number(reverse) * _number(multiplier)}
    if not native_pair_flush_samples_match(samples, requested=requested):
        raise WorkerError("Native tower purge did not match every requested directional volume.")
    return samples
