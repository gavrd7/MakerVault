"""Signed native Prusa MMU colour + manual support-enforcer adapter.

This only interprets the existing MakerVault 3MF paint attributes. It does
not create geometry, rebuild PrusaSlicer, or authorize printer submission.
"""
import io
import math
import zipfile
from defusedxml import ElementTree as SafeET
from .prusa_colour_gcode_audit import NS, WORD, _wall_regions
from .prusa_material_validation import MODEL, CONFIG, PAINT
from .runner import WorkerError

SUPPORT = "{http://schemas.slic3r.org/3mf/2017/06}custom_supports"
HEADER = "slic3rpe:FdmSupportsPaintingVersion"


def qualified_prusa_colour_support(project):
    """Return one independently sourced downward support footprint, or False."""
    if not isinstance(project, bytes) or not 0 < len(project) <= 32*1024*1024:
        raise WorkerError("Invalid Prusa colour/support source.")
    from .prusa_semantic_view import semantic_view
    project=semantic_view(project,"support")
    # A non-support contract is not a support candidate. Its original
    # material validator remains responsible for rejecting malformed source.
    # This also preserves the existing test-only independent colour auditor
    # contracts that pass opaque fixture bytes to mocked material admission.
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as z:
            model_bytes=z.read(MODEL)
            config_bytes=z.read(CONFIG)
    except (OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile):
        return False
    try:
        root=SafeET.fromstring(model_bytes)
        config=SafeET.fromstring(config_bytes)
        headers=[node.get("name") for node in root.findall(NS+"metadata")]
        objs=root.findall("./"+NS+"resources/"+NS+"object")
        records=config.findall("./object")
        if len(objs)!=1 or len(records)!=1:
            raise ValueError("Expected exactly one native ModelPart")
        faces=objs[0].findall("./"+NS+"mesh/"+NS+"triangles/"+NS+"triangle")
        version=HEADER in headers
        present=any(SUPPORT in face.attrib for face in faces)
        if not version and not present:
            return False
        support_headers=[node for node in root.findall(NS+"metadata")
                         if node.get("name")==HEADER]
        if (len(support_headers)!=1 or
                support_headers[0].attrib!={"name":HEADER} or
                support_headers[0].text!="2" or
                set(headers)-{"slic3rpe:Version3mf",
                              "slic3rpe:MmPaintingVersion",HEADER} or
                not present or len(faces)<4 or
                len(records[0].findall("./volume"))!=1):
            raise ValueError("Unsupported native colour/support composition")
        volumes=records[0].findall("./volume")
        if (volumes[0].get("firstid")!="0" or
                volumes[0].get("lastid")!=str(len(faces)-1)):
            raise ValueError("Support must target printable ModelPart")
        vertices=[tuple(float(v.get(k)) for k in ("x","y","z"))
                  for v in objs[0].findall(
                      "./"+NS+"mesh/"+NS+"vertices/"+NS+"vertex")]
        if (not 4<=len(vertices)<=1_500_000 or
                any(not all(math.isfinite(n) and abs(n)<2000 for n in p)
                    for p in vertices)):
            raise ValueError("Invalid painted support geometry")
        support=[]
        for face in faces:
            if any(key not in {"v1","v2","v3",PAINT,SUPPORT}
                   for key in face.attrib):
                raise ValueError("Unexpected native paint channel")
            if face.get(PAINT) not in (None,"8") or face.get(SUPPORT) not in (None,"4"):
                raise ValueError("Unsupported native tool or support state")
            if face.get(PAINT) and face.get(SUPPORT):
                raise ValueError("Colour and support cannot claim the same face")
            if face.get(SUPPORT)!="4":
                continue
            pts=[vertices[int(face.get(k))] for k in ("v1","v2","v3")]
            a,b,c=pts
            signed=((b[0]-a[0])*(c[1]-a[1])-
                    (b[1]-a[1])*(c[0]-a[0]))
            if signed>=-0.01 or max(p[2] for p in pts)<2:
                raise ValueError("Support enforcer is not a downward underside")
            support.extend(pts)
        if len(support)<3:
            raise ValueError("Missing downward painted support")
        # The existing native full-wall colour auditor is the sole material
        # admission route. Reuse it rather than treating T1 mentions as proof.
        _wall_regions(project,1)
        xs=[p[0] for p in support]
        ys=[p[1] for p in support]
        zs=[p[2] for p in support]
        if max(xs)-min(xs)<1 or max(ys)-min(ys)<1:
            raise ValueError("Support enforcer has insufficient footprint")
        return (min(xs)-1.5,max(xs)+1.5,min(ys)-1.5,max(ys)+1.5,
                max(zs)+.5)
    except WorkerError:
        raise
    except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError,
            AttributeError,zipfile.BadZipFile,SafeET.ParseError):
        raise WorkerError("Unqualified signed Prusa colour/support source.") from None


