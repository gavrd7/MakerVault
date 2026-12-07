"""Offline inspection of vendor DEB files before separate runtime admission.

Uses dpkg-deb metadata/listing only. Does not install, unpack, execute,
download, or approve any slicer binary. Caller must supply SHA-256 from
independently verified official release metadata.
"""
import hashlib
from pathlib import Path
import re
import subprocess

MAX_DEB = 1024 * 1024 * 1024
HEX = re.compile(r"^[a-f0-9]{64}$")
PACKAGE = frozenset({"anycubicslicernext", "anycubicslicernext-linux"})
VERSION = re.compile(r"^[0-9][0-9A-Za-z.+:~_-]{0,79}$")


class AnycubicDebInspectionError(ValueError):
    pass


def _read_dpkg_field(path, field):
    try:
        result = subprocess.run(
            ["dpkg-deb", "--field", str(path), field],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AnycubicDebInspectionError("Could not inspect official DEB control metadata.") from exc
    if len(result.stdout) > 4096:
        raise AnycubicDebInspectionError("Oversized DEB control metadata.")
    return result.stdout.decode("utf-8", errors="strict").strip()


def inspect_official_deb(path, *, expected_sha256):
    """Report package identity without running scripts or trusting its contents."""
    file = Path(path)
    if (not isinstance(expected_sha256, str) or not HEX.fullmatch(expected_sha256)
            or file.is_symlink() or not file.is_file()):
        raise AnycubicDebInspectionError("Expected a regular checksum-identified DEB.")
    size = file.stat().st_size
    if not 0 < size <= MAX_DEB:
        raise AnycubicDebInspectionError("Anycubic package exceeds size limit.")
    sha = hashlib.sha256()
    with file.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            sha.update(chunk)
    if sha.hexdigest() != expected_sha256:
        raise AnycubicDebInspectionError("DEB checksum differs from official metadata.")
    fields = {
        field: _read_dpkg_field(file, field)
        for field in ("Package", "Version", "Architecture")
    }
    if (fields["Package"].lower() not in PACKAGE
            or not VERSION.fullmatch(fields["Version"])
            or fields["Architecture"] != "amd64"):
        raise AnycubicDebInspectionError("Unexpected Anycubic package control identity.")
    return {
        "engine": "anycubicslicernext", "version": fields["Version"],
        "package": fields["Package"], "architecture": "linux/amd64",
        "package_sha256": expected_sha256, "package_size": size,
        "binary_executed": False, "runtime_approved": False,
        "printer_submission_verified": False,
    }
