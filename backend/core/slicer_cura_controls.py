"""Candidate-only mapping of MakerVault controls to Cura setting keys.

These keys document upstream CuraEngine capability research. A matching key
does not establish parity or authorize running a slicer. The per-face / per-
model annotations require separate native geometry+protocol validation.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class CuraControlCandidate:
    native_settings: tuple[str, ...]
    transport: str
    evidence: str = "candidate"


CURA_CONTROL_CANDIDATES = {
    "layer_height": CuraControlCandidate(("layer_height", "layer_height_0"), "setting"),
    "wall_count": CuraControlCandidate(("wall_line_count",), "setting"),
    "infill": CuraControlCandidate(("infill_sparse_density", "infill_pattern"), "setting"),
    "print_speed": CuraControlCandidate(("speed_print",), "setting"),
    "nozzle_temperature": CuraControlCandidate(("material_print_temperature",), "extruder_setting"),
    "bed_temperature": CuraControlCandidate(("material_bed_temperature",), "setting"),
    "retraction": CuraControlCandidate(("retraction_enable", "retraction_amount"), "extruder_setting"),
    "supports": CuraControlCandidate(("support_enable", "support_type", "support_structure"), "setting"),
    "adhesion": CuraControlCandidate(("adhesion_type", "brim_width"), "setting"),
    "seam_position": CuraControlCandidate(("z_seam_type", "z_seam_position"), "setting"),
    "fuzzy_skin": CuraControlCandidate(("magic_fuzzy_skin_enabled",), "setting"),
    "adaptive_layers": CuraControlCandidate(("adaptive_layer_height_enabled",
                                               "adaptive_layer_height_variation"), "setting"),
    "prime_tower": CuraControlCandidate(("prime_tower_enable",), "setting"),
    "prime_tower_position": CuraControlCandidate(
        ("prime_tower_position_x", "prime_tower_position_y"), "setting"),
    "multi_extruder": CuraControlCandidate(("extruder_nr",), "mesh_assignment"),
    "support_blocker": CuraControlCandidate(("anti_overhang_mesh",), "arcus_nonprinting_mesh"),
    "support_enforcer": CuraControlCandidate((), "mesh_protocol"),
    "infill_modifier": CuraControlCandidate(("infill_mesh",), "arcus_nonprinting_mesh"),
    "negative_volume": CuraControlCandidate(("cutting_mesh",), "arcus_nonprinting_mesh"),
    "colour_paint": CuraControlCandidate((), "arcus_uv_texture_extruder"),
    "seam_paint": CuraControlCandidate((), "arcus_uv_texture_seam"),
    "support_paint": CuraControlCandidate((), "arcus_uv_texture_support"),
    "fuzzy_skin_paint": CuraControlCandidate((), "mesh_protocol"),
    "variable_layer_profile": CuraControlCandidate((), "per_mesh_layer_schedule"),
    "bed_type": CuraControlCandidate((), "buildplate_variant_resource"),
}


def describe_cura_control(name, available_keys=()):
    """Return advisory mapping information; never a 'supported' flag."""
    candidate = CURA_CONTROL_CANDIDATES.get(name)
    if candidate is None:
        return {
            "status": "unmapped", "native_settings": (),
            "transport": "unknown", "present": False,
        }
    keys = frozenset(available_keys)
    return {
        "status": "candidate",
        "native_settings": candidate.native_settings,
        "transport": candidate.transport,
        "present": bool(candidate.native_settings) and all(
            name in keys for name in candidate.native_settings
        ),
    }
