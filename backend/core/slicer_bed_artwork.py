"""Bounded, same-origin native build-plate artwork from official Orca presets.

A machine preset can declare bed_texture, but it is not a trusted URL.
Only an asset basename from a hash-checked owned machine preset, under
MakerVault's pinned upstream official profile source, is eligible.
No external URLs from imported profiles are followed.
"""
import hashlib
import json
import base64
from io import BytesIO
from PIL import Image
import re
from configparser import ConfigParser, Error as ConfigError
from functools import lru_cache
from defusedxml import ElementTree

import requests
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from .slicer_official_profiles import VENDORS as ORCA_VENDORS
from .slicer_creality_official_profiles import VENDORS as CREALITY_VENDORS
from .slicer_elegoo_official_profiles import SOURCE as ELEGOO_SOURCE, VENDORS as ELEGOO_VENDORS
from .slicer_snapmaker_official_profiles import (
    VENDORS as SNAPMAKER_VENDORS, snapmaker_profile_source, BUNDLED_PROFILE_REFS,
)
from .slicer_prusa_official_profiles import VENDORS as PRUSA_VENDORS, _native_sections
from .slicer_official_release_resolver import resolve_official_release
from .slicer_mesh import inspect_stl, MeshInspectionError
from .slicer_profile_lineage import _inspect_source
from .slicer_native_resolution import resolved_native_profile
from .slicer_profiles import SlicerProfileError, _check_orca_json
from .slicer_official_profiles import _get_json, OfficialProfileError


MAX_ARTWORK_BYTES = 256 * 1024
MAX_BED_MODEL_BYTES = 4 * 1024 * 1024
# Only fixed, audited upstream owners and version-tagged profiles are eligible.
# The user's own profile provenance cannot supply a hostname or URL.
SOURCES = {
    "orcaslicer": ("OrcaSlicer/OrcaSlicer", ORCA_VENDORS),
    "crealityprint": ("CrealityOfficial/CrealityPrint", CREALITY_VENDORS),
    "bambustudio": ("bambulab/BambuStudio", ("BBL",)),
    "prusaslicer": ("prusa3d/PrusaSlicer", tuple(vendor for vendor in PRUSA_VENDORS if vendor != "PrusaResearchINDX")),
    "elegooslicer": (ELEGOO_SOURCE, ELEGOO_VENDORS),
    "snapmakerorca": ("Snapmaker/OrcaSlicer", SNAPMAKER_VENDORS),
}
_VERSION = re.compile(r"^v?([0-9]+(?:\.[0-9]+){1,3})$")
_ASSET_PATH = re.compile(r"^(?:[A-Za-z0-9_ -]+/){0,2}[A-Za-z0-9][A-Za-z0-9_. -]{0,119}$")
_XML_SVG = "{http://www.w3.org/2000/svg}"


