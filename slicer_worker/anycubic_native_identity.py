"""Validate the exact unmodified Anycubic ELF behind the managed AppRun.

The launcher checksum alone is insufficient: replacing the vendor binary
without modifying its shell wrapper must never retain qualified engine access.
The trusted installer records both identities at staging time.
"""
import json
from pathlib import Path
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
        if not isinstance(metadata, dict) or (
                metadata.get("source") != "official-anycubic-apt"
                or metadata.get("application_version") != version
                or not isinstance(metadata.get("native_elf_sha256"), str)
                or not HEX.fullmatch(metadata["native_elf_sha256"])
                or not isinstance(metadata.get("package_sha256"), str)
                or not HEX.fullmatch(metadata["package_sha256"])):
            return False
        # Do not resolve the ELF through a symlink into a different runtime.
        if not executable.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            return False
        stat = executable.stat()
        return (digest_file(str(executable), stat.st_size, stat.st_mtime_ns,
                            stat.st_ino) == metadata["native_elf_sha256"])
    except (OSError, ValueError, TypeError, UnicodeError):
        return False
