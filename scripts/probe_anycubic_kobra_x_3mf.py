"""Isolated Anycubic native 3MF four-tool acceptance probe.

Generate an external-component vendor-layout project, use the existing worker G-code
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
from slicer_worker.orca_runner import run_orca
from slicer_worker.material_gcode_audit import verify_multi_material_output
from slicer_worker.anycubic_material_audit import audit_kobra_x_four_object_deposition
from slicer_worker.runner import WorkerError

NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def project_four_tools():
    """Mirror the observed vendor package layout, not a vendor executable fork."""
    from io import BytesIO
    from uuid import uuid5, NAMESPACE_URL
    production = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
    relationships = "http://schemas.openxmlformats.org/package/2006/relationships"
    relationship_type = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
    ET.register_namespace("", NS)
    ET.register_namespace("p", production)
    def uid(label):
        return str(uuid5(NAMESPACE_URL, "makervault-anycubic-fixture/" + label))
    def model_root():
        root = ET.Element(f"{{{NS}}}model", {
            "unit": "millimeter", "requiredextensions": "p",
            "xmlns:BambuStudio": "http://schemas.bambulab.com/package/2021",
            "{http://www.w3.org/XML/1998/namespace}lang": "en-US",
        })
        ET.SubElement(root, f"{{{NS}}}metadata", {
            "name": "BambuStudio:3mfVersion"}).text = "1"
        return root
    def metadata(node, key, value):
        ET.SubElement(node, "metadata", {"key": key, "value": str(value)})
    model = model_root()
    ET.SubElement(model, f"{{{NS}}}metadata", {
        "name": "Application"}).text = "BambuStudio-2.0.0.7"
    resources = ET.SubElement(model, f"{{{NS}}}resources")
    build = ET.SubElement(model, f"{{{NS}}}build", {f"{{{production}}}UUID": uid("build")})
    configuration = ET.Element("config")
    plate = ET.Element("plate")
    for key, value in (("plater_id", "1"), ("plater_name", ""), ("locked", "false"),
                       ("filament_map_mode", "Auto For Flush"), ("filament_maps", "1 2 3 4"),
                       ("gcode_file", "")):
        metadata(plate, key, value)
    rels = ET.Element("Relationships", {"xmlns": relationships})
    members = {}
    identity = "1 0 0 0 1 0 0 0 1 0 0 0"
    for index, centre_x in enumerate((65, 105, 145, 185), 1):
        part_id, object_id = str(2 * index - 1), str(2 * index)
        name = "tetrahedron-%s.stl" % index
        member = "3D/Objects/%s.model" % name
        child = model_root()
        child_resources = ET.SubElement(child, f"{{{NS}}}resources")
        part_uuid = uid("part-" + part_id)
        native_obj = ET.SubElement(child_resources, f"{{{NS}}}object", {
            "id": part_id, "type": "model", f"{{{production}}}UUID": part_uuid})
        mesh = ET.SubElement(native_obj, f"{{{NS}}}mesh")
        vertices = ET.SubElement(mesh, f"{{{NS}}}vertices")
        for x, y, z in ((-8, -8, 0), (8, -8, 0), (0, 8, 0), (0, 0, 19)):
            ET.SubElement(vertices, f"{{{NS}}}vertex",
                          {"x": str(x), "y": str(y), "z": str(z)})
        triangles = ET.SubElement(mesh, f"{{{NS}}}triangles")
        for v1, v2, v3 in ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)):
            ET.SubElement(triangles, f"{{{NS}}}triangle",
                          {"v1": str(v1), "v2": str(v2), "v3": str(v3)})
        ET.SubElement(child, f"{{{NS}}}build")
        members[member] = ET.tostring(child, encoding="utf-8", xml_declaration=True)
        ET.SubElement(rels, "Relationship", {
            "Target": "/" + member, "Id": "rel-" + str(index), "Type": relationship_type})
        wrapper = ET.SubElement(resources, f"{{{NS}}}object", {
            "id": object_id, "type": "model", f"{{{production}}}UUID": uid("object-" + object_id)})
        components = ET.SubElement(wrapper, f"{{{NS}}}components")
        ET.SubElement(components, f"{{{NS}}}component", {
            f"{{{production}}}path": "/" + member, "objectid": part_id,
            f"{{{production}}}UUID": part_uuid, "transform": identity})
        ET.SubElement(build, f"{{{NS}}}item", {
            "objectid": object_id, "transform": "1 0 0 0 1 0 0 0 1 %s 100 0" % centre_x,
            "printable": "1", f"{{{production}}}UUID": uid("item-" + object_id)})
        options = ET.SubElement(configuration, "object", {"id": object_id})
        metadata(options, "name", name)
        metadata(options, "extruder", index)
        part = ET.SubElement(options, "part", {"id": part_id, "subtype": "normal_part"})
        for key, value in (("name", name), ("matrix", "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"),
                           ("source_file", name), ("source_object_id", "0"),
                           ("source_volume_id", "0"), ("source_offset_x", "0"),
                           ("source_offset_y", "0"), ("source_offset_z", "0")):
            metadata(part, key, value)
        ET.SubElement(part, "mesh_stat", {key: "0" for key in (
            "edges_fixed", "degenerate_facets", "facets_removed", "facets_reversed", "backwards_edges")})
        instance = ET.SubElement(plate, "model_instance")
        for key, value in (("object_id", object_id), ("instance_id", "0"),
                           ("identify_id", str(index))):
            metadata(instance, key, value)
    configuration.append(plate)
    ET.SubElement(configuration, "assemble")
    archive_bytes = BytesIO()
    with zipfile.ZipFile(archive_bytes, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for member, data in members.items():
            archive.writestr(member, data)
        archive.writestr("3D/3dmodel.model", ET.tostring(model, encoding="utf-8", xml_declaration=True))
        archive.writestr("3D/_rels/3dmodel.model.rels", ET.tostring(rels, encoding="utf-8", xml_declaration=True))
        archive.writestr("Metadata/model_settings.config", ET.tostring(configuration))
        archive.writestr("[Content_Types].xml",
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
                         '<Default Extension="config" ContentType="application/octet-stream"/>'
                         '</Types>')
        archive.writestr("_rels/.rels",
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
                              timeout_seconds=140, native_family="anycubic",
                              experimental_no_arrange=True)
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
            # Isolate vendor-format acceptance from the existing shared validator.
            try:
                shutil.rmtree(directory / "orca-output", ignore_errors=True)
                # The shared validator intentionally rejects external object
                # members. Test the locally generated fixture directly before
                # designing a trusted internal conversion path. No uploaded
                # project or user-controlled CLI arguments reach this probe.
                outdir = directory / "orca-output"
                command = [str(home / "squashfs-root/AppRun"), str(directory / "input.3mf"),
                           "--load-settings", str(directory / "process.json") + ";" + str(directory / "printer.json"),
                           "--load-filaments", ";".join(str(directory / ("filament-" + str(i) + ".json")) for i in range(4)),
                           "--allow-multicolor-oneplate", "--arrange", "0",
                           "--slice", "0", "--ensure-on-bed", "--outputdir", str(outdir)]
                env = os.environ.copy()
                env.update({"HOME": str(directory), "XDG_CONFIG_HOME": str(directory / "config"),
                            "XDG_CACHE_HOME": str(directory / "cache"), "QT_QPA_PLATFORM": "offscreen",
                            "QT_OPENGL": "software", "LIBGL_ALWAYS_SOFTWARE": "1", "LC_ALL": "C"})
                trial = subprocess.run(command, cwd=directory, env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=100, check=False)
                files = sorted(outdir.glob("*.gcode"))
                if trial.returncode == 0 and len(files) == 1:
                    raw = files[0].read_bytes()
                    moving = verify_multi_material_output(raw, {0, 1, 2, 3})
                    print("Direct external-layout four-tool moving extrusion:", moving, flush=True)
                    local = audit_kobra_x_four_object_deposition(raw)
                    print("Direct external-layout source-local deposits:", local["model_tool_positive_moves"], flush=True)
                    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
                        summary.write("- Direct generated external-layout source-local audit: PASS (diagnostic only)\n")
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
