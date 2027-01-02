"""Fail-closed official catalogue release selection.

Only explicitly supported immutable upstream release refs may be fetched.
The native worker's selected exact engine version is the lookup key;
profile imports never silently use a nearby release or rewrite old assets.
This is source identity, not execution approval.
"""
from dataclasses import dataclass
from functools import lru_cache
import re
from .slicer_official_profiles import _get_json

from .slicer_official_profiles import OfficialProfileError

@dataclass(frozen=True)
class CatalogueRelease:
    engine: str
    version: str
    source: str
    ref: str

# The providers themselves own the upstream layout and index parsers.
# Every new slicer engine release needs its own reviewed source mapping.
_RELEASES = {
    "orcaslicer": {
        "2.4.2": ("OrcaSlicer/OrcaSlicer", "v2.4.2"),
        "2.5.0": ("OrcaSlicer/OrcaSlicer", "v2.5.0"),
        "2.5.3": ("OrcaSlicer/OrcaSlicer", "40c05129f566f3aef354ef4f9a6b3761fc678365"),
        "2.5.4": ("OrcaSlicer/OrcaSlicer", "74449c731fb5ebcbb13dd950aa2016feef83a76c"),
        "2.5.5": ("OrcaSlicer/OrcaSlicer", "3c88cf761ea11187b6b7fb48b2e0dd85ddf8a49a"),
    },
    "crealityprint": {
        "7.3.1": ("CrealityOfficial/CrealityPrint", "v7.3.1"),
        "7.3.2": ("CrealityOfficial/CrealityPrint", "6262848e302b8c0d593f2b341cd01310aa2f58a1"),
    },
    "bambustudio": {
        "02.08.02.61": ("bambulab/BambuStudio", "926a7192574bcb9b3a732e1ec59a46d79cb45466"),
        "02.09.02.62": ("bambulab/BambuStudio", "23a33758933e712c6041e1f8f135f7d6b50004aa"),
        "02.09.02.65": ("bambulab/BambuStudio", "7aff212e8ab491fb29065973e65de5e5fe0918b8"),
        "02.09.01.70": ("bambulab/BambuStudio", "v02.09.01.70"),
    },
    "prusaslicer": {
        "2.9.7": ("prusa3d/PrusaSlicer", "version_2.9.7"),
        "2.9.8": ("prusa3d/PrusaSlicer", "9d6d12461f0ac466fa3f923a266a6ba818ef464a"),
    },
    "snapmakerorca": {
        "2.4.0": ("Snapmaker/OrcaSlicer", "b1831e5dcb464172de33783142425aafda834fbc"),
        "2.4.1": ("Snapmaker/OrcaSlicer", "v2.4.1"),
        "2.4.2": ("Snapmaker/OrcaSlicer", "e8f1aa06d6881c87083fcb79c674479dae22b6a7"),
        "2.5.0-beta": ("Snapmaker/OrcaSlicer", "4f3c591d20b0ebb14640f67fcf2ce134facfd18f"),
        "2.4.3": ("Snapmaker/OrcaSlicer", "4e2cec3ab81a332c18b27d05e69ddbc63438189a"),
    },
    "elegooslicer": {
        "1.5.3.4": ("elegooofficial/ElegooSlicer", "06333543f6298edd7783ccf75b7507949b1797ab"),
        "1.5.3.5": ("elegooofficial/ElegooSlicer", "v1.5.3.5"),
    },
}


def approved_catalogue_versions(engine):
    return tuple(_RELEASES.get(engine, ()))


