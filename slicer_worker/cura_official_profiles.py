"""Installed, receipt-bound provider for MakerVault's shared profile catalogue."""
import base64
import re
from functools import lru_cache
from pathlib import PurePosixPath

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from backend.core.slicer_cura_definitions import CuraDefinitionError
from backend.core.slicer_cura_resources import parse_instance
from .cura_profile_binding import _read_signed
from .cura_profile_service import _index_machine
from .cura_resource_manifest import read_cura_resource_manifest
from .cura_runtime_lock import cura_runtime_lease
from .cura_version_store import read_qualified_cura_version
from .runner import WorkerError

_KIND = {"printer": ("definitions/", ".def.json", 1024 * 1024),
         "filament": ("materials/", ".xml.fdm_material", 512 * 1024),
         "process": ("quality/", ".inst.cfg", 256 * 1024)}
_XML = "{http://www.ultimaker.com/material}"
_DIAMETER = re.compile(r"[0-9](?:\.[0-9]{1,3})?")


def _material_label(raw, stem):
    root = ElementTree.fromstring(raw)
    label = root.find(_XML + "metadata/" + _XML + "name")
    if label is None:
        return None
    vendor = (label.findtext(_XML + "brand") or "Generic").strip()
    name = (label.findtext(_XML + "label") or label.findtext(_XML + "material") or stem).strip()
    title = name if vendor.casefold() in name.casefold() else f"{vendor} {name}"
    # Show authored filament diameter, not nozzle size or an inference from
    # the filename. Binding still checks the actual machine/tool combination.
    prop = root.find(_XML + "properties")
    entries = prop.findall(_XML + "diameter") if prop is not None else []
    if len(entries) == 1:
        diameter = (entries[0].text or "").strip()
        if _DIAMETER.fullmatch(diameter) and 1 <= float(diameter) <= 4:
            suffix = f" ({float(diameter):g} mm filament)"
            if len(title) + len(suffix) <= 200:
                title += suffix
    return title, vendor


@lru_cache(maxsize=9)
def _rows(runtime, version, receipt, kind):
    manifest = read_cura_resource_manifest(runtime, version)
    prefix, suffix, maximum = _KIND[kind]
    parsed, machines, rows = {}, {}, []
    resources = runtime / "resources"
    for path in sorted(manifest):
        if not path.startswith(prefix) or not path.endswith(suffix):
            continue
        row = {"sub_path": path, "sha256": manifest[path]}
        stem = PurePosixPath(path).name[:-len(suffix)]
        if kind == "printer":
            machine = _index_machine(runtime, manifest, stem, parsed, machines)
            if stem == "fdmprinter" or not machine["_visible"]:
                continue
            row.update(name=machine["name"], vendor=machine["manufacturer"],
                       definition_id=stem, native_tools=machine["native_extruder_trains"],
                       family=machine["_metadata"].get("quality_definition") or stem)
        else:
            raw = _read_signed(resources, manifest, path, maximum)
            try:
                if kind == "process":
                    quality = parse_instance(raw)
                    meta = quality["metadata"]
                    if (quality["type"] != "quality" or meta.get("global_quality", "").strip().lower() == "false"
                            or "position" in meta or meta.get("variant") or meta.get("material")):
                        continue
                    row.update(name=quality["name"], family=quality["definition"], vendor="")
                else:
                    display = _material_label(raw, stem)
                    if display is None:
                        continue
                    row.update(name=display[0], vendor=display[1])
            except (ValueError, CuraDefinitionError, ElementTree.ParseError, DefusedXmlException):
                continue
        if (isinstance(row.get("family", ""), str) and 0 < len(row["name"]) <= 200
                and len(row["vendor"]) <= 200 and len(path) <= 240):
            rows.append(row)
    return tuple(sorted(rows, key=lambda row: (row["name"].casefold(), row["sub_path"])))


def official_cura_profiles(root, payload):
    fields = {"engine", "action", "version", "kind", "operation", "vendor", "model", "q", "offset", "sub_path"}
    if (set(payload) != fields or payload["operation"] not in ("facets", "search", "import")
            or not isinstance(payload["kind"], str) or payload["kind"] not in _KIND
            or any(not isinstance(payload[k], str) or len(payload[k]) > n
                   for k, n in {"vendor": 200, "model": 200, "q": 80, "sub_path": 240}.items())
            or type(payload["offset"]) is not int or not 0 <= payload["offset"] <= 20000):
        raise WorkerError("Invalid Cura official profile selection.")
    kind, version, operation = (payload[k] for k in ("kind", "version", "operation"))
    with cura_runtime_lease(root, version):
        runtime, report = read_qualified_cura_version(root, version)
        receipt = report["source_receipt_sha256"]
        if report["candidate_only"] is not True:
            raise WorkerError("Cura profile release is not signed and qualified.")
        printers = _rows(runtime, version, receipt, "printer")
        rows = _rows(runtime, version, receipt, kind)
        result = {"engine": "cura", "version": version, "kind": kind, "source_receipt_sha256": receipt}
        vendor, model = payload["vendor"].casefold(), payload["model"].casefold()
        if operation == "facets":
            return {**result, "vendors": sorted({p["vendor"] for p in printers if p["vendor"]}, key=str.casefold),
                    "models": sorted({p["name"] for p in printers if not vendor or p["vendor"].casefold() == vendor}, key=str.casefold),
                    "brands": sorted({p["vendor"] for p in rows if p["vendor"]}, key=str.casefold) if kind == "filament" else []}
        if operation == "import":
            row = next((r for r in rows if r["sub_path"] == payload["sub_path"]), None)
            if not row:
                raise WorkerError("Cura profile is not listed in this signed release.")
            manifest = read_cura_resource_manifest(runtime, version)
            raw = _read_signed(runtime / "resources", manifest, row["sub_path"], _KIND[kind][2])
            if manifest[row["sub_path"]] != row["sha256"]:
                raise WorkerError("Cura profile changed within its signed release.")
            return {**result, "profile": row, "content": base64.b64encode(raw).decode("ascii")}
        terms = payload["q"].casefold().split()
        selected = [p for p in printers if (not vendor or p["vendor"].casefold() == vendor)
                    and (not model or p["name"].casefold() == model)]
        families = {p["family"] for p in selected} | {p["definition_id"] for p in selected}
        matches = []
        for row in rows:
            if kind == "printer" and row not in selected:
                continue
            if kind == "filament" and vendor and row["vendor"].casefold() != vendor:
                continue
            if kind == "process" and (model or vendor) and row["family"] not in families:
                continue
            label = " ".join([row["name"], row["vendor"], row["sub_path"]]).casefold()
            if all(term in label for term in terms):
                matches.append(row)
        offset = payload["offset"]
        return {**result, "profiles": matches[offset:offset + 40], "total_matches": len(matches)}
