"""Bounded orthographic CSG thumbnail rasterisation for native negative volumes.

Each ray orders mesh and cutter surface crossings. Printable surfaces exist
where at least one model is inside AND no applicable negative cutter is inside.
This computes the visible boundary of a boolean difference at image resolution
without changing the actual slicer geometry, printer commands, or native binaries.
Fail closed for excessive work rather than drawing a misleading uncut model.
"""
from array import array
from io import BytesIO
import math

from PIL import Image

MAX_FACES = 650_000
MAX_RASTER_TESTS = 30_000_000
MAX_HITS = 3_000_000


def _point(x, y, z):
    return ((x-y)*.7071067811865476,
            (x+y)*.4082482904638631-z*.8164965809277261,
            (x+y+z)*.5773502691896258)


def render_boolean_mesh_thumbnails(models, colours, cutters, paint_layers=(),
                                   sizes=(96, 300)):
    """Render closed model meshes minus closed negative primitives.

    models: sequence of triangle iterables (one per printable model).
    cutters: (triangles, model_id_or_None) pairs; None affects whole plate.
    paint_layers: (triangles, model_id, RGB) overlays on existing model faces.
    A degraded/nonclosed source must not produce a fabricated solid image.
    """
    if (not models or not cutters or len(models) != len(colours)
            or any(not 0 < n <= 1024 for n in sizes)):
        return {}
    faces = []
    low = [math.inf, math.inf]
    high = [-math.inf, -math.inf]
    total = 0
    def append(tris, category, identity, colour):
        nonlocal total
        for tri in tris:
            total += 1
            if total > MAX_FACES:
                raise ValueError("CSG thumbnail face budget exceeded")
            a, b, c = tri
            u = tuple(b[i]-a[i] for i in range(3))
            v = tuple(c[i]-a[i] for i in range(3))
            normal = (u[1]*v[2]-u[2]*v[1],
                      u[2]*v[0]-u[0]*v[2],
                      u[0]*v[1]-u[1]*v[0])
            length = math.hypot(*normal)
            if length < 1e-12:
                continue
            light = max(.38, min(1., .48 + .52 * abs(
                sum(normal[i]*(-.36,-.48,.8)[i] for i in range(3))/length)))
            projected = [_point(*p) for p in tri]
            if not all(math.isfinite(v) for p in projected for v in p):
                raise ValueError("Nonfinite CSG triangle")
            if category == 0:
                for p in projected:
                    for axis in (0, 1):
                        low[axis] = min(low[axis], p[axis])
                        high[axis] = max(high[axis], p[axis])
            faces.append((projected, category, identity, colour, light))
    for index, triangles in enumerate(models):
        append(triangles, 0, index, colours[index])
    if not all(math.isfinite(x) for x in low+high):
        return {}
    scopes = []
    for triangles, scope in cutters:
        if scope is not None and (type(scope) is not int or
                                   not 0 <= scope < len(models)):
            raise ValueError("Invalid negative-volume model scope")
        scopes.append(scope)
        append(triangles, 1, len(scopes)-1, (0,0,0))
    for triangles, index, colour in paint_layers:
        if type(index) is not int or not 0 <= index < len(models):
            raise ValueError("Invalid paint model index")
        append(triangles, 2, index, colour)

    n = max(sizes)*2
    factor = n*.84/max(high[0]-low[0],high[1]-low[1],.001)
    centre = [(low[i]+high[i])/2 for i in range(2)]
    events = [None]*(n*n)
    pixels = bytearray(n*n*4)
    tests = hits_count = 0
    for tri, category, identity, rgb, light in faces:
        a, b, c = [(n/2+(p[0]-centre[0])*factor,
                    n/2+(p[1]-centre[1])*factor, p[2]) for p in tri]
        ux,uy = b[0]-a[0], b[1]-a[1]
        vx,vy = c[0]-a[0], c[1]-a[1]
        det = ux*vy-uy*vx
        if abs(det) < 1e-9:
            continue
        x0=max(0, math.floor(min(a[0],b[0],c[0])))
        x1=min(n, math.ceil(max(a[0],b[0],c[0]))+1)
        y0=max(0, math.floor(min(a[1],b[1],c[1])))
        y1=min(n, math.ceil(max(a[1],b[1],c[1]))+1)
        tests += (x1-x0)*(y1-y0)
        if tests > MAX_RASTER_TESTS:
            raise ValueError("CSG thumbnail raster budget exceeded")
        for y in range(y0,y1):
            dy=y+.5-a[1]
            for x in range(x0,x1):
                dx=x+.5-a[0]
                t=(dx*vy-dy*vx)/det
                s=(ux*dy-uy*dx)/det
                if min(t,s,1-t-s) < -1e-8:
                    continue
                depth=a[2]+t*(b[2]-a[2])+s*(c[2]-a[2])
                cell=y*n+x
                if events[cell] is None:
                    events[cell]=[]
                events[cell].append((depth,category,identity,rgb,light))
                hits_count += 1
                if hits_count > MAX_HITS:
                    raise ValueError("CSG thumbnail ray budget exceeded")

    # The first camera-facing printable boundary must come from a complete
    # closed mesh, not an arbitrary visible slice of triangle soup.
    incomplete = populated = 0
    for cell, hits in enumerate(events):
        if not hits:
            continue
        hits.sort(key=lambda e: -e[0])
        # A ray passing exactly through the diagonal shared by two STL
        # triangles hits the same physical surface twice. Treat these as
        # ONE boundary crossing; otherwise parity would create fake holes.
        unique = []
        last_depth = {}
        for event in hits:
            depth, category, identity, _, _ = event
            key = (category, identity)
            previous = last_depth.get(key)
            if previous is not None and abs(previous-depth) < 1e-6:
                continue
            unique.append(event)
            last_depth[key] = depth
        hits = unique
        models_inside = set()
        cutters_inside = set()
        paints = [h for h in hits if h[1] == 2]
        chosen = None
        for depth, category, identity, rgb, light in hits:
            if category == 2:
                continue
            before = next((m for m in models_inside
                           if not any(scope is None or scope == m
                                      for cut in cutters_inside
                                      for scope in (scopes[cut],))), None)
            if category == 0:
                if identity in models_inside:
                    models_inside.remove(identity)
                else:
                    models_inside.add(identity)
            else:
                if identity in cutters_inside:
                    cutters_inside.remove(identity)
                else:
                    cutters_inside.add(identity)
            visible = next((m for m in sorted(models_inside)
                            if not any(scopes[cut] is None or scopes[cut] == m
                                       for cut in cutters_inside)), None)
            if before is None and visible is not None and chosen is None:
                base = colours[visible]
                # Paint only where its source triangle is still a visible,
                # uncut boundary. Cutter walls inherit their model's colour.
                if category == 0:
                    for pd, pc, mi, swatch, pl in paints:
                        if mi == visible and abs(pd-depth) < .005:
                            base = swatch
                            light = pl
                            break
                chosen = (*[max(0,min(255,round(c*light))) for c in base],255)
        if models_inside or cutters_inside:
            incomplete += 1
        populated += 1
        if chosen:
            pixels[cell*4:cell*4+4] = bytes(chosen)
    # Open/non-manifold geometry can have odd intersections; in that case do
    # not manufacture boolean surfaces that may cover real holes.
    if populated and incomplete > max(20, populated//100):
        return {}
    image = Image.frombytes("RGBA",(n,n),bytes(pixels))
    output = {}
    for size in sizes:
        data = BytesIO()
        image.resize((size,size),Image.Resampling.LANCZOS).save(data,format="PNG")
        output[size] = data.getvalue()
    return output
