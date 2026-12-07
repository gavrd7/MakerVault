"""Audit actual installed-bed artwork bytes, independently from slicing.

This is a review artifact, not an image conversion or an installation receipt.
All discovered vendor artwork is checked against its real file content.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET
import zlib

MAX_ART_BYTES = 128 * 1024 * 1024
MAX_SVG_BYTES = 4 * 1024 * 1024
MAX_DIMENSION = 8192
FLOAT_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _bytes(path, limit):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("Missing, linked, empty or oversized native artwork.")
    return path.read_bytes()


def _svg(path):
    payload = _bytes(path, MAX_SVG_BYTES)
    upper = payload.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ValueError("Native SVG must not declare entities or DTD.")
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise ValueError("Invalid native SVG artwork.") from exc
    if root.tag not in ("{http://www.w3.org/2000/svg}svg", "svg"):
        raise ValueError("Native artwork is not an SVG.")
    if len(list(root.iter())) > 60000:
        raise ValueError("Excessively complex native SVG.")
    blocked = {"script", "foreignObject", "iframe", "image", "animate",
               "set", "animateTransform", "animateMotion"}
    for element in root.iter():
        local = element.tag.rsplit("}", 1)[-1]
        if local in blocked:
            raise ValueError("Active content in native SVG.")
        for key, value in element.attrib.items():
            attr = key.rsplit("}", 1)[-1].lower()
            if (attr.startswith("on") or attr in ("href", "src")
                    and not value.startswith("#")
                    or any(token in value.lower() for token in (
                        "javascript:", "file:", "http:", "https:", "data:", "@import"))):
                raise ValueError("External or active native SVG attribute.")
    return {"format": "svg", "elements": len(list(root.iter()))}


def _png(path):
    payload = _bytes(path, 32 * 1024 * 1024)
    if payload[:8] != b"\x89PNG\r\n\x1a\n" or payload[12:16] != b"IHDR":
        raise ValueError("Invalid native PNG header.")
    if len(payload) < 33 or struct.unpack(">I", payload[8:12])[0] != 13:
        raise ValueError("Invalid native PNG IHDR.")
    w, h = struct.unpack(">II", payload[16:24])
    if not 0 < w <= MAX_DIMENSION or not 0 < h <= MAX_DIMENSION:
        raise ValueError("Invalid native PNG dimensions.")
    crc = struct.unpack(">I", payload[29:33])[0]
    if zlib.crc32(payload[12:29]) & 0xffffffff != crc:
        raise ValueError("Native PNG IHDR checksum mismatch.")
    return {"format": "png", "width": w, "height": h}


def _stl(path):
    payload = _bytes(path, MAX_ART_BYTES)
    points = []
    if len(payload) >= 84:
        count = struct.unpack_from("<I", payload, 80)[0]
        if count and 84 + 50 * count == len(payload):
            if count > 2_000_000:
                raise ValueError("Unbounded native STL triangles.")
            for pos in range(84, len(payload), 50):
                numbers = struct.unpack_from("<12f", payload, pos)
                points.extend(numbers[3:12])
            kind = "binary"
        else:
            kind = "ascii"
    else:
        kind = "ascii"
    if kind == "ascii":
        if not payload.lstrip().lower().startswith(b"solid"):
            raise ValueError("Native STL is neither valid binary nor ASCII.")
        matches = re.findall(rb"(?m)^\s*vertex\s+([^\r\n]+)", payload, flags=re.I)
        if not matches or len(matches) > 6_000_000 or len(matches) % 3:
            raise ValueError("Invalid ASCII native STL vertices.")
        for line in matches:
            values = FLOAT_RE.findall(line.decode("ascii", "strict"))
            if len(values) != 3:
                raise ValueError("Invalid ASCII native STL coordinates.")
            points.extend(float(n) for n in values)
    if not points or len(points) % 3 or not all(math.isfinite(x) and abs(x) <= 20000 for x in points):
        raise ValueError("Invalid or nonfinite native STL geometry.")
    bounds = [[round(min(points[i::3]), 4), round(max(points[i::3]), 4)]
              for i in range(3)]
    if any(lo == hi for lo, hi in bounds[:2]):
        raise ValueError("Native bed STL has degenerate XY geometry.")
    return {"format": "stl", "encoding": kind, "bounds_xyz_mm": bounds,
            "triangles": len(points) // 9}


def audit_native_bed_artwork(runtime, *, expected_version):
    """Inspect available vendor art; absence of art means procedural fallback."""
    root = Path(runtime)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid community artwork root.")
    version_file = root / "resources/build-version.txt"
    if (_bytes(version_file, 80).decode("utf-8").strip() != expected_version):
        raise ValueError("Artwork source belongs to another native version.")
    profiles = root / "resources/profiles"
    if profiles.is_symlink() or not profiles.is_dir():
        raise ValueError("Missing native printer profile assets.")
    assets = []
    for vendor in sorted(profiles.iterdir()):
        if vendor.is_symlink():
            raise ValueError("Symlinked native vendor directory.")
        if not vendor.is_dir():
            continue
        for art in sorted(vendor.iterdir()):
            if "_buildplate_texture." in art.name and art.suffix.lower() in (".svg", ".png"):
                details = _svg(art) if art.suffix.lower() == ".svg" else _png(art)
                kind = "texture"
            elif art.name.endswith("_buildplate_model.stl"):
                details = _stl(art)
                kind = "model"
            else:
                continue
            assets.append({
                "vendor": vendor.name,
                "model": art.name.split("_buildplate_", 1)[0],
                "kind": kind,
                "path": art.relative_to(root).as_posix(),
                "sha256": hashlib.sha256(art.read_bytes()).hexdigest(),
                **details,
            })
    return {"version": expected_version, "source": "installed-native-community-payload",
            "vendor_count": len({a["vendor"] for a in assets}),
            "texture_count": sum(a["kind"] == "texture" for a in assets),
            "geometry_count": sum(a["kind"] == "model" for a in assets),
            "assets": assets, "slicing_required": False,
            "fallback": "makervault-procedural-plate",
            "runtime_approved": False}
