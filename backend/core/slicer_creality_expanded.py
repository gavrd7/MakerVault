"""Version-scoped gates for expanded Creality plain-part slicing evidence."""

from dataclasses import dataclass
from hashlib import sha256

from .slicer_creality_bounds import (
    inspect_creality_extrusion_bounds, matches_reviewed_creality_startup,
)
from .slicer_creality_release_gate import (
    CrealityCfsGateError, audit_creality_multicolor_gcode, audit_legacy_k2_purge,
)
from .slicer_gcode_bounds import GcodeExtrusionBoundsError


@dataclass(frozen=True)
class ExpandedCrealityPolicy:
    printable_size: int
    qualified_counts: tuple[int, ...]
    purge_protocol: str
    prime_signature: bool
    start_digest: str
    end_digest: str
    change_digest: str


_K2_END = "2267b4fcd8d8bf42fa35b9f70a36cc4ca8f9c7d4b0769129f86034e7ecb23f9c"
# Resolved, bundled stock configurations from the verified 7.3.1.6378 Linux
# release. These fixture counts are not physical slot availability. Each job
# must separately authenticate its printer and verify all selected loaded slots.
_QUALIFIED = {
    "Creality K2": ExpandedCrealityPolicy(
        260, (4,), "legacy", True,
        "1d30c61d6813335b850e815ef18d5287bab69b64928277903541753ee52d80b0",
        _K2_END,
        "8968463ed2d54b486c7e0d5a449839b2ed689bd5e5fa038a369a994cac64b2da"),
    "Creality K2 Plus": ExpandedCrealityPolicy(
        350, (4, 8, 16), "m8200", True,
        "b9b619b4aae31c2392be087fd78664fc125a61bc6e0be6aed7c5b4b1f41b4ba0",
        _K2_END,
        "0cefd3665202683f79aef1d23df62c5aecc4cee38c2b2be02579c67df6ea14cd"),
    "Creality Ender-3 V3 Mega": ExpandedCrealityPolicy(
        420, (4,), "m8200", False,
        "f7b3877c5cb4613d581dd7515ae88b9730f9e41b1d37b7f4da4c2f2fc125d7e9",
        "4cab01e7c7985c20f287871b3d18c5ba3515a05bd8a5468386f7e1ab6aa80ac3",
        "07f9b5b99eaa145cb2f15400446c76bcfb2569535041ed64c9bb01059bf40881"),
}


def expanded_creality_policy(machine, *, version, count, width, depth):
    """Require the verified machine geometry, capability and exact OEM macros."""
    if version != "7.3.1" or type(count) is not int or not isinstance(machine, dict):
        raise CrealityCfsGateError("Expanded Creality profile or version is not qualified.")
    model = machine.get("printer_model")
    policy = _QUALIFIED.get(model) if isinstance(model, str) else None
    if not policy or count not in policy.qualified_counts:
        raise CrealityCfsGateError("Expanded Creality material count is not qualified for this profile.")
    size = policy.printable_size
    expected_area = f"0x0,{size}x0,{size}x{size},0x{size}"
    if (machine.get("name") != f"{model} 0.4 nozzle"
            or machine.get("nozzle_diameter") != ["0.4"]
            or machine.get("printable_area") != expected_area
            or machine.get("bed_exclude_area") != "0x0"
            or machine.get("gcode_flavor") != "klipper"
            or width != size or depth != size
            or (("multicolor_method" in machine) if policy.purge_protocol == "legacy"
                else machine.get("multicolor_method") != "1")):
        raise CrealityCfsGateError("Expanded Creality machine geometry or purge mode is not qualified.")
    for field, digest in (
            ("machine_start_gcode", policy.start_digest),
            ("machine_end_gcode", policy.end_digest),
            ("change_filament_gcode", policy.change_digest)):
        value = machine.get(field)
        if not isinstance(value, str) or sha256(value.encode("utf-8")).hexdigest() != digest:
            raise CrealityCfsGateError("Expanded Creality machine macros are not the qualified stock macros.")
    return policy


def audit_expanded_creality_output(raw, machine, *, version, count, width, depth):
    """Check purge and strict extrusion limits; never approve printer submission.

    The model region and loaded-slot mapping must separately be audited.
    Neither the legacy wipe tower nor any first-layer motion can inherit a
    startup exception. Only verified OEM strokes outside the model rectangle
    before the first layer are recognisable.
    """
    policy = expanded_creality_policy(machine, version=version, count=count, width=width, depth=depth)
    purge = (audit_legacy_k2_purge(raw) if policy.purge_protocol == "legacy"
             else audit_creality_multicolor_gcode(raw))
    try:
        gcode = raw.decode("utf-8")
        bounds = inspect_creality_extrusion_bounds(gcode, width=width, depth=depth)
    except (UnicodeDecodeError, GcodeExtrusionBoundsError) as exc:
        raise CrealityCfsGateError("Expanded Creality extrusion coordinates could not be verified.") from exc
    if bounds["toolpath_outside"]:
        raise CrealityCfsGateError("Expanded Creality model or purge tower extrudes beyond the printable area.")
    if (bounds["startup_outside"] or policy.prime_signature) and not (
            policy.prime_signature and matches_reviewed_creality_startup(
                gcode, bounds, machine, version=version, width=width, depth=depth)):
        raise CrealityCfsGateError("Expanded Creality startup extrusion did not match the stock prime routine.")
    return purge, bounds
