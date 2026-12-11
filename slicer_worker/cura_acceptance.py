"""Explicit operator-only staging CuraEngine acceptance.

Example (inside a sandboxed test worker with manually validated installation):
  python3 -m slicer_worker.cura_acceptance --runtime /opt/cura-staging/5.14.0 \
      --scratch /tmp/curatest-job

The scratch directory must contain input.stl and no output.gcode. The runtime
must have a trusted, installer-generated manifest and a validated executable.
This entrypoint is NOT linked to MakerVault's HTTP worker or printer submission.
"""
import argparse
import json
import math
from pathlib import Path
import re

from .cura_runtime_manifest import read_staged_cura_runtime
from .cura_machine_profile import derive_cura_machine_contract
from .cura_runner import run_cura_offline


def run_staged_acceptance(runtime_root, scratch_root, *, machine_id=None,
                          layer_height=0.2, extruder_count=1, extra_models=(),
                          infill_density=None, wall_count=None, supports=None,
                          mesh_settings=None, tool_temperatures=None,
                          tool_retractions=None, fuzzy_skin=None,
                          adaptive_layers=None, adaptive_variation=None,
                          adhesion=None, prime_tower=None,
                          prime_tower_xy=None, timeout_seconds=300, _profile_binding=None,
                          _preserve_placement=False, _first_tool=0, _infill_region_density=None,
                          _runtime_lease_fd=None, _queued_job=False):
    if (type(layer_height) not in (int, float) or
            not 0.04 <= layer_height <= 0.8):
        raise ValueError("Invalid Cura offline layer height.")
    if (infill_density is not None and (
            type(infill_density) not in (int, float)
            or not 0 <= infill_density <= 100)):
        raise ValueError("Invalid Cura offline infill density.")
    if wall_count is not None and (
            type(wall_count) is not int or not 0 <= wall_count <= 20):
        raise ValueError("Invalid Cura offline wall count.")
    if supports is not None and type(supports) is not bool:
        raise ValueError("Invalid Cura offline support selection.")
    if type(extruder_count) is not int or not 1 <= extruder_count <= 16:
        raise ValueError("Invalid Cura offline extruder count.")
    # Reviewed Cura 5.14 native scalar setting keys, operator-only. The
    # corresponding toolpath effect still requires real G-code comparison;
    # this interface grants no painting or production feature support.
    for flag, name in ((fuzzy_skin, "fuzzy skin"),
                       (adaptive_layers, "adaptive layers"),
                       (prime_tower, "prime tower")):
        if flag is not None and type(flag) is not bool:
            raise ValueError("Invalid Cura " + name + " selection.")
    if adhesion is not None and adhesion not in ("skirt", "brim", "raft", "none"):
        raise ValueError("Invalid Cura native adhesion style.")
    if adaptive_variation is not None and (
            adaptive_layers is not True
            or type(adaptive_variation) not in (int, float)
            or not math.isfinite(adaptive_variation)
            or not 0 <= adaptive_variation <= 0.4):
        raise ValueError("Invalid Cura adaptive layer variation.")
    if prime_tower is True and extruder_count < 2:
        raise ValueError("Native Cura prime tower requires multiple logical tools.")
    if prime_tower_xy is not None and (
            prime_tower is not True
            or not isinstance(prime_tower_xy, (tuple, list))
            or len(prime_tower_xy) != 2
            or any(type(v) not in (int, float) or not math.isfinite(v)
                   or not 0 <= v <= 1000 for v in prime_tower_xy)):
        raise ValueError("Invalid native Cura prime tower position.")
    # Preserve native tool identities from the shared material-slot selector.
    scoped = ({tool: dict(values) for tool, values in _profile_binding.tools.items()}
              if _profile_binding else {})
    for values, key, minimum, maximum in (
        (tool_temperatures, "material_print_temperature", 0, 450),
        (tool_retractions, "retraction_amount", 0, 40),
    ):
        if values is None:
            continue
        if not isinstance(values, dict) or len(values) > extruder_count:
            raise ValueError("Invalid Cura tool settings.")
        for index, value in values.items():
            if (type(index) is not int or not 0 <= index < extruder_count
                    or type(value) not in (int, float)
                    or not math.isfinite(value) or not minimum <= value <= maximum):
                raise ValueError("Invalid Cura scoped tool setting.")
            tool_values = scoped.setdefault(index, {})
            tool_values[key] = value
            if _profile_binding and key == "material_print_temperature":
                # Profile validation derived first/initial/final targets from
                # the exact reviewed formulas. Do not mix an override with
                # stale targets that were calculated for a different nominal.
                if any(k != key and k.startswith("material_") for k in tool_values):
                    raise ValueError("Use either the bound Cura material or a manual print temperature for this tool.")
    settings = dict(_profile_binding.settings) if _profile_binding else {}
    settings.update(layer_height=layer_height, machine_extruder_count=extruder_count)
    if infill_density is not None:
        settings["infill_sparse_density"] = infill_density
    if wall_count is not None:
        settings["wall_line_count"] = wall_count
    if supports is not None:
        settings["support_enable"] = supports
    if fuzzy_skin is not None:
        settings["magic_fuzzy_skin_enabled"] = fuzzy_skin
    if adaptive_layers is not None:
        settings["adaptive_layer_height_enabled"] = adaptive_layers
    if adaptive_variation is not None:
        settings["adaptive_layer_height_variation"] = adaptive_variation
    if adhesion is not None:
        settings["adhesion_type"] = adhesion
    if prime_tower is not None:
        settings["prime_tower_enable"] = prime_tower
    if prime_tower_xy is not None:
        settings["prime_tower_position_x"] = prime_tower_xy[0]
        settings["prime_tower_position_y"] = prime_tower_xy[1]
    root = Path(runtime_root)
    if machine_id is None:
        runtime = read_staged_cura_runtime(root)
    elif (root / "source-receipt.json").is_file():
        # A source-sealed official distribution must derive per-printer
        # settings only from independently hashed release resources.
        runtime = derive_cura_machine_contract(root, machine_id)
    else:
        # Backward-compatible manually reviewed operator fixtures have
        # prebuilt, immutable per-printer manifests. This never grants
        # eligibility in the qualified store or HTTP worker.
        runtime = read_staged_cura_runtime(root, machine_id=machine_id)
    result = run_cura_offline(
        runtime.binary,
        Path(scratch_root),
        runtime.resources,
        definition=runtime.machine_id + ".def.json",
        definition_sha256=runtime.definition_sha256,
        parent_hashes=runtime.parent_hashes,
        binary_sha256=runtime.binary_sha256,
        loader_mode=runtime.loader_mode,
        library_hashes=runtime.library_hashes,
        settings=settings,
        extruder_count=extruder_count, extra_models=extra_models,
        mesh_settings=mesh_settings,
        extruder_settings=scoped,
        timeout_seconds=timeout_seconds,
        **({"_runtime_lease_fd": _runtime_lease_fd} if _runtime_lease_fd is not None else {}),
        **({"_queued_job": True} if _queued_job else {}),
        **({"_preserve_placement": True} if _preserve_placement else {}),
        **({"_first_tool": _first_tool} if _first_tool else {}),
        **({"_infill_region_density": _infill_region_density} if _infill_region_density is not None else {}),
    )
    # Report the staging slice and version, never grant production capability.
    return {
        "version": runtime.version,
        "status": result["status"],
        "bytes": result["bytes"],
        "audit": result["audit"],
        "candidate_only": True,
        "models": 1 + len(extra_models),
        "extruders": extruder_count,
        "tool_settings": scoped,
        "controls": {key: value for key, value in settings.items()
                     if key != "machine_extruder_count"},
    }


