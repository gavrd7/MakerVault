"""Verify an official Cura Linux AppImage with an independently trusted key.

The trusted GPG keyring and accepted full signing-key fingerprint must come
from an administrator-reviewed, out-of-band source, NOT a key downloaded next
to the AppImage. Caller is responsible for obtaining release files from the
official GitHub release and for secure installer ownership of these paths.

No installer or service imports this yet. Signature verification must succeed
before a distribution or binary can be approved and entered in the engine store.
"""
import hashlib
from pathlib import Path
import re
import subprocess

MAX_APPIMAGE_BYTES = 1024 * 1024 * 1024
MAX_SIGNATURE_BYTES = 64 * 1024
MAX_KEYRING_BYTES = 256 * 1024
_FINGERPRINT = re.compile(r"^(?:[0-9A-F]{40}|[0-9A-F]{64})$")
_GPGV = Path("/usr/bin/gpgv")


class CuraSignatureError(ValueError):
    pass


def _checked_file(path, maximum):
    p = Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise CuraSignatureError("Unsafe Cura signature verification input.")
    size = p.stat().st_size
    if not 0 < size <= maximum:
        raise CuraSignatureError("Cura signature verification input is invalid or oversized.")
    return p, size


def verify_official_cura_appimage(appimage, signature, trusted_keyring, fingerprint):
    """Cryptographically verify a staged AppImage with gpgv, then hash it.

    A verified signature is necessary but not sufficient for version/runtime
    qualification. The separately authenticated installer must check the
    GitHub source identity, asset version, extracted binary and resources.
    """
    if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
        raise CuraSignatureError("An out-of-band trusted key fingerprint is required.")
    image, size = _checked_file(appimage, MAX_APPIMAGE_BYTES)
    detached, _ = _checked_file(signature, MAX_SIGNATURE_BYTES)
    keyring, _ = _checked_file(trusted_keyring, MAX_KEYRING_BYTES)
    if not _GPGV.is_file():
        raise CuraSignatureError("gpgv is unavailable in the installer image.")
    try:
        result = subprocess.run(
            [str(_GPGV), "--status-fd", "1", "--keyring", str(keyring),
             "--", str(detached), str(image)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=120, check=False, env={
                "PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C",
            },
        )
    except (OSError, subprocess.TimeoutExpired):
        raise CuraSignatureError("Cura upstream signature verification could not complete.") from None
    if result.returncode != 0:
        raise CuraSignatureError("Cura upstream signature was not valid.")
    try:
        messages = result.stdout.decode("ascii", errors="strict").splitlines()
    except (UnicodeDecodeError, AttributeError):
        raise CuraSignatureError("Invalid Cura signature verifier status.") from None
    valid_signers = []
    for line in messages:
        if line.startswith("[GNUPG:] VALIDSIG "):
            fields = line.split()
            if len(fields) < 3:
                raise CuraSignatureError("Invalid Cura signature verifier result.")
            valid_signers.append(fields[2])
    if valid_signers != [fingerprint]:
        raise CuraSignatureError("Cura signature did not match the trusted signing key.")
    digest = hashlib.sha256()
    with image.open("rb") as src:
        while chunk := src.read(1024 * 1024):
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "bytes": size, "signer": fingerprint}
