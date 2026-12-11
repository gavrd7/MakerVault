"""Record firmware-facing facts of exact signed Cura output without printer I/O."""
import argparse
import base64
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.core.slicer_placed_stl import build_placed_stl
from scripts.check_cura_positive_modifier import _box_stl
from slicer_worker import combined_service, cura_preview_service as worker
from slicer_worker.cura_placed_plate import signed_cura_plate
from slicer_worker.cura_resource_manifest import read_cura_resource_manifest
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools
from slicer_worker.cura_version_store import read_qualified_cura_version

VERSION = "5.14.0"
CASES = {
    "creality_ender3": ("Marlin", "Creality Ender-3", "G28",
                        "quality/creality/base/base_global_super.inst.cfg",
                        "materials/eryone_pla.xml.fdm_material"),
    "creality_ender3v2neo": ("Marlin", "Creality Ender-3 v2 Neo", "G28",
                             "quality/creality/base/base_global_super.inst.cfg",
                             "materials/eryone_pla.xml.fdm_material"),
    "ultimaker_s5": ("Griffin", "Ultimaker S5", "G280",
                    "quality/ultimaker_s5/um_s5_global_Normal_Quality.inst.cfg",
                    "materials/generic_pla.xml.fdm_material"),
}
# Exact additional regression fixtures, not a printer or firmware allowlist.
CROSS_VENDOR_CASES = (
    ("anycubic_kobra", "Anycubic Kobra",
     "quality/anycubic_kobra/anycubic_kobra_pla.inst.cfg",
     "materials/generic_pla_175.xml.fdm_material", 200, 60, True),
    ("anycubic_kobra", "Anycubic Kobra",
     "quality/anycubic_kobra/anycubic_kobra_abs.inst.cfg",
     "materials/generic_abs_175.xml.fdm_material", 230, 80, True),
    ("snapmaker2_A250", "Snapmaker A250",
     "quality/snapmaker2/snapmaker2_fast.inst.cfg",
     "materials/generic_petg_175.xml.fdm_material", 215, 70, False),
    ("gmax15plus", "gMax 1.5 Plus",
     "quality/gmax15plus/gmax15plus_global_normal.inst.cfg",
     "materials/generic_pla_175.xml.fdm_material", 200, None, True),
)

_CANCELLATION = re.compile(rb"(?:M486(?=\s|[A-Z]|$)|EXCLUDE_OBJECT_(?:DEFINE|START|END)(?=\s|$))", re.I)
_UNRESOLVED = re.compile(rb"[{}]|\[[A-Za-z_][A-Za-z0-9_]*\]|%[A-Za-z_][A-Za-z0-9_]*%")
_TOOL_IDENTITIES = re.compile(rb"^;EXTRUDER_TRAIN\.([01])\.(NOZZLE\.NAME|MATERIAL\.GUID):([^\r\n]+)$")


_TOOL_SELECT = re.compile(rb"T([0-9]{1,2})$")
_HEATER_PARAMETER = re.compile(rb"([SRT])([-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))$")
_START_END_MACROS = {b"START_PRINT", b"PRINT_START", b"END_PRINT", b"PRINT_END"}


def _heater_target(parameters, command):
    """Parse the finite, whitespace-delimited subset emitted by these fixtures."""
    values = {}
    for token in parameters:
        match = _HEATER_PARAMETER.fullmatch(token)
        if match is None or match[1] in values:
            raise ValueError("Unreviewed Cura heater command parameters.")
        values[match[1]] = float(match[2])
    targets = [values[key] for key in (b"S", b"R") if key in values]
    if (len(targets) != 1 or not 0 <= targets[0] <= 500
            or (b"R" in values and command not in (b"M109", b"M190"))):
        raise ValueError("Invalid Cura heater target in native fixture output.")
    explicit = values.get(b"T")
    if explicit is not None and (command in (b"M140", b"M190")
                                 or not 0 <= explicit < 16 or not explicit.is_integer()):
        raise ValueError("Invalid Cura heater tool in native fixture output.")
    return int(explicit) if explicit is not None else None, targets[0]


