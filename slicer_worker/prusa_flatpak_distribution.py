"""Official GPG-authenticated Flathub distribution source for PrusaSlicer.

Installer-only: network access and Flatpak's signed OSTree repository stay
outside the worker. The catalogue advertises the publisher's immutable app
commit as a selection token, not an invented tarball SHA-256. The worker
is never allowed to choose a remote, a URL or a version-specific command.
"""
from __future__ import annotations

import os
import logging
from pathlib import Path
import re
import subprocess

from .prusa_flatpak_identity import APP_REF, APP_ID, COLLECTION, commit_release_version

LOGGER = logging.getLogger(__name__)
FLATHUB_REPO = "https://dl.flathub.org/repo/flathub.flatpakrepo"
FLATHUB_URL = "https://dl.flathub.org/repo/"
FLATPAK = "/usr/bin/flatpak"
HEX = re.compile(r"[0-9a-f]{64}\Z")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")


def _field(source: str, key: str) -> str:
    if not isinstance(source, str) or not 0 < len(source) < 16384:
        raise ValueError("Official Prusa catalogue metadata is invalid.")
    values = [line.partition(":")[2].strip() for line in source.splitlines()
              if line.strip().startswith(key + ":")]
    if len(values) != 1 or not values[0]:
        raise ValueError("Official Prusa catalogue metadata is ambiguous.")
    return values[0]


def parse_official_prusa_release(text: str, *, historical: bool = False) -> dict:
    """Validate a signed remote-info result for the stable AMD64 ref."""
    ref = _field(text, "Ref")
    version = commit_release_version(text, required=historical) or _field(text, "Version")
    commit = _field(text, "Commit")
    collection = _field(text, "Collection")
    if (ref != APP_REF or not VERSION.fullmatch(version)
            or not HEX.fullmatch(commit) or collection != COLLECTION):
        raise ValueError("Official Prusa upstream release identity is unapproved.")
    return {
        "engine": "prusaslicer", "version": version,
        "bundle_sha256": commit,  # Signed OSTree commit ID, NOT tar archive digest.
        "bundle_url": None, "source": "official-flathub",
        "architecture": "linux/amd64", "asset_size": 0,
        "notes": "PrusaSlicer " + version + " — official Flathub stable AMD64",
    }


def installer_flatpak_environment(store: Path) -> dict[str, str]:
    """Create a private user installation owned exclusively by installer UID."""
    store = Path(store)
    home = store / ".prusa-flatpak-installer"
    if store.is_symlink() or not store.is_dir() or home.is_symlink():
        raise ValueError("Unsafe upstream Flatpak installer store.")
    home.mkdir(mode=0o700, exist_ok=True)
    if home.stat().st_mode & 0o077:
        raise ValueError("Flatpak installer home must be private.")
    scratch = home / ".tmp"
    scratch.mkdir(mode=0o700, exist_ok=True)
    if scratch.is_symlink() or scratch.stat().st_mode & 0o077:
        raise ValueError("Flatpak installer scratch must be private.")
    runtime = home / ".runtime"
    runtime.mkdir(mode=0o700, exist_ok=True)
    if runtime.is_symlink() or runtime.stat().st_mode & 0o077:
        raise ValueError("Flatpak installer runtime must be private.")
    env = {
        "XDG_RUNTIME_DIR": str(runtime),
        "HOME": str(home), "TMPDIR": str(scratch),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
        "PATH": "/usr/bin:/bin",
    }
    return env


def run_flatpak(store: Path, args: list[str], *, timeout: int = 180) -> str:
    """Run only caller-supplied internal command vectors, never a shell."""
    if not isinstance(args, list) or not args or any(
            not isinstance(value, str) or not value or len(value) > 300
            for value in args):
        raise ValueError("Invalid official Flatpak operation.")
    if not isinstance(timeout, int) or timeout < 1 or timeout > 1800:
        raise ValueError("Invalid Flatpak operation timeout.")
    try:
        result = subprocess.run(
            ["/usr/bin/dbus-run-session", "--", "/bin/sh", "-c",
             'export DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS"; exec "$@"',
             "makervault-flatpak", FLATPAK, "--user", *args],
            env=installer_flatpak_environment(store), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, check=False, text=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"Prusa Flatpak {args[0]} timed out after {timeout}s.") from exc
    except OSError as exc:
        raise ValueError(f"Prusa Flatpak {args[0]} could not start.") from exc
    if result.returncode != 0:
        detail = " ".join((result.stderr or "").split())[-1200:]
        LOGGER.warning("Prusa Flatpak %s failed (exit %s): %s",
                       args[0], result.returncode, detail)
        raise ValueError(f"Prusa Flatpak {args[0]} failed (exit {result.returncode}); see installer logs.")
    if len(result.stdout) > 32768 and args[0] not in {"install", "update"}:
        raise ValueError(f"Prusa Flatpak {args[0]} metadata exceeds size limit.")
    return result.stdout


