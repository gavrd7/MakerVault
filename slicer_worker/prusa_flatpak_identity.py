"""Strict metadata identity for official upstream PrusaSlicer Flathub installs.

This is NOT an installer and cannot establish trusted code execution alone.
The Flathub remote's GPG/OSTree verification must occur before calling it.
Do not treat vendor-informational strings as user-authorized shell commands.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

APP_ID = "com.prusa3d.PrusaSlicer"
APP_REF = "app/com.prusa3d.PrusaSlicer/x86_64/stable"
ORIGIN = "flathub"
COLLECTION = "org.flathub.Stable"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
COMMIT = re.compile(r"[0-9a-f]{64}\Z")
FIELDS = frozenset({"Ref", "Version", "Origin", "Collection", "Commit"})
SUBJECT_VERSION = re.compile(r"Release ([0-9]+\.[0-9]+\.[0-9]+) \([0-9a-f]{7,64}\)\Z")


def commit_release_version(raw: str, *, required: bool = False) -> str | None:
    """Extract version from the selected immutable OSTree commit subject.

    AppStream Version describes the current ref and can be stale for a
    historical commit. Only a recognised publisher release subject can
    identify a historical version. Do not infer versions from arbitrary text.
    """
    subjects = [line.partition(":")[2].strip() for line in raw.splitlines()
                if line.strip().startswith("Subject:")]
    if len(subjects) == 1:
        match = SUBJECT_VERSION.fullmatch(subjects[0])
        if match:
            return match[1]
    if required or len(subjects) > 1:
        raise ValueError("Official Prusa commit release subject is unavailable or ambiguous.")
    return None


class PrusaFlatpakIdentityError(ValueError):
    """A fixed-message refusal; do not expose untrusted metadata as commands."""


@dataclass(frozen=True)
class PrusaFlatpakIdentity:
    version: str
    ostree_commit: str
    ref: str = APP_REF
    remote: str = ORIGIN


def parse_official_prusa_info(raw: str) -> PrusaFlatpakIdentity:
    """Parse `flatpak info --user` after verified official remote installation.

    Rejects missing/ambiguous entries and off-channel apps. The immutable
    version+commit identity must be rechecked whenever the engine is launched.
    """
    if not isinstance(raw, str) or not 0 < len(raw) < 16_384:
        raise PrusaFlatpakIdentityError("Invalid upstream Prusa installation metadata.")
    fields = {}
    for line in raw.splitlines():
        left, separator, right = line.strip().partition(":")
        if separator and left in FIELDS:
            if left in fields:
                raise PrusaFlatpakIdentityError("Ambiguous upstream Prusa installation metadata.")
            fields[left] = right.strip()
    if (set(fields) != FIELDS
            or fields["Ref"] != APP_REF
            or fields["Origin"] != ORIGIN
            or fields["Collection"] != COLLECTION
            or VERSION.fullmatch(fields["Version"]) is None
            or COMMIT.fullmatch(fields["Commit"]) is None):
        raise PrusaFlatpakIdentityError("Unsupported upstream Prusa release identity.")
    return PrusaFlatpakIdentity(commit_release_version(raw) or fields["Version"], fields["Commit"])