def _firmware_lifecycle(lines, deposition_by_tool):
    if not deposition_by_tool or any(not 1 <= first <= last <= len(lines)
                                     for first, last in deposition_by_tool.values()):
        raise ValueError("No observed Cura extrusion for firmware lifecycle evidence.")
    first = min(span[0] for span in deposition_by_tool.values())
    last = max(span[1] for span in deposition_by_tool.values())
    active = 0
    home_before_print = set()
    waits_by_tool, waits_for_bed = {}, set()
    post_print_hotend_off = {}
    heat_by_tool, heat_for_bed = {}, None
    waited_targets, waited_bed_target = {}, None
    first_deposition_heat = {}
    tool_starts = {span[0]: tool for tool, span in deposition_by_tool.items()}
    if len(tool_starts) != len(deposition_by_tool):
        raise ValueError("Multiple Cura tools cannot first deposit on the same line.")
    first_deposition_bed = None
    startup_macros, shutdown_macros = [], []
    final_fan_off = False
    motor_release = False
    post_print_bed_off = False
    for number, line in enumerate(lines, 1):
        if number == first:
            first_deposition_bed = {
                "commanded_target_c": heat_for_bed,
                "waited_for_current_target": waited_bed_target is not None,
            }
        if number in tool_starts:
            tool = tool_starts[number]
            first_deposition_heat[tool] = {
                "commanded_target_c": heat_by_tool.get(tool),
                "waited_for_current_target": tool in waited_targets,
            }
        fields = line.split(b";", 1)[0].strip().upper().split()
        if not fields:
            continue
        command = fields[0]
        if command in _START_END_MACROS:
            if number < first:
                startup_macros.append(command.decode("ascii"))
            elif number > last:
                shutdown_macros.append(command.decode("ascii"))
        if select := _TOOL_SELECT.fullmatch(command):
            active = int(select[1])
        if command in (b"G28", b"G280") and number < first:
            home_before_print.add(command.decode("ascii"))
        if command in (b"M104", b"M109", b"M140", b"M190"):
            tool, target = _heater_target(fields[1:], command)
            before_print = number < first and target > 0
            if command in (b"M104", b"M109"):
                tool = active if tool is None else tool
                if command == b"M109" and target > 0:
                    waited_targets[tool] = target
                elif waited_targets.get(tool) != target:
                    waited_targets.pop(tool, None)
                heat_by_tool[tool] = target
                if before_print and command == b"M109":
                    waits_by_tool.setdefault(tool, set()).add(target)
                if tool in deposition_by_tool and number > deposition_by_tool[tool][1] and target == 0:
                    post_print_hotend_off.setdefault(tool, number)
            else:
                if command == b"M190" and target > 0:
                    waited_bed_target = target
                elif waited_bed_target != target:
                    waited_bed_target = None
                heat_for_bed = target
                if before_print and command == b"M190":
                    waits_for_bed.add(target)
                post_print_bed_off |= number > last and target == 0
        if number > last:
            if command == b"M107":
                final_fan_off = True
            if command == b"M106":
                final_fan_off = len(fields) == 2 and fields[1] == b"S0"
            motor_release |= command in (b"M18", b"M84")
    return {
        "first_xy_deposition_line": first, "last_xy_deposition_line": last,
        "xy_deposition_lines_by_tool": dict(sorted(deposition_by_tool.items())),
        "startup_before_deposition": sorted(home_before_print),
        "firmware_macros_before_deposition": startup_macros,
        "firmware_macros_after_deposition": shutdown_macros,
        "positive_hotend_wait_tools_before_deposition": sorted(waits_by_tool),
        "positive_bed_wait_before_deposition": bool(waits_for_bed),
        "hotend_wait_targets_before_deposition_c": {tool: sorted(values) for tool, values in sorted(waits_by_tool.items())},
        "bed_wait_targets_before_deposition_c": sorted(waits_for_bed),
        "hotend_state_at_first_deposition_by_tool": dict(sorted(first_deposition_heat.items())),
        "bed_state_at_first_deposition": first_deposition_bed,
        "hotend_off_after_deposition_tools": sorted(post_print_hotend_off),
        "first_hotend_off_after_deposition_lines_by_tool": dict(sorted(post_print_hotend_off.items())),
        "last_commanded_hotend_targets_c": dict(sorted(heat_by_tool.items())),
        "last_commanded_bed_target_c": heat_for_bed,
        "bed_off_after_deposition": post_print_bed_off,
        "fan_off_after_deposition": final_fan_off,
        "motor_release_after_deposition": motor_release,
    }


