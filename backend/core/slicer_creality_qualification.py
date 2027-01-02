"""Reviewed Creality Print stock machine policies shared by app and worker."""

from dataclasses import dataclass
from hashlib import sha256


class CrealityProfileQualificationError(ValueError):
    """The selected machine/palette does not match qualified stock inputs."""


@dataclass(frozen=True)
class ReviewedCrealityAsset:
    build: str
    appimage_sha256: str
    launcher_sha256: str
    native_sha256: str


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
_STOCK_73 = {
    "Creality K2": ExpandedCrealityPolicy(
        260, tuple(range(3, 17)), "legacy", True,
        "1d30c61d6813335b850e815ef18d5287bab69b64928277903541753ee52d80b0",
        _K2_END,
        "8968463ed2d54b486c7e0d5a449839b2ed689bd5e5fa038a369a994cac64b2da"),
    "Creality K2 Plus": ExpandedCrealityPolicy(
        350, tuple(range(3, 17)), "m8200", True,
        "b9b619b4aae31c2392be087fd78664fc125a61bc6e0be6aed7c5b4b1f41b4ba0",
        _K2_END,
        "0cefd3665202683f79aef1d23df62c5aecc4cee38c2b2be02579c67df6ea14cd"),
    "Creality Ender-3 V3 Mega": ExpandedCrealityPolicy(
        420, (3, 4), "m8200", False,
        "f7b3877c5cb4613d581dd7515ae88b9730f9e41b1d37b7f4da4c2f2fc125d7e9",
        "4cab01e7c7985c20f287871b3d18c5ba3515a05bd8a5468386f7e1ab6aa80ac3",
        "07f9b5b99eaa145cb2f15400446c76bcfb2569535041ed64c9bb01059bf40881"),
}


# CI runs the same full native contract against every exact asset here.
# A new release can reuse the stock policy if the fixtures pass as-is.
# Identical AppRun launchers can execute different native ELF builds.
_CRE_73_LAUNCHER = "b5038d0cdf458dfb847f210cae8c8d957999c4454c50991da62bd4aad1ee29d4"
_REVIEWED_RELEASES = {
    "7.3.1": (_STOCK_73, (ReviewedCrealityAsset(
        "6378", "f8c8dbf18a6b0d5878961b24490fc20958eefe2f03f6a89f524cb9b21e55a107",
        _CRE_73_LAUNCHER, "5e0f31568f535f83611b72ec4e8d277bd193eee63daf8367dbfd0b5c6221a6d0"),)),
    "7.3.2": (_STOCK_73, (ReviewedCrealityAsset(
        "6412", "8bb5dc45a8dc5a3cbc8def89cfb8e36fcd19c839b77e9e8b622d97624b0ff05a",
        _CRE_73_LAUNCHER, "4ce15b61ff52ec8edc5a76b264e27b5efe7f66d977b514cf1d58310c8d6a33f4"),)),
    "7.3.3": (_STOCK_73, (
        ReviewedCrealityAsset(
            "6461", "a17cb313434eda3edffafd0e4c0a8cd4b73853a44b64495d4a1b3bd08ebd75b0",
            _CRE_73_LAUNCHER, "37aa58a016d75d0d3c88c29c090ea120f9f94769dbddb84f4ab16f6f9bf85726"),
        ReviewedCrealityAsset(
            "6465", "24797d80a9d68642c9edcdddafea7a3bad60293757630cd7970cbec8e232df35",
            _CRE_73_LAUNCHER, "390e556dc48befa91a6d31a3d19f62445a3169229e7d9572ac9cc64d27b55844"),
    )),
}
EXPANDED_PALETTES = frozenset(range(3, 17))
EXPANDED_MODEL_LIMIT = 16


def expanded_creality_tool_mapping(tools, *, model_count):
    """Separate object count from supplied native tools; allow repeated tools."""
    if not 3 <= model_count <= EXPANDED_MODEL_LIMIT or len(tools) != model_count:
        return False
    if any(type(tool) is not int for tool in tools):
        return False
    unique = set(tools)
    return len(unique) in EXPANDED_PALETTES and unique == set(range(len(unique)))


def is_expanded_creality_version(version):
    return isinstance(version, str) and version in _REVIEWED_RELEASES


# The unmodified 8.0.0.7764 binary passed the existing seven-object
# placement/exclusion audit for K1 and K2. This is NOT expanded CFS admission.
_PLAIN_8_ASSET = ReviewedCrealityAsset(
    "7764", "d947e33e993612fef1957eb62c30df22ebff8a9bc48808b9c6901a203fb987a4",
    _CRE_73_LAUNCHER, "3676f37102798ccce0e3799909691dea8961f91b7db95e41271a2fdbe1810b1d")


def is_plain_creality_version(version):
    return is_expanded_creality_version(version) or version == "8.0.0"


def reviewed_plain_creality_assets(version):
    return (_PLAIN_8_ASSET,) if version == "8.0.0" else reviewed_creality_assets(version)


def reviewed_plain_creality_machine(version, machine):
    if version != "8.0.0":
        return is_expanded_creality_version(version)
    return (isinstance(machine, dict)
            and machine.get("printer_model") in {"Creality K1", "Creality K2"}
            and machine.get("nozzle_diameter") in (["0.4"], [0.4]))


def reviewed_creality_assets(version):
    return _REVIEWED_RELEASES[version][1] if is_expanded_creality_version(version) else ()


def reviewed_creality_matrix():
    from dataclasses import asdict
    return [{"version": version, **asdict(asset)}
            for version in _REVIEWED_RELEASES for asset in reviewed_creality_assets(version)]


def expanded_creality_policy(machine, *, version, count, width=None, depth=None):
    """Require the verified machine geometry, capability and exact OEM macros."""
    if not is_expanded_creality_version(version) or type(count) is not int or not isinstance(machine, dict):
        raise CrealityProfileQualificationError("Expanded Creality profile or version is not qualified.")
    model = machine.get("printer_model")
    policy = _REVIEWED_RELEASES[version][0].get(model) if isinstance(model, str) else None
    if not policy or count not in policy.qualified_counts:
        raise CrealityProfileQualificationError("Expanded Creality material count is not qualified for this profile.")
    size = policy.printable_size
    expected_area = f"0x0,{size}x0,{size}x{size},0x{size}"
    if (machine.get("name") != f"{model} 0.4 nozzle"
            or machine.get("nozzle_diameter") != ["0.4"]
            or machine.get("printable_area") != expected_area
            or machine.get("bed_exclude_area") != "0x0"
            or machine.get("gcode_flavor") != "klipper"
            or (width is not None and width != size)
            or (depth is not None and depth != size)
            or (("multicolor_method" in machine) if policy.purge_protocol == "legacy"
                else machine.get("multicolor_method") != "1")):
        raise CrealityProfileQualificationError("Expanded Creality machine geometry or purge mode is not qualified.")
    for field, digest in (
            ("machine_start_gcode", policy.start_digest),
            ("machine_end_gcode", policy.end_digest),
            ("change_filament_gcode", policy.change_digest)):
        value = machine.get(field)
        if not isinstance(value, str) or sha256(value.encode("utf-8")).hexdigest() != digest:
            raise CrealityProfileQualificationError("Expanded Creality machine macros are not the qualified stock macros.")
    return policy


