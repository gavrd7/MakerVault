"""Authenticated installer-side Cura profile preview from signed installed releases.

Only the installer API may call this with the installer-owned store root.
The response is read-only candidate metadata; it cannot install user profiles,
set temperatures, activate Cura, slice models or submit G-code.
"""
import json
import hashlib
from pathlib import Path
import re

from .cura_manifest_builder import _unique_object, _no_nonfinite
from .cura_resource_manifest import read_cura_resource_manifest
from .cura_version_store import (
    read_qualified_cura_inventory, read_qualified_cura_version,
    read_cura_preview_selection,
)
from .runner import WorkerError

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_QUERY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./()+-]{0,99}$")
_KINDS = frozenset(("printers", "materials", "instances"))
_MACHINE_DEPTH = 12


def _index_machine(runtime, manifest, machine_id, parsed, resolved):
    if machine_id in resolved:
        return resolved[machine_id]
    current = machine_id
    seen = set()
    ancestry = []
    for _ in range(_MACHINE_DEPTH):
        if not isinstance(current, str) or not _ID.fullmatch(current) or current in seen:
            raise WorkerError("Invalid Cura signed printer ancestry.")
        seen.add(current)
        item = parsed.get(current)
        if item is None:
            path = runtime / "resources" / "definitions" / (current + ".def.json")
            expected = manifest.get("definitions/" + current + ".def.json")
            if (not isinstance(expected, str) or path.is_symlink()
                    or not path.is_file()):
                raise WorkerError("Cura printer definition is not source-bound.")
            try:
                with path.open("rb") as stream:
                    raw = stream.read(1024 * 1024 + 1)
            except OSError:
                raise WorkerError("Invalid Cura printer metadata.") from None
            if len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != expected:
                raise WorkerError("Cura printer definition is not source-bound.")
            try:
                item = json.loads(raw.decode("utf-8-sig"),
                                  object_pairs_hook=_unique_object,
                                  parse_constant=_no_nonfinite)
            except (OSError, UnicodeError, ValueError):
                raise WorkerError("Invalid Cura printer metadata.") from None
            if (not isinstance(item, dict) or type(item.get("version")) is not int
                    or item["version"] != 2 or not isinstance(item.get("name"), str)
                    or not isinstance(item.get("metadata", {}), dict)):
                raise WorkerError("Invalid Cura printer metadata schema.")
            parsed[current] = item
        ancestry.append(item)
        parent = item.get("inherits")
        if parent is None:
            break
        current = parent
    else:
        raise WorkerError("Cura printer metadata lineage exceeds limit.")
    metadata = {}
    for item in reversed(ancestry):
        metadata.update(item.get("metadata", {}))
    leaf = ancestry[0]
    name = leaf["name"]
    if not 0 < len(name) <= 200:
        raise WorkerError("Cura machine display label is invalid.")
    manufacturer = metadata.get("manufacturer", "Unknown")
    if not isinstance(manufacturer, str) or len(manufacturer) > 200:
        raise WorkerError("Cura manufacturer metadata is invalid.")
    result = {
        "definition_id": machine_id, "name": name,
        "manufacturer": manufacturer,
        "version": runtime.name, "status": "preview_only",
        "_visible": metadata.get("visible") is True,
        "_metadata": metadata,
    }
    trains = metadata.get("machine_extruder_trains", {})
    if not isinstance(trains, dict) or len(trains) > 32:
        raise WorkerError("Cura native extruder metadata is invalid.")
    if any(not isinstance(k, str) or not k.isdigit()
           or not isinstance(v, str) or not _ID.fullmatch(v)
           for k, v in trains.items()):
        raise WorkerError("Cura native extruder topology is invalid.")
    result["native_extruder_trains"] = len(trains)
    # Never infer MMU/ACE/AMS logical material count from physical trains.
    resolved[machine_id] = result
    return result


