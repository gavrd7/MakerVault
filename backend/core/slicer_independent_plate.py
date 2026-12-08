"""Plain positioned Workbench plates; never change assembly or paint routes."""

import io
import json
import re

from .slicer_profiles import SlicerProfileError

ENGINES = frozenset({
    "orcaslicer", "bambustudio", "elegooslicer", "snapmakerorca",
    "anycubicslicernext", "prusaslicer",
})
PAINT_FIELDS = ("colour_paint", "support_paint", "seam_paint", "fuzzy_skin_paint")


def plain_placement(objects):
    if not objects:
        return False
    for item in objects:
        if not isinstance(item, dict) or item.get("modifier_volumes") or item.get("process_overrides"):
            return False
        for key in PAINT_FIELDS:
            paint = item.get(key)
            if paint and (not isinstance(paint, dict) or paint.get("regions") or paint.get("faces")):
                return False
        layers = item.get("variable_layer_profile")
        if layers and (not isinstance(layers, dict) or layers.get("bands")):
            return False
    return True


def plain_multifilament_models(objects):
    """Independent whole-model assignments, not paint or typed assemblies."""
    return bool(objects) and len(objects) > 1 and plain_placement(objects)


def enable_object_labels(process, engine, *, filament):
    """Modify only the disposable resolved copy, not the saved profile."""
    if engine == "prusaslicer":
        lines = [line for line in process.splitlines()
                 if not re.match(rb"^\s*gcode_label_objects\s*=", line)]
        return b"\n".join(lines + [b"gcode_label_objects = firmware", b""]), filament
    doc = json.loads(process)
    doc.update(gcode_label_objects="1", exclude_object="1")
    if engine == "anycubicslicernext":
        material = json.loads(filament)
        if not (material.get("filament_colour") or material.get("default_filament_colour")):
            # A stock Anycubic preset may omit its display colour. The
            # selected physical swatch is applied earlier if one exists.
            material["filament_colour"] = ["#FFFFFF"]
            filament = json.dumps(material, separators=(",", ":")).encode()
    return json.dumps(doc, separators=(",", ":")).encode(), filament


def audit_independent_objects(gcode, expected):
    """Recognise the native ID dialects, not merely a printed filename."""
    defined, klipper, marlin, bambu, bambu_starts = set(), set(), set(), set(), set()
    for line in io.BytesIO(gcode):
        if line.startswith(b"EXCLUDE_OBJECT_DEFINE NAME="):
            name = line.split(None, 2)[1]
            if not re.fullmatch(rb"NAME=[a-zA-Z0-9_.-]{1,160}", name):
                raise SlicerProfileError("Invalid native exclusion object identifier.")
            defined.add(name)
        elif line.startswith(b"EXCLUDE_OBJECT_START NAME="):
            klipper.add(line.split(None, 2)[1])
        elif line.startswith(b"M486 S"):
            found = re.match(rb"^M486 S([0-9]{1,3})(?:\s|$)", line)
            if found:
                marlin.add(int(found[1]))
        elif line.startswith(b"; OBJECT_ID: "):
            found = re.match(rb"^; OBJECT_ID: ([0-9]{1,6})(?:\s|$)", line)
            if found:
                bambu.add(int(found[1]))
        elif line.startswith(b"M624 ") and len(line) < 512:
            bambu_starts.add(line.strip())
            if len(bambu_starts) > expected * 16:
                raise SlicerProfileError("Unexpected Bambu object-routing commands.")
        if max(len(defined), len(klipper), len(marlin), len(bambu)) > expected:
            raise SlicerProfileError("Native G-code added unexpected print objects.")
    if defined and len(defined) == expected and defined == klipper:
        return
    if not defined and (len(marlin) == expected or
                        len(bambu) == expected and len(bambu_starts) >= expected):
        return
    raise SlicerProfileError("Native G-code did not keep every placed model independently excludable.")