# Providers with version-aware native preset parsers can resolve new releases.
# Binary admission remains separate; a profile source is not executable approval.
_DYNAMIC = {
    "crealityprint": ("CrealityOfficial/CrealityPrint", "Creality", r"[0-9]+\.[0-9]+\.[0-9]+"),
    "bambustudio": ("bambulab/BambuStudio", "BBL", r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+"),
    "snapmakerorca": ("Snapmaker/OrcaSlicer", "Snapmaker", r"[0-9]+\.[0-9]+\.[0-9]+"),
    "elegooslicer": ("elegooofficial/ElegooSlicer", "Elegoo", r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+"),
}


@lru_cache(maxsize=128)
def _discover_release(engine, version):
    source, vendor, pattern = _DYNAMIC[engine]
    if not re.fullmatch(pattern + r"(?:-(?:alpha|beta|rc)(?:[.-]?[0-9]{1,4})?)?", version) or len(version) > 32:
        raise OfficialProfileError("No approved official profile catalogue matches this version.")
    # A published prerelease is an explicit version selection, never a
    # substitute for the stable default. Resolve the exact tag and immutable
    # commit using the same manifest completeness checks as stable releases.
    # Snapmaker publishes both v/V prefixes; use only exact tag candidates.
    prefixes = ("v", "V") if engine == "snapmakerorca" else ("v",)
    for prefix in prefixes:
        release_tag = prefix + version
        try:
            release, _ = _get_json(
                f"https://api.github.com/repos/{source}/releases/tags/{release_tag}", 2 * 1024 * 1024)
        except OfficialProfileError:
            continue
        if (release.get("tag_name") != release_tag or release.get("draft") is not False
                or type(release.get("prerelease")) is not bool
                or ("-" in version and release["prerelease"] is not True)):
            raise OfficialProfileError("No matching published official release.")
        break
    else:
        raise OfficialProfileError("No matching published official release.")
    tag, _ = _get_json(
        f"https://api.github.com/repos/{source}/git/ref/tags/{release_tag}", 128 * 1024)
    obj = tag.get("object", {})
    for _ in range(4):
        sha = obj.get("sha", "")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise OfficialProfileError("Invalid upstream release identity.")
        if obj.get("type") == "commit":
            break
        if obj.get("type") != "tag":
            raise OfficialProfileError("Invalid upstream release reference.")
        annotated, _ = _get_json(
            f"https://api.github.com/repos/{source}/git/tags/{sha}", 128 * 1024)
        obj = annotated.get("object", {})
    else:
        raise OfficialProfileError("Upstream tag chain exceeds its limit.")
    index, _ = _get_json(
        f"https://raw.githubusercontent.com/{source}/{sha}/resources/profiles/{vendor}.json",
        512 * 1024)
    if any(not isinstance(index.get(key), list) or not index[key] or len(index[key]) > 5000
           for key in ("machine_list", "process_list", "filament_list")):
        raise OfficialProfileError("Matching upstream native profile catalogue is incomplete.")
    return source, sha


@lru_cache(maxsize=64)
def _discover_prusa_release(version):
    # Version-specific native Prusa INI files are pinned to an immutable
    # commit. An upstream release is not proof that a Linux binary is usable.
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or len(version) > 30:
        raise OfficialProfileError("Invalid Prusa release version.")
    repo = "prusa3d/PrusaSlicer"
    tag = "version_" + version
    release, _ = _get_json(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", 2 * 1024 * 1024)
    if release.get("tag_name") != tag or release.get("draft") is not False or release.get("prerelease") is not False:
        raise OfficialProfileError("No stable upstream Prusa release matches this version.")
    head, _ = _get_json(f"https://api.github.com/repos/{repo}/git/ref/tags/{tag}", 128 * 1024)
    obj = head.get("object", {})
    for _ in range(4):
        sha = obj.get("sha")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise OfficialProfileError("Invalid Prusa source commit.")
        if obj.get("type") == "commit":
            return repo, sha
        if obj.get("type") != "tag":
            raise OfficialProfileError("Invalid Prusa signed release source.")
        nested, _ = _get_json(f"https://api.github.com/repos/{repo}/git/tags/{sha}", 128 * 1024)
        obj = nested.get("object", {})
    raise OfficialProfileError("Prusa source tag nesting exceeds limit.")


@lru_cache(maxsize=128)
def _discover_orca_release(version):
    match = re.fullmatch(r"([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})(-(?:alpha|beta|rc)[0-9]{0,3})?", version)
    if not match or tuple(map(int, match.groups()[:3])) <= (2, 5, 5):
        raise OfficialProfileError("No approved official Orca profile catalogue matches this version.")
    source = "OrcaSlicer/OrcaSlicer"
    tag = "v" + version
    release, _ = _get_json(f"https://api.github.com/repos/{source}/releases/tags/{tag}", 2 * 1024 * 1024)
    if (release.get("tag_name") != tag or release.get("draft") is not False
            or release.get("prerelease") is not ("-" in version)):
        raise OfficialProfileError("No matching official Orca release.")
    head, _ = _get_json(f"https://api.github.com/repos/{source}/git/ref/tags/{tag}", 128 * 1024)
    obj = head.get("object", {})
    for _ in range(4):
        sha = obj.get("sha")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise OfficialProfileError("Invalid Orca source commit.")
        if obj.get("type") == "commit":
            break
        if obj.get("type") != "tag":
            raise OfficialProfileError("Invalid Orca release source.")
        nested, _ = _get_json(f"https://api.github.com/repos/{source}/git/tags/{sha}", 128 * 1024)
        obj = nested.get("object", {})
    else:
        raise OfficialProfileError("Orca source tag nesting exceeds limit.")
    index, _ = _get_json(
        f"https://raw.githubusercontent.com/{source}/{sha}/resources/profiles/Creality.json", 512 * 1024)
    if any(not isinstance(index.get(key), list) or not index[key] or len(index[key]) > 5000
           for key in ("machine_list", "process_list", "filament_list")):
        raise OfficialProfileError("Matching upstream Orca profile catalogue is incomplete.")
    return source, sha


def resolve_official_release(engine, version):
    """Resolve only an exact approved engine/version pair, never a fallback."""
    if not isinstance(engine, str) or not isinstance(version, str):
        raise OfficialProfileError("Select an exact slicer engine and release.")
    # The tagged source is not the Linux package. Only the authenticated
    # installed provider may resolve this version; never substitute the tag.
    if engine == "crealityprint" and version == "8.0.0":
        from .slicer_creality_installed_profiles import installed_vendors, REF
        installed_vendors()
        return CatalogueRelease(engine, version, "CrealityOfficial/CrealityPrint", REF)
    source_ref = _RELEASES.get(engine, {}).get(version)
    if source_ref is None and engine == "orcaslicer":
        source_ref = _discover_orca_release(version)
    if source_ref is None and engine in _DYNAMIC:
        source_ref = _discover_release(engine, version)
    if source_ref is None and engine == "prusaslicer":
        source_ref = _discover_prusa_release(version)
    if source_ref is None:
        supported = ", ".join(approved_catalogue_versions(engine)) or "none"
        raise OfficialProfileError(
            "No approved official profile catalogue matches "
            + engine[:48] + " " + version[:48]
            + ". Approved releases: " + supported
            + ". Select a supported engine release or import a "
            "separately reviewed native preset.")
    return CatalogueRelease(engine, version, *source_ref)


def default_catalogue_version(engine):
    """Legacy requests with no version must not invent a different release."""
    values = approved_catalogue_versions(engine)
    if len(values) == 1:
        return values[0]
    # Preserve the legacy no-version API contract independently of how many
    # reviewed releases are added. Explicit selections always resolve exactly.
    legacy_defaults = {
        "crealityprint": "7.3.1", "orcaslicer": "2.4.2",
        "bambustudio": "02.09.01.70", "snapmakerorca": "2.4.1",
        "elegooslicer": "1.5.3.5", "prusaslicer": "2.9.7",
    }
    default = legacy_defaults.get(engine)
    if default in values:
        return default
    raise OfficialProfileError("Select an exact supported catalogue version.")
