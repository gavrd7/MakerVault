"""Offline 4-, 8- and 16-material build-plate evidence for the selected official Creality Linux binary."""
import argparse
import base64
import io
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import uuid
import zipfile

from check_creality_plain_plate import box, load_profiles, require
from core.slicer_creality_plate import audit_creality_plain_object_labels
from slicer_worker.creality_runner import run_creality
from slicer_worker.material_gcode_audit import expected_native_tools, verify_multi_material_output
from slicer_worker.runner import WorkerError
from slicer_worker.service import _decode_payload
from core.slicer_creality_project import build_creality_positioned_plate, build_creality_project_candidate
from core.slicer_profiles import SlicerProfileError
from core.slicer_gcode_bounds import audit_extrusion_xy_bounds, GcodeExtrusionBoundsError
from core.slicer_creality_release_gate import (
    audit_creality_multicolor_gcode, audit_legacy_k2_purge, CrealityCfsGateError)
from core.slicer_creality_bounds import (
    inspect_creality_extrusion_bounds, matches_reviewed_creality_startup)
from core.slicer_creality_expanded import (
    audit_creality_assigned_parts, audit_expanded_creality_output, expanded_creality_policy)

SIZE = 350
COLOURS = ("#111111", "#DD2222", "#22AA22", "#2222DD")
CENTRES = ((109, 109), (241, 109), (109, 241), (241, 241))


def verify(raw, centres, colours, tools):
    count = len(centres)
    audit_creality_plain_object_labels(raw, expected=count)
    require(("; filament_colour = " + ";".join(colours) + "\n").encode() in raw,
            "Creality changed the native colour bindings.")
    seen = set()
    active = tool = None
    position = [None, None]
    role = ""
    relative = False
    e = 0.0
    for line in raw.decode().splitlines():
        if match := re.fullmatch(r"T([0-9]+)", line):
            tool = int(match[1])
            require(tool in range(len(colours)), "Unexpected tool.")
        elif match := re.match(r"EXCLUDE_OBJECT_START NAME=Model_([1-9][0-9]*)_", line):
            active = int(match[1]) - 1
        elif line.startswith("EXCLUDE_OBJECT_END "):
            active = None
        elif line.startswith((";TYPE:", ";FEATURE:")):
            role = line.split(":", 1)[1].strip().lower()
        elif line.strip() in ("M82", "M83"):
            relative = line.strip() == "M83"
        elif match := re.match(r"G92 E([+-]?[\d.]+)", line):
            e = float(match[1])
        elif line.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
            axes = {key: float(value) for key, value in
                    re.findall(r"\s([XYE])([+-]?[\d.]+)(?=\s|$)", line.partition(";")[0])}
            end = [axes.get(key, old) for key, old in zip("XY", position)]
            if "E" in axes:
                positive = axes["E"] > (0 if relative else e)
                if not relative:
                    e = axes["E"]
                if (active is not None and positive and role == "outer wall"
                        and None not in [*position, *end] and end != position):
                    cx, cy = centres[active]
                    require(tool == tools[active] and all(abs(x - cx) <= 8.1 and abs(y - cy) <= 8.1
                        for x, y in (position, end)), "Outer wall used the wrong tool or position.")
                    seen.add(active)
            position = end
    require(seen == set(range(count)), "Missing positive outer-wall extrusion for a tool/model.")


def fixture_sources(size, centres, heights=None):
    rows = [({"asset_id": str(i), "x_mm": x - size / 2, "y_mm": y - size / 2,
              "scale_percent": 100, "rotation_deg": 0}, box(16, 16, heights[i] if heights else 2))
            for i, (x, y) in enumerate(centres)]
    return rows


