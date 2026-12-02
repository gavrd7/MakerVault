"""Official Elegoo semantic paint native CLI research using MakerVault's exporter.

The source-identical A/B comparison verifies native CLI motion effects only;
physical printer delivery or generalized mask compatibility is not implied.
"""
import argparse
import json
from pathlib import Path

from scripts.probe_elegoo_native import native_profiles
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset as native_nozzle_offset
from scripts.build_snapmaker_semantic_fixture import make
from slicer_worker.snapmaker_semantic_probe import probe_semantic_effect


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apprun", required=True, type=Path)
    p.add_argument("--profiles", required=True, type=Path)
    p.add_argument("--kind", choices=("support", "support-blocker", "seam", "seam-faces", "seam-aligned-faces", "seam-production-faces", "seam-front-face", "seam-left-modes", "seam-left-mirror", "fuzzy", "fuzzy-local", "fuzzy-modes", "fuzzy-arachne", "support-fuzzy"), required=True)
    p.add_argument("--printer", choices=("cc2", "k1"), default="cc2")
    args = p.parse_args()
    if args.printer == "k1" and args.kind != "fuzzy-local":
        p.error("K1 is qualified only by the source-local fuzzy A/B probe.")
    originals = (native_profiles(args.profiles, "Creality K1 (0.4 nozzle)", "Creality")
                 if args.printer == "k1" else native_profiles(args.profiles, "cc2"))
    if args.printer == "cc2" and str(originals["printer"].get("support_mms")) != "1":
        p.error("Expected original CC2 native machine profile")
    if args.kind == "support-fuzzy":
        from slicer_worker.snapmaker_semantic_probe import probe_combined_support_fuzzy
        raw = {name: json.dumps(originals[name]).encode("utf-8")
               for name in ("printer", "filament", "process")}
        proof = probe_combined_support_fuzzy(
            args.apprun.resolve(strict=True), raw["printer"],
            raw["filament"], raw["process"])
        print(json.dumps({
            "engine": "elegooslicer",
            "official_profile": "Elegoo Centauri Carbon 2 0.4 nozzle",
            "native_combined_support_fuzzy_effects": proof["native_combined_support_fuzzy_effects"],
            "reference": proof["reference"], "combined": proof["combined"],
            "printer_submission_verified": False,
        }, sort_keys=True))
        return
    if args.kind == "fuzzy-arachne":
        # Source: v1.5.3.5 PrintConfig defines painted-only as "none",
        # and alternative fuzzy generators require Arachne. Check whether
        # production defaults mask the otherwise valid source facets.
        # Never reinterpret "external" as selective painted-only output.
        import tempfile
        from slicer_worker.orca_runner import run_orca
        from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
        from core.slicer_snapmaker_semantic_process import apply_semantic_modes
        project, source = make(
            "fuzzy", preserve_native_placement=True,
            full_facet=True, return_source=True)
        base = dict(originals["process"])
        apply_semantic_modes(base, [source[0]], {"fuzzy_skin_paint"})
        evidence = {}
        for generator, mode in (("classic", "displacement"),
                                ("arachne", "displacement"),
                                ("arachne", "extrusion"),
                                ("arachne", "combined")):
            settings = dict(base)
            settings["wall_generator"] = generator
            settings["fuzzy_skin_mode"] = mode
            with tempfile.TemporaryDirectory(prefix="elegoo-fuzzy-arachne-") as tmp:
                folder = Path(tmp)
                (folder / "input.3mf").write_bytes(project)
                for kind in ("printer", "filament", "process"):
                    payload = settings if kind == "process" else originals[kind]
                    (folder / (kind + ".json")).write_text(
                        json.dumps(payload, separators=(",", ":")), encoding="utf-8")
                try:
                    output = run_orca(
                        args.apprun.resolve(strict=True), folder,
                        timeout_seconds=180)
                    evidence[generator + ":" + mode] = audit_elegoo_fuzzy_region(
                        Path(output["gcode_path"]).read_bytes(), source,
                        bed_width=220, bed_depth=220,
                        nozzle_xy_offset=native_nozzle_offset(originals["printer"]), research_diagnostics=True)
                except Exception as exc:
                    # Report only a fixed code and exception class, never
                    # expose native stderr, local binary paths or user presets.
                    evidence[generator + ":" + mode] = {
                        "localized_effect_verified": False,
                        "native_failed": type(exc).__name__}
        print(json.dumps({
            "engine": "elegooslicer",
            "official_version": "1.5.3.5",
            "upstream_wall_generator_and_fuzzy_mode": evidence,
            "printer_submission_verified": False,
        }, sort_keys=True), flush=True)
        if not all(row.get("localized_effect_verified") is True
                   for row in evidence.values()):
            raise ValueError(
                "Native Elegoo painted-only fuzzy failed with upstream Arachne and displacement settings.")
        return
    if args.kind == "fuzzy-modes":
        import tempfile
        from slicer_worker.orca_runner import run_orca
        from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
        from core.slicer_snapmaker_semantic_process import apply_semantic_modes
        project, source = make(
            "fuzzy", preserve_native_placement=True,
            full_facet=True, return_source=True)
        native = dict(originals["process"])
        apply_semantic_modes(native, [source[0]], {"fuzzy_skin_paint"})
        cases = {}
        for mode in ("none", "external", "disabled_fuzzy"):
            settings = dict(native)
            settings["fuzzy_skin"] = mode
            with tempfile.TemporaryDirectory(prefix="elegoo-fuzzy-modes-") as tmp:
                folder = Path(tmp)
                (folder / "input.3mf").write_bytes(project)
                for kind in ("printer", "filament", "process"):
                    (folder / (kind + ".json")).write_text(
                        json.dumps(settings if kind == "process" else originals[kind]),
                        encoding="utf-8")
                output = run_orca(
                    args.apprun.resolve(strict=True), folder, timeout_seconds=180)
                raw = Path(output["gcode_path"]).read_bytes()
                cases[mode] = audit_elegoo_fuzzy_region(
                    raw, source, bed_width=220, bed_depth=220,
                    nozzle_xy_offset=native_nozzle_offset(originals["printer"]),
                        research_diagnostics=True)
        print(json.dumps({
            "engine": "elegooslicer",
            "native_fuzzy_mode_comparison": cases,
            "printer_submission_verified": False,
        }, sort_keys=True), flush=True)
        if cases["external"]["unpainted_short_outer_e"] < 80:
            raise ValueError(
                "Official native Elegoo external mode did not alter unpainted "
                "exterior walls; check source geometry and G-code role mapping.")
        # External is a whole-contour diagnostic, not a safe substitute for
        # selective paint. Only mode='none' can qualify painted-only output.
        if (not cases["none"]["localized_effect_verified"] or
                cases["external"]["localized_effect_verified"] or
                cases["disabled_fuzzy"]["localized_effect_verified"]):
            raise ValueError(
                "Elegoo native painted-only fuzzy remains unqualified; "
                "the mode comparison above distinguishes no native texture "
                "from incorrect selective-source localization.")
        return
    if args.kind == "fuzzy-local":
        import tempfile
        from slicer_worker.orca_runner import run_orca
        from slicer_worker.snapmaker_semantic_probe import (
            remove_semantic_attribute, motion_summary)
        from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
        from core.slicer_snapmaker_semantic_process import apply_semantic_modes
        model, source = make("fuzzy", preserve_native_placement=True,
                             full_facet=True, return_source=True)
        control, _ = remove_semantic_attribute(model, "fuzzy")
        process = dict(originals["process"])
        apply_semantic_modes(process, [source[0]], {"fuzzy_skin_paint"})
        summaries = []
        evidence = None
        for project in (control, model):
            with tempfile.TemporaryDirectory(prefix="elegoo-fuzzy-local-") as tmp:
                folder = Path(tmp)
                (folder / "input.3mf").write_bytes(project)
                for kind, native in originals.items():
                    (folder / (kind + ".json")).write_text(
                        json.dumps(process if kind == "process" else native),
                        encoding="utf-8")
                output = run_orca(args.apprun.resolve(strict=True), folder,
                                  timeout_seconds=180)
                raw = Path(output["gcode_path"]).read_bytes()
                summaries.append(motion_summary(raw))
                if project is model:
                    evidence = audit_elegoo_fuzzy_region(
                        raw, source, bed_width=220, bed_depth=220,
                        nozzle_xy_offset=native_nozzle_offset(originals["printer"]),
                        research_diagnostics=True)
        if summaries[0]["motion_sha256"] == summaries[1]["motion_sha256"]:
            raise ValueError("Official Elegoo fuzzy face annotations did not alter motion.")
        print(json.dumps({
            "engine": "elegooslicer",
            "official_profile": originals["printer"]["name"],
            "native_fuzzy_localized": bool(evidence["localized_effect_verified"]),
            "native_fuzzy_evidence": evidence,
            "printer_submission_verified": False,
        }, sort_keys=True), flush=True)
        if not evidence["localized_effect_verified"]:
            raise ValueError(
                "Native Elegoo fuzzy output did not pass source-local limits; "
                "inspect painted/unpainted extrusion counts above.")
        return
    if args.kind == "seam-left-mirror":
        # Upstream SeamPlacer gathers painted facet meshes using the object's
        # transformed local coordinates (trafo_centered * volume matrix).
        # Compare a native left-face painted cube to the SAME cube with a
        # right-face local mask and 180-degree Z rotation. In world space both
        # masks target the left exterior; only transform handling differs.
        import tempfile
        from scripts.build_snapmaker_semantic_fixture import make as make_semantic
        from core.slicer_plate_3mf import build_plate_3mf
        from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
        from core.slicer_material_gcode_audit import MaterialGcodeAuditError
        from slicer_worker.orca_runner import run_orca
        from slicer_worker.snapmaker_semantic_probe import _native_cube_seam_starts
        cases = {}
        process = dict(originals["process"])
        process["seam_position"] = "random"
        for name, local_face, rotation in (
                ("direct_left", "left", 0),
                ("rotated_local_right", "right", 180)):
            _base, (item, mesh) = make_semantic(
                "seam", preserve_native_placement=True, full_facet=True,
                seam_face=local_face, return_source=True)
            item = {**item, "rotation_deg": rotation}
            source = (item, mesh)
            project = build_plate_3mf(
                [source], bed_width=220, bed_depth=220,
                preserve_native_object_placement=True)
            with tempfile.TemporaryDirectory(prefix="elegoo-seam-mirror-") as tmp:
                folder = Path(tmp)
                (folder / "input.3mf").write_bytes(project)
                for kind in ("printer", "filament", "process"):
                    preset = process if kind == "process" else originals[kind]
                    (folder / (kind + ".json")).write_text(
                        json.dumps(preset, separators=(",", ":")), encoding="utf-8")
                output = run_orca(args.apprun.resolve(strict=True), folder,
                                  timeout_seconds=180)
                gcode = Path(output["gcode_path"]).read_bytes()
            spatial = _native_cube_seam_starts(gcode)
            try:
                local = audit_snapmaker_seam(
                    gcode, source, bed_width=220, bed_depth=220)
            except (MaterialGcodeAuditError, ValueError) as exc:
                local = {"passed": False, "error_type": type(exc).__name__}
            cases[name] = {"starts": spatial, "source_local_audit": local}
        print(json.dumps({
            "engine": "elegooslicer", "version": "1.5.3.5",
            "world_left_seam_transform_comparison": cases,
            "printer_submission_verified": False,
        }, sort_keys=True), flush=True)
        if not isinstance(cases["rotated_local_right"]["source_local_audit"].get(
                "native_seam"), str):
            raise ValueError(
                "Elegoo native rotated-right seam mask did not qualify on world left.")
        return
    if args.kind == "seam-left-modes":
        import tempfile
        from scripts.build_snapmaker_semantic_fixture import make as make_semantic
        from slicer_worker.snapmaker_semantic_probe import (
            remove_semantic_attribute, _native_cube_seam_starts)
        from slicer_worker.orca_runner import run_orca
        from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
        from core.slicer_material_gcode_audit import MaterialGcodeAuditError
        model, source = make_semantic(
            "seam", preserve_native_placement=True, full_facet=True,
            seam_face="left", return_source=True)
        baseline, _ = remove_semantic_attribute(model, "seam")
        evidence = {}
        # Reviewed upstream PrintConfig.cpp also exposes aligned_back;
        # its SeamPlacer uses an alternative normal-based visibility score
        # while retaining explicit enforcer priority. Previously omitted
        # from our left-face native investigation.
        for mode in ("random", "aligned", "aligned_back", "nearest", "back"):
            comparisons = []
            for data in (baseline, model):
                with tempfile.TemporaryDirectory(prefix="elegoo-seam-left-") as tmp:
                    folder = Path(tmp)
                    (folder / "input.3mf").write_bytes(data)
                    for key in ("printer", "filament", "process"):
                        native = dict(originals[key])
                        if key == "process":
                            native["seam_position"] = mode
                        (folder / (key + ".json")).write_text(
                            json.dumps(native, separators=(",", ":")),
                            encoding="utf-8")
                    output = run_orca(
                        args.apprun.resolve(strict=True), folder,
                        timeout_seconds=180)
                    gc = Path(output["gcode_path"]).read_bytes()
                    comparisons.append(_native_cube_seam_starts(gc))
                    if data is model:
                        try:
                            localized = audit_snapmaker_seam(
                                gc, source, bed_width=220, bed_depth=220)
                        except (ValueError, MaterialGcodeAuditError) as exc:
                            localized = {"passed": False, "reason": str(exc)[:250]}
            baseline_counts, painted_counts = comparisons
            evidence[mode] = {
                "baseline": baseline_counts, "painted": painted_counts,
                "native_spatial": localized,
                "left_move_count": painted_counts["left"],
                "changed_left_count": painted_counts["left"] - baseline_counts["left"],
            }
        print(json.dumps({"engine": "elegooslicer",
                          "official_version": "1.5.3.5",
                          "native_left_seam_modes": evidence,
                          "printer_submission_verified": False},
                         sort_keys=True), flush=True)
        if not any(row["left_move_count"] >= row["painted"]["layers"] * .8
                   and row["changed_left_count"] >= row["painted"]["layers"] * .15
                   for row in evidence.values()):
            raise ValueError(
                "Official native Elegoo left-face seam painting remains unqualified "
                "under the examined native algorithms; see per-mode G-code evidence.")
        return
    if args.kind in ("seam-aligned-faces", "seam-production-faces", "seam-front-face"):
        # Compare two native settings without changing the user's mesh.
        # The confirmed production mapping uses random. Aligned is only a
        # research control because it failed the previous back-face audit.
        import tempfile
        from scripts.build_snapmaker_semantic_fixture import make as make_semantic
        from slicer_worker.orca_runner import run_orca
        from slicer_worker.snapmaker_semantic_probe import (
            remove_semantic_attribute, _native_cube_seam_starts)
        from core.slicer_snapmaker_seam_audit import audit_snapmaker_seam
        evidence = {}
        from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
        nozzle_offset = elegoo_seam_tool_offset(originals["printer"])
        process = dict(originals["process"])
        native_mode = "aligned" if args.kind == "seam-aligned-faces" else "random"
        process["seam_position"] = native_mode
        for face in (("front",) if args.kind == "seam-front-face" else ("back", "right")):
            painted, source = make_semantic(
                "seam", preserve_native_placement=True,
                full_facet=True, seam_face=face, return_source=True)
            baseline, _ = remove_semantic_attribute(painted, "seam")
            comparisons = []
            localized = None
            for project in (baseline, painted):
                with tempfile.TemporaryDirectory(prefix="elegoo-aligned-seam-") as tmp:
                    folder = Path(tmp)
                    (folder / "input.3mf").write_bytes(project)
                    for kind in ("printer", "filament", "process"):
                        preset = process if kind == "process" else originals[kind]
                        (folder / (kind + ".json")).write_text(
                            json.dumps(preset, separators=(",", ":")), encoding="utf-8")
                    output = run_orca(
                        args.apprun.resolve(strict=True), folder, timeout_seconds=180)
                    gcode = Path(output["gcode_path"]).read_bytes()
                    comparisons.append(_native_cube_seam_starts(gcode))
                    if project is painted:
                        from core.slicer_material_gcode_audit import MaterialGcodeAuditError
                        localized = audit_snapmaker_seam(
                            gcode, source, bed_width=220, bed_depth=220,
                            first_extrusion_start=True,
                            research_diagnostics=True,
                            nozzle_xy_offset=nozzle_offset)
            before, after = comparisons
            evidence[face] = {
                "baseline": before, "painted": after, "source_local": localized,
                # The historical nearest-face heuristic uses raw CC2 carriage
                # coordinates; it cannot assess front/left seam placement
                # because those may lie outside the uncorrected XY bounds.
                "legacy_carriage_nearest_face_heuristic": (
                    after["layers"] >= 35 and after[face] >= after["layers"] * .80),
            }
        print(json.dumps({
            "engine": "elegooslicer", "official_version": "1.5.3.5",
            "examined_seam_mode": native_mode,
            "production_seam_mode": args.kind != "seam-aligned-faces",
            "source_local_native_face_evidence": evidence,
            "printer_submission_verified": False,
        }, sort_keys=True), flush=True)
        if not all(row["source_local"].get("native_seam_qualified") is True
                   for row in evidence.values()):
            raise ValueError(
                "Native Elegoo selected seam mode did not pass strict original-source seam audit.")
        return
    if args.kind == "seam-faces":
        import tempfile
        from scripts.build_snapmaker_semantic_fixture import make as make_semantic
        from slicer_worker.snapmaker_semantic_probe import (
            remove_semantic_attribute, _native_cube_seam_starts)
        from slicer_worker.orca_runner import run_orca
        profile = {name: json.dumps(originals[name]).encode("utf-8")
                   for name in ("printer", "filament", "process")}
        process = dict(originals["process"])
        process["seam_position"] = "random"
        cases = {}
        for face in ("back", "left", "right"):
            painted = make_semantic(
                "seam", preserve_native_placement=True, full_facet=True,
                seam_face=face)
            baseline, _ = remove_semantic_attribute(painted, "seam")
            observations = []
            for data in (baseline, painted):
                with tempfile.TemporaryDirectory(prefix="elegoo-native-seam-map-") as tmp:
                    folder = Path(tmp)
                    (folder / "input.3mf").write_bytes(data)
                    (folder / "printer.json").write_bytes(profile["printer"])
                    (folder / "filament.json").write_bytes(profile["filament"])
                    (folder / "process.json").write_text(
                        json.dumps(process), encoding="utf-8")
                    output = run_orca(
                        args.apprun.resolve(strict=True), folder,
                        timeout_seconds=180)
                    observations.append(_native_cube_seam_starts(
                        Path(output["gcode_path"]).read_bytes()))
            before, after = observations
            layers = after["layers"]
            cases[face] = {
                "reference": before, "painted": after,
                "face_80_percent": layers >= 35 and after[face] >= layers * .8,
                "changed_by_15_percent": layers >= 35 and (
                    after[face] - before[face] >= layers * .15),
            }
        print(json.dumps({
            "engine": "elegooslicer",
            "native_seam_face_research": cases,
            "printer_submission_verified": False,
        }, sort_keys=True), flush=True)
        if not all(x["face_80_percent"] and x["changed_by_15_percent"]
                   for x in cases.values()):
            raise ValueError(
                "Official native Elegoo seam faces have insufficient localized placement; "
                "see per-face A/B counters above.")
        return
    if args.kind == "support-blocker":
        from slicer_worker.snapmaker_semantic_probe import probe_native_support_blocker
        raw = {name: json.dumps(originals[name]).encode("utf-8")
               for name in ("printer", "filament", "process")}
        evidence = probe_native_support_blocker(
            args.apprun.resolve(strict=True), raw["printer"],
            raw["filament"], raw["process"])
        print(json.dumps({
            "engine": "elegooslicer",
            "official_profile": "Elegoo Centauri Carbon 2 0.4 nozzle",
            "native_support_blocker_effect": evidence["native_support_blocker_effect"],
            "reference": evidence["reference"],
            "blocked": evidence["blocked"],
            "printer_submission_verified": False,
        }, sort_keys=True))
        return
    model = make(args.kind, preserve_native_placement=True, full_facet=True)
    profile_blobs = {
        kind: json.dumps(originals[kind]).encode("utf-8")
        for kind in ("printer", "filament", "process")
    }
    proof = probe_semantic_effect(
        args.apprun.resolve(strict=True), model,
        profile_blobs["printer"], profile_blobs["filament"],
        profile_blobs["process"], args.kind,
        seam_random=args.kind == "seam")
    print(json.dumps({
        "engine": "elegooslicer",
        "official_profile": "Elegoo Centauri Carbon 2 0.4 nozzle",
        "semantic": args.kind,
        "native_motion_changed": proof["native_motion_changed"],
        "annotated_facets": proof["annotated_facets"],
        "localized_effect_verified": proof["localized_effect_verified"],
        "printer_submission_verified": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
