"""Resolve explicit installed Cura nozzle-quality relationships without admitting execution."""
from pathlib import Path
import math
import re

from defusedxml import ElementTree as ET
from backend.core.slicer_cura_definitions import resolve_machine_definition
from backend.core.slicer_cura_material_settings import inspect_cura_material_settings
from backend.core.slicer_cura_resources import parse_instance, parse_material
from backend.core.slicer_cura_settings_preview import _literal, preview_literal_settings
from .cura_resource_manifest import read_cura_resource_manifest
from .runner import WorkerError

_XML = "{http://www.ultimaker.com/material}"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_MATERIAL_SUFFIX = ".xml.fdm_material"


def _material_ids(resources, manifest, path, raw, material):
    from .cura_profile_binding import _read_signed

    container_id = Path(path).name.removesuffix(_MATERIAL_SUFFIX)
    keys = {container_id}
    # Cura's generic 1.75 mm profiles share nozzle/quality metadata with
    # their generic base family. Require both signed authored identities.
    if (material.generic_values.get("material_diameter") == 1.75 and container_id.startswith("generic_")
            and container_id.endswith("_175")):
        base = path.removesuffix("_175" + _MATERIAL_SUFFIX) + _MATERIAL_SUFFIX
        if base in manifest:
            name = parse_material(raw)
            alias = parse_material(_read_signed(resources, manifest, base, 512 * 1024))
            if (name["brand"] == alias["brand"] == "Generic" and name["material"]
                    and name["material"] == alias["material"]):
                keys.add(container_id.removesuffix("_175"))
    return keys


def _hardware_allowed(raw, manufacturer, products, nozzle):
    # Inspect only the signed XML declarations, never evaluate settings.
    data = ET.fromstring(raw).find(_XML + "settings")
    if data is None:
        return False
    parents = [data]
    owners = [item for item in data.findall(_XML + "machine") if any(
        ident.get("manufacturer") == manufacturer and ident.get("product") in products
        for ident in item.findall(_XML + "machine_identifier"))]
    if len(owners) > 1:
        return False  # No guessed precedence for conflicting declarations.
    if owners:
        parents.extend(owners)
        hotends = [item for item in owners[0].findall(_XML + "hotend") if item.get("id") == nozzle]
        if len(hotends) > 1:
            return False
        parents.extend(hotends)
    allowed = True
    for parent in parents:
        flags = [((s.text or "").strip().lower()) for s in parent.findall(_XML + "setting")
                 if s.get("key") == "hardware compatible"]
        if flags:
            if len(flags) != 1 or flags[0] not in ("yes", "no", "true", "false"):
                return False
            allowed = flags[0] in ("yes", "true")
    return allowed


