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
_CANCELLATION = re.compile(rb"(?:M486(?=\s|[A-Z]|$)|EXCLUDE_OBJECT_(?:DEFINE|START|END)(?=\s|$))", re.I)
_UNRESOLVED = re.compile(rb"[{}]|\[[A-Za-z_][A-Za-z0-9_]*\]|%[A-Za-z_][A-Za-z0-9_]*%")
_TOOL_IDENTITIES = re.compile(rb"^;EXTRUDER_TRAIN\.([01])\.(NOZZLE\.NAME|MATERIAL\.GUID):([^\r\n]+)$")


_TOOL_SELECT = re.compile(rb"T([0-9]{1,2})$")
_HEATER_PARAMETER = re.compile(rb"([SRT])([-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))$")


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


def _firmware_lifecycle(lines, deposition_span):
    if len(deposition_span) != 2:
        raise ValueError("No observed Cura extrusion for firmware lifecycle evidence.")
    first, last = deposition_span
    if not 1 <= first <= last <= len(lines):
        raise ValueError("No observed Cura extrusion for firmware lifecycle evidence.")
    active = 0
    home_before_print, waits_by_tool = set(), set()
    waits_for_bed = False
    heat_by_tool, heat_for_bed = {}, None
    final_fan_off = False
    motor_release = False
    post_print_bed_off = False
    for number, line in enumerate(lines, 1):
        fields = line.split(b";", 1)[0].strip().upper().split()
        if not fields:
            continue
        command = fields[0]
        if select := _TOOL_SELECT.fullmatch(command):
            active = int(select[1])
        if command in (b"G28", b"G280") and number < first:
            home_before_print.add(command.decode("ascii"))
        if command in (b"M104", b"M109", b"M140", b"M190"):
            tool, target = _heater_target(fields[1:], command)
            before_print = number < first and target > 0
            if command in (b"M104", b"M109"):
                tool = active if tool is None else tool
                heat_by_tool[tool] = target
                if before_print and command == b"M109":
                    waits_by_tool.add(tool)
            else:
                heat_for_bed = target
                waits_for_bed |= before_print and command == b"M190"
                post_print_bed_off |= number > last and target == 0
        if number > last:
            if command == b"M107":
                final_fan_off = True
            if command == b"M106":
                final_fan_off = len(fields) == 2 and fields[1] == b"S0"
            motor_release |= command in (b"M18", b"M84")
    return {
        "first_xy_deposition_line": first, "last_xy_deposition_line": last,
        "startup_before_deposition": sorted(home_before_print),
        "positive_hotend_wait_tools_before_deposition": sorted(waits_by_tool),
        "positive_bed_wait_before_deposition": waits_for_bed,
        "last_commanded_hotend_targets_c": dict(sorted(heat_by_tool.items())),
        "last_commanded_bed_target_c": heat_for_bed,
        "bed_off_after_deposition": post_print_bed_off,
        "fan_off_after_deposition": final_fan_off,
        "motor_release_after_deposition": motor_release,
    }


def firmware_facts(raw, *, deposition_span=None):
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
            **({"lifecycle": _firmware_lifecycle(lines, deposition_span)} if deposition_span is not None else {})}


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

    deposition_span = []

    def observe_deposition(line_number):
        if not deposition_span:
            deposition_span.append(line_number)
            deposition_span.append(line_number)
        else:
            deposition_span[1] = line_number

    with TemporaryDirectory(prefix="cura-firmware-fixture-") as tmp:
        path = Path(tmp) / "output.gcode"
        path.write_bytes(gcode)
        inspect_cura_gcode_tools(path, _observe_object_wall=observe, _observe_deposition_line=observe_deposition)
    assert set(evidence) == {"input", "model_1"} and min(evidence.values()) > 60
    assert not outside, outside
    return {**firmware_facts(gcode, deposition_span=deposition_span), "gcode_sha256": result["gcode_sha256"],
            "outer_walls_by_native_mesh": dict(evidence),
            "includes_native_prime_tower": "prime_tower_evidence" in result}


def check(store):
    runtime, qualification = read_qualified_cura_version(store, VERSION)
    receipt = qualification["source_receipt_sha256"]
    evidence = {}
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent)):
        for machine, (flavour, target, start, quality, material) in CASES.items():
            plate = signed_cura_plate(runtime, VERSION, machine, receipt=receipt)
            result = _slice(machine, plate, receipt, quality, material)
            assert (result["flavour"], result["target"], result["startup_codes"]) == (flavour, target, [start])
            assert not result["firmware_cancellation_commands"]
            lifecycle = result["lifecycle"]
            assert lifecycle["startup_before_deposition"] == [start], lifecycle
            assert lifecycle["positive_hotend_wait_tools_before_deposition"] == list(range(plate.tools)), lifecycle
            assert lifecycle["positive_bed_wait_before_deposition"], lifecycle
            assert lifecycle["last_commanded_hotend_targets_c"] == dict.fromkeys(range(plate.tools), 0), lifecycle
            assert lifecycle["last_commanded_bed_target_c"] == 0 and lifecycle["bed_off_after_deposition"], lifecycle
            assert lifecycle["fan_off_after_deposition"], lifecycle
            if flavour == "Griffin":
                assert result["includes_native_prime_tower"]
                assert set(result["griffin_tool_headers"]) == {"0", "1"}
                result["incomplete_griffin_tool_metadata"] = [
                    tool for tool, row in result["griffin_tool_headers"].items()
                    if row.get("NOZZLE.NAME") in (None, "unknown") or not row.get("MATERIAL.GUID")
                ]
            evidence[machine] = result
    return {"engine_version": VERSION, "source_receipt_sha256": receipt,
            "scope": "signed-software-fixture-only", "printer_submission_verified": False, "profiles": evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    combined_service.block_worker_outbound_connections()
    print(json.dumps(check(args.store), sort_keys=True))
