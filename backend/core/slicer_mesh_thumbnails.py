"""Engine-neutral, headless solid mesh thumbnails for ordinary prepared plates.

Render actual triangles with a per-pixel depth buffer. No browser, GL context,
G-code moves or infill are needed. Native negative/painted projects must be
handled by an evaluated geometry provider, not silently drawn unmodified.
"""
from array import array
from io import BytesIO
import math

from PIL import Image

MAX_FACES = 600_000
MAX_PIXEL_TESTS = 30_000_000


def render_mesh_thumbnails(rows, colours, *, sizes=(96, 300)):
    """Rows are (triangle iterable, RGB tuple); return size -> PNG."""
    faces = []
    lo = [math.inf, math.inf]
    hi = [-math.inf, -math.inf]
    for triangles, rgb in zip(rows, colours, strict=True):
        for tri in triangles:
            if len(faces) >= MAX_FACES:
                raise ValueError("Thumbnail geometry budget exceeded")
            a, b, c = tri
            u = [b[i]-a[i] for i in range(3)]
            v = [c[i]-a[i] for i in range(3)]
            normal = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
            norm = math.hypot(*normal)
            if norm < 1e-12:
                continue
            # Two-sided lighting also accommodates imperfect STL winding.
            light = .43 + .57 * abs(sum(n*l for n,l in zip(normal, (-.36,-.48,.8)))/norm)
            colour = bytes((*[round(x*light) for x in rgb], 255))
            points = []
            for x,y,z in tri:
                # Orthographic camera from negative X/Y and positive Z.
                p = ((x-y)*.70710678, (x+y)*.40824829-z*.81649658,
                     (x+y+z)*.57735027)
                if not all(math.isfinite(k) for k in p):
                    raise ValueError("Non-finite thumbnail geometry")
                for i in range(2):
                    lo[i] = min(lo[i],p[i])
                    hi[i] = max(hi[i],p[i])
                points.append(p)
            faces.append((points, colour))
    if not faces:
        return {}
    # Render once at twice the largest resolution and downsample.
    n = max(sizes)*2
    scale = n*.84/max(hi[0]-lo[0],hi[1]-lo[1],1e-6)
    centre = [(lo[i]+hi[i])/2 for i in range(2)]
    depth = array("f", [float("-inf")])*(n*n)
    rgba = bytearray(n*n*4)
    work = 0
    for points, colour in faces:
        a,b,c = [(n/2+(x-centre[0])*scale,n/2+(y-centre[1])*scale,z)
                 for x,y,z in points]
        ux,uy = b[0]-a[0],b[1]-a[1]
        vx,vy = c[0]-a[0],c[1]-a[1]
        det = ux*vy-uy*vx
        if abs(det)<1e-10:
            continue
        x0=max(0,math.floor(min(a[0],b[0],c[0])))
        x1=min(n,math.ceil(max(a[0],b[0],c[0]))+1)
        y0=max(0,math.floor(min(a[1],b[1],c[1])))
        y1=min(n,math.ceil(max(a[1],b[1],c[1]))+1)
        work += (x1-x0)*(y1-y0)
        if work>MAX_PIXEL_TESTS:
            raise ValueError("Thumbnail raster budget exceeded")
        for y in range(y0,y1):
            dy=y+.5-a[1]
            for x in range(x0,x1):
                dx=x+.5-a[0]
                t=(dx*vy-dy*vx)/det
                s=(ux*dy-uy*dx)/det
                if t< -1e-8 or s< -1e-8 or t+s>1+1e-8:
                    continue
                z=a[2]+t*(b[2]-a[2])+s*(c[2]-a[2])
                i=y*n+x
                if z>depth[i]:
                    depth[i]=z
                    rgba[i*4:i*4+4]=colour
    image=Image.frombytes("RGBA",(n,n),bytes(rgba))
    result={}
    for size in sizes:
        out=BytesIO()
        image.resize((size,size),Image.Resampling.LANCZOS).save(out,format="PNG")
        result[size]=out.getvalue()
    return result