_TOOL_VALUE = re.compile(r"^([0-9]{1,2}):([0-9]+(?:\.[0-9]+)?)$")


def _parse_tool_values(items, *, maximum):
    """Parse repeated operator-only N:VALUE options into native tool slots."""
    if not isinstance(items, list) or len(items) > 16:
        raise ValueError("Too many Cura tool overrides.")
    result = {}
    for entry in items:
        match = _TOOL_VALUE.fullmatch(entry) if isinstance(entry, str) else None
        if match is None:
            raise ValueError("Invalid Cura tool override.")
        index = int(match.group(1))
        value = float(match.group(2))
        if index in result or index >= 16 or not 0 <= value <= maximum:
            raise ValueError("Duplicate or unbounded Cura tool override.")
        result[index] = value
    return result


_MESH_ASSIGNMENT = re.compile(r"^(model_[1-9][0-9]?\.stl):([0-9]{1,2})$")


def _parse_mesh_assignments(items):
    if not isinstance(items, list) or len(items) > 11:
        raise ValueError("Too many Cura candidate mesh assignments.")
    parsed = []
    for raw in items:
        if not isinstance(raw, str):
            raise ValueError("Invalid Cura mesh assignment.")
        match = _MESH_ASSIGNMENT.fullmatch(raw)
        if match is None:
            raise ValueError("Cura mesh assignments must use model_N.stl:extruder.")
        parsed.append((match.group(1), int(match.group(2))))
    return tuple(parsed)