def _owned_profile_data(profile):
    """Read the selected user's registered and hash-checked native source."""
    if (not profile.file_asset.file or
            profile.file_asset.owner_id != profile.owner_id):
        raise SlicerProfileError("Native source file is not owned.")
    with profile.file_asset.file.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if not raw or len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != profile.content_sha256:
        raise SlicerProfileError("Native source does not match its registration.")
    if profile.engine == "prusaslicer":
        parser = ConfigParser(interpolation=None, strict=False, delimiters=("=",))
        parser.optionxform = str.lower
        try:
            text = raw.decode("utf-8-sig")
            # Executable official imports are flattened INI, unlike older
            # artwork-only model records that contain a [printer_model:*].
            parser.read_string(text if text.lstrip().startswith("[") else "[preset]\n" + text)
        except (UnicodeDecodeError, ConfigError):
            raise SlicerProfileError("Prusa vendor bundle cannot be inspected.") from None
        if parser.has_section("preset"):
            return dict(parser.items("preset"))
        matches = []
        for section in parser.sections():
            if not section.startswith("printer_model:"):
                continue
            model = section.split(":", 1)[1]
            label = parser.get(section, "name", fallback=model)
            if profile.name.casefold() in (model.casefold(), label.casefold()):
                matches.append(dict(parser.items(section)))
        if len(matches) != 1:
            raise SlicerProfileError("Choose an unambiguous printer model in the Prusa vendor bundle.")
        return matches[0]
    try:
        data = _check_orca_json(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise SlicerProfileError("Native JSON is not UTF-8.") from None
    if profile.engine == "bambustudio" and data.get("type") not in ("machine", "machine_model"):
        raise SlicerProfileError("A Bambu machine or vendor machine-model record is required.")
    return data


@lru_cache(maxsize=64)
def _official_machine_model(source, ref, vendor, model, *, profile_root=None):
    """Inspect the exact upstream model entry indexed by a versioned vendor manifest."""
    root = profile_root or f"https://raw.githubusercontent.com/{source}/{ref}/resources/profiles"
    try:
        index, _ = _get_json(f"{root}/{vendor}.json", 1024 * 1024)
    except OfficialProfileError:
        return None
    records = index.get("machine_model_list")
    if not isinstance(records, list) or len(records) > 5000:
        return None
    matches = [
        row["sub_path"] for row in records
        if isinstance(row, dict) and row.get("name") == model
        and isinstance(row.get("sub_path"), str)
        and re.fullmatch(r"machine/(?:[A-Za-z0-9_ +()-]+/){0,2}[A-Za-z0-9_. +()-]+\.json", row["sub_path"])
    ]
    if len(matches) != 1:
        return None
    try:
        data, _ = _get_json(f"{root}/{vendor}/{matches[0]}", 1024 * 1024)
    except OfficialProfileError:
        return None
    if data.get("type") != "machine_model" or data.get("name") != model:
        return None
    return data


def official_asset_source(profile, kind="texture"):
    """Resolve version-aware, owner-checked profile metadata to a fixed host.

    No profile may supply a URL. Future source adapters must be explicitly
    registered and audited; newer engine versions work without a code release
    only when a registered profile has a validated version tag/provenance.
    """
    if profile.kind != "printer" or kind not in ("texture", "model"):
        return None
    if profile.engine == "anycubicslicernext":
        return _installed_anycubic_source(profile, kind)
    if profile.engine == "crealityprint" and profile.engine_version == "8.0.0":
        # No remote tagged artwork may be attached to installed-bundle provenance.
        return None
    provider = SOURCES.get(profile.engine)
    if provider is None:
        return None
    source, vendors = provider
    try:
        release = resolve_official_release(profile.engine, profile.engine_version)
    except OfficialProfileError:
        return None
    if release.source != source:
        return None
    ref = release.ref
    provenance_source, provenance_ref, profile_root = source, ref, None
    if profile.engine == "snapmakerorca" and release.version in BUNDLED_PROFILE_REFS:
        # The machine-model metadata is in the matching publisher profile
        # repository; artwork files are still in the engine source tree.
        ps, pr, root = snapmaker_profile_source("Snapmaker", release.version)
        if str(profile.provenance or "").startswith(f"{ps}@{pr}/Snapmaker/"):
            provenance_source, provenance_ref, profile_root = ps, pr, root
    if profile.engine == "prusaslicer":
        provenance = re.fullmatch(
            re.escape(source) + "@" + re.escape(ref) +
            r"/([A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+\.ini)",
            str(profile.provenance or ""),
        )
    else:
        provenance = re.fullmatch(
            re.escape(provenance_source) + "@" + re.escape(provenance_ref) +
            r"/([A-Za-z0-9_ -]+)/machine/((?:[A-Za-z0-9_ +()-]+/){0,2}[A-Za-z0-9_. +()-]+\.json)",
            str(profile.provenance or ""),
        )
    if not provenance or provenance.group(1) not in vendors:
        return None
    vendor = provenance.group(1)
    if profile.engine == "snapmakerorca" and release.version in BUNDLED_PROFILE_REFS and vendor == "Snapmaker" and profile_root is None:
        return None  # The app source does not define these bundled presets.
    key = "bed_texture" if kind == "texture" else "bed_model"
    try:
        if profile.engine in ("orcaslicer", "snapmakerorca"):
            data = _inspect_source(profile)
        elif profile.engine in ("crealityprint", "elegooslicer"):
            data = json.loads(resolved_native_profile(profile))
        else:
            data = _owned_profile_data(profile)
        if not data.get(key) and data.get("inherits") and profile.engine in ("orcaslicer", "snapmakerorca"):
            data = {**data, **json.loads(resolved_native_profile(profile))}
        filename = data.get(key)
        model = data.get("printer_model")
        if not filename and isinstance(model, str) and 0 < len(model) <= 200:
            model_data = (_native_sections(vendor, release.version).get("printer_model:" + model)
                          if profile.engine == "prusaslicer"
                          else (_official_machine_model(source, ref, vendor, model, profile_root=profile_root)
                                if profile_root else _official_machine_model(source, ref, vendor, model)))
            if model_data is not None:
                filename = model_data.get(key)
    except (SlicerProfileError, OfficialProfileError, ValueError, UnicodeDecodeError, OSError, AttributeError):
        return None
    extension = ".svg" if kind == "texture" else ".stl"
    if kind == "texture" and isinstance(filename, str) and filename.lower().endswith(".png"):
        extension = ".png"
    if not isinstance(filename, str) or not _ASSET_PATH.fullmatch(filename) or not filename.lower().endswith(extension):
        return None
    # Only a bounded relative asset path under the approved release/vendor root.
    url = f"https://raw.githubusercontent.com/{source}/{ref}/resources/profiles/{vendor}/{filename}"
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return url, f"slicer-reviewed-native-artwork/{digest}{extension}"


def _installed_anycubic_source(profile, kind):
    version = str(profile.engine_version or "")
    prefix = "installed-official-anycubic@" + version + "/"
    scope = profile.source_scope or ""
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version) or not re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9][A-Za-z0-9_ -]{0,79}", scope):
        return None
    provenance = re.fullmatch(re.escape(scope) + r"/(machine/(?:[A-Za-z0-9_ +()-]+/){0,3}[A-Za-z0-9_. +()-]+\.json)", profile.provenance or "")
    if not provenance:
        return None
    try:
        resolved = resolved_native_profile(profile)
    except (SlicerProfileError, ValueError, OSError, AttributeError):
        return None
    resolved_sha256 = hashlib.sha256(resolved).hexdigest()
    # Invalidate entries from before the installer checked the entire chain.
    digest = hashlib.sha256(("chain-v2:" + profile.provenance + ":" + profile.content_sha256 + ":" + resolved_sha256 + ":" + kind).encode()).hexdigest()
    return provenance.group(1), f"slicer-reviewed-native-artwork/{digest}.installed", resolved_sha256


