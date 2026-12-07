"""Read-only qualification of a Cura printer candidate from verified release bytes.

This is discovery/preflight, not a slicer installation or printer approval.
Every selection remains tied to the supplied manifest of already hash-checked
release assets; expressions and non-literal settings are reported unresolved.
"""
from dataclasses import dataclass

from .slicer_cura_definitions import CuraDefinitionError, resolve_machine_definition
from .slicer_cura_artwork_source import resolve_verified_cura_artwork
from .slicer_cura_resource_loader import read_verified_resource_bundle
from .slicer_cura_resources import (
    inspect_resource_bundle, compatible_machine_quality_instances,
    qualified_machine_extruders,
)
from .slicer_cura_settings_preview import preview_literal_settings

DEFAULT_PREVIEW_SETTINGS = (
    "layer_height", "layer_height_0", "wall_line_count",
    "infill_sparse_density", "speed_print", "speed_travel",
    "support_enable", "material_bed_temperature",
    "material_print_temperature",
)


@dataclass(frozen=True)
class CuraPrinterCandidate:
    definition_id: str
    name: str
    manufacturer: str
    extruders: tuple
    quality_path: str | None
    compatible_quality_paths: tuple
    literal_settings: dict
    unresolved_settings: tuple
    artwork: dict
    verified_artwork_sources: dict
    needs_procedural_artwork: bool
    status: str = "preview_only"


def inspect_verified_cura_printer(root, manifest, definition_id, *,
                                  quality_path=None, setting_keys=DEFAULT_PREVIEW_SETTINGS):
    """Return an inert printer preview, never an engine capability claim.

    Explicit quality selection must be in the *verified* machine's direct
    or declared official family. No imported profile or unrelated vendor
    value may be substituted as a fallback.
    """
    files = read_verified_resource_bundle(root, manifest)
    catalogue = inspect_resource_bundle(files)
    matching = [entry for entry in catalogue["machines"]
                if entry.definition_id == definition_id]
    if len(matching) != 1:
        raise CuraDefinitionError("Cura printer is not uniquely discoverable.")
    machine = matching[0]
    extruders = qualified_machine_extruders(catalogue, definition_id)
    definitions = {
        path[len("definitions/"):-len(".def.json")]: raw
        for path, raw in files.items() if path.startswith("definitions/")
    }
    quality = compatible_machine_quality_instances(
        catalogue, definition_id, definitions,
    )
    if quality_path is not None:
        if not isinstance(quality_path, str) or quality_path not in quality:
            raise CuraDefinitionError("Selected Cura quality is not compatible.")
        selected = quality[quality_path]
    else:
        selected = None
    preview = preview_literal_settings(
        definition_id, definitions, setting_keys, quality=selected,
    )
    artwork = resolve_verified_cura_artwork(
        resolve_machine_definition(definition_id, definitions).get("metadata", {}),
        files, manifest,
    )
    return CuraPrinterCandidate(
        definition_id=definition_id, name=machine.name,
        manufacturer=machine.manufacturer, extruders=extruders,
        quality_path=quality_path,
        compatible_quality_paths=tuple(sorted(quality)),
        literal_settings=dict(preview.settings),
        unresolved_settings=tuple(preview.unresolved),
        artwork=dict(machine.artwork),
        verified_artwork_sources={
            "texture": artwork.native_texture,
            "texture_sha256": artwork.texture_sha256,
            "mesh": artwork.native_mesh,
            "mesh_sha256": artwork.mesh_sha256,
        },
        needs_procedural_artwork=artwork.fallback,
    )