def _nozzle_process_defaults(binding):
    """Display-only MakerVault values, sourced from the actual CLI binding."""
    from backend.core.slicer_cura_preview_contract import checked_cura_process_defaults

    tool = binding.tools[0]
    values = {**binding.settings, **tool}
    mapping = {
        "layer_height": "layer_height", "initial_layer_print_height": "layer_height_0",
        "wall_loops": "wall_line_count", "top_shell_layers": "top_layers",
        "sparse_infill_density": "infill_sparse_density",
        "outer_wall_speed": "speed_wall_0", "inner_wall_speed": "speed_wall_x",
        "sparse_infill_speed": "speed_infill", "travel_speed": "speed_travel",
        "initial_layer_speed": "speed_print_layer_0", "initial_layer_travel_speed": "speed_travel_layer_0",
        "initial_layer_width_percent": "initial_layer_line_width_factor",
        "support_threshold_angle": "support_angle", "support_top_z_distance": "support_top_distance",
        "support_bottom_z_distance": "support_bottom_distance",
        "skirt_loops": "skirt_line_count", "skirt_distance": "skirt_gap", "brim_width": "brim_width",
    }
    result = {field: values[key] for field, key in mapping.items() if key in values}
    # MakerVault's single bottom count must not misrepresent two native counts.
    if values.get("bottom_layers") == values.get("initial_bottom_layers") and "bottom_layers" in values:
        result["bottom_shell_layers"] = values["bottom_layers"]
    for field, key in {
        "sparse_infill_width_percent": "infill_line_width", "outer_wall_width_percent": "wall_line_width_0",
        "inner_wall_width_percent": "wall_line_width_x", "skin_width_percent": "skin_line_width",
    }.items():
        if key in tool:
            result[field] = round(100 * tool[key] / tool["machine_nozzle_size"], 4)
    height = values.get("layer_height")
    for region, side in (("top", "roof"), ("bottom", "bottom")):
        width, spacing = (tool.get(f"support_{side}_{k}") for k in ("line_width", "line_distance"))
        if tool.get(f"support_{side}_pattern") == "grid" and width and spacing:
            result[f"support_interface_{region}_density"] = round(200 * width / spacing, 4)
        thickness = tool.get(f"support_{side}_height")
        if height and thickness is not None:
            layer_count = thickness / height
            if abs(layer_count - round(layer_count)) < 1e-8:
                result[f"support_interface_{region}_layers"] = round(layer_count)
    return checked_cura_process_defaults(result)


def _read_installed_nozzle_recipes(root, payload):
    from backend.core.slicer_cura_preview_contract import (
        MAX_NOZZLE_OPTIONS, NOZZLE_PROFILE_FIELDS, NOZZLE_RECIPE_FIELDS, SHA256,
        preview_nozzle_provenance, preview_nozzle_recipe, preview_selection,
    )
    from .cura_profile_binding import bind_signed_cura_profiles
    from .cura_nozzle_catalogue import signed_nozzle_catalogue
    from .cura_runtime_lock import cura_runtime_lease

    listing = payload["action"] == "nozzle-options"
    fields = NOZZLE_PROFILE_FIELDS if listing else NOZZLE_RECIPE_FIELDS
    if (set(payload) != fields | {"action", "engine", "receipt"}
            or not isinstance(payload["receipt"], str) or not SHA256.fullmatch(payload["receipt"])):
        raise WorkerError("Invalid Cura installed nozzle selector.")
    recipe = (preview_selection(*(payload[key] for key in ("version", "machine", "quality", "material")))
              if listing else preview_nozzle_recipe({key: payload[key] for key in fields}))
    version = recipe["version"]
    with cura_runtime_lease(root, version):
        runtime, report = read_qualified_cura_version(root, version)
        if report["source_receipt_sha256"] != payload["receipt"] or report["candidate_only"] is not True:
            raise WorkerError("The installed Cura recipe source has changed.")
        result = {"engine": "cura", "status": "preview_only", "source_receipt_sha256": payload["receipt"],
                  "selection": recipe}

        def bind(variant, tool_quality, catalogue=None):
            binding = bind_signed_cura_profiles(
                runtime, version, recipe["machine"], 1, preserve_placement=True,
                quality_path=recipe["quality"], material_paths={0: recipe["material"]},
                variant_path=variant, variant_quality_path=tool_quality, source_receipt=payload["receipt"],
                _catalogue_options=catalogue,
            )
            return preview_nozzle_provenance(
                {"variant_path": variant, "variant_quality_path": tool_quality}, binding.sources.get("nozzle"),
            ), _nozzle_process_defaults(binding)

        if not listing:
            nozzle, _ = bind(recipe["variant_path"], recipe["variant_quality_path"])
            return {**result, "nozzle": nozzle}
        from backend.core.slicer_cura_definitions import CuraDefinitionError
        try:
            catalogue = signed_nozzle_catalogue(runtime, version, recipe["machine"], recipe["quality"], recipe["material"])
        except CuraDefinitionError as exc:
            raise WorkerError("The signed Cura nozzle catalogue could not be resolved.") from exc
        if len(catalogue) > MAX_NOZZLE_OPTIONS:
            raise WorkerError("Too many matching Cura nozzle options.")
        options, recognized = [], []
        for row in catalogue:
            try:
                nozzle, defaults = bind(row["variant_path"], row["variant_quality_path"], catalogue)
            except WorkerError:
                recognized.append(row)
            else:
                options.append({**row, "nozzle": nozzle, "process_defaults": defaults})
        return {**result, "options": options, "catalogue_options": recognized}