def _cached_anycubic_asset(profile, kind, source):
    from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable
    path, name, resolved_sha256 = source
    limit = MAX_ARTWORK_BYTES if kind == "texture" else MAX_BED_MODEL_BYTES
    def verify(raw):
        if kind == "model":
            return _verify_stl(raw)
        return _verify_png(raw) if raw.startswith(b"\x89PNG\r\n\x1a\n") else _verify_svg(raw)
    if default_storage.exists(name):
        with default_storage.open(name, "rb") as stream:
            raw = stream.read(limit + 1)
        try:
            return verify(raw)
        except ValueError:
            default_storage.delete(name)
    try:
        result = installer_request("POST", "/native-profiles", {
            "engine": profile.engine, "version": profile.engine_version,
            "kind": "printer", "action": "artwork", "asset_kind": kind,
            "name": profile.name, "sub_path": path, "sha256": profile.content_sha256,
            "resolved_sha256": resolved_sha256,
            "vendor": profile.source_scope.rsplit("/", 1)[-1],
        })
        if (result.get("engine") != profile.engine or result.get("engine_version") != profile.engine_version
                or result.get("vendor") != profile.source_scope.rsplit("/", 1)[-1]
                or result.get("sha256") != profile.content_sha256 or result.get("asset_kind") != kind
                or result.get("resolved_sha256") != resolved_sha256):
            return None
        encoded = result.get("base64")
        if not isinstance(encoded, str) or len(encoded) > (limit + 2) // 3 * 4:
            return None
        raw = verify(base64.b64decode(encoded, validate=True))
    except (EngineInstallerUnavailable, ValueError, OSError):
        return None
    default_storage.save(name, ContentFile(raw))
    return raw

