"""Strict offline source-local four-tool Kobra X G-code acceptance.

Only for a fixed, separated native test plate. Positive XY extrusion by
T0-T3 must occur at the corresponding source model footprint. This makes no
claims about ACE feeder IDs, colour accuracy or physical printer submission.
"""
import re

from .runner import WorkerError

TOOL = re.compile(r"^T([0-9]{1,2})(?:\s|$)", re.I)
MOVE = re.compile(r"^G0?[01](?:\s|$)", re.I)
AXIS = re.compile(r"(?<!\S)([XYE])([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?=\s|$)", re.I)
FOOTPRINTS = ((54.0, 76.0), (94.0, 116.0),
              (134.0, 156.0), (174.0, 196.0))


def audit_kobra_x_four_object_deposition(raw, *, min_moves=5):
    """Require each fixture model's nozzle moves to use its expected tool."""
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= 64 * 1024 * 1024
            or type(min_moves) is not int or not 1 <= min_moves <= 1000):
        raise WorkerError("Invalid bounded Anycubic four-object G-code.")
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        raise WorkerError("Anycubic material G-code is not valid UTF-8.") from None
    if len(lines) > 1_500_000:
        raise WorkerError("Anycubic material G-code has too many lines.")
    tool = None
    absolute_xyz = True
    absolute_e = True
    coords = {"X": 0.0, "Y": 0.0}
    prior_e = {}
    hits = [0, 0, 0, 0]
    incorrect = [0, 0, 0, 0]
    for rawline in lines:
        line = rawline.partition(";")[0].strip().upper()
        if not line:
            continue
        selected = TOOL.fullmatch(line)
        if selected:
            tool = int(selected.group(1))
            continue
        instruction = line.split(None, 1)[0]
        if instruction == "G90":
            absolute_xyz = True
        elif instruction == "G91":
            absolute_xyz = False
        elif instruction == "M82":
            absolute_e = True
        elif instruction == "M83":
            absolute_e = False
        elif instruction in {"G0", "G00", "G1", "G01", "G92"}:
            values = {name: float(value) for name, value in AXIS.findall(line)}
            if instruction == "G92":
                for name in ("X", "Y"):
                    if name in values:
                        coords[name] = values[name]
                if "E" in values and tool is not None:
                    prior_e[tool] = values["E"]
                continue
            if "X" not in values and "Y" not in values:
                if "E" in values and tool is not None and absolute_e:
                    prior_e[tool] = values["E"]
                continue
            if "X" in values:
                coords["X"] = values["X"] if absolute_xyz else coords["X"] + values["X"]
            if "Y" in values:
                coords["Y"] = values["Y"] if absolute_xyz else coords["Y"] + values["Y"]
            if tool is None or "E" not in values:
                continue
            previous = prior_e.get(tool, 0.0)
            amount = values["E"]
            if absolute_e:
                prior_e[tool] = amount
            depositing = (amount > previous + 1e-6 if absolute_e else amount > 1e-6)
            if not depositing:
                continue
            for index, (lower, upper) in enumerate(FOOTPRINTS):
                if lower <= coords["X"] <= upper and 90 <= coords["Y"] <= 110:
                    if tool == index:
                        hits[index] += 1
                    else:
                        incorrect[index] += 1
                    break
    if min(hits) < min_moves or any(incorrect):
        raise WorkerError("Kobra X native model footprints lack correct, exclusive T0-T3 extrusion.")
    return {
        "model_tool_positive_moves": tuple(hits),
        "incorrect_tool_moves": tuple(incorrect),
        "hardware_mapping_verified": False,
    }
