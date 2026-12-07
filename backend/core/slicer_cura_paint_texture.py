"""Read-only validation of Cura's native UV paint texture metadata.

Cura 5.14's PaintTool stores paint modes in bit ranges packed in a PNG,
with a "Description" metadata item containing JSON mapping mode -> [start,end].
StartSliceJob sends both mesh UV coordinates and packed texture over Arcus.

This module does not rasterize MakerVault masks, change RGBA byte order, or
claim native colour/support/seam painting works via the CuraEngine STL CLI.
Those operations require a verified Arcus scene adapter and real G-code tests.
"""
from dataclasses import dataclass
from io import BytesIO
import json

from PIL import Image, UnidentifiedImageError

MAX_TEXTURE_BYTES = 8 * 1024 * 1024
MAX_TEXTURE_PIXELS = 4096 * 4096
_MODES = frozenset({"extruder", "support", "seam"})


class CuraPaintError(ValueError):
    pass


@dataclass(frozen=True)
class CuraPaintTexturePreview:
    width: int
    height: int
    mapping: dict
    present_modes: tuple


def inspect_cura_paint_texture(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_TEXTURE_BYTES:
        raise CuraPaintError("Cura paint texture size is invalid.")
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format != "PNG":
                raise CuraPaintError("Cura native paint texture must be PNG.")
            if image.width < 1 or image.height < 1 or image.width * image.height > MAX_TEXTURE_PIXELS:
                raise CuraPaintError("Cura paint texture dimensions exceed the limit.")
            description = image.info.get("Description")
            if not isinstance(description, str) or len(description) > 1024:
                raise CuraPaintError("Cura native paint mapping is missing or oversized.")
            mapping = json.loads(description)
            if not isinstance(mapping, dict) or not mapping or set(mapping) - _MODES:
                raise CuraPaintError("Unknown Cura native paint channels.")
            intervals = []
            for key, value in mapping.items():
                if (not isinstance(value, (list, tuple)) or len(value) != 2
                        or any(type(v) is not int for v in value)
                        or not 0 <= value[0] <= value[1] <= 31):
                    raise CuraPaintError("Invalid Cura native paint bit interval.")
                if key == "extruder" and value[1] - value[0] > 4:
                    raise CuraPaintError("Cura native extruder paint channel is too wide.")
                intervals.append((value[0], value[1]))
            for index, (left, right) in enumerate(intervals):
                for other_left, other_right in intervals[index + 1:]:
                    if max(left, other_left) <= min(right, other_right):
                        raise CuraPaintError("Overlapping Cura native paint intervals.")
            image.load()
            return CuraPaintTexturePreview(
                width=image.width,
                height=image.height,
                mapping={key: tuple(values) for key, values in mapping.items()},
                present_modes=tuple(sorted(mapping)),
            )
    except (OSError, UnidentifiedImageError, json.JSONDecodeError,
            Image.DecompressionBombError) as exc:
        raise CuraPaintError("Malformed Cura native paint texture.") from exc
