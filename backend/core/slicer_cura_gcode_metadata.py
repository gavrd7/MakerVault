"""Read Cura's declared estimates without changing the native toolpath."""
import math
import re

_GENERATOR = re.compile(r"^;\s*(?:Generated with Cura_SteamEngine [\w.+-]+|GENERATOR\.NAME:\s*Cura_SteamEngine)$", re.I)
_TIME = re.compile(r"^;\s*(?:TIME|PRINT\.TIME):\s*(\d{1,10})$", re.I)
_METRES = r"[0-9]{1,7}(?:\.[0-9]{1,10})?m"
_LENGTH = re.compile(rf"^;\s*Filament used:\s*({_METRES}(?:[ \t]*,[ \t]*{_METRES}){{0,15}})$", re.I)
# CuraEngine gcodeExport.cpp writes a per-extruder list for Marlin Volumetric.
_MM3 = r"[0-9]{1,10}(?:\.[0-9]{1,10})?(?:[eE][+-]?[0-9]{1,2})?mm3"
_VOLUMES = re.compile(rf"^;\s*Filament used:\s*({_MM3}(?:[ \t]*,[ \t]*{_MM3}){{0,15}})$", re.I)
_VOLUME = re.compile(r"^;\s*EXTRUDER_TRAIN\.(\d{1,2})\.MATERIAL\.VOLUME_USED:\s*(\d{1,10})$", re.I)
_THUMBNAIL = re.compile(r"^;\s*thumbnail (begin \d{1,5}x\d{1,5} \d{1,8}|end)$", re.I)
_MAX_HEADER = 1024 * 1024


class CuraGcodeHeader:
    """Bound the native header scan while skipping leading thumbnail comments."""

    def __init__(self):
        self.active = True
        self.cura = False
        self.time = None
        self.lengths = None
        self.volumes = {}
        self.ambiguous_volumes = False
        self.volumetric_list = False
        self._bytes = self._lines = 0
        self._thumbnail = False

    def feed(self, raw):
        self._bytes += len(raw) + 1
        if self._bytes > _MAX_HEADER or len(raw) > 4096:
            self.active = False
            return
        line = raw.strip()
        if not line:
            return
        if not line.startswith(";"):
            self.active = False
            return
        if match := _THUMBNAIL.fullmatch(line):
            self._thumbnail = match.group(1).lower() != "end"
            return
        if self._thumbnail:
            return
        self._lines += 1
        if self._lines > 128:
            self.active = False
            return
        if _GENERATOR.fullmatch(line):
            self.cura = True
        if self.time is None and (match := _TIME.fullmatch(line)):
            seconds = int(match.group(1))
            if 0 < seconds < 365 * 86400:
                self.time = seconds
        if self.lengths is None and (match := _LENGTH.fullmatch(line)):
            lengths = [float(part.strip()[:-1]) * 1000 for part in match.group(1).split(",")]
            if self.volumetric_list:
                self.ambiguous_volumes = True
            elif sum(lengths) <= 100_000_000:
                self.lengths = lengths
        if match := _VOLUMES.fullmatch(line):
            values = [float(part.strip()[:-3]) for part in match.group(1).split(",")]
            if self.volumes or self.lengths is not None or max(values) > 1_000_000_000:
                self.ambiguous_volumes = True
            else:
                self.volumes = dict(enumerate(values))
            self.volumetric_list = True
        if match := _VOLUME.fullmatch(line):
            tool, volume = map(int, match.groups())
            if self.volumetric_list or tool >= 16 or tool in self.volumes or volume > 1_000_000_000:
                self.ambiguous_volumes = True
            else:
                self.volumes[tool] = volume

    def estimates(self, materials=None):
        if not self.cura:
            return {}
        result = {}
        if self.time is not None:
            result["estimated_time_seconds"] = self.time
        lengths = ({tool: value for tool, value in enumerate(self.lengths) if value > 0}
                   if self.lengths is not None and not self.volumetric_list else None)
        if lengths is not None:
            result["filament_mm"] = round(sum(lengths.values()), 2)
        volumes = self.volumes if self.volumes and not self.ambiguous_volumes else None
        materials = materials or {}
        if volumes is None and lengths and not self.ambiguous_volumes:
            areas = {tool: _material_area(materials.get(tool, {})) for tool in lengths}
            if all(areas.values()):
                volumes = {tool: length * areas[tool] for tool, length in lengths.items()}
        if volumes is not None:
            result["filament_cm3"] = round(sum(volumes.values()) / 1000, 2)
            used = {tool: v for tool, v in volumes.items() if v > 0}
            if lengths is None and used:
                areas = {tool: _material_area(materials.get(tool, {})) for tool in used}
                if all(areas.values()):
                    result["filament_mm"] = round(sum(v / areas[tool] for tool, v in used.items()), 2)
            densities = {tool: materials.get(tool, {}).get("density_g_cm3") for tool in used}
            if used and all(type(v) in (int, float) and 0 < v <= 30 for v in densities.values()):
                result["filament_g"] = round(sum(v * densities[tool] for tool, v in used.items()) / 1000, 2)
        return result


def _material_area(material):
    d = material.get("diameter_mm")
    if type(d) in (int, float) and 0 < d <= 5:
        return math.pi * (d / 2) ** 2
    return None


def native_cura_material_estimates(raw, materials):
    """Convert only native declared usage and signed per-tool material properties."""
    header = CuraGcodeHeader()
    for line in raw[:_MAX_HEADER].decode("utf-8", errors="replace").splitlines():
        header.feed(line)
        if not header.active:
            break
    return {key: value for key, value in header.estimates(materials).items()
            if key != "estimated_time_seconds"}


def validated_cura_material_estimates(value):
    limits = {"filament_mm": 100_000_000, "filament_cm3": 2_000_000,
              "filament_g": 60_000_000}
    if not isinstance(value, dict):
        return {}
    return {key: amount for key, maximum in limits.items()
            if type(amount := value.get(key)) in (int, float) and 0 <= amount <= maximum}
