"""Bounded, read-only preview of generated FDM G-code.

Never estimate print times by simply dividing travelled distance by speed:
acceleration, firmware motion planning and pauses make that misleading.
Only show explicit slicer-declared estimates. Geometry is sampled, not a
replacement for the slicer's native layer-by-layer simulation.
"""
import math
import re
from collections import Counter
from .slicer_preview_arcs import arc_points

ARC_PARAM = re.compile(r"([IJR])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)
MOVE = re.compile(r"([XYZEF])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))", re.I)
DURATION = re.compile(r"^;\s*(?:estimated printing time(?: \(normal mode\))?|"
                      r"total estimated time|print time|printing time)\s*[:=]\s*(.+)$", re.I)
FILAMENT = re.compile(r"^;\s*(?:filament used|total filament (?:length|weight|volume))\s*\[(mm|g|cm3|cm\^3)\]\s*[:=]\s*(.+)$", re.I)
TYPE = re.compile(r"^;\s*(?:TYPE|FEATURE)\s*:\s*([^;]+)", re.I)
WIDTH = re.compile(r"^;\s*(?:WIDTH|LINE_WIDTH)\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*$", re.I)
# Cura writes these near the file header, with identity after the totals.
_CURA_GENERATOR = re.compile(r"^;\s*Generated with Cura_SteamEngine [\w.+-]+\s*$", re.I)
_CURA_TIME = re.compile(r"^;\s*(?:TIME|PRINT\.TIME)\s*:\s*(\d{1,10})\s*$", re.I)
_CURA_LENGTH = re.compile(
    r"^;\s*Filament used\s*:\s*([0-9]{1,7}(?:\.[0-9]{1,10})?m"
    r"(?:[ \t]*,[ \t]*[0-9]{1,7}(?:\.[0-9]{1,10})?m){0,15})$",
    re.I,
)
MAX_SEGMENTS = 80000
MAX_LAYERS = 2000


def _duration_seconds(value):
    raw = value.strip().lower()
    try:
        if re.fullmatch(r"\d+(?:\.\d+)?", raw):
            seconds = float(raw)
        elif re.fullmatch(r"\d+(?::\d{1,2}){1,2}", raw):
            parts = [int(item) for item in raw.split(":")]
            seconds = sum(value * 60 ** index for index, value in enumerate(reversed(parts)))
        else:
            parts = re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", raw)
            if not parts or re.sub(r"(\d+(?:\.\d+)?)\s*[dhms]", "", raw).strip():
                return None
            seconds = sum(float(amount) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
                          for amount, unit in parts)
        return round(seconds) if 0 < seconds < 60 * 60 * 24 * 365 else None
    except (ValueError, OverflowError):
        return None


def _filament_values(value):
    parts = re.split(r"[,;]", value.strip())
    if len(parts) > 16:
        return None
    try:
        numbers = [float(item.strip()) for item in parts]
    except ValueError:
        return None
    return round(sum(numbers), 2) if numbers and all(
        math.isfinite(n) and 0 <= n <= 100000000 for n in numbers) else None


def generated_preview(text, *, truncated=False):
    stats = {"estimated_time_seconds": None, "filament_mm": None,
             "filament_g": None, "filament_cm3": None,
             "layer_count": None, "layers": [], "segments": [],
             "segment_count": 0, "sampled": False, "complete": not truncated,
             "unresolved_arc_moves": 0,
             "feature_counts": {}, "observed_tools": []}
    absolute_xyz = True
    absolute_e = True
    absolute_centres = False
    x = y = z = e = 0.0
    feature = "Other"
    width = None  # Slicer-declared per-path bead width, when available.
    segments = []
    stride = 1
    heights = set()
    counts = Counter()
    tool = None
    observed_tools = set()
    cura_header = False
    cura_time = None
    cura_length = None
    in_header = True
    for line_number, raw in enumerate(text.splitlines() if isinstance(text, str) else text):
        if len(raw) > 4096:
            continue
        line = raw.strip()
        if line.startswith(";"):
            if in_header and line_number < 128:
                if _CURA_GENERATOR.fullmatch(line):
                    cura_header = True
                if cura_time is None and (match := _CURA_TIME.fullmatch(line)):
                    cura_time = _duration_seconds(match.group(1))
                if cura_length is None and (match := _CURA_LENGTH.fullmatch(line)):
                    mm = sum(float(token.strip()[:-1]) * 1000 for token in match.group(1).split(","))
                    if 0 <= mm <= 100000000:
                        cura_length = round(mm, 2)
            found = DURATION.match(line)
            if found and stats["estimated_time_seconds"] is None:
                stats["estimated_time_seconds"] = _duration_seconds(found.group(1))
            found = FILAMENT.match(line)
            if found:
                key = {"mm": "filament_mm", "g": "filament_g",
                       "cm3": "filament_cm3", "cm^3": "filament_cm3"}[found.group(1).lower()]
                if stats[key] is None:
                    value = _filament_values(found.group(2))
                    # Some Bambu releases label a mm³ total as cm³.
                    # Do not show a volume conflicting with actual length.
                    if key == "filament_cm3" and "total filament volume" in line.lower():
                        length = stats["filament_mm"]
                        if value is not None and length is not None:
                            expected = length * math.pi * (1.75 / 2) ** 2 / 1000
                            if expected > 0 and value > expected * 10:
                                value = None
                    stats[key] = value
            found = TYPE.match(line)
            if found:
                feature = found.group(1).strip()[:48] or "Other"
            found = WIDTH.match(line)
            if found:
                candidate = float(found.group(1))
                if math.isfinite(candidate) and 0.05 <= candidate <= 3.0:
                    width = round(candidate, 3)
            continue
        if line:
            in_header = False
        line = line.split(";", 1)[0].strip().upper()
        command = line.split(None, 1)[0] if line else ""
        if len(command) in (2, 3) and command.startswith("T") and command[1:].isdigit():
            candidate = int(command[1:])
            if command == "T" + str(candidate) and candidate < 16 and line == command:
                tool = candidate
                observed_tools.add(tool)
                continue
        if command in {"G90", "G91"}:
            absolute_xyz = command == "G90"
        elif command in {"M82", "M83"}:
            absolute_e = command == "M82"
        elif command in {"G90.1", "G91.1"}:
            absolute_centres = command == "G90.1"
        elif command == "G92":
            for key, raw_value in MOVE.findall(line[3:]):
                v = float(raw_value)
                if key == "E": e = v
                if key == "X": x = v
                if key == "Y": y = v
                if key == "Z": z = v
        elif command in {"G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03"}:
            nx, ny, nz, ne = x, y, z, e
            for key, raw_value in MOVE.findall(line[len(command):]):
                v = float(raw_value)
                if not math.isfinite(v) or abs(v) > 1000000:
                    continue
                if key.upper() == "X": nx = v if absolute_xyz else x + v
                if key.upper() == "Y": ny = v if absolute_xyz else y + v
                if key.upper() == "Z": nz = v if absolute_xyz else z + v
                if key.upper() == "E": ne = v if absolute_e else e + v
            is_arc = command in {"G2", "G02", "G3", "G03"}
            moves = None
            if is_arc:
                params = {key.upper(): float(raw_value)
                          for key,raw_value in ARC_PARAM.findall(line[len(command):])}
                moves = arc_points(x,y,z,nx,ny,nz,
                                   command in {"G2","G02"},params,
                                   absolute_centres=absolute_centres)
                if moves is None and ne > e + 0.000001:
                    stats["unresolved_arc_moves"] += 1
                    stats["complete"] = False
            elif nx != x or ny != y:
                moves = [(nx, ny, nz, 1.0)]
            if ne > e + 0.000001 and moves:
                px,py,pz = x,y,z
                for ax,ay,az,_ in moves:
                    if math.hypot(ax-px,ay-py) < 0.000001:
                        px,py,pz=ax,ay,az
                        continue
                    counts[feature] += 1
                    heights.add(round(az, 3))
                    total = sum(counts.values())
                    if total % stride == 0:
                        segments.append([round(px,3),round(py,3),
                                         round(ax,3),round(ay,3),
                                         round(az,3),feature,width,tool])
                    if len(segments) > MAX_SEGMENTS:
                        stride *= 2
                        segments = segments[::2]
                        stats["sampled"] = True
                    px,py,pz=ax,ay,az
            x, y, z, e = nx, ny, nz, ne
    if cura_header:
        if stats["estimated_time_seconds"] is None:
            stats["estimated_time_seconds"] = cura_time
        if stats["filament_mm"] is None:
            stats["filament_mm"] = cura_length
    stats["segments"] = segments
    # Segments are exact native XY/Z moves within the bounded sample. Width
    # is reported only when declared in G-code, never invented server-side.
    stats["segment_count"] = sum(counts.values())
    stats["feature_counts"] = dict(counts.most_common(12))
    stats["observed_tools"] = sorted(observed_tools)
    stats["layers"] = sorted(heights)
    if not truncated:
        stats["layer_count"] = len(heights)
    else:
        stats["sampled"] = True
    return stats
