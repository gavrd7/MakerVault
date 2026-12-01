"""Scoped native 1.5.3.5 left-wall seam adaptation (no binary rebuild).

Unmodified official CC2 AppRun accepts left-face V2 seam enforcers but may
place the seam on the opposite wall. Actual native A/B demonstrates that a
0.5mm narrow strip on the physically adjacent front/back outside wall,
*in addition* to the original left-face annotations, moves all 89 deposited
outer-wall starts within 0.5mm of the requested original left face.

Only the ephemeral native 3MF gets these extra small enforcer facets. The
original owner-scoped painting stays untouched; the actual output MUST pass
the strict G-code audit against the original source mask in nozzle coords.
Geometry, source mesh and upstream native executable are never modified.
"""
import math

from .slicer_mesh import inspect_stl
from .slicer_native_support_paint import _fingerprint
from .slicer_plate_3mf import _triangles
from .slicer_snapmaker_seam_audit import snapmaker_seam_direction


def _clip_scalar(poly, axis, boundary, *, above):
    """Clip a source coplanar polygon to one half-space without resampling."""
    if not poly:
        return []
    result = []
    for old, new in zip(poly[-1:] + poly[:-1], poly):
        da = old[axis] - boundary if above else boundary - old[axis]
        db = new[axis] - boundary if above else boundary - new[axis]
        inside_a = da >= -1e-7
        inside_b = db >= -1e-7
        if inside_a != inside_b:
            t = da / (da - db)
            result.append([old[k] + t * (new[k] - old[k]) for k in range(3)])
        if inside_b:
            result.append(list(new))
    clean = []
    for point in result:
        if not clean or math.dist(point, clean[-1]) > 1e-7:
            clean.append(point)
    if len(clean) > 1 and math.dist(clean[0], clean[-1]) <= 1e-7:
        clean.pop()
    return clean if len(clean) >= 3 else []


def _area_3d(poly):
    origin = poly[0]
    area_twice = [0., 0., 0.]
    for j in range(1, len(poly)-1):
        a = [poly[j][k] - origin[k] for k in range(3)]
        b = [poly[j+1][k] - origin[k] for k in range(3)]
        for k in range(3):
            area_twice[k] += a[(k+1)%3]*b[(k+2)%3] - a[(k+2)%3]*b[(k+1)%3]
    return math.sqrt(sum(n*n for n in area_twice)) / 2.


def augment_elegoo_left_seam_for_native(source, *, width_mm=0.5):
    """Return temporary (item, STL) with proven narrow adjacent enforcer strips.

    Refuse non-left masks, hidden/missing corners, non-vertical source sides,
    arbitrarily painted interior patches, and unsafe/complex geometries.
    This is a *source-local native mapping* only; it must not modify source.
    """
    if (not isinstance(source, tuple) or len(source) != 2
            or not isinstance(source[0], dict) or not isinstance(source[1], bytes)
            or type(width_mm) not in (int, float)
            or width_mm != 0.5):
        raise ValueError("Unqualified Elegoo native seam corner mapping.")
    item, raw = source
    from .slicer_elegoo_combined import _elegoo_native_identity_placement
    if not _elegoo_native_identity_placement(item):
        raise ValueError("This native left-seam strategy requires upright, unscaled source geometry.")
    paint, face = snapmaker_seam_direction(item)
    if face != "left" or paint["version"] != 2:
        raise ValueError("Elegoo native corner strategy needs one painted left face.")
    triangles = list(_triangles(raw, inspected_format=inspect_stl(raw)["format"]))
    if not triangles or len(triangles) > 500_000:
        raise ValueError("Invalid native seam source geometry.")
    low = [min(vertex[k] for tri in triangles for vertex in tri) for k in range(3)]
    high = [max(vertex[k] for tri in triangles for vertex in tri) for k in range(3)]
    if not all(map(math.isfinite, low + high)) or high[0] - low[0] < 4:
        raise ValueError("Native left seam needs an upright printable wall.")
    origin = ((low[0]+high[0])/2, (low[1]+high[1])/2, low[2])
    local = [[tuple(float(point[k])-origin[k] for k in range(3))
              for point in triangle] for triangle in triangles]
    if paint["signature"] != _fingerprint(local):
        raise ValueError("Native painted seam source fingerprint changed.")
    requested = [p for region in paint["regions"] for p in region["patches"]]
    if not requested or any(
            abs(vertex[0] - (low[0]-origin[0])) > .0001
            for patch in requested for vertex in patch["polygon"]):
        raise ValueError("Native left seam must paint the actual outer left wall.")
    painted_points = [v for p in requested for v in p["polygon"]]
    z_min, z_max = (min(p[2] for p in painted_points),
                    max(p[2] for p in painted_points))
    if z_max-z_min < 8:
        raise ValueError("Native left seam patch has insufficient vertical coverage.")
    side_patches = []
    # Do not invent an additional mask at a corner not touched by the user's
    # original left-face painted region. The native strategy needs at least
    # one true adjacent outside wall in the source mesh.
    for y_side in (low[1]-origin[1], high[1]-origin[1]):
        if not any(abs(p[1]-y_side) <= 1e-4 for p in painted_points):
            continue
        added = 0
        for index, triangle in enumerate(local):
            if (not all(abs(p[1]-y_side) <= 1e-5 for p in triangle)
                    or not any(abs(p[0]-(low[0]-origin[0])) <= 1e-5
                               for p in triangle)
                    or max(p[0] for p in triangle) < (low[0]-origin[0]) + .51):
                continue
            polygon = [list(point) for point in triangle]
            polygon = _clip_scalar(
                polygon, 0, (low[0]-origin[0])+.5, above=False)
            polygon = _clip_scalar(polygon, 2, z_min, above=True)
            polygon = _clip_scalar(polygon, 2, z_max, above=False)
            if len(polygon) < 3 or _area_3d(polygon) <= 1e-5:
                continue
            side_patches.append({"face": index, "polygon": polygon})
            added += 1
        if added == 0:
            raise ValueError("Painted left seam reaches an unsupported native corner.")
    if not side_patches or len(side_patches) > 2048:
        raise ValueError("No independently verified adjacent native seam facet.")
    # Return a fresh item; leave the immutable user-requested source patch
    # intact for the *real* deposited G-code verification.
    original_regions = paint["regions"]
    cloned_regions = [
        {"slot": region["slot"],
         "patches": [{"face": p["face"],
                      "polygon": [point[:] for point in p["polygon"]]}
                     for p in region["patches"]]}
        for region in original_regions]
    ]
    if any(region["slot"] != 0 for region in cloned_regions):
        raise ValueError("Unsupported mixed native seam blockers.")
    cloned_regions[0]["patches"].extend(side_patches)
    edited = dict(item)
    edited["seam_paint"] = {
        "version": paint["version"], "signature": paint["signature"],
        "regions": cloned_regions}
    return edited, raw
