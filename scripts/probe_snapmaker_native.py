"""Real, offline Snapmaker Orca v2.4.1 U1 CLI acceptance (no printer).

This is a *fixture probe*, not an alternate slicer, profile importer or
production implementation. Use the existing MakerVault Orca CLI argument
contract and the exact official fork's native presets, without rewriting
the U1 machine topology or firmware macros.
"""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import urllib.parse
import urllib.request

VERSION = "2.4.1"
SOURCE = "Snapmaker/OrcaSlicer"
PROFILE_BASES = {
    "2.4.1": f"https://raw.githubusercontent.com/{SOURCE}/v2.4.1/resources/profiles",
    "2.4.3": "https://raw.githubusercontent.com/Snapmaker/snapmaker-profiles/bcc264bdac86110bfe9a87b2bb5c65a1b5186177",
}
PREFIX = PROFILE_BASES[VERSION]
CHOICES = {
    "printer": "Snapmaker U1 (0.4 nozzle)",
    "process": "0.20mm Standard @Snapmaker U1 (0.4 nozzle)",
    "filament": "Snapmaker PLA Basic @U1",
}
INDEX_KEYS = {"printer": "machine_list", "process": "process_list", "filament": "filament_list"}
HEADER = {"User-Agent": "MakerVault-Snapmaker-native-fixture/1"}


def fetch_json(relative, limit=1024 * 1024, *, version=VERSION, bundle_profiles=None):
    if bundle_profiles is not None:
        path = (bundle_profiles / relative).resolve(strict=True)
        if not path.is_relative_to(bundle_profiles.resolve(strict=True)) or path.stat().st_size > limit:
            raise ValueError("Invalid bundle preset path or size.")
        result = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(result, dict):
            raise ValueError("Bundled Snapmaker native profile is invalid.")
        return result
    prefix = PROFILE_BASES[version]
    url = prefix + "/" + "/".join(urllib.parse.quote(bit, safe="") for bit in relative.split("/"))
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADER), timeout=30) as response:
        raw = response.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError("Official Snapmaker native profile exceeds fixture budget.")
    result = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(result, dict):
        raise ValueError("Official Snapmaker native profile is invalid.")
    return result


def native_profiles(*, colour_mixing=False, version=VERSION, bundle_profiles=None):
    manifest = fetch_json("Snapmaker.json", 512 * 1024, version=version, bundle_profiles=bundle_profiles)
    result = {}
    selected = dict(CHOICES)
    if version == "2.4.3":
        selected["filament"] = "Snapmaker PLA Basic @U1 0.4 nozzle"
    if colour_mixing:
        selected["process"] = "0.10mm Color Mixing @Snapmaker U1 (0.4 nozzle)"
    for kind, name in selected.items():
        entries = manifest[INDEX_KEYS[kind]]
        index = {row["name"]: row["sub_path"] for row in entries}
        def resolve(selected, visited=()):
            if selected in visited or len(visited) >= 12 or selected not in index:
                raise ValueError("Snapmaker native preset parent missing or circular.")
            filename = index[selected]
            prefix = "machine/" if kind == "printer" else kind + "/"
            if not filename.startswith(prefix) or ".." in filename or not filename.endswith(".json"):
                raise ValueError("Unexpected native preset path.")
            current = fetch_json("Snapmaker/" + filename, version=version, bundle_profiles=bundle_profiles)
            parent = current.get("inherits")
            if parent:
                inherited = resolve(parent, visited + (selected,))
                inherited.update(current)
                current = inherited
            current.pop("inherits", None)
            return current
        result[kind] = resolve(name)
        if result[kind].get("name") != name:
            raise ValueError("Resolved official native identity differs from requested preset.")
    return result


