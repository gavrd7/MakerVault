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
                p = ((x-y)*.70710678, (x+y)*.40824829-z*.81649658,
                     -(x+y)*.57735027-z*.57735027)
                # Camera looks from negative X/Y and positive Z.
                p = (p[0], p[1], -(x+y)*.57735027+z*.57735027)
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


def prepared_plate_thumbnails(source_models, display_colours, bindings=None, *,
                              model_tools=None, paint_tools=None):
    """Use the same validated STL placement adapter as native preparation.

    Unsupported geometry-changing features return no image; a caller must
    preserve native imagery or explicitly select another fallback.
    """
    from .slicer_plate_3mf import _triangles, _transform
    from .slicer_mesh import inspect_stl
    from .slicer_gcode_thumbnails import _rgb
    rows=[]
    colours=[]
    total=0
    from .slicer_native_support_paint import native_combined_paint_triangles
    for index, (item, raw) in enumerate(source_models):
        if (item.get("modifier_volumes") or item.get("negative_volumes") or
                any((item.get(name) or {}).get(k)
                    for name in ("support_paint", "fuzzy_skin_paint")
                    for k in ("regions", "faces"))):
            # Native support structures, fuzzy topology, modifiers and CSG
            # cannot be fabricated from the original source triangles.
            return {}
        paint = item.get("colour_paint") or {}
        painted = any(paint.get(k) for k in ("regions", "faces"))
        if painted and (not isinstance(paint_tools, dict) or
                        not paint.get("regions")):
            return {}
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
        # The same audited facet splitter used to build native Prusa colour
        # projects supplies the true surface tessellation. This never
        # approximates an entire original face as one painted colour.
        if painted:
            signed = native_combined_paint_triangles(
                triangles, colour=paint, colour_tool_indices=paint_tools)
        else:
            signed = [(tri, {}) for tri in triangles]
        placed = [(tuple(mapped(p) for p in tri), tags) for tri, tags in signed]
        dz = float(item.get("z_mm", 0)) - min(
            p[2] for tri, _ in placed for p in tri)
        base_tool=(model_tools[index] if isinstance(model_tools,(tuple,list)) and
                   index<len(model_tools) else
                   0 if bindings is None else
                   bindings.get((item.get("material_slot") or {}).get("slot_id")))
        grouped = {}
        for tri, tags in placed:
            state = tags.get("paint_color")
            if state is None:
                tool = base_tool
            elif state == "4":
                tool = 0
            elif state == "8":
                tool = 1
            elif isinstance(state, str) and state.endswith("C"):
                try:
                    tool = int(state[:-1], 16) + 2
                except ValueError:
                    return {}
            else:
                return {}
            if type(tool) is not int or not 0 <= tool < len(display_colours):
                return {}
            grouped.setdefault(tool, []).append(
                tuple((x, y, z + dz) for x, y, z in tri))
        for tool, faces in grouped.items():
            rows.append(faces)
            colour = display_colours[tool]
            colours.append(_rgb(colour or item.get("color") or ""))
    return render_mesh_thumbnails(rows,colours)