def official_texture_rect(profile):
    """Decorative image destination relative to the printable rectangle.

    Elegoo's PartPlate::generate_logo_polygon defines bed_texture_area
    relative to the first printable-area vertex. Only a bounded rectangle
    covering the complete printable area is admitted; never change the bed.
    """
    if profile.engine != "elegooslicer":
        return None
    from .slicer_bed import POINT
    try:
        data = json.loads(resolved_native_profile(profile))
        def rectangle(values):
            if not isinstance(values, list) or len(values) != 4:
                raise ValueError("Invalid texture rectangle")
            points = [tuple(map(float, POINT.fullmatch(v).groups())) for v in values]
            if any(abs(c) > 10000 for point in points for c in point):
                raise ValueError("Unbounded texture coordinates")
            x0, y0 = map(min, zip(*points))
            x1, y1 = map(max, zip(*points))
            if x1 <= x0 or y1 <= y0 or set(points) != {(x0,y0),(x0,y1),(x1,y0),(x1,y1)}:
                raise ValueError("Nonrectangular texture")
            return points[0], (x0,y0,x1,y1)
        origin, (bx,by,bx1,by1) = rectangle(data.get("printable_area"))
        _, (x,y,x1,y1) = rectangle(data.get("bed_texture_area"))
        x += origin[0]; x1 += origin[0]
        y += origin[1]; y1 += origin[1]
        if x > bx or y > by or x1 < bx1 or y1 < by1:
            return None
        w,h = bx1-bx,by1-by
        rect = [(x-bx)/w, (by1-y1)/h, (x1-x)/w, (y1-y)/h]
        return rect if all(abs(v) <= 2 for v in rect) else None
    except (SlicerProfileError, ValueError, TypeError, AttributeError, OSError):
        return None


def official_artwork_source(profile):
    return official_asset_source(profile, "texture")


def official_bed_model_source(profile):
    return official_asset_source(profile, "model")


def official_bed_model_origin(profile, source):
    """Placement for a validated decorative asset, independent of the print origin."""
    if profile.engine in {"crealityprint", "orcaslicer", "bambustudio"}:
        # The upstream Bed3D implementations place local zero at the bed
        # centre, except for legacy Bambu models named bbl-3dp-*. Preserve
        # that exception even when those assets ship in another engine.
        return "machine" if "bbl-3dp-" in source[0].rsplit("/", 1)[-1] else "center"
    if profile.engine in {"prusaslicer", "snapmakerorca", "elegooslicer", "anycubicslicernext"}:
        return "center"
    return "machine"


