"""Review-only Prusa 3 relocatable packaging. No release admission.

Repack only the independently verified source artifact. Never extract its raw
Flatpak /usr links. Preserve in-package hardlinks, license files and resources;
drop symbols, relocate /usr and /app links and report omitted external links.
"""
from __future__ import annotations

import gzip
import posixpath
import tarfile
from pathlib import Path, PurePosixPath

MAX_MEMBERS = 60_000
MAX_EXPANDED = 3 * 1024**3
ROOTS = {"app", "runtime"}
DEBUG = "app/lib/debug"


def _path(name):
    p = PurePosixPath(name)
    if not p.parts or p.is_absolute() or ".." in p.parts or p.parts[0] not in ROOTS:
        raise ValueError("Unsafe candidate archive path.")
    return p.as_posix()


def _within(name):
    return name.split("/", 1)[0] in ROOTS


def _link(parent, value):
    if value == "/usr" or value.startswith("/usr/"):
        return "runtime" + value[4:]
    if value == "/app" or value.startswith("/app/"):
        return "app" + value[4:]
    if value.startswith("/"):
        return None
    target = posixpath.normpath(posixpath.join(parent, value))
    return target if _within(target) else None


def repack(source: Path, dest: Path):
    """Bound raw member count/size, normalize links, produce nonprivileged tar."""
    source, dest = Path(source), Path(dest)
    if dest.exists() or dest.is_symlink() or source.is_symlink() or not source.is_file():
        raise ValueError("Candidate package paths are invalid.")
    recorded, modes, links, omitted = {}, {}, {}, []
    debug_bytes = expanded = count = 0
    # Never extract raw tar; no path writes until the sanitized output is reviewed.
    try:
        with tarfile.open(source, "r|gz") as incoming, dest.open("xb") as file:
            with gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as stream:
                with tarfile.open(fileobj=stream, mode="w|", format=tarfile.PAX_FORMAT) as output:
                    for member in incoming:
                        count += 1
                        if member.isfile():
                            expanded += member.size
                        if count > MAX_MEMBERS or expanded > MAX_EXPANDED:
                            raise ValueError("Candidate exceeds archive bounds.")
                        name = _path(member.name)
                        if name in recorded:
                            raise ValueError("Duplicate member path.")
                        recorded[name] = "omitted"
                        if name == DEBUG or name.startswith(DEBUG + "/"):
                            if member.isfile():
                                debug_bytes += member.size
                            continue
                        entry = tarfile.TarInfo(name)
                        entry.mtime = member.mtime
                        entry.uid = entry.gid = 0
                        if member.isdir():
                            entry.type, entry.mode = tarfile.DIRTYPE, 0o755
                            recorded[name] = "directory"
                            output.addfile(entry)
                        elif member.isfile():
                            entry.mode = 0o755 if member.mode & 0o111 else 0o644
                            entry.size = member.size
                            recorded[name] = "file"
                            modes[name] = entry.mode
                            with incoming.extractfile(member) as payload:
                                output.addfile(entry, payload)
                        elif member.issym():
                            parent = posixpath.dirname(name)
                            target = _link(parent, member.linkname)
                            if target is not None:
                                target = posixpath.normpath(target)
                            if target is None or not _within(target):
                                # Do not ship links to a host's /etc, /run, etc.
                                # Never silently discard a license symlink.
                                if "/licenses/" in name or "/license/" in name:
                                    raise ValueError("License link escapes the candidate.")
                                omitted.append((name, member.linkname))
                                continue
                            entry.type, entry.mode = tarfile.SYMTYPE, 0o777
                            entry.linkname = posixpath.relpath(target, parent)
                            recorded[name] = "symlink"
                            links[name] = target
                            output.addfile(entry)
                        elif member.islnk():
                            target = _path(member.linkname)
                            if recorded.get(target) not in {"file", "hardlink"}:
                                raise ValueError("Hardlink target is not a preceding retained file.")
                            entry.type, entry.mode = tarfile.LNKTYPE, modes[target]
                            modes[name] = entry.mode
                            entry.linkname = target
                            recorded[name] = "hardlink"
                            output.addfile(entry)
                        else:
                            raise ValueError("Special tar member rejected.")
        for name, kind in recorded.items():
            if kind == "omitted":
                continue
            for parent in PurePosixPath(name).parents:
                if parent.as_posix() == ".":
                    break
                if recorded.get(parent.as_posix()) not in {None, "directory"}:
                    raise ValueError("Archive writes beneath a non-directory member.")
        for name, target in links.items():
            if "/licenses/" in name and recorded.get(target) in {None, "omitted"}:
                raise ValueError("License target missing from candidate.")
        return {"members": count, "uncompressed_bytes": expanded,
                "removed_debug_bytes": debug_bytes, "omitted_external_links": omitted}
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
