"""Isolated Anycubic native 3MF four-tool acceptance probe.

Generate a strict MakerVault-format project, use the existing worker G-code
runner and report tool-specific extrusion. No hardware access or runtime
approval. Probes the compatibility gap between four loose STLs and actual
engine-native multi-object 3MF transport.
"""
import json
import os
from pathlib import Path
import tempfile
import subprocess
import shutil
import zipfile
from xml.etree import ElementTree as ET

from probe_anycubic_kobra_x_slice import find_exact, resolved_preset
from slicer_worker.orca_runner import run_orca, orca_command
from slicer_worker.material_gcode_audit import verify_multi_material_output
from slicer_worker.anycubic_material_audit import audit_kobra_x_four_object_deposition
from slicer_worker.runner import WorkerError

NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def project_four_tools():
    model = ET.Element(f"{{{NS}}}model", {"unit": "millimeter"})
    resources = ET.SubElement(model, f"{{{NS}}}resources")
    build = ET.SubElement(model, f"{{{NS}}}build")
    configuration = ET.Element("config")
    plate = ET.Element("plate")
    ET.SubElement(plate, "metadata", {"key": "plater_id", "value": "1"})
    for index, centre_x in enumerate((65, 105, 145, 185), 1):
        native_obj = ET.SubElement(resources, f"{{{NS}}}object", {"id": str(index), "type": "model"})
        mesh = ET.SubElement(native_obj, f"{{{NS}}}mesh")
        vertices = ET.SubElement(mesh, f"{{{NS}}}vertices")
        # Four triangular sides, base at Z=0. Individual object centre kept
        # in the build transform, not inferred from physical ACE feeder slot.
        coords = ((-8, -8, 0), (8, -8, 0), (0, 8, 0), (0, 0, 19))
        for x, y, z in coords:
            ET.SubElement(vertices, f"{{{NS}}}vertex",
                          {"x": str(x), "y": str(y), "z": str(z)})
        triangles = ET.SubElement(mesh, f"{{{NS}}}triangles")
        for v1, v2, v3 in ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)):
            ET.SubElement(triangles, f"{{{NS}}}triangle",
                          {"v1": str(v1), "v2": str(v2), "v3": str(v3)})
        transform = "1 0 0 0 1 0 0 0 1 %s 100 0" % centre_x
        ET.SubElement(build, f"{{{NS}}}item",
                      {"objectid": str(index), "transform": transform})
        object_options = ET.SubElement(configuration, "object", {"id": str(index)})
        ET.SubElement(object_options, "metadata",
                      {"key": "extruder", "value": str(index)})
        instance = ET.SubElement(plate, "model_instance")
        for key, value in (("object_id", str(index)), ("instance_id", "0"),
                           ("identify_id", str(index))):
            ET.SubElement(instance, "metadata", {"key": key, "value": value})
    configuration.append(plate)
    from io import BytesIO
    archive_bytes = BytesIO()
    with zipfile.ZipFile(archive_bytes, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("3D/3dmodel.model", ET.tostring(model))
        archive.writestr("Metadata/model_settings.config", ET.tostring(configuration))
        archive.writestr("[Content_Types].xml",
                         '<?xml version="1.0" encoding="UTF-8"?>'
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
                         '</Types>')
        archive.writestr("_rels/.rels",
                         '<?xml version="1.0" encoding="UTF-8"?>'
                         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
                         'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
                         '</Relationships>')
    return archive_bytes.getvalue()


def main():
    home = Path.cwd()
    vendor = home / "squashfs-root/resources/profiles/Anycubic"
    model = "Anycubic Kobra X 0.4 nozzle"
    machine = find_exact(vendor, "machine", model)
    process = find_exact(vendor, "process", model)
    candidates = sorted((p for p in (vendor / "filament").glob("*.json")
                         if "@Anycubic Kobra X 0.4 nozzle" in p.stem
                         and "PLA" in p.stem.upper()), key=lambda p: p.name)[:4]
    if len(candidates) != 4:
        raise ValueError("Four Kobra X native material profiles are unavailable.")
    with tempfile.TemporaryDirectory(prefix="anycubic-3mf-") as scratch:
        directory = Path(scratch)
        (directory / "input.3mf").write_bytes(project_four_tools())
        for name, preset in (("printer", machine), ("process", process),
                             ("filament", candidates[0])):
            (directory / (name + ".json")).write_text(
                json.dumps(resolved_preset(preset), ensure_ascii=False))
        for i, preset in enumerate(candidates):
            (directory / ("filament-" + str(i) + ".json")).write_text(
                json.dumps(resolved_preset(preset), ensure_ascii=False))
        try:
            result = run_orca(home / "squashfs-root/AppRun", directory,
                              timeout_seconds=140, native_family="anycubic")
            gcode = (directory / "output.gcode").read_bytes()
            audited = verify_multi_material_output(gcode, {0, 1, 2, 3})
            print("MakerVault native 3MF status:", result["status"], flush=True)
            print("Four-tool moving extrusion:", audited, flush=True)
            per_model = audit_kobra_x_four_object_deposition(gcode)
            print("Four source-local tool deposits:", per_model["model_tool_positive_moves"], flush=True)
            accepted = audited and len(gcode) > 1000
        except (WorkerError, OSError, ValueError) as exc:
            print("Anycubic 3MF runner finding:", type(exc).__name__,
                  str(exc)[:250], flush=True)
            accepted = False
            # Research-only CLI diagnostics: rerun once with the same generated
            # local test assets, capturing only known exit/validation markers.
            # Do not widen production's fail-closed error reporting.
            try:
                shutil.rmtree(directory / "orca-output", ignore_errors=True)
                command = orca_command(home / "squashfs-root/AppRun", directory,
                                       native_family="anycubic")
                trial = subprocess.run(command, cwd=directory,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=100, check=False)
                print("Diagnostic 3MF CLI exit:", trial.returncode, flush=True)
                lines = (trial.stderr + b"\\n" + trial.stdout).decode(
                    "utf-8", errors="replace").splitlines()
                allowed_words = ("error", "invalid", "3mf", "filament", "object",
                                 "slice", "extruder", "plate", "preset", "config")
                selected = [line.strip()[:280] for line in lines
                            if any(w in line.lower() for w in allowed_words)]
                print("3MF CLI validation markers:", selected[-12:], flush=True)
            except (OSError, ValueError, WorkerError, subprocess.TimeoutExpired) as diagnostic:
                print("3MF diagnostic unavailable:", type(diagnostic).__name__, flush=True)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write("### Anycubic 4-material native MakerVault 3MF research\n\n")
            summary.write("- Unmodified community-packaged CLI; producer unapproved\n")
            summary.write("- Strict shared runner + complete positive-E audit: {}\n".format(accepted))
            summary.write("- Physical ACE mapping: unverified\n")
        # Research report must never be misrepresented as production parity;
        # keep the diagnostic job passing while reporting individual failures.
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
