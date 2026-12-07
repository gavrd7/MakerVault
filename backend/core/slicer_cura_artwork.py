"""In-memory Cura native bed texture normalization for reviewed assets.

No network requests or user-configurable paths. Callers obtain image bytes from
a version-matched, installer-owned release resource bundle. The downloaded
asset hash/provenance gate is external and must run *before* this decoder.
OBJ/STL bed meshes need separate mesh validation; they are not image files.
"""
from io import BytesIO
import hashlib
import re

from PIL import Image, UnidentifiedImageError

from .slicer_cura_definitions import CuraDefinitionError, machine_artwork_names

MAX_SOURCE_BYTES = 256 * 1024
MAX_DECODED_PIXELS = 4096 * 4096
MAX_OUTPUT_BYTES = 1024 * 1024
_SHA = re.compile(r"^[a-f0-9]{64}$")


def normalize_official_cura_texture(metadata, raw, expected_sha256):
    """Return re-encoded PNG bytes and the original official basename.

    The caller MUST get expected_sha256 from the reviewed upstream release
    manifest rather than from user/imported profile content.
    """
    artwork = machine_artwork_names({"metadata": metadata})
    name = artwork.get("platform_texture")
    if not name:
        return None
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_SOURCE_BYTES
            or not isinstance(expected_sha256, str) or not _SHA.fullmatch(expected_sha256)
            or hashlib.sha256(raw).hexdigest() != expected_sha256):
        raise CuraDefinitionError("Cura artwork bytes do not match the official asset digest.")
    try:
        with Image.open(BytesIO(raw)) as im:
            if im.format not in ("PNG", "JPEG"):
                raise CuraDefinitionError("Unsupported Cura artwork image.")
            if im.width < 1 or im.height < 1 or im.width * im.height > MAX_DECODED_PIXELS:
                raise CuraDefinitionError("Cura artwork image dimensions exceed the limit.")
            im.load()
            clean = im.convert("RGBA")
            output = BytesIO()
            clean.save(output, format="PNG", optimize=True)
            data = output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise CuraDefinitionError("Cura artwork cannot be decoded safely.") from exc
    if not 0 < len(data) <= MAX_OUTPUT_BYTES:
        raise CuraDefinitionError("Cura artwork normalized image exceeds the limit.")
    return {"filename": name, "png": data, "sha256": hashlib.sha256(data).hexdigest()}