def audit_prusa_colour_support_gcode(data,project,*,model_local=False,
                                     allowed_tools=None):
    from .prusa_semantic_view import semantic_view
    project=semantic_view(project,"support")
    """Require actual moving support E in the signed downward 3MF footprint."""
    box=qualified_prusa_colour_support(project)
    if not box or not isinstance(data,bytes) or not 0<len(data)<=90*1024*1024:
        raise WorkerError("Unqualified Prusa colour/support G-code.")
    x=y=z=None
    e=0.
    relative_e=relative_xyz=False
    role=""
    tool=None
    # The enforcer selects where supports are generated, not which native
    # filament prints them. Prusa may use another selected MMU material for
    # support paths on a mixed plate. Palette selection is verified by the
    # full material auditor; retain a strict tool allowlist here too.
    if model_local:
        if (not isinstance(allowed_tools,(tuple,list)) or not allowed_tools or
                any(type(t) is not int or not 0<=t<=7 for t in allowed_tools) or
                0 not in allowed_tools or 1 not in allowed_tools or
                len(set(allowed_tools))!=len(allowed_tools)):
            raise WorkerError("Missing signed Prusa material tools for model-local support.")
        selected=set(allowed_tools)
    else:
        selected={0,1}
    hits=0
    layers=set()
    for index,raw in enumerate(io.BytesIO(data)):
        if index>=2_000_000 or len(raw)>16384:
            raise WorkerError("Prusa support G-code exceeds audit budget.")
        try:
            line=raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise WorkerError("Prusa support G-code is not UTF-8.") from None
        if line.startswith(";TYPE:"):
            role=line.partition(":")[2].strip().lower()
        cmd=line.split(";",1)[0].strip()
        if not cmd:
            continue
        op=cmd.split(None,1)[0].upper()
        if op.startswith("T") and op[1:].isdigit():
            tool=int(op[1:])
            if tool not in selected:
                raise WorkerError("Unexpected Prusa support material tool.")
            continue
        if op not in ("M82","M83","G90","G91","G92",
                      "G0","G00","G1","G01"):
            continue
        values={key.upper():float(value) for key,value in WORD.findall(cmd)}
        if any(not math.isfinite(value) or abs(value)>1e9
               for value in values.values()):
            raise WorkerError("Invalid Prusa support motion.")
        if op=="M82":
            relative_e=False
        elif op=="M83":
            relative_e=True
        elif op=="G90":
            relative_xyz=False
        elif op=="G91":
            relative_xyz=True
        elif op=="G92":
            e=values.get("E",e)
            x,y,z=(values.get(k,old) for k,old in
                   zip("XYZ",(x,y,z)))
        else:
            old_x,old_y=x,y
            if relative_xyz:
                x=x+values["X"] if x is not None and "X" in values else x
                y=y+values["Y"] if y is not None and "Y" in values else y
            else:
                x=values.get("X",x)
                y=values.get("Y",y)
            z=values.get("Z",z)
            if "E" not in values:
                continue
            delta=values["E"] if relative_e else values["E"]-e
            e=e+values["E"] if relative_e else values["E"]
            if (op not in ("G1","G01") or delta<=1e-6
                    or role not in ("support material","support material interface")
                    or None in (x,y,z,old_x,old_y)
                    or math.hypot(x-old_x,y-old_y)<=1e-6):
                continue
            midx=(x+old_x)/2
            midy=(y+old_y)/2
            if (box[0]<=midx<=box[1] and box[2]<=midy<=box[3]
                    and .3<z<=box[4]):
                hits+=1
                layers.add(round(z,2))
    if hits<25 or len(layers)<3:
        raise WorkerError("Native Prusa colour/support lacks signed moving support deposition.")
    return {"support_moves":hits,"support_layers":len(layers),"offline_only":True}