def _patch_lies_on_face(polygon, face):
    """Do not let malformed paint polygons cover holes or adjacent faces."""
    a, b, c = face
    u = tuple(b[i] - a[i] for i in range(3))
    v = tuple(c[i] - a[i] for i in range(3))
    uu = sum(x*x for x in u)
    uv = sum(x*y for x, y in zip(u, v))
    vv = sum(x*x for x in v)
    denominator = uu*vv - uv*uv
    if denominator <= 1e-18:
        return False
    for point in polygon:
        w = tuple(point[i]-a[i] for i in range(3))
        wu = sum(x*y for x, y in zip(w,u))
        wv = sum(x*y for x, y in zip(w,v))
        beta = (wu*vv - wv*uv)/denominator
        gamma = (wv*uu - wu*uv)/denominator
        projected = tuple(a[i]+beta*u[i]+gamma*v[i] for i in range(3))
        if (min(beta, gamma, 1-beta-gamma) < -0.002
                or math.dist(projected, point) > 0.02):
            return False
    return True


def _negative_primitive_faces(volume, transform, *, parent_dz=0.0):
    """Use the exact source primitive and placement convention of native 3MF."""
    from .slicer_modifier_3mf import _primitive_geometry
    from .slicer_plate_3mf import _transform
    verts, faces = _primitive_geometry(volume)
    if volume.get("coordinate_space") == "world":
        pose = {
            "x_mm": volume["x_mm"], "y_mm": volume["y_mm"],
            "z_mm": volume["z_mm"],
            "rotation_deg": volume["rotation_xyz_deg"][2],
            "rotation_xyz_deg": volume["rotation_xyz_deg"][:2],
            "scale_xyz_percent": volume["scale_xyz_percent"],
        }
        matrix = [float(x) for x in _transform(pose, 0, 0).split()]
        offset = (0, 0, 0)
        dz = 0.0
    else:
        matrix = transform
        offset = (volume["x_mm"], volume["y_mm"], volume["z_mm"])
        dz = parent_dz
    result = []
    for p in verts:
        local = [p[i] + offset[i] for i in range(3)]
        result.append(tuple(sum(matrix[axis+3*i]*local[i] for i in range(3))
                            + matrix[9+axis] + (dz if axis == 2 else 0)
                            for axis in range(3)))
    return [tuple(result[v] for v in face) for face in faces]