def read_installed_cura_profiles(engine_store, payload):
    """Handle bounded preview-only selectors for authenticated installer IPC."""
    if not isinstance(payload, dict) or payload.get("engine") != "cura":
        raise WorkerError("Invalid Cura native catalogue request.")
    root = Path(engine_store) / "cura-versions"
    if payload.get("action") == "versions":
        if set(payload) != {"engine", "action"}:
            raise WorkerError("Invalid Cura version inventory request.")
        try:
            root.lstat()
        except FileNotFoundError:
            versions, selection = (), None
        else:
            versions, selection = read_qualified_cura_inventory(root)
        return {"engine": "cura", "status": "preview_only", "versions": versions,
                "selection": selection}
    if payload.get("action") == "preview-selection":
        if set(payload) != {"engine", "action"}:
            raise WorkerError("Invalid Cura preview selection request.")
        try:
            root.lstat()
        except FileNotFoundError:
            selection = None
        else:
            selection = read_cura_preview_selection(root)
        return {"engine": "cura", "status": "preview_only", "selection": selection}
    if payload.get("action") in ("nozzle-recipe", "nozzle-options"):
        return _read_installed_nozzle_recipes(root, payload)
    if payload.get("action") == "official-profiles":
        from .cura_official_profiles import official_cura_profiles
        return official_cura_profiles(root, payload)
    if payload.get("action") == "placement":
        from backend.core.slicer_cura_preview_contract import preview_machine
        from .cura_placed_plate import signed_cura_plate
        if set(payload) != {"engine", "action", "version", "machine"}:
            raise WorkerError("Invalid Cura placement selector.")
        identity = preview_machine(payload["version"], payload["machine"])
        runtime, report = read_qualified_cura_version(root, identity["version"])
        plate = signed_cura_plate(runtime, **identity, receipt=report["source_receipt_sha256"])
        machine = _index_machine(runtime, read_cura_resource_manifest(runtime, identity["version"]),
                                 identity["machine"], {}, {})
        return {"engine": "cura", "status": "preview_only", **identity,
                "source_receipt_sha256": report["source_receipt_sha256"], "bed": plate.public(),
                "machine_name": machine["name"], "machine_manufacturer": machine["manufacturer"]}
    if (payload.get("action") != "search"
            or set(payload) != {"engine", "action", "version",
                                "kind", "query", "offset", "limit"}):
        raise WorkerError("Invalid Cura native catalogue selector.")
    version = payload["version"]
    kind = payload["kind"]
    query = payload["query"]
    offset = payload["offset"]
    limit = payload["limit"]
    if (not isinstance(kind, str) or kind not in _KINDS or not isinstance(query, str)
            or len(query) > 100 or (query and not _QUERY.fullmatch(query))
            or type(offset) is not int or not 0 <= offset <= 20000
            or type(limit) is not int or not 1 <= limit <= 100):
        raise WorkerError("Invalid Cura native search bounds.")
    runtime, receipt = read_qualified_cura_version(root, version)
    if not receipt["candidate_only"]:
        raise WorkerError("Cura profile release is not a candidate.")
    manifest = read_cura_resource_manifest(runtime, version)
    if kind == "printers":
        parsed = {}
        resolved = {}
        entries = []
        for path in sorted(manifest):
            if path.startswith("definitions/") and path.endswith(".def.json"):
                machine_id = path[len("definitions/"):-len(".def.json")]
                machine = _index_machine(runtime, manifest, machine_id, parsed, resolved)
                if machine_id == "fdmprinter":
                    continue
                # Cura visibility is inherited, not only leaf-declared.
                if machine["_visible"]:
                    entries.append({key: value for key, value in machine.items()
                                    if not key.startswith("_")})
        field = "definition_id"
    else:
        prefix = "materials/" if kind == "materials" else (
            "quality/", "variants/", "intent/", "quality_changes/", "variant_buildplates/"
        )
        entries = [
            {"resource_path": path, "version": version, "status": "preview_only"}
            for path in manifest
            if path.startswith(prefix)
        ]
        field = "resource_path"
    terms = query.casefold().split()
    matched = sorted(
        (item for item in entries
         if all(term in " ".join(
             str(item.get(key, "")) for key in
             (("definition_id", "name", "manufacturer") if kind == "printers" else ("resource_path",))
         ).casefold() for term in terms)),
        key=lambda item: (item[field].casefold(), item[field]),
    )
    page = matched[offset:offset + limit]
    end = offset + len(page)
    return {
        "engine": "cura", "version": version, "kind": kind,
        "status": "preview_only", "candidate_only": True,
        "items": page, "total": len(matched), "offset": offset,
        "next_offset": end if end < len(matched) else None,
        "source_receipt_sha256": receipt["source_receipt_sha256"],
    }