def verify_gcode(outputdir):
    files = list(outputdir.glob("*.gcode"))
    if len(files) != 1 or not 0 < files[0].stat().st_size < 64 * 1024 * 1024:
        raise ValueError("Native Snapmaker CLI did not produce exactly one bounded G-code.")
    with files[0].open("rb") as handle:
        raw = handle.read()
    if b"\x00" in raw or not any(line.startswith((b"G1 ", b"G1\t")) and b"E" in line
                                   for line in raw.splitlines()):
        raise ValueError("Native Snapmaker output has no printable extrusion moves.")
    return {"gcode_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--official-version", choices=PROFILE_BASES, default=VERSION)
    parser.add_argument("--bundle-profiles", type=Path, help="Use profiles from verified extracted AppImage")
    parser.add_argument("--apprun", type=Path, required=True)
    parser.add_argument("--appimage-extract-and-run", action="store_true")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--gdb", action="store_true", help="CI-only crash backtrace")
    parser.add_argument("--native-seam-random", action="store_true",
                        help="Compare official U1 painted seam candidates with random seam preference")
    parser.add_argument("--verify-seam-front", action="store_true",
                        help="Require native first outer-wall seam starts on the painted front face")
    parser.add_argument("--support-blocker-research", action="store_true",
                        help="Compare U1 source-identical automatic supports with a native left-ledge blocker")
    parser.add_argument("--seam-blockers", action="store_true")
    parser.add_argument("--other-seam-faces", action="store_true",
                        help="Research source-identical back/left/right U1 seam enforcer deposition")
    parser.add_argument("--combined-support-fuzzy", action="store_true",
                        help="Research isolated source U1 manual support and selective fuzzy in one 3MF")
    parser.add_argument("--semantic-motion-fixture", choices=("support", "seam", "fuzzy"),
                        help="Compare pinned native G-code motion on identical 3MF mesh, with/without paint tags")
    parser.add_argument("--tower-volume-fixture", action="store_true",
                        help="Prove real U1 prime_volume native tower extrusion effect")
    parser.add_argument("--tower-shift-fixture", action="store_true",
                        help="Prove native U1 prime-tower X/Y relocation with actual positive-E paths")
    parser.add_argument("--negative-fixtures", action="store_true",
                        help="Offline actual native negative-volume CSG subtraction G-code test")
    parser.add_argument("--composite-fixtures", action="store_true")
    parser.add_argument("--modifier-shape", choices=("box", "cylinder", "sphere", "disc", "cone", "torus"), default="box")
    parser.add_argument("--modifier-production-validator", action="store_true",
                        help="Exercise exact worker-native modifier marker and G-code audit")
    parser.add_argument("--modifier-fixtures", action="store_true",
                        help="Offline native modifier A/B G-code regression, no printer")
    parser.add_argument("--worker-snapmaker-semantic", choices=("support", "seam", "fuzzy", "support-fuzzy"),
                        help="Require real U1 model-local native semantic G-code via existing worker")
    parser.add_argument("--worker-snapmaker-painted", type=int, choices=(2,4),
                        help="Run pinned native component 3MF through strict MakerVault worker and spatial paint audit")
    parser.add_argument("--verify-mixed-bed", action="store_true",
                        help="Check every source object in a heterogeneous 6-STL native U1 plate")
    parser.add_argument("--worker-contract", action="store_true",
                        help="Run the actual MakerVault isolated Orca runner offline")
    parser.add_argument("--official-project-version-compat", action="store_true",
                        help="Research only: official native CLI supports a gated project version override")
    parser.add_argument("--native-project-paint-tools", type=int, choices=(2, 4),
                        help="Direct official-fork CLI test of source-native project palette; no worker bypass")
    parser.add_argument("--native-colour-mixing-process", action="store_true",
                        help="Use exact official U1 Color Mixing profile in native painting research")
    parser.add_argument("--verify-painted-tools", type=int, choices=(2, 4),
                        help="Prove native two/four-tool extrusion inside ONE painted MakerVault cube")
    parser.add_argument("--verify-prime-tower", action="store_true",
                        help="Audit native two-tool fixture for real prime-tower deposition")
    parser.add_argument("--verify-variable-layers", action="store_true",
                        help="Audit actual native U1 layer heights from shared 3MF band export")
    parser.add_argument("--verify-four-tools", action="store_true",
                        help="Verify the official U1 four-nozzle separate extrusion fixture")
    parser.add_argument("--verify-two-tools", action="store_true",
                        help="Prove two U1 printheads deposit in separate model regions")
    parser.add_argument("--verify-object-effects", action="store_true")
    parser.add_argument("--reverse-object-effects", action="store_true")
    parser.add_argument("--verify-painted-group", action="store_true")
    parser.add_argument("--verify-painted-pair", action="store_true")
    parser.add_argument("--verify-painted-region", action="store_true")
    args = parser.parse_args()
    if args.official_project_version_compat and not args.native_project_paint_tools:
        parser.error("Official project-version research only accepts fixed local paint fixtures.")
    if (args.native_seam_random or args.verify_seam_front) and args.semantic_motion_fixture!="seam":
        parser.error("Native seam research requires the exact seam motion A/B fixture.")
    if args.worker_snapmaker_semantic and not args.worker_contract:
        parser.error("Semantic output qualification requires isolated native worker.")
    if args.worker_snapmaker_painted and not args.worker_contract:
        parser.error("Painted worker qualification requires the isolated worker route.")
    if args.native_project_paint_tools and args.worker_contract:
        parser.error("Native project-vector research cannot override the production worker validator.")
    if not args.apprun.is_file() or not args.model.is_file():
        parser.error("Native runtime or model is missing.")
    # Native CLI runs in an isolated temporary workdir, so resolve the
    # checked-in source model to an absolute path before launching it.
    model_path = args.model.resolve(strict=True)
    runtime_path = args.apprun.resolve(strict=True)
    profiles = native_profiles(colour_mixing=args.native_colour_mixing_process, version=args.official_version, bundle_profiles=args.bundle_profiles)
    if profiles["printer"].get("printer_model") != "Snapmaker U1":
        raise ValueError("Official Snapmaker U1 machine identity changed.")
    # Snapmaker 2.4.1's CLI load_config_file() normalizes each JSON
    # separately. In PrintConfig.cpp::normalize_fdm(), the presence of
    # wipe_tower_filament dereferences nozzle_diameter without checking
    # whether that option was loaded. Supply the *selected native machine's*
    # exact nozzle vector in the ephemeral CLI preset (not a stored edit).
    for kind in ("process", "filament"):
        if ("wipe_tower_filament" in profiles[kind]
                and "nozzle_diameter" not in profiles[kind]):
            profiles[kind]["nozzle_diameter"] = list(
                profiles["printer"]["nozzle_diameter"])
            print(f"Snapmaker CLI preset normalization: supplied native nozzle vector to {kind}",
                  flush=True)
    nozzles = profiles["printer"].get("nozzle_diameter")
    if not isinstance(nozzles, list) or len(nozzles) != 4:
        raise ValueError("U1 0.4 nozzle native profile no longer declares four tools.")
    with tempfile.TemporaryDirectory(prefix="snapmaker-native-fixture-") as root:
        workdir = Path(root)
        for kind, payload in profiles.items():
            (workdir / (kind + ".json")).write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        if args.verify_mixed_bed and not args.worker_contract:
            parser.error("Mixed native U1 plate acceptance must use the isolated worker.")
        if args.worker_contract:
            if args.appimage_extract_and_run or args.gdb:
                parser.error("Worker contract requires an extracted, verified AppRun.")
            from slicer_worker.orca_runner import run_orca
            if model_path.suffix.lower() not in {".stl", ".3mf"}:
                parser.error("Only the MakerVault STL/3MF fixture may be used.")
            shutil.copyfile(model_path, workdir / ("input" + model_path.suffix.lower()))
            if args.verify_two_tools or args.verify_four_tools or args.verify_painted_tools or args.worker_snapmaker_painted:
                native = (workdir / "filament.json").read_bytes()
                for index in range(args.worker_snapmaker_painted or args.verify_painted_tools or (4 if args.verify_four_tools else 2)):
                    (workdir / ("filament-" + str(index) + ".json")).write_bytes(native)
            if args.worker_snapmaker_semantic:
                prepared = json.loads((workdir / "process.json").read_bytes())
                if args.worker_snapmaker_semantic in ("support","support-fuzzy"):
                    prepared.update({"enable_support":"1", "support_type":"normal(manual)"})
                if args.worker_snapmaker_semantic == "seam":
                    prepared["seam_position"] = "random"
                if args.worker_snapmaker_semantic in ("fuzzy","support-fuzzy"):
                    prepared.update({"fuzzy_skin":"none",
                                     "fuzzy_skin_point_distance":"0.5",
                                     "fuzzy_skin_thickness":"0.25"})
                (workdir / "process.json").write_text(
                    json.dumps(prepared,separators=(",",":")),encoding="utf-8")
            if args.worker_snapmaker_painted:
                # This is not an arbitrary bypass: orca_runner independently
                # validates original source mesh, fixed component geometry,
                # selected exact profiles, palette and every native facet.
                (workdir / "snapmaker-painted-project.marker").write_bytes(b"v1")
            result = run_orca(runtime_path, workdir, timeout_seconds=180)
            proof = verify_gcode(Path(result["gcode_path"]).parent)
            if args.verify_two_tools or args.verify_four_tools:
                if model_path.suffix.lower() != ".3mf":
                    parser.error("Native U1 multi-tool fixture requires a verified 3MF.")
                from slicer_worker.material_gcode_audit import (
                    verify_multi_material_output, expected_native_tools,
                    verify_two_object_tool_regions, verify_four_u1_object_tool_regions,
                )
                raw = Path(result["gcode_path"]).read_bytes()
                expected = expected_native_tools(model_path.read_bytes())
                verify_multi_material_output(raw, expected)
                proof.update(verify_four_u1_object_tool_regions(raw) if args.verify_four_tools
                             else verify_two_object_tool_regions(raw))
                proof["native_tool_deposition_verified"] = sorted(expected)
            if args.verify_mixed_bed:
                if model_path.suffix.lower() != ".3mf":
                    parser.error("U1 mixed-bed fixture must be a reviewed 3MF.")
                from slicer_worker.snapmaker_mixed_bed_probe import verify_native_mixed_bed
                proof.update(verify_native_mixed_bed(
                    Path(result["gcode_path"]).read_bytes()))
            if args.worker_snapmaker_painted:
                from slicer_worker.snapmaker_paint_probe import verify_native_painted_cube
                from slicer_worker.material_gcode_audit import verify_multi_material_output
                raw = Path(result["gcode_path"]).read_bytes()
                expected = set(range(args.worker_snapmaker_painted))
                verify_multi_material_output(raw, expected)
                proof.update(verify_native_painted_cube(raw, args.worker_snapmaker_painted))
                proof["native_component_worker_validated"] = True
                if args.verify_painted_pair or args.verify_painted_group:
                    from scripts.build_snapmaker_paint_fixture import build_painted_region
                    from core.slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate
                    _, sources = build_painted_region("group" if args.verify_painted_group else "pair",
                                                      colours=args.worker_snapmaker_painted, return_sources=True)
                    proof["painted_objects"] = audit_snapmaker_painted_plate(
                        raw, sources, [expected] * len(sources), bed_width=220, bed_depth=220)
                if args.verify_painted_region:
                    from slicer_worker.modifier_gcode_audit import audit_modifier_positive_e
                    proof.update(audit_modifier_positive_e(raw, model_path.read_bytes(), "snapmakerorca"))
            if args.verify_painted_tools:
                if model_path.suffix.lower() != ".3mf":
                    parser.error("Native U1 painted model requires the exact 3MF fixture.")
                from slicer_worker.material_gcode_audit import (
                    verify_multi_material_output, expected_native_tools)
                from slicer_worker.snapmaker_paint_probe import verify_native_painted_cube
                raw = Path(result["gcode_path"]).read_bytes()
                expected = expected_native_tools(model_path.read_bytes())
                if expected != set(range(args.verify_painted_tools)):
                    raise RuntimeError("Native painted fixture palette does not match requested tools.")
                # Native fork paint diagnostics must distinguish an ignored
                # 3MF paint channel (T0 only) from missing model-region
                # deposition (T1 exists only in a purge tower). No raw
                # G-code, model coordinates or firmware macros are logged.
                from slicer_worker.material_gcode_audit import TOOL
                selected = sorted({
                    int(match.group(1))
                    for line in raw.decode("utf-8").splitlines()
                    if (match := TOOL.fullmatch(line.partition(";")[0].strip().upper()))
                })
                print(json.dumps({
                    "snapmaker_painted_fixture_requested_tools": sorted(expected),
                    "native_gcode_selected_tools": selected,
                }, sort_keys=True), flush=True)
                verify_multi_material_output(raw, expected)
                proof.update(verify_native_painted_cube(raw, args.verify_painted_tools))
            if args.worker_snapmaker_semantic:
                import sys
                backend = Path(__file__).resolve().parents[1] / "backend"
                if str(backend) not in sys.path:
                    sys.path.insert(0,str(backend))
                from core.slicer_snapmaker_semantic_audit import audit_snapmaker_semantic_output
                from scripts.build_snapmaker_semantic_fixture import overhang_fixture_stl, cube_fixture_stl
                raw_model = (overhang_fixture_stl()[0] if args.worker_snapmaker_semantic=="support"
                             else cube_fixture_stl())
                source = ({"x_mm": -35 if args.worker_snapmaker_painted else 0,"y_mm":0,"z_mm":0,
                           "rotation_deg":0,"rotation_xyz_deg":[0,0],
                           "scale_percent":100,
                           "scale_xyz_percent":[100,100,100]},raw_model)
                if args.worker_snapmaker_painted:
                    from scripts.build_snapmaker_paint_fixture import build
                    _, source = build(args.worker_snapmaker_painted, semantic=args.worker_snapmaker_semantic,
                                      return_source=True)
                if args.worker_snapmaker_painted and args.worker_snapmaker_semantic == "seam":
                    from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
                    if args.verify_painted_region:
                        from scripts.build_snapmaker_paint_fixture import build_painted_region
                        _, sources = build_painted_region("negative", semantic="seam", return_sources=True)
                        source = sources[0]
                    proof.update(audit_snapmaker_seam(raw, source, bed_width=220, bed_depth=220, base_tool=0))
                elif args.worker_snapmaker_painted and args.worker_snapmaker_semantic == "support-fuzzy":
                    from core.slicer_snapmaker_combined_audit import audit_snapmaker_support_fuzzy
                    proof.update(audit_snapmaker_support_fuzzy(raw, source, bed_width=220, bed_depth=220))
                elif args.worker_snapmaker_semantic == "support-fuzzy":
                    from scripts.build_snapmaker_semantic_fixture import make
                    import io, zipfile
                    expected, combo_source = make(
                        "support-fuzzy", preserve_native_placement=True,
                        return_source=True)
                    with zipfile.ZipFile(io.BytesIO(expected)) as reference, \
                            zipfile.ZipFile(model_path) as submitted:
                        names=reference.namelist()
                        if (len(names)!=len(set(names)) or
                                names != submitted.namelist() or
                                any(reference.read(name)!=submitted.read(name)
                                    for name in names)):
                            raise RuntimeError("Native combined semantic 3MF differs from trusted fixture.")
                    from core.slicer_snapmaker_combined_audit import audit_snapmaker_support_fuzzy
                    proof.update(audit_snapmaker_support_fuzzy(
                        Path(result["gcode_path"]).read_bytes(), combo_source,
                        bed_width=220,bed_depth=220))
                elif args.worker_snapmaker_semantic == "seam":
                    # Rebuild the same bounded fixture from its source STL,
                    # exact fingerprint and entire front-wall facet masks.
                    # This production audit never counts seam metadata alone.
                    from scripts.build_snapmaker_semantic_fixture import make
                    expected, seam_source = make(
                        "seam", preserve_native_placement=True,
                        full_facet=True, return_source=True)
                    # ZIP timestamps/headers are not semantic geometry.
                    # Compare *every* member's actual bytes so the native
                    # painted facets, placements and metadata must still be
                    # identical to the trusted generated fixture.
                    import io, zipfile
                    with zipfile.ZipFile(io.BytesIO(expected)) as reference, \
                            zipfile.ZipFile(model_path) as submitted:
                        names = reference.namelist()
                        if (len(names) != len(set(names)) or
                                names != submitted.namelist() or
                                any(reference.read(name) != submitted.read(name)
                                    for name in names)):
                            raise RuntimeError(
                                "Native front seam model members differ from the trusted fixture.")
                    from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
                    proof.update(audit_snapmaker_seam(
                        Path(result["gcode_path"]).read_bytes(), seam_source,
                        bed_width=220, bed_depth=220))
                else:
                    proof.update(audit_snapmaker_semantic_output(
                        Path(result["gcode_path"]).read_bytes(),source,
                        bed_width=220,bed_depth=220,
                        kind={"support":"support_paint","fuzzy":"fuzzy_skin_paint"}[
                            args.worker_snapmaker_semantic]))
                proof["native_semantic_worker_validated"] = True
            if args.verify_prime_tower:
                if model_path.suffix.lower() != ".3mf":
                    parser.error("Native U1 prime tower audit requires the exact two-object fixture.")
                from slicer_worker.material_gcode_audit import (
                    verify_two_object_tool_regions, verify_k2_fixture_purge_tower_evidence)
                raw = Path(result["gcode_path"]).read_bytes()
                # The U1 two-cube fixture uses the same fixed X/Y geometry
                # as the existing shared K2 deposition audit, but has its own
                # native Snapmaker machine/process/filament and its own result.
                proof.update(verify_two_object_tool_regions(raw))
                proof.update(verify_k2_fixture_purge_tower_evidence(raw))
            if args.verify_variable_layers:
                if model_path.suffix.lower() != ".3mf":
                    parser.error("Native U1 variable-height fixture requires a validated 3MF.")
                import sys
                backend = Path(__file__).resolve().parents[1] / "backend"
                if str(backend) not in sys.path:
                    sys.path.insert(0, str(backend))
                from core.slicer_variable_layers import audit_orca_variable_layers
                from scripts.build_snapmaker_u1_fixture import VARIABLE_LAYER_BANDS
                proof.update(audit_orca_variable_layers(
                    Path(result["gcode_path"]).read_text(encoding="utf-8"),
                    VARIABLE_LAYER_BANDS))
            if args.verify_object_effects:
                from slicer_worker.probe import _verify_two_native_object_effects
                effects = _verify_two_native_object_effects(
                    result["gcode_path"], reverse=args.reverse_object_effects)
                proof.update(effects)
            print(json.dumps({
                "engine": "snapmakerorca", "version": args.official_version,
                "printer": CHOICES["printer"], "native_tools": len(nozzles),
                "via": "MakerVault existing Orca worker",
                **proof,
            }, sort_keys=True))
            return
        if args.support_blocker_research:
            if args.gdb or args.appimage_extract_and_run or args.worker_contract:
                parser.error("U1 support-blocker research requires the official extracted runtime.")
            from slicer_worker.snapmaker_semantic_probe import probe_native_support_blocker
            outcome=probe_native_support_blocker(
                runtime_path,(workdir/"printer.json").read_bytes(),
                (workdir/"filament.json").read_bytes(),
                (workdir/"process.json").read_bytes())
            print(json.dumps(outcome,sort_keys=True))
            return
        if args.other_seam_faces or args.seam_blockers:
            if args.gdb or args.appimage_extract_and_run or args.worker_contract:
                parser.error("U1 seam-face qualification requires the reviewed native AppRun.")
            from slicer_worker.snapmaker_semantic_probe import probe_native_seam_faces
            report=probe_native_seam_faces(
                runtime_path,(workdir/"printer.json").read_bytes(),
                (workdir/"filament.json").read_bytes(),
                (workdir/"process.json").read_bytes(),
                directions=("front","back","left","right") if args.seam_blockers else ("back","left","right"),
                blocker=args.seam_blockers)
            print(json.dumps(report,sort_keys=True))
            return
        if args.combined_support_fuzzy:
            if args.gdb or args.appimage_extract_and_run or args.worker_contract:
                parser.error("Combined native semantic proof needs extracted official runtime.")
            from slicer_worker.snapmaker_semantic_probe import probe_combined_support_fuzzy
            proof=probe_combined_support_fuzzy(
                runtime_path,(workdir/"printer.json").read_bytes(),
                (workdir/"filament.json").read_bytes(),
                (workdir/"process.json").read_bytes())
            print(json.dumps(proof,sort_keys=True))
            return
        if args.semantic_motion_fixture:
            if (args.gdb or args.appimage_extract_and_run or
                    model_path.suffix.lower() != ".3mf"):
                parser.error("Native semantic comparison needs extracted AppRun and a validated 3MF.")
            from slicer_worker.snapmaker_semantic_probe import probe_semantic_effect
            proof = probe_semantic_effect(
                runtime_path, model_path.read_bytes(),
                (workdir / "printer.json").read_bytes(),
                (workdir / "filament.json").read_bytes(),
                (workdir / "process.json").read_bytes(),
                args.semantic_motion_fixture,seam_random=args.native_seam_random,
            )
            if args.verify_seam_front:
                baseline=proof["reference_spatial_evidence"]
                painted=proof["painted_spatial_evidence"]
                if (painted.get("front_first_outer_layers",0)<10 or
                        painted["front_first_outer_layers"]<=baseline.get("front_first_outer_layers",0)):
                    raise RuntimeError("Snapmaker native seam enforcers did not move outer starts to front face.")
                proof["front_seam_enforcer_verified"]=True
            print(json.dumps(proof, sort_keys=True))
            return
        if args.tower_volume_fixture:
            if (args.gdb or args.appimage_extract_and_run or
                    model_path.suffix.lower() != ".3mf"):
                parser.error("Native U1 prime-volume acceptance needs extracted AppRun and a 3MF.")
            from slicer_worker.snapmaker_tower_probe import probe_native_prime_volume
            proof = probe_native_prime_volume(
                runtime_path, model_path.read_bytes(),
                (workdir / "printer.json").read_bytes(),
                (workdir / "filament.json").read_bytes(),
                (workdir / "process.json").read_bytes(),
            )
            print(json.dumps(proof, sort_keys=True))
            return
        if args.tower_shift_fixture:
            if (args.gdb or args.appimage_extract_and_run or
                    model_path.suffix.lower() != ".3mf"):
                parser.error("U1 tower relocation acceptance requires extracted AppRun and a 3MF.")
            from slicer_worker.snapmaker_tower_probe import probe_tower_relocation
            proof = probe_tower_relocation(
                runtime_path, model_path.read_bytes(),
                (workdir / "printer.json").read_bytes(),
                (workdir / "filament.json").read_bytes(),
                (workdir / "process.json").read_bytes(),
            )
            print(json.dumps(proof, sort_keys=True))
            return
        if args.composite_fixtures:
            from scripts.build_native_composite_fixture import build
            from slicer_worker.composite_acceptance_probe import probe
            fixtures = build(workdir / "composite")
            for kind in ("printer", "filament", "process"):
                shutil.copyfile(workdir / (kind + ".json"), fixtures / (kind + ".json"))
            print(json.dumps(probe(fixtures, runtime_path, "snapmakerorca"), sort_keys=True))
            return
        if args.modifier_fixtures:
            if args.gdb or args.appimage_extract_and_run or model_path.suffix.lower() != ".stl":
                parser.error("Modifier acceptance requires official extracted AppRun.")
            from scripts.build_native_modifier_fixture import build
            from slicer_worker.modifier_acceptance_probe import probe
            fixture_dir = workdir / "modifiers"
            build(fixture_dir, shape=args.modifier_shape)
            for kind in ("printer", "filament", "process"):
                shutil.copyfile(workdir / (kind + ".json"),
                                fixture_dir / (kind + ".json"))
            result = probe(fixture_dir, runtime_path, engine="snapmakerorca",
                           production_validator=args.modifier_production_validator)
            print(json.dumps({"engine": "snapmakerorca",
                "version": args.official_version, "native_tools": len(nozzles),
                "modifier_audit": result}, sort_keys=True))
            return
        if args.negative_fixtures:
            if args.gdb or args.appimage_extract_and_run or model_path.suffix.lower() != ".stl":
                parser.error("Native negative-volume fixture requires official extracted AppRun.")
            from slicer_worker.snapmaker_negative_probe import probe_negative_volume
            evidence = probe_negative_volume(
                runtime_path, (workdir / "printer.json").read_bytes(),
                (workdir / "filament.json").read_bytes(),
                (workdir / "process.json").read_bytes(), shape=args.modifier_shape)
            print(json.dumps(evidence, sort_keys=True))
            return
        if args.native_project_paint_tools:
            # Research input is generated by the bounded local fixture builder,
            # never received from a user request or approved by the worker.
            import io
            import zipfile
            from defusedxml import ElementTree as SafeET
            if model_path.suffix.lower() != ".3mf":
                parser.error("Research paint project must be a locally generated 3MF.")
            with zipfile.ZipFile(io.BytesIO(model_path.read_bytes())) as archive:
                names = set(archive.namelist())
                if names != {
                    "3D/3dmodel.model", "Metadata/model_settings.config",
                    "Metadata/project_settings.config", "[Content_Types].xml",
                    "_rels/.rels",
                }:
                    raise ValueError("Research Snapmaker project has unexpected members.")
                vectors = json.loads(archive.read("Metadata/project_settings.config"))
                if (vectors.get("filament_colour") !=
                        ["#666666", "#FFCC00", "#00AACC", "#EE44AA"][:args.native_project_paint_tools]
                        or len(vectors.get("filament_settings_id", [])) !=
                        args.native_project_paint_tools):
                    raise ValueError("Research project palette does not match fixed fixture.")
                xml = SafeET.fromstring(archive.read("3D/3dmodel.model"))
                generators = [node.text for node in xml
                              if node.get("name") == "Application"]
                if generators not in ([], ["Snapmaker_Orca-2.4.1"]):
                    raise ValueError("Research project has an unexpected native generator identity.")
                if (args.official_project_version_compat and
                        generators != ["Snapmaker_Orca-2.4.1"]):
                    raise ValueError("Official project version workaround needs exact pinned generator.")
            native = (workdir / "filament.json").read_bytes()
            for index in range(args.native_project_paint_tools):
                (workdir / f"filament-{index}.json").write_bytes(native)
        destination = workdir / "output"
        destination.mkdir()
        cmd = [
            str(runtime_path), *(["--appimage-extract-and-run"]
                if args.appimage_extract_and_run else []), str(model_path), "--load-settings",
            str(workdir / "process.json") + ";" + str(workdir / "printer.json"),
            "--load-filaments", (
                ";".join(str(workdir / f"filament-{index}.json")
                         for index in range(args.native_project_paint_tools))
                if args.native_project_paint_tools else str(workdir / "filament.json")),
            "--load-defaultfila",
            *(["--arrange", "1"] if model_path.suffix.lower() != ".3mf"
              else ["--arrange", "0"] if args.native_project_paint_tools else []),
            "--slice", "1",
            "--mtcpp", "500000", "--mstpp", "300",
            "--outputdir", str(destination),
        ]
        env = {**os.environ, "HOME": str(workdir), "TMPDIR": str(workdir),
               "QT_QPA_PLATFORM": "offscreen", "LIBGL_ALWAYS_SOFTWARE": "1"}
        if args.official_project_version_compat:
            # Official upstream v2.4.1 source, Snapmaker_Orca.cpp:1274-1278:
            # the CLI compares APP v2.4.1 to internal SLIC3R_VERSION v1.x
            # (line 1432), producing exit 232 on its own project files.
            # This upstream-provided opt-in only applies to a fixed, locally
            # generated and checked exact-version project in this research
            # probe. Never accept arbitrary user-authored project packages.
            env["SNAPMAKER_ORCA_ALLOW_NEWER_FILE"] = "1"
        if args.gdb:
            # AppRun is a shell wrapper: gdb on the script follows bash,
            # not the fork's crashing native executable. Debug the real ELF
            # with the same bundled library search path as AppRun.
            native = runtime_path.parent / "bin" / "snapmaker-orca"
            if not native.is_file():
                raise RuntimeError("Official Snapmaker native executable not present in AppDir.")
            cmd[0] = str(native)
            env["LD_LIBRARY_PATH"] = (
                str(native.parent) + ":" + env.get("LD_LIBRARY_PATH", ""))
            env["LC_ALL"] = "C"
            cmd = ["gdb", "--batch", "-q", "-ex", "set pagination off",
                   "-ex", "run", "-ex", "thread apply all bt 16", "--args", *cmd]
        result = subprocess.run(cmd, cwd=workdir, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=240, check=False)
        if args.gdb or result.returncode != 0:
            # Do not print native preset contents or commands. Only a bounded
            # exit code is reported to prevent accidentally logging scripts.
            import re
            # CI uses only public, unmodified manufacturer presets. Keep a
            # bounded, scrubbed diagnostic to distinguish firmware/profile
            # parsing from machine-independent runtime failure.
            tail = (result.stderr + b"\n" + result.stdout)[-18000 if args.gdb else -2400:].decode(
                "utf-8", errors="replace")
            tail = re.sub(r"/(?:[^\\s]+/)*[^\\s]+", "<path>", tail)
            raise RuntimeError(
                f"Snapmaker official native CLI failed: exit={result.returncode}; "
                + tail[-12500 if args.gdb else -1200:])
        if args.gdb:
            raise RuntimeError("Debugger probe is diagnostic only; cannot qualify native G-code.")
        proof = verify_gcode(destination)
        if args.native_project_paint_tools:
            from slicer_worker.snapmaker_paint_probe import verify_native_painted_cube
            raw = next(destination.glob("*.gcode")).read_bytes()
            proof.update(verify_native_painted_cube(
                raw, args.native_project_paint_tools))
        print(json.dumps({"engine": "snapmakerorca", "version": args.official_version,
                          "printer": CHOICES["printer"], "native_tools": len(nozzles),
                          **proof}, sort_keys=True))


if __name__ == "__main__":
    main()