def firmware_facts(raw, *, deposition_by_tool=None):
    """Inventory the emitted dialect and cancellation evidence, not its safety."""
    flavours, targets, startup_codes = [], [], set()
    markers, identity = Counter(), {}
    lines = raw.splitlines()
    for raw_line in lines:
        row = raw_line.strip()
        for prefix, output in ((b";FLAVOR:", flavours), (b";TARGET_MACHINE.NAME:", targets)):
            if row.startswith(prefix):
                output.append(row[len(prefix):].strip().decode("ascii"))
        if match := _TOOL_IDENTITIES.fullmatch(row):
            tool, name, value = (group.decode("ascii") for group in match.groups())
            headers = identity.setdefault(tool, {})
            if name in headers:
                raise ValueError("Ambiguous Cura Griffin tool metadata.")
            headers[name] = value
        code = row.split(b";", 1)[0].strip()
        if not code:
            continue
        if _UNRESOLVED.search(code):
            raise ValueError("Unresolved Cura placeholder in executable fixture output.")
        if match := _CANCELLATION.match(re.sub(rb"^N[0-9]+\s*", b"", code, flags=re.I).split(b"*", 1)[0].rstrip()):
            markers[match[0].decode("ascii").upper()] += 1
        cmd = code.split()[0].upper()
        if cmd in (b"G28", b"G280"):
            startup_codes.add(cmd.decode("ascii"))
    if len(flavours) != 1 or len(targets) != 1:
        raise ValueError("Missing or ambiguous Cura firmware flavour or target.")
    return {"flavour": flavours[0], "target": targets[0], "startup_codes": sorted(startup_codes),
            "firmware_cancellation_commands": dict(markers), "griffin_tool_headers": identity,
            **({"lifecycle": _firmware_lifecycle(lines, deposition_by_tool)} if deposition_by_tool is not None else {})}


def _slice(machine, plate, receipt, quality, material):
    dual = plate.tools == 2
    scene_x = (-43, 43)
    source = bytes(_box_stl((10, 10, 5), (20, 20, 10)))
    placed = [build_placed_stl([(dict(x_mm=x, y_mm=12, rotation_deg=17 * i,
                                      scale_percent=100 - i * 25), source)],
                               bed_width=plate.width, bed_depth=plate.depth)
              for i, x in enumerate(scene_x)]
    models = [base64.b64encode(stl).decode("ascii") for stl in placed]
    wire = dict(scope=worker.DUAL_PLACED_SCOPE if dual else worker.PLACED_SCOPE,
                version=VERSION, machine=machine, receipt=receipt, quality=quality,
                material=material, models=models)
    if dual:
        wire.update(material_2=material, tools=[0, 1], prime_tower={"x": 55, "y": 60})
    selection, received, meshes = worker._decode(json.dumps(wire).encode(), worker.MAX_MODEL_BYTES)
    result = worker._slice(selection, received, meshes)
    assert received == receipt == result["receipt"] and result["preview_only"] is True
    gcode = base64.b64decode(result["gcode"], validate=True)
    assert hashlib.sha256(gcode).hexdigest() == result["gcode_sha256"]
    offsets = result["placed_tool_offsets"] if dual else ((0, 0),)
    evidence = Counter()
    outside = Counter()

    def observe(mesh, tool, start, end):
        if mesh not in (b"INPUT", b"MODEL_1"):
            raise ValueError("Outer wall lacks an identifiable Cura mesh comment.")
        index = int(mesh == b"MODEL_1")
        expected_tool = index if dual else 0
        if tool != expected_tool:
            raise ValueError("Cura mesh comment claims an outer wall from the wrong tool.")
        dx, dy = offsets[tool]
        cx, cy = plate.width / 2 + scene_x[index], plate.depth / 2 + 12
        name = mesh.decode("ascii").lower()
        if any(abs(point[b"X"] + dx - cx) > 13.5 or abs(point[b"Y"] + dy - cy) > 13.5
               for point in (start, end)):
            outside[name] += 1
        evidence[name] += 1

    deposition_by_tool = {}

    def observe_deposition(line_number, tool):
        span = deposition_by_tool.setdefault(tool, [line_number, line_number])
        span[1] = line_number

    with TemporaryDirectory(prefix="cura-firmware-fixture-") as tmp:
        path = Path(tmp) / "output.gcode"
        path.write_bytes(gcode)
        inspect_cura_gcode_tools(path, _observe_object_wall=observe, _observe_deposition_line=observe_deposition)
    assert set(evidence) == {"input", "model_1"} and min(evidence.values()) > 60
    assert not outside, outside
    return {**firmware_facts(gcode, deposition_by_tool=deposition_by_tool), "gcode_sha256": result["gcode_sha256"],
            "outer_walls_by_native_mesh": dict(evidence),
            "includes_native_prime_tower": "prime_tower_evidence" in result}


