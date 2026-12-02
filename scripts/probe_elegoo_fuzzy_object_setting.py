"""Find the official Elegoo per-object "Painted only" fuzzy-skin requirement.

The upstream gizmo sets object config fuzzy_skin=none when enabling native
painting. This research fixture compares the same painted 3MF with and
without that object-local override. A positive result needs a separate,
strictly allowlisted worker/exporter mapping before production admission.
"""
import argparse
import io
import json
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_native import native_profiles
from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
from core.slicer_elegoo_seam_offset import elegoo_seam_tool_offset
from core.slicer_snapmaker_semantic_process import apply_semantic_modes
from slicer_worker.orca_runner import run_orca


def with_native_object_fuzzy_option(project, *, native_mode="none"):
    if native_mode not in ("none", "external"):
        raise ValueError("Unsupported native research fuzzy mode.")
    if not isinstance(project, bytes) or len(project) > 90 * 1024 * 1024:
        raise ValueError("Invalid research 3MF source.")
    output = io.BytesIO()
    found = False
    with zipfile.ZipFile(io.BytesIO(project), "r") as source:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as dest:
            for info in source.infolist():
                data = source.read(info.filename)
                if info.filename == "Metadata/model_settings.config":
                    root = ET.fromstring(data)
                    objects = root.findall("object")
                    if len(objects) != 1 or objects[0].attrib != {"id": "1"}:
                        raise ValueError("Expected one native painted object.")
                    if any(element.get("key") == "fuzzy_skin"
                           for element in objects[0]):
                        raise ValueError("Native research fixture is already configured.")
                    ET.SubElement(objects[0], "metadata",
                                  {"key": "fuzzy_skin", "value": native_mode})
                    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                    found = True
                dest.writestr(info, data)
    if not found:
        raise ValueError("Native 3MF has no object-settings manifest.")
    return output.getvalue()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apprun", required=True, type=Path)
    p.add_argument("--profiles", required=True, type=Path)
    args = p.parse_args()
    upstream = native_profiles(args.profiles, "cc2")
    project, source = make(
        "fuzzy", preserve_native_placement=True,
        full_facet=True, return_source=True)
    object_override = with_native_object_fuzzy_option(project)
    object_external = with_native_object_fuzzy_option(project, native_mode="external")
    native_process = dict(upstream["process"])
    apply_semantic_modes(native_process, [source[0]], {"fuzzy_skin_paint"})
    evidence = {}
    for name, payload in (("global_only", project),
                          ("object_painted_only", object_override),
                          ("object_external_control", object_external)):
        with tempfile.TemporaryDirectory(prefix="elegoo-fuzzy-obj-") as tmp:
            folder = Path(tmp)
            (folder / "elegoo-fuzzy-object-research.marker").touch()
            (folder / "input.3mf").write_bytes(payload)
            for kind in ("printer", "filament", "process"):
                native = native_process if kind == "process" else upstream[kind]
                (folder / (kind + ".json")).write_text(
                    json.dumps(native, separators=(",", ":")), encoding="utf-8")
            result = run_orca(
                args.apprun.resolve(strict=True), folder, timeout_seconds=180)
            gcode = Path(result["gcode_path"]).read_bytes()
            evidence[name] = audit_elegoo_fuzzy_region(
                gcode, source, bed_width=220, bed_depth=220,
                nozzle_xy_offset=elegoo_seam_tool_offset(upstream["printer"]),
                research_diagnostics=True)
    print(json.dumps({
        "engine": "elegooslicer",
        "official_version": "1.5.3.5",
        "object_local_fuzzy_setting_evidence": evidence,
        "worker_contract_extended": False,
        "printer_submission_verified": False,
    }, sort_keys=True), flush=True)
    if not evidence["object_painted_only"]["localized_effect_verified"]:
        raise ValueError(
            "Native Elegoo object-local fuzzy setting still did not preserve "
            "regional painted texture; review experiment evidence above.")


if __name__ == "__main__":
    main()