def prepared_plate_thumbnails(source_models, display_colours, bindings=None, *,
                              plate_volumes=None, model_tools=None, paint_tools=None):
    """Use the same validated STL placement adapter as native preparation.

    Unsupported geometry-changing features return no image; a caller must
    preserve native imagery or explicitly select another fallback.
    """
    from .slicer_plate_3mf import _triangles, _transform
    from .slicer_mesh import inspect_stl
    from .slicer_gcode_thumbnails import _rgb
    rows = []
    colours = []
    models = []
    model_colours = []
    painted = []
    cutters = []
    world_ids = set()
    total = 0
    for model_index, (item, raw) in enumerate(source_models):
        info=inspect_stl(raw)
        total+=info["triangles"]
        if total>MAX_FACES:
            return {}
        triangles=list(_triangles(raw,inspected_format=info["format"]))
        if not triangles:
            return {}
        lo=[min(p[i] for tri in triangles for p in tri) for i in range(3)]
        hi=[max(p[i] for tri in triangles for p in tri) for i in range(3)]
        pivot=((lo[0]+hi[0])/2,(lo[1]+hi[1])/2,lo[2])
        matrix=list(map(float,_transform(item,0,0).split()))
        def mapped(p):
            x,y,z=(p[i]-pivot[i] for i in range(3))
            return tuple(matrix[i]*x+matrix[i+3]*y+matrix[i+6]*z+matrix[i+9] for i in range(3))
        placed=[tuple(mapped(p) for p in tri) for tri in triangles]
        dz=float(item.get("z_mm",0))-min(p[2] for tri in placed for p in tri)
        model_triangles = [tuple((x,y,z+dz) for x,y,z in tri) for tri in placed]
        rows.append(model_triangles)
        models.append(model_triangles)
        model_index = len(models)-1
        for volume in item.get("modifier_volumes") or []:
            if volume.get("kind") != "negative":
                continue
            if volume.get("coordinate_space") == "world":
                if volume["id"] in world_ids:
                    continue
                world_ids.add(volume["id"])
                scope = None
            else:
                scope = model_index
            cutters.append((_negative_primitive_faces(volume, matrix, parent_dz=dz), scope))
        tool=(model_tools[model_index] if isinstance(model_tools,(tuple,list))
              and model_index<len(model_tools) else
              0 if bindings is None else
              bindings.get((item.get("material_slot") or {}).get("slot_id")))
        if model_tools is not None and (type(tool) is not int or
                not 0<=tool<len(display_colours)):
            return {}
        colour=display_colours[tool] if type(tool) is int and 0<=tool<len(display_colours) else None
        colours.append(_rgb(colour or item.get("color") or ""))
        model_colours.append(colours[-1])
        # Painted patch polygons are authored in the source mesh coordinate
        # frame. Render exact painted triangles, not whole source faces.
        paint = item.get("colour_paint") or {}
        if paint.get("regions"):
            from .slicer_colour_painting import validate_colour_paint
            paint = validate_colour_paint(paint)
            if paint["version"] != 2 or int(paint["signature"].split(":")[0]) != len(triangles):
                return {}
            for region in paint["regions"]:
                swatch = paint["palette"][region["slot"]]
                painted_tool = (paint_tools.get(region["slot"]) if
                                isinstance(paint_tools,dict) else
                                bindings.get(swatch.get("slot_id"))
                                if bindings is not None else None)
                if paint_tools is not None and (type(painted_tool) is not int
                        or not 0<=painted_tool<len(display_colours)):
                    return {}
                painted_colour = (display_colours[painted_tool]
                                  if type(painted_tool) is int
                                  and 0<=painted_tool<len(display_colours) else None)
                painted_colour = _rgb(painted_colour or swatch["color"])
                overlays = []
                for patch in region["patches"]:
                    face_id = patch["face"]
                    if face_id >= len(triangles):
                        return {}
                    polygon = patch["polygon"]
                    if not _patch_lies_on_face(polygon, triangles[face_id]):
                        return {}
                    # A small camera-facing offset avoids z-fighting with the
                    # underlying surface without filling empty geometry.
                    origin = polygon[0]
                    for i in range(1, len(polygon)-1):
                        piece = (origin, polygon[i], polygon[i+1])
                        overlays.append(tuple((x,y,z+dz+0.0005)
                                              for x,y,z in (mapped(p) for p in piece)))
                if len(overlays) + sum(len(row) for row in rows) > MAX_FACES:
                    return {}
                rows.append(overlays)
                colours.append(painted_colour)
                painted.append((overlays, model_index, painted_colour))
        elif paint.get("faces"):
            # Legacy whole-face painted data cannot describe split patches.
            # Do not silently drop its paint assignments.
            return {}
    for volume in plate_volumes or []:
        if volume.get("kind") != "negative" or volume.get("id") in world_ids:
            continue
        if volume.get("coordinate_space") != "world":
            return {}
        world_ids.add(volume["id"])
        cutters.append((_negative_primitive_faces(volume, None), None))
    if cutters:
        from .slicer_mesh_boolean_thumbnails import render_boolean_mesh_thumbnails
        return render_boolean_mesh_thumbnails(models, model_colours, cutters, painted)
    return render_mesh_thumbnails(rows, colours)