def signed_nozzle_catalogue(runtime, version, machine, quality_path, material_path, *, manifest=None):
    """Recognise explicit compatible single-train pairs, independently of slicing evidence."""
    from .cura_profile_binding import _lineage, _read_signed

    data = Path(runtime) / "resources"
    manifest = read_cura_resource_manifest(runtime, version) if manifest is None else manifest
    defs = _lineage(data, manifest, machine)
    resolved = resolve_machine_definition(machine, defs)
    meta = resolved["metadata"]
    trains = meta.get("machine_extruder_trains")
    if meta.get("visible") is not True or not isinstance(trains, dict) or set(trains) != {"0"}:
        return ()
    train = trains["0"]
    train_defs = _lineage(data, manifest, train, train=True)
    global_quality = parse_instance(_read_signed(data, manifest, quality_path, 256 * 1024))
    qdef, qmeta = global_quality["definition"], global_quality["metadata"]
    qtype = qmeta.get("quality_type")
    quality_family = meta.get("quality_definition")
    if (global_quality["type"] != "quality" or not _ID.fullmatch(qtype or "")
            or qmeta.get("global_quality", "").lower() != "true"
            or qmeta.get("variant") or "position" in qmeta
            or qdef not in defs or qdef not in {machine, quality_family}):
        return ()
    raw_material = _read_signed(data, manifest, material_path, 512 * 1024)
    manufacturer = meta.get("manufacturer")
    product = resolved["name"]
    material = inspect_cura_material_settings(raw_material, manufacturer=manufacturer, product=product)
    diameter = material.machine_values.get("material_diameter", material.generic_values.get("material_diameter"))
    target = preview_literal_settings(train, train_defs, {"material_diameter"}).settings.get("material_diameter")
    if target is None:
        target = preview_literal_settings(machine, defs, {"material_diameter"}).settings.get("material_diameter")
    if target is None or diameter is None or not math.isclose(target, diameter, rel_tol=0, abs_tol=.05):
        return ()
    identifiers = _material_ids(data, manifest, material_path, raw_material, material)
    # Some native families (e.g. Dagoma) author the material on both the
    # global and nozzle quality. A matching tool quality never cancels
    # an incompatible declaration on its selected global quality.
    if "material" in qmeta and qmeta["material"] not in identifiers:
        return ()
    variant_defs = {machine, train}
    family = meta.get("variant_definition")
    if isinstance(family, str) and family in defs:
        variant_defs.add(family)
    variant_paths = sorted(p for p in manifest if p.startswith("variants/") and p.endswith(".inst.cfg"))
    if len(variant_paths) > 4096:
        raise WorkerError("Signed Cura variant catalogue exceeds its budget.")
    variants = {}
    for path in variant_paths:
        profile = parse_instance(_read_signed(data, manifest, path, 256 * 1024))
        name = profile["name"]
        if (profile["type"] != "variant" or profile["definition"] not in variant_defs
                or profile["metadata"].get("hardware_type") != "nozzle" or not 0 < len(name) <= 100
                or not name.isprintable()
                or "machine_nozzle_size" not in profile["values"]):
            continue
        value = _literal(profile["values"]["machine_nozzle_size"], "float")
        if .1 <= value <= 2:
            variants.setdefault(name, []).append((profile["definition"] in {machine, train}, path, value))
    if not variants:
        return ()
    # Signed definitions and tool qualities do not have to live in the
    # same directory as the global quality (several manufacturer trees
    # place machine variants at top level). Filter by authored identities.
    quality_paths = sorted(p for p in manifest if p.startswith("quality/") and p.endswith(".inst.cfg"))
    if len(quality_paths) > 8192:
        raise WorkerError("Signed Cura quality catalogue exceeds its budget.")
    by_variant = {}
    for path in quality_paths:
        profile = parse_instance(_read_signed(data, manifest, path, 256 * 1024))
        tags = profile["metadata"]
        if (profile["type"] == "quality" and profile["definition"] in {qdef, machine, train}
                and tags.get("quality_type") == qtype and tags.get("material") in identifiers
                and tags.get("variant") in variants and tags.get("global_quality", "").lower() != "true"
                and "position" not in tags):
            # Prefer an exact material and machine/tool definition over a
            # generic alias or family match. Equal-priority ties are ambiguous.
            rank = (tags["material"] == Path(material_path).name.removesuffix(_MATERIAL_SUFFIX),
                    profile["definition"] in {machine, train})
            by_variant.setdefault(tags["variant"], []).append((rank, path))
    matches = []
    for name, entries in variants.items():
        options = by_variant.get(name)
        if not options or not _hardware_allowed(raw_material, manufacturer, (product, machine), name):
            continue
        variant_rank = max(item[0] for item in entries)
        variant_picks = [(path, value) for key, path, value in entries if key == variant_rank]
        quality_rank = max(item[0] for item in options)
        picks = [path for key, path in options if key == quality_rank]
        if len(picks) != 1 or len(variant_picks) != 1:
            continue
        path, nozzle = variant_picks[0]
        tool = picks[0]
        matches.append({"variant_path": path, "variant_quality_path": tool, "variant_name": name, "nozzle": {
            "resource": path, "sha256": manifest[path], "diameter_mm": nozzle,
            "tool_quality_resource": tool, "tool_quality_sha256": manifest[tool],
        }})
    return tuple(sorted(matches, key=lambda row: (row["nozzle"]["diameter_mm"], row["variant_path"])))
