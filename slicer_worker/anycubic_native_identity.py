"""Validate the exact unmodified Anycubic ELF behind the managed AppRun.

The launcher checksum alone is insufficient: replacing the vendor binary
without modifying its shell wrapper must never retain qualified engine access.
The trusted installer records both identities at staging time.
"""
import json
from pathlib import Path
from .anycubic_community_policy import REVIEWED_ARCHIVES, REVIEWED_NATIVE_ELF
import re

HEX = re.compile(r"[a-f0-9]{64}\Z")


def verify_anycubic_native_elf(store, version, launcher, *, digest_file):
    """Return true only if the exact vendor ELF still matches installer provenance.

    `digest_file` is the worker registry's existing stat-keyed SHA-256
    function. All content and paths are read from the trusted engine store,
    never from an incoming slicing job or browser request.
    """
    if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+){3}", version):
        return False
    root = Path(store) / "versions" / "anycubicslicernext" / version
    executable = root / "runtime/bin/AnycubicSlicerNext"
    expected_launcher = root / "runtime/AppRun"
    provenance = root / "anycubic-origin.json"
    try:
        if (Path(launcher) != expected_launcher
                or root.is_symlink() or executable.is_symlink()
                or provenance.is_symlink() or not provenance.is_file()
                or not executable.is_file() or not expected_launcher.is_file()
                or not 0 < provenance.stat().st_size <= 4096
                or not 0 < executable.stat().st_size <= 1024 * 1024 * 1024):
            return False
        metadata = json.loads(provenance.read_text(encoding="utf-8"))
        if (not isinstance(metadata, dict)
                or metadata.get("application_version") != version
                or not isinstance(metadata.get("native_elf_sha256"), str)
                or not HEX.fullmatch(metadata["native_elf_sha256"])):
            return False
        if metadata.get("source") == "official-anycubic-apt":
            if (not isinstance(metadata.get("package_sha256"), str)
                    or not HEX.fullmatch(metadata["package_sha256"])):
                return False
        elif metadata.get("source") == "community-anycubic-appimage":
            from .anycubic_community_inspection import inspect_tree, native_manifest_sha256
            expected = REVIEWED_ARCHIVES.get((metadata.get("provider"), version))
            if (expected is None
                    or metadata.get("archive_sha256") != expected[0]
                    or metadata.get("native_elf_sha256") != REVIEWED_NATIVE_ELF.get(
                        (metadata.get("provider"), version))
                    or type(metadata.get("archive_size")) is not int
                    or metadata.get("archive_size") != expected[1]
                    or not isinstance(metadata.get("payload_manifest_sha256"), str)
                    or not HEX.fullmatch(metadata["payload_manifest_sha256"])):
                return False
            try:
                observed = inspect_tree(root / "runtime", version)
                if (native_manifest_sha256(observed["files"])
                        != metadata["payload_manifest_sha256"]
                        or observed["native_elf_sha256"] != metadata["native_elf_sha256"]):
                    return False
            except (OSError, ValueError, RuntimeError):
                return False
        else:
            return False
        # Do not resolve the ELF through a symlink into a different runtime.
        if not executable.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            return False
        stat = executable.stat()
        return (digest_file(str(executable), stat.st_size, stat.st_mtime_ns,
                            stat.st_ino) == metadata["native_elf_sha256"])
    except (OSError, ValueError, TypeError, UnicodeError):
        return False