def candidate(binary, model, size, centres, colours=COLOURS, *, version, tower=None, legacy_fixture=False, tools=None, heights=None):
    machine, process, filament = load_profiles(
        binary.parent / "resources" / "profiles" / "Creality", model)
    for profile in (machine, process, filament):
        profile.pop("different_settings_to_system", None)
    process["enable_prime_tower"] = "1"
    rows = fixture_sources(size, centres, heights)
    if tools is None:
        tools = tuple(range(len(colours)))
    plate = build_creality_positioned_plate(rows, bed_width=size, bed_depth=size, tool_ids=tools,
                                             expanded=True)
    return build_creality_project_candidate(
        plate, printer=json.dumps(machine).encode(), process=json.dumps(process).encode(),
        filaments=[json.dumps(dict(filament, filament_colour=[colour])).encode() for colour in colours],
        tool_colours=colours, bed_width=size, bed_depth=size, independent_labels=True,
        prime_tower=tower, version=version,
        require_verified_multicolor_purge=not legacy_fixture, expanded_material_count=len(colours))


def check_stock_k2(binary, version):
    # The stock non-Plus preset must not inherit the K2 Plus qualification.
    # Verify this on the actual bundled profile, before any CLI is started.
    try:
        candidate(binary, "K2", 260, ((66, 66), (194, 66), (66, 194), (194, 194)), version=version)
    except SlicerProfileError as exc:
        require("wrong native purge protocol" in str(exc),
                f"Unexpected stock K2 profile rejection: {exc}")
    else:
        raise RuntimeError("Stock K2 admission changed; qualify it separately before proceeding.")
    print("Stock K2 correctly declined the modern purge protocol.")


