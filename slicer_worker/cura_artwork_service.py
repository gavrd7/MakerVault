"""Signed, installed Cura build-plate artwork delivery to the backend.

Unlike an arbitrary imported profile, only a release-local asset basename
in an independently authenticated official Cura resource index is eligible.
Actual image decoding, PNG rewriting and shared-bed rendering belong to the
Django-side trusted artwork adapter, not to the installer HTTP service.
"""
import base64
import hashlib
from pathlib import Path
import re

from backend.core.slicer_cura_preview_contract import MAX_ARTWORK_SOURCE_BYTES
from .cura_profile_service import _index_machine
from .cura_resource_manifest import read_cura_resource_manifest
from .cura_version_store import read_qualified_cura_version
from .runner import WorkerError

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_ART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. +()\-]{0,119}$")


def read_installed_cura_artwork(engine_store, payload):
    """Return source-bound image bytes or procedural-fallback metadata only."""
    if (not isinstance(payload, dict)
            or set(payload) != {"engine", "action", "version", "machine_id"}
            or payload.get("engine") != "cura"
            or payload.get("action") != "artwork"
            or not isinstance(payload.get("machine_id"), str)
            or not _ID.fullmatch(payload["machine_id"])):
        raise WorkerError("Invalid Cura artwork selector.")
    version = payload["version"]
    root = Path(engine_store) / "cura-versions"
    runtime, report = read_qualified_cura_version(root, version)
    if report.get("candidate_only") is not True:
        raise WorkerError("Unqualified Cura artwork source.")
    index = read_cura_resource_manifest(runtime, version)
    machine = _index_machine(runtime, index, payload["machine_id"], {}, {})
    if not machine["_visible"]:
        raise WorkerError("Hidden Cura printer cannot supply artwork.")
    metadata = machine["_metadata"]
    texture = metadata.get("platform_texture")
    mesh = metadata.get("platform")
    if mesh is not None and (
            not isinstance(mesh, str) or not _ART.fullmatch(mesh)
            or ".." in mesh or not mesh.lower().endswith((".stl", ".obj", ".3mf"))):
        raise WorkerError("Unsafe Cura native platform mesh identity.")
    response = {
        "engine": "cura", "version": version,
        "definition_id": payload["machine_id"],
        "status": "preview_only", "candidate_only": True,
        "source_receipt_sha256": report["source_receipt_sha256"],
        "native_mesh": mesh if mesh and "meshes/" + mesh in index else None,
    }
    if texture is None:
        return {**response, "fallback": True}
    if (not isinstance(texture, str) or not _ART.fullmatch(texture)
            or ".." in texture
            or not texture.lower().endswith((".png", ".jpg", ".jpeg"))):
        raise WorkerError("Unsafe Cura platform texture identity.")
    asset = "images/" + texture
    expected = index.get(asset)
    if expected is None:
        return {**response, "fallback": True}
    path = runtime / "resources" / asset
    if path.is_symlink() or not path.is_file():
        raise WorkerError("Official Cura artwork is not a regular file.")
    with path.open("rb") as source:
        raw = source.read(MAX_ARTWORK_SOURCE_BYTES + 1)
    if not 0 < len(raw) <= MAX_ARTWORK_SOURCE_BYTES:
        raise WorkerError("Official Cura artwork exceeds its size limit.")
    if hashlib.sha256(raw).hexdigest() != expected:
        raise WorkerError("Official Cura artwork digest mismatch.")
    # The installer only authenticates source bytes. Django MUST decode and
    # normalize image content before showing or caching it.
    return {
        **response, "fallback": False, "native_texture": texture,
        "source_image_sha256": expected,
        "base64": base64.b64encode(raw).decode("ascii"),
    }
