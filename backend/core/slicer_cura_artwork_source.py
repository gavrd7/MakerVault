"""Resolve official Cura artwork from already-verified release resources.

This is a preflight source adapter for MakerVault's shared artwork pipeline,
not an independent artwork downloader. Input files MUST have passed the
versioned release-manifest hash checks. Meshes are returned as candidates,
never rendered or interpreted as executable model geometry.
"""
from dataclasses import dataclass

from .slicer_cura_artwork import normalize_official_cura_texture
from .slicer_cura_bed_geometry import inspect_cura_bed_mesh
from .slicer_mesh import MeshInspectionError
from .slicer_cura_definitions import CuraDefinitionError, machine_artwork_names


@dataclass(frozen=True)
class CuraArtworkCandidate:
    texture_png: bytes | None
    texture_sha256: str | None
    native_texture: str | None
    native_mesh: str | None
    mesh_sha256: str | None
    fallback: bool


def resolve_verified_cura_artwork(metadata, files, manifest):
    """Select only release-local, manifest-checked images and mesh names.

    Missing assets invoke MakerVault's procedural bed fallback; a manifest
    digest mismatch is a validation failure, NOT a fallback.
    """
    if not isinstance(files, dict) or not isinstance(manifest, dict):
        raise CuraDefinitionError("Cura artwork requires a verified release manifest.")
    names = machine_artwork_names({"metadata": metadata})
    texture = names.get("platform_texture")
    mesh = names.get("platform")
    selected_texture = None
    selected_mesh = None
    normalized = None
    if texture:
        path = "images/" + texture
        if path in files:
            if path not in manifest:
                raise CuraDefinitionError("Unverified Cura platform texture.")
            normalized = normalize_official_cura_texture(
                metadata, files[path], manifest[path],
            )
            selected_texture = path
    if mesh:
        path = "meshes/" + mesh
        if path in files:
            digest = manifest.get(path)
            import hashlib
            if (not isinstance(digest, str) or len(digest) != 64
                    or hashlib.sha256(files[path]).hexdigest() != digest):
                raise CuraDefinitionError("Unverified Cura platform mesh.")
            try:
                inspect_cura_bed_mesh(mesh, files[path])
            except MeshInspectionError as exc:
                raise CuraDefinitionError("Cura native bed mesh geometry is unsafe.") from exc
            selected_mesh = path
    return CuraArtworkCandidate(
        texture_png=normalized["png"] if normalized is not None else None,
        texture_sha256=normalized["sha256"] if normalized is not None else None,
        native_texture=selected_texture,
        native_mesh=selected_mesh,
        mesh_sha256=manifest[selected_mesh] if selected_mesh is not None else None,
        # Native OBJ/3MF geometry is a source candidate, not yet a drawable
        # image in the shared MakerVault plate renderer.
        fallback=normalized is None,
    )