def check_layout(binary, model, size, centres, colours, *, version, expects_bounds_rejection,
                 tower=None, expects_tower_overflow=False, legacy_fixture=False, tools=None,
                 heights=None, expect_interlayer_wipe=False):
    if tools is None:
        tools = tuple(range(len(colours)))
    machine, _, _ = load_profiles(binary.parent / "resources/profiles/Creality", model)
    machine_params = dict(version=version, count=len(colours), width=size, depth=size)
    policy = expanded_creality_policy(machine, **machine_params)
    require((policy.purge_protocol == "legacy") == legacy_fixture,
            "Unexpected stock Creality purge policy.")
    if legacy_fixture:
        require(model == "K2" and 3 <= len(colours) <= 16 and tower is None,
                "Stock legacy K2 fixture identity changed.")
    project = candidate(binary, model, size, centres, colours,
                        version=version, tower=tower, legacy_fixture=legacy_fixture, tools=tools,
                        heights=heights)
    checked_machine, process, filament = load_profiles(
        binary.parent / "resources" / "profiles" / "Creality", model)

    def encoded(value):
        return base64.b64encode(value).decode("ascii")

    palette = [encoded(json.dumps(dict(filament, filament_colour=[colour])).encode())
               for colour in colours]
    request = dict(job_id=str(uuid.uuid4()), engine="crealityprint", engine_version=version,
                   model_format="3mf", model=encoded(project), creality_native_project="expanded-v1",
                   printer_profile=encoded(json.dumps(checked_machine).encode()),
                   process_profile=encoded(json.dumps(process).encode()),
                   filament_profile=palette[0], filament_profiles=palette)
    decoded = _decode_payload(request)
    if legacy_fixture:
        variants = [dict(request, creality_native_project=True),
                    dict(request, engine_version="99.0.0"),
                    dict(request, engine_version="7.3.2" if version == "7.3.1" else "7.3.1")]
        for member, update in (
            ("Metadata/project_settings.config",
             lambda blob: json.dumps(dict(json.loads(blob), machine_start_gcode="G28")).encode()),
            ("Metadata/project_settings.config",
             lambda blob: json.dumps(dict(json.loads(blob), before_layer_change_gcode="G28")).encode()),
            ("Metadata/model_settings.config",
             lambda blob: blob.replace(b'key="extruder" value="2"', b'key="extruder" value="17"')),
        ):
            changed = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(project)) as original, zipfile.ZipFile(
                    changed, "w", compression=zipfile.ZIP_DEFLATED) as output:
                for name in original.namelist():
                    data = original.read(name)
                    if name == member:
                        data = update(data)
                        require(data != original.read(name), "Expanded negative control changed no bytes.")
                    output.writestr(name, data)
            variants.append(dict(request, model=encoded(changed.getvalue())))
        if len(colours) == len(centres):
            changed = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(project)) as original, zipfile.ZipFile(
                    changed, "w", compression=zipfile.ZIP_DEFLATED) as output:
                for name in original.namelist():
                    data = original.read(name)
                    if name == "Metadata/model_settings.config":
                        data = data.replace(b'key="extruder" value="2"', b'key="extruder" value="1"')
                    output.writestr(name, data)
            variants.append(dict(request, model=encoded(changed.getvalue())))
        for variant in variants:
            try:
                _decode_payload(variant)
            except WorkerError:
                pass
            else:
                raise RuntimeError("Worker admitted a mismatched Creality expanded project.")
    with TemporaryDirectory(prefix="creality-four-") as directory:
        root = Path(directory)
        for field, name in (("model", "input.3mf"), ("printer_profile", "printer.json"),
                            ("filament_profile", "filament.json"), ("process_profile", "process.json")):
            (root / name).write_bytes(decoded[field])
        for index, preset in enumerate(decoded["filament_profiles"]):
            (root / f"filament-{index}.json").write_bytes(preset)
        (root / "creality-native-project.marker").write_text(
            decoded["creality_native_project"], encoding="ascii")
        try:
            result = run_creality(binary, root, timeout_seconds=120)
        except WorkerError as exc:
            # Newer CLI builds can reject this negative fixture themselves.
            # Generic validation failures do not establish out-of-bed detection.
            if (expects_tower_overflow and getattr(exc, "cli_exit_code", None) == 205
                    and getattr(exc, "cli_prime_tower_outside", False)):
                print(f"Creality Print {version} {model}: native CLI rejected the outside prime tower.")
                return
            raise
        raw = Path(result["gcode_path"]).read_bytes()
        verify_multi_material_output(raw, expected_native_tools(project))
        verify(raw, centres, colours, tools)
        if legacy_fixture:
            report = audit_legacy_k2_purge(raw, count=len(colours))
            sections = report["balanced_legacy_sections"]
            if expect_interlayer_wipe:
                require(report["interlayer_wipe_sections"] > 0,
                        "The uneven-height K2 fixture did not exercise the native interlayer wipe.")
            for changed in (
                raw.replace(b"G1 X0 Y140 F30000", b"G1 X1 Y140 F30000"),
                raw.replace(b"; CP TOOLCHANGE WIPE", b"; absent native wipe"),
                raw.replace(b"; CP TOOLCHANGE END", b"; absent native end"),
            ):
                require(changed != raw, "Legacy fixture negative control did not modify output.")
                try:
                    audit_legacy_k2_purge(changed, count=len(colours))
                except CrealityCfsGateError:
                    pass
                else:
                    raise RuntimeError("Corrupted legacy transition passed verification.")
            print(f"Stock K2: {sections} balanced legacy transitions; "
                  f"{report['interlayer_wipe_sections']} same-tool interlayer tower wipes.")
        else:
            purge = audit_creality_multicolor_gcode(raw)
            require(purge["offline_native_purge_observed"], "Expected native purge was not observed.")
        if expects_tower_overflow:
            try:
                audit_expanded_creality_output(raw, machine, **machine_params)
            except CrealityCfsGateError as exc:
                require("tower extrudes beyond" in str(exc), "Wrong overflow rejection.")
            else:
                raise RuntimeError("The qualification gate accepted a real tower overflow.")
        else:
            _, bounds = audit_expanded_creality_output(raw, machine, **machine_params)
            require(bounds["toolpath_outside"] == 0, "Unexpected outside toolpath extrusion.")
            sources = fixture_sources(size, centres, heights)
            audit_creality_assigned_parts(raw, sources, tools, width=size, depth=size)
            try:
                audit_creality_assigned_parts(
                    raw, sources, (tools[1], tools[0], *tools[2:]), width=size, depth=size)
            except CrealityCfsGateError:
                pass
            else:
                raise RuntimeError("A swapped model-to-tool assignment passed.")
            for unqualified in (dict(machine, machine_start_gcode="G28"), dict(machine, bed_exclude_area="1x1")):
                try:
                    expanded_creality_policy(unqualified, **machine_params)
                except CrealityCfsGateError:
                    pass
                else:
                    raise RuntimeError("A changed machine profile inherited qualification.")
        strict = inspect_creality_extrusion_bounds(raw.decode("utf-8"), width=size, depth=size)
        require((strict["toolpath_outside"] > 0) == expects_tower_overflow,
                f"{model}: unexpected strict toolpath bounds result.")
        if expects_bounds_rejection:
            machine, _, _ = load_profiles(binary.parent / "resources/profiles/Creality", model)
            require(matches_reviewed_creality_startup(
                raw.decode("utf-8"), strict, machine, version=version, width=size, depth=size),
                f"{model}: strict parser did not match the six exact native startup strokes.")
        else:
            require(strict["startup_outside"] == 0, f"{model}: unexpected startup extrusion outside the bed.")
        if legacy_fixture:
            # The older scanner misses genuine adjacent-axis startup moves
            # in this fixture. The strict report above remains authoritative
            # for this offline test, not an exception to admission.
            print("Strict bounds: six stock startup strokes and no outside toolpath extrusion.")
        else:
            verify_original_bounds(raw, size, model, expects_bounds_rejection)
    print(f"Creality Print {version} {model}: {len(centres)} separately deposited parts with {len(colours)} tools.")