def _verify_svg(raw):
    if not raw or len(raw) > MAX_ARTWORK_BYTES:
        raise ValueError("Native SVG artwork has an invalid size.")
    lower = raw.lower()
    # Permit only the exact local paint-server reference used by official
    # assets; decoded attributes are validated again below.
    lower = re.sub(rb"url\(#[a-z0-9_-]+\)", b"", lower)
    # No active content, external loads, DTDs or non-local CSS URLs.
    if any(token in lower for token in (
        b"<!doctype", b"<!entity", b"<script", b"foreignobject",
        b"href=", b"url(", b"@import", b"javascript:", b"<animate",
        b"<set", b"<style",
    )):
        raise ValueError("Native SVG artwork contains unsupported content.")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        raise ValueError("Native SVG artwork is malformed.") from None
    if root.tag != _XML_SVG + "svg":
        raise ValueError("Native artwork is not SVG.")
    allowed_tags = {
        "svg", "g", "path", "rect", "circle", "ellipse", "line",
        "polyline", "polygon", "defs", "clipPath", "linearGradient",
        "radialGradient", "stop", "text", "tspan",
    }
    for element in root.iter():
        if not isinstance(element.tag, str) or not element.tag.startswith(_XML_SVG):
            raise ValueError("Native SVG contains unsupported elements.")
        if element.tag[len(_XML_SVG):] not in allowed_tags:
            raise ValueError("Native SVG contains unsupported elements.")
        for key in element.attrib:
            if key == "{http://www.w3.org/XML/1998/namespace}space":
                continue
            if not key.startswith(_XML_SVG) and "}" in key:
                raise ValueError("Native SVG contains a foreign attribute.")
            local = key.rsplit("}", 1)[-1].lower()
            if local.startswith("on") or local in ("href", "src"):
                raise ValueError("Native SVG contains an unsafe attribute.")
            value = element.attrib[key]
            if re.search(r"url\s*\(", value, re.IGNORECASE):
                safe_ref = r"url\(#[A-Za-z0-9_-]+\)"
                if not ((local in ("fill", "stroke") and re.fullmatch(safe_ref, value))
                        or (local == "style" and re.fullmatch(r"(?:fill|stroke):" + safe_ref + r";?", value))):
                    raise ValueError("Native SVG contains an unsafe paint reference.")
    return raw


def _verify_png(raw):
    if not raw or len(raw) > MAX_ARTWORK_BYTES:
        raise ValueError("Native PNG exceeds size limit.")
    try:
        with Image.open(BytesIO(raw)) as img:
            if img.format != "PNG" or max(img.width, img.height) > 8192 or img.width * img.height > 32 * 1024 * 1024:
                raise ValueError("Invalid native PNG dimensions or format.")
            img.verify()
        with Image.open(BytesIO(raw)) as img:
            img.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid native PNG.") from exc
    return raw


def _verify_stl(raw):
    if not raw or len(raw) > MAX_BED_MODEL_BYTES:
        raise ValueError("Bed-model STL is empty or exceeds the size limit.")
    try:
        geometry = inspect_stl(raw)
    except MeshInspectionError:
        raise ValueError("Bed-model STL is invalid.") from None
    if geometry["triangles"] > 100000:
        raise ValueError("Bed-model STL exceeds the triangle limit.")
    return raw


def cached_official_asset(profile, kind="texture"):
    """Cache bounded official SVG/STL assets. Never fetch supplied external URLs."""
    source = official_asset_source(profile, kind)
    if source is None:
        return None
    if profile.engine == "anycubicslicernext":
        return _cached_anycubic_asset(profile, kind, source)
    url, name = source
    limit = MAX_ARTWORK_BYTES if kind == "texture" else MAX_BED_MODEL_BYTES
    verify = (_verify_png if name.endswith(".png") else _verify_svg) if kind == "texture" else _verify_stl
    if default_storage.exists(name):
        with default_storage.open(name, "rb") as stream:
            raw = stream.read(limit + 1)
        try:
            return verify(raw)
        except ValueError:
            default_storage.delete(name)
    try:
        response = requests.get(
            url, timeout=(3, 12), stream=True, allow_redirects=False,
            headers={"Accept": ("image/png" if name.endswith(".png") else "image/svg+xml") if kind == "texture" else "model/stl",
                     "User-Agent": "MakerVault-BedArtwork/1"},
        )
        try:
            if response.status_code != 200:
                return None
            declared = response.headers.get("Content-Length")
            if declared and int(declared) > limit:
                return None
            chunks = bytearray()
            for chunk in response.iter_content(32768):
                chunks.extend(chunk)
                if len(chunks) > limit:
                    return None
            raw = verify(bytes(chunks))
        finally:
            response.close()
    except (requests.RequestException, ValueError, OSError):
        return None
    default_storage.save(name, ContentFile(raw))
    return raw


def cached_official_artwork(profile):
    return cached_official_asset(profile, "texture")


def cached_official_bed_model(profile):
    return cached_official_asset(profile, "model")