def ensure_flathub(store: Path) -> None:
    run_flatpak(store, [
        "remote-add", "--if-not-exists", "flathub", FLATHUB_REPO], timeout=65)
    # Never silently honor an earlier local remote named "flathub" that
    # points to an untrusted repository.
    rows = run_flatpak(store, [
        "remotes", "--columns=name,url,options"], timeout=15).splitlines()
    remotes = [row.split() for row in rows
               if row.split() and row.split()[0] == "flathub"]
    if (len(remotes) != 1 or len(remotes[0]) < 2
            or remotes[0][1] != FLATHUB_URL
            or any(flag in " ".join(remotes[0][2:]).lower()
                   for flag in ("no-gpg-verify", "disabled", "oci"))):
        raise ValueError("Official Flathub repository origin or signature policy changed.")


def discover_official_prusa(store: Path) -> dict:
    ensure_flathub(store)
    # Flatpak's "Version" field comes from publisher AppStream metadata,
    # not the OSTree commit itself. A fresh private installer home has no
    # AppStream cache, so remote-info omits Version until it is updated.
    # This fetch stays installer-only and remains GPG-authenticated.
    run_flatpak(store, ["update", "--appstream", "flathub"], timeout=180)
    raw = run_flatpak(store, ["remote-info", "flathub", APP_ID], timeout=90)
    return parse_official_prusa_release(raw)


def discover_official_prusa_versions(store: Path, *, max_versions: int = 8, on_release=None) -> list[dict]:
    """Enumerate distinct publisher versions from bounded signed OSTree history.

    A historical build is eligible only if the official Flathub repository
    can still resolve and verify its exact commit. Unavailable or pruned
    historical commits are never advertised as downloadable releases.
    """
    if type(max_versions) is not int or not 1 <= max_versions <= 12:
        raise ValueError("Invalid official upstream history limit.")
    current = discover_official_prusa(store)
    releases = [current]
    if on_release is not None:
        on_release(current)
    seen_versions = {current["version"]}
    seen_commits = {current["bundle_sha256"]}
    try:
        history = run_flatpak(store, [
            "remote-info", "--log", "flathub", APP_ID], timeout=90)
    except ValueError:
        # The signed latest stable ref remains usable when historical commit
        # metadata is unavailable.
        return releases
    for digest in re.findall(
            r"(?m)^\s*Commit:\s*([0-9a-f]{64})\s*$", history):
        if digest in seen_commits:
            continue
        seen_commits.add(digest)
        if len(seen_commits) > 30 or len(releases) >= max_versions:
            break
        try:
            info = run_flatpak(store, [
                "remote-info", "--commit=" + digest,
                "flathub", APP_ID], timeout=60)
            release = parse_official_prusa_release(info, historical=True)
        except ValueError:
            continue
        if (release["bundle_sha256"] != digest
                or release["version"] in seen_versions):
            continue
        seen_versions.add(release["version"])
        releases.append(release)
        if on_release is not None:
            on_release(release)
    return releases


def installed_official_prusa(store: Path) -> tuple[str, str, str, str]:
    """Return strict installed app info, location, runtime ref and location."""
    app_info = run_flatpak(store, ["info", APP_ID])
    app_location = run_flatpak(store, ["info", "--show-location", APP_ID]).strip()
    runtime_ref = run_flatpak(store, ["info", "--show-runtime", APP_ID]).strip()
    if not re.fullmatch(r"org\.gnome\.Platform/x86_64/[0-9]+", runtime_ref):
        raise ValueError("Official Prusa GNOME runtime identity is unsupported.")
    platform, _, version = runtime_ref.partition("/")
    branch = runtime_ref.rsplit("/", 1)[1]
    ref = platform + "//" + branch
    runtime_info = run_flatpak(store, ["info", ref])
    runtime_location = run_flatpak(store, [
        "info", "--show-location", ref]).strip()
    return app_info, app_location, runtime_info, runtime_location


def cleanup_official_prusa(store: Path) -> None:
    """Remove the private Flatpak app when MakerVault removes all Prusa versions.

    Keep signed remote configuration and reusable downloaded objects. Never
    touch the host Flatpak installation or another engine's files.
    """
    home = Path(store) / ".prusa-flatpak-installer"
    if not home.exists() and not home.is_symlink():
        return
    refs = run_flatpak(store, ["list", "--app", "--columns=application"])
    if APP_ID in {line.strip() for line in refs.splitlines()}:
        run_flatpak(store, ["uninstall", "--noninteractive", "--assumeyes",
                            APP_ID], timeout=300)
    run_flatpak(store, ["uninstall", "--unused", "--noninteractive",
                        "--assumeyes"], timeout=300)
