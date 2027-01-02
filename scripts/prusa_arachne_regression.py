"""Isolated exact Prusa 2.9.8 fixture using the existing offline worker."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.arachne_regression import audit, compare, fixture_bytes
from slicer_worker.prusa_flatpak_launcher import official_prusa_exec_prefix
from slicer_worker.prusa_vendor_profiles import (
    flatten_prusa_vendor_preset, validate_flat_prusa_preset,
)
from slicer_worker.runner import run_prusa

VERSION = "2.9.8"
APP_COMMIT = "1e56c9157b538e72cbe2ba68ef8207deb7a37faef3c27a1d7bb760d4ff592bfa"
VENDOR_SHA256 = "a6155d92471d3b0ae11bed051bb04a4c1157fd6b05fef22416eafd12bce9c839"


def native(vendor, kind, name):
    raw = flatten_prusa_vendor_preset(vendor, kind=kind, name=name,
                                      expected_sha256=VENDOR_SHA256)
    # Worker's existing requirement is text G-code; preparation mirrors the
    # application importer for these fixed, publisher-owned presets.
    lines = [b"binary_gcode = 0" if line.partition(b"=")[0].strip()==b"binary_gcode"
             else line for line in raw.splitlines()]
    return validate_flat_prusa_preset(b"\n".join(lines)+b"\n", kind=kind)


def encode(settings):
    return "".join(f"{key} = {value}\n" for key,value in sorted(settings.items())).encode()


def run(binary, vendor_file, output):
    metadata = json.loads((binary.parent.parent.parent/"official-flatpak.json").read_text())
    if metadata["version"]!=VERSION or metadata["app_commit"]!=APP_COMMIT:
        raise ValueError("Unexpected signed native Prusa release")
    official_prusa_exec_prefix(binary)
    vendor=vendor_file.read_bytes()
    printer=native(vendor,"printer","Original Prusa MK4S 0.4 nozzle")
    filament=native(vendor,"filament","Generic PLA @MK4S")
    process=native(vendor,"print","0.20mm SPEED @MK4S 0.4")
    process.update(perimeters="2",layer_height="0.2",first_layer_height="0.2",
                   support_material="0",arc_fitting="disabled")
    # Some presets locate this switch in the printer definition; explicit
    # matching pure text preparation ensures both runs use linear deposition.
    printer["arc_fitting"]="disabled"
    process.pop("perimeter_generator",None)
    fingerprint=hashlib.sha256(encode(printer)+b"\0"+encode(filament)+b"\0"+encode(process)).hexdigest()
    model=fixture_bytes()
    model_digest=hashlib.sha256(model).hexdigest()
    reports={}
    for mode in ("classic","arachne"):
        with TemporaryDirectory(prefix="prusa-arachne-") as tmp:
            work=Path(tmp)
            for name,content in (("input.stl",model),("printer.ini",encode(printer)),
                                 ("filament.ini",encode(filament)),
                                 ("process.ini",encode({**process,"perimeter_generator":mode}))):
                (work/name).write_bytes(content)
            result=run_prusa(binary,work)
            path=Path(result["gcode_path"])
            # Check that the actual native output identifies the selected
            # generator, rather than trusting only requested settings.
            gcode=path.read_text(encoding="utf-8")
            if f"; perimeter_generator = {mode}" not in gcode:
                raise ValueError(f"Native Prusa {mode} output did not confirm selected wall generator")
            report=audit(path,engine="prusaslicer",version=VERSION,
                         profile="MK4S 0.4 0.20 SPEED",mode=mode,
                         fixture_sha256=model_digest,profile_sha256=fingerprint,
                         extrusion_units="filament-mm",diameter=float(filament["filament_diameter"]))
            if report["model_labelled_plane_count"]!=20:
                raise ValueError("Native Prusa output lacks twenty fixture model planes")
            reports[mode]=report
            (output/(mode+".json")).write_text(json.dumps(report,indent=2)+"\n")
            print(mode,report["model_labelled_plane_count"],"model planes;",
                  report["deposited_filament_mm"],"mm deposition;",
                  report.get("reported_filament_mm"),"mm reported;",
                  sum(l["near_coincident_wall_solid_pairs"] for l in report["layers"]),
                  "near-coincident pairs",flush=True)
    (output/"comparison.json").write_text(json.dumps(compare(reports["classic"],reports["arachne"]),indent=2)+"\n")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("vendor_file",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    run(args.binary,args.vendor_file,args.output)


if __name__=="__main__":
    main()