def _parse_native_mesh_roles(items):
    allowed = {"cutting_mesh", "anti_overhang_mesh", "infill_mesh"}
    if not isinstance(items, list) or len(items) > 11:
        raise ValueError("Too many Cura native mesh-role assignments.")
    assigned = {}
    for item in items:
        if not isinstance(item, str) or ":" not in item:
            raise ValueError("Invalid Cura native mesh-role assignment.")
        filename, role = item.split(":", 1)
        if (not _MESH_ASSIGNMENT.fullmatch(filename + ":0")
                or role not in allowed or filename in assigned):
            raise ValueError("Unsafe Cura native mesh-role selector.")
        assigned[filename] = {role: True}
    return assigned


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run a pinned staging CuraEngine slice")
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--machine", help="Existing installer-pinned machine manifest ID")
    parser.add_argument("--layer-height", default=0.2, type=float)
    parser.add_argument("--extruders", default=1, type=int)
    parser.add_argument("--infill-density", type=float)
    parser.add_argument("--wall-count", type=int)
    parser.add_argument("--fuzzy-skin", choices=("on", "off"))
    parser.add_argument("--adaptive-layers", choices=("on", "off"))
    parser.add_argument("--adaptive-variation", type=float)
    parser.add_argument("--adhesion", choices=("skirt", "brim", "raft", "none"))
    parser.add_argument("--prime-tower", choices=("on", "off"))
    parser.add_argument("--prime-tower-x", type=float)
    parser.add_argument("--prime-tower-y", type=float)
    parser.add_argument("--tool-temperature", action="append", default=[],
                        help="Candidate-only logical tool index:temperature C")
    parser.add_argument("--tool-retraction", action="append", default=[],
                        help="Candidate-only logical tool index:retraction mm")
    parser.add_argument("--supports", choices=("on", "off"))
    parser.add_argument("--extra-mesh", action="append", default=[],
                        help="Additional staged model_N.stl:extruder assignment")
    parser.add_argument("--mesh-role", action="append", default=[],
                        help="Optional verified model_N.stl:cutting_mesh/infill_mesh/anti_overhang_mesh")
    parser.add_argument("--timeout", default=300, type=int)
    arguments = parser.parse_args(argv)
    result = run_staged_acceptance(
        arguments.runtime, arguments.scratch,
        machine_id=arguments.machine,
        layer_height=arguments.layer_height,
        extruder_count=arguments.extruders,
        extra_models=_parse_mesh_assignments(arguments.extra_mesh),
        infill_density=arguments.infill_density,
        wall_count=arguments.wall_count,
        supports=None if arguments.supports is None else arguments.supports == "on",
        fuzzy_skin=None if arguments.fuzzy_skin is None else arguments.fuzzy_skin == "on",
        adaptive_layers=None if arguments.adaptive_layers is None else arguments.adaptive_layers == "on",
        adaptive_variation=arguments.adaptive_variation,
        adhesion=arguments.adhesion,
        prime_tower=None if arguments.prime_tower is None else arguments.prime_tower == "on",
        prime_tower_xy=(arguments.prime_tower_x, arguments.prime_tower_y)
            if arguments.prime_tower_x is not None or arguments.prime_tower_y is not None
            else None,
        mesh_settings=_parse_native_mesh_roles(arguments.mesh_role),
        tool_temperatures=_parse_tool_values(arguments.tool_temperature, maximum=450),
        tool_retractions=_parse_tool_values(arguments.tool_retraction, maximum=40),
        timeout_seconds=arguments.timeout,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