def _check_fixture(runtime, receipt, index, machine, flavour, target, start, quality, material, *, bed_wait=True):
    plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
    result = _slice(machine, plate, receipt, quality, material)
    assert (result["flavour"], result["target"], result["startup_codes"]) == (flavour, target, [start])
    assert not result["firmware_cancellation_commands"]
    lifecycle = result["lifecycle"]
    assert lifecycle["startup_before_deposition"] == [start], lifecycle
    tools = list(range(plate.tools))
    assert lifecycle["positive_hotend_wait_tools_before_deposition"] == tools, lifecycle
    assert lifecycle["positive_bed_wait_before_deposition"] is bed_wait, lifecycle
    assert lifecycle["last_commanded_hotend_targets_c"] == dict.fromkeys(tools, 0), lifecycle
    assert lifecycle["hotend_off_after_deposition_tools"] == tools, lifecycle
    assert lifecycle["last_commanded_bed_target_c"] == 0 and lifecycle["bed_off_after_deposition"], lifecycle
    assert lifecycle["fan_off_after_deposition"], lifecycle
    if flavour == "Griffin":
        assert result["includes_native_prime_tower"]
        assert set(result["griffin_tool_headers"]) == {"0", "1"}
        result["incomplete_griffin_tool_metadata"] = [
            tool for tool, row in result["griffin_tool_headers"].items()
            if row.get("NOZZLE.NAME") in (None, "unknown") or not row.get("MATERIAL.GUID")
        ]
    return {**result, "machine": machine, "quality_resource": quality, "quality_sha256": index[quality],
            "material_resource": material, "material_sha256": index[material]}


def check(store):
    runtime, qualification = read_qualified_cura_version(store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    index = read_cura_resource_manifest(runtime, VERSION)
    additional = []
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent)):
        evidence = {machine: _check_fixture(runtime, receipt, index, machine, *case)
                    for machine, case in CASES.items()}
        for machine, target, quality, material, nozzle, bed, motor_release in CROSS_VENDOR_CASES:
            result = _check_fixture(runtime, receipt, index, machine, "Marlin", target, "G28",
                                    quality, material, bed_wait=bed is not None)
            lifecycle = result["lifecycle"]
            assert nozzle in lifecycle["hotend_wait_targets_before_deposition_c"][0], lifecycle
            assert lifecycle["bed_wait_targets_before_deposition_c"] == ([] if bed is None else [bed]), lifecycle
            assert lifecycle["motor_release_after_deposition"] is motor_release, lifecycle
            additional.append(result)
        # Keep macro-driven firmware separate from fixtures that home directly.
        # The Marlin header does not tell us what firmware executes these macros.
        machine = "creality_k1max"
        quality = "quality/creality/base/base_global_super.inst.cfg"
        material = "materials/eryone_pla.xml.fdm_material"
        plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
        macro_fixture = _slice(machine, plate, receipt, quality, material)
        lifecycle = macro_fixture["lifecycle"]
        assert (macro_fixture["flavour"], macro_fixture["target"]) == ("Marlin", "Creality K1 Max")
        assert not macro_fixture["firmware_cancellation_commands"]
        assert lifecycle["startup_before_deposition"] == []
        assert lifecycle["firmware_macros_before_deposition"] == ["START_PRINT"]
        assert lifecycle["firmware_macros_after_deposition"] == ["END_PRINT"]
        zero = {"commanded_target_c": 0.0, "waited_for_current_target": False}
        assert lifecycle["bed_state_at_first_deposition"] == zero
        assert lifecycle["hotend_state_at_first_deposition_by_tool"] == {0: zero}
        macro_fixture.update(machine=machine, quality_resource=quality, quality_sha256=index[quality],
                             material_resource=material, material_sha256=index[material])
    return {"engine_version": VERSION, "source_receipt_sha256": receipt,
            "scope": "signed-software-fixture-only", "printer_submission_verified": False,
            "profiles": evidence, "cross_vendor_fixtures": additional, "macro_firmware_fixture": macro_fixture}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    print(json.dumps(check(args.store), sort_keys=True))
