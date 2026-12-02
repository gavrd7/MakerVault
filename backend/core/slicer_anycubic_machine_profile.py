"""Read-only Kobra X machine profile identity and script digest inspection."""
import hashlib
import json
import re

from .slicer_anycubic_topology import inspect_native_topology, AnycubicTopologyError

KOBRA_X = re.compile(r"^(?:anycubic\\s+)?kobra\\s+x(?:\\s+0\\.4\\s+nozzle)?$", re.I)


class AnycubicMachineProfileError(ValueError):
    pass


def inspect_kobra_x_profile(raw, *, require_machine_scripts=False):
    """Inspect resolved official profile; never rewrite native G-code or approve printing."""
    if not isinstance(raw, (str, bytes)) or len(raw) > 1024 * 1024:
        raise AnycubicMachineProfileError("Expected bounded native Kobra X JSON.")
    try:
        original = raw.encode("utf-8") if isinstance(raw, str) else raw
        data = json.loads(original.decode("utf-8-sig"))
    except (TypeError, ValueError, UnicodeDecodeError) as exc:
        raise AnycubicMachineProfileError("Invalid native Kobra X profile.") from exc
    if not isinstance(data, dict) or data.get("type") not in ("machine", None):
        raise AnycubicMachineProfileError("Expected a machine profile.")
    name = data.get("name")
    if not isinstance(name, str) or not KOBRA_X.fullmatch(" ".join(name.strip().split())):
        raise AnycubicMachineProfileError("Exact Kobra X machine identity is required.")
    try:
        topology = inspect_native_topology(data)
    except AnycubicTopologyError as exc:
        raise AnycubicMachineProfileError(str(exc)) from exc
    hashes = {}
    for key in ("machine_start_gcode", "machine_end_gcode", "change_filament_gcode"):
        value = data.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or len(value) > 128 * 1024:
            raise AnycubicMachineProfileError("Malformed native machine G-code field.")
        hashes[key] = hashlib.sha256(value.encode("utf-8")).hexdigest()
    if require_machine_scripts and not all(
        isinstance(data.get(key), str) and data[key].strip()
        for key in ("machine_start_gcode", "machine_end_gcode")
    ):
        raise AnycubicMachineProfileError("Native Kobra X start/end G-code is incomplete.")
    return {
        "engine": "anycubicslicernext",
        "profile_name": name,
        "profile_sha256": hashlib.sha256(original).hexdigest(),
        "machine_script_sha256": hashes,
        "slicer_topology": topology,
        "physical_feeder_mapping_verified": False,
        "printer_submission_verified": False,
    }