def verify_original_bounds(raw, size, model, expects_bounds_rejection):
    try:
        audit_extrusion_xy_bounds(raw.decode("utf-8"), width=size, depth=size)
    except GcodeExtrusionBoundsError as exc:
        require(str(exc) == "Generated G-code extrudes outside the native printable rectangle.",
                "Unexpected bounds audit result.")
        require(expects_bounds_rejection, "Unexpected bounds rejection on stock " + model)
        print("Bounds rejection retained; no production admission.")
    else:
        require(not expects_bounds_rejection, "Bounds rejection changed; review before promotion.")


def check(binary, version):
    check_stock_k2(binary, version)
    check_layout(binary, "K2", 260, ((70, 70), (180, 70), (70, 165), (145, 165)), COLOURS,
                 version=version, expects_bounds_rejection=True, legacy_fixture=True)
    # Staging report: four imported parts, with two sharing one of three slots.
    for model, size, centres, legacy in (
            ("K2", 260, ((70, 70), (180, 70), (70, 165), (145, 165)), True),
            ("K2 Plus", SIZE, CENTRES, False),
            ("Ender-3 V3 Mega", 420, ((117, 117), (302, 117), (117, 302), (302, 302)), False)):
        check_layout(binary, model, size, centres, COLOURS[:3], version=version,
                     expects_bounds_rejection=model != "Ender-3 V3 Mega",
                     legacy_fixture=legacy, tools=(0, 1, 2, 1),
                     heights=(8.0, 2.0, 5.2, .8) if legacy else None,
                     expect_interlayer_wipe=legacy and version == "7.3.2")
    check_layout(binary, "K2 Plus", SIZE, CENTRES, COLOURS, version=version, expects_bounds_rejection=True)
    check_layout(binary, "Ender-3 V3 Mega", 420,
                 ((117, 117), (302, 117), (117, 302), (302, 302)),
                 COLOURS, version=version, expects_bounds_rejection=False)
    for count in range(5, 17):
        centres = tuple((85 + 60 * (i % 4), 60 + 57 * (i // 4)) for i in range(count))
        colours = tuple("#%02X%02X%02X" % (i * 11 + 13, (i * 41 + 14) % 255,
                                            (i * 75 + 29) % 255) for i in range(count))
        if count == 16:
            # Negative control: the old square estimate misses a wider
            # emitted tower. Do not hide this genuine extrusion violation
            # by treating all out-of-bed moves as manufacturer priming.
            check_layout(binary, "K2 Plus", SIZE, centres, colours,
                         version=version, expects_bounds_rejection=True, tower={"x": 293, "y": 293},
                         expects_tower_overflow=True)
        check_layout(binary, "K2 Plus", SIZE, centres, colours, version=version, expects_bounds_rejection=True)
        # Keep the rear clear for the larger native purge tower on the 260 mm bed.
        k2_centres = tuple((50 + 45 * (i % 4), min(45 + 44 * (i // 4), 159)) for i in range(count))
        check_layout(binary, "K2", 260, k2_centres, colours, version=version,
                     expects_bounds_rejection=True, legacy_fixture=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    check(args.binary.resolve(strict=True), args.version)
