"""Authenticated Prusa 2.9.7 MMU T1 colour plus opposite T0 seam.

Reconstruct the exact full opposite seam wall from signed native 3MF.
Audit actual first T0 external positive-E motion per layer. Never infer
successful seam painting from a saved 3MF attribute or CLI exit alone.
"""
import io
import math
import zipfile
from defusedxml import ElementTree as SafeET
from .prusa_colour_gcode_audit import NS, WORD, _wall_regions
from .prusa_material_validation import MODEL, CONFIG, PAINT
from .runner import WorkerError

SEAM="{http://schemas.slic3r.org/3mf/2017/06}custom_seam"
HEADER="slic3rpe:SeamPaintingVersion"

def qualified_prusa_colour_seam(project):
    if not isinstance(project,bytes) or not 0<len(project)<=32*1024*1024:
        raise WorkerError("Invalid native Prusa painted seam archive.")
    from .prusa_semantic_view import semantic_view
    project=semantic_view(project,"seam")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as z:
            if (z.getinfo(MODEL).file_size>80*1024*1024 or
                    z.getinfo(CONFIG).file_size>65536):
                raise ValueError("Oversized native Prusa painted seam XML.")
            root=SafeET.fromstring(z.read(MODEL))
            cfg=SafeET.fromstring(z.read(CONFIG))
        headers=[n.get("name") for n in root.findall(NS+"metadata")]
        objects=root.findall("./"+NS+"resources/"+NS+"object")
        records=cfg.findall("./object")
        if len(objects)!=1 or len(records)!=1:
            raise ValueError("Expected a single painted model.")
        faces=objects[0].findall("./"+NS+"mesh/"+NS+"triangles/"+NS+"triangle")
        marked=[face for face in faces if SEAM in face.attrib]
        if HEADER not in headers and not marked:
            return False
        if (headers.count(HEADER)!=1 or not marked or
                len(records[0].findall("./volume"))!=1 or
                any(name not in ("slic3rpe:Version3mf","slic3rpe:MmPaintingVersion",HEADER)
                    for name in headers) or
                any(face.get(SEAM) not in (None,"4") for face in faces)):
            raise ValueError("Unqualified mixed native painted seam.")
        _wall_regions(project,1)
        vertices=[tuple(float(v.get(k)) for k in ("x","y","z"))
                  for v in objects[0].findall("./"+NS+"mesh/"+NS+"vertices/"+NS+"vertex")]
        if not vertices or any(not all(math.isfinite(n) and abs(n)<2000 for n in p)
                               for p in vertices):
            raise ValueError("Invalid seam source coordinates.")
        points=lambda face:tuple(vertices[int(face.get(k))] for k in ("v1","v2","v3"))
        painted=[p for face in faces if face.get(PAINT)=="8" for p in points(face)]
        seam=[p for face in marked for p in points(face)]
        if not painted or not seam:
            raise ValueError("Missing painted or seam facets.")
        pairs=[]
        for axis in (0,1):
            lo=min(p[axis] for p in vertices)
            hi=max(p[axis] for p in vertices)
            if hi-lo<=4:continue
            for front,back in ((lo,hi),(hi,lo)):
                if not all(abs(p[axis]-front)<.0001 for p in painted):continue
                if not all(abs(p[axis]-back)<.0001 for p in seam):continue
                back_faces=[f for f in faces if all(abs(p[axis]-back)<.0001
                                                  for p in points(f))]
                if len(back_faces)<2 or len(back_faces)!=len(marked):continue
                if any(f.get(SEAM)!="4" for f in back_faces):continue
                pairs.append((axis,back))
        if len(pairs)!=1:
            raise ValueError("Native T0 seam must cover the full opposite wall.")
        xs=[p[0] for p in seam];ys=[p[1] for p in seam];zs=[p[2] for p in seam]
        if max(zs)-min(zs)<4:raise ValueError("Seam wall too short.")
        return (min(xs)-.8,max(xs)+.8,min(ys)-.8,max(ys)+.8,
                min(zs)+.5,max(zs)-.5)
    except WorkerError:raise
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,
            OverflowError,OSError,zipfile.BadZipFile,SafeET.ParseError):
        raise WorkerError("Unqualified signed native Prusa colour/seam source.") from None

def audit_prusa_colour_seam_gcode(data,project,*,model_local=False):
    from .prusa_semantic_view import semantic_view
    project=semantic_view(project,"seam")
    box=qualified_prusa_colour_seam(project)
    if not box or not isinstance(data,bytes) or not 0<len(data)<=90*1024*1024:
        raise WorkerError("Invalid native Prusa colour/seam G-code.")
    footprint=None
    if model_local:
        try:
            with zipfile.ZipFile(io.BytesIO(project)) as archive:
                model=SafeET.fromstring(archive.read(MODEL))
            points=[(float(vertex.get("x")),float(vertex.get("y")))
                    for vertex in model.findall(
                        "./"+NS+"resources/"+NS+"object/"+NS+"mesh/"+
                        NS+"vertices/"+NS+"vertex")]
            if not points:
                raise ValueError("No model-local seam vertices.")
            footprint=(min(p[0] for p in points)-2,
                       max(p[0] for p in points)+2,
                       min(p[1] for p in points)-2,
                       max(p[1] for p in points)+2)
        except (OSError,ValueError,IndexError,TypeError,KeyError,
                zipfile.BadZipFile,SafeET.ParseError):
            raise WorkerError("Cannot isolate native model-local painted seam.") from None
    pos={"X":None,"Y":None,"Z":None}
    e=0.
    rel_e=rel_xyz=False
    role=""
    active=None
    captured=False
    sampled=matching=0
    for n,raw in enumerate(io.BytesIO(data)):
        if n>=2000000 or len(raw)>16384:
            raise WorkerError("Native colour/seam G-code exceeds audit budget.")
        try:line=raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise WorkerError("Invalid native seam G-code encoding.") from None
        if line==";LAYER_CHANGE":captured=False
        elif line.startswith(";TYPE:"):role=line.partition(":")[2].strip().lower()
        cmd=line.split(";",1)[0].strip()
        if not cmd:continue
        op=cmd.split(None,1)[0].upper()
        if op.startswith("T") and op[1:].isdigit():
            active=int(op[1:])
            if active not in (0,1) and not model_local:
                raise WorkerError("Unexpected native seam tool.")
            continue
        if op not in ("M82","M83","G90","G91","G92","G0","G00","G1","G01"):continue
        values={k.upper():float(value) for k,value in WORD.findall(cmd)}
        if any(not math.isfinite(value) or abs(value)>1e9 for value in values.values()):
            raise WorkerError("Invalid native seam G-code coordinate.")
        if op=="M82":rel_e=False
        elif op=="M83":rel_e=True
        elif op=="G90":rel_xyz=False
        elif op=="G91":rel_xyz=True
        elif op=="G92":
            e=values.get("E",e)
            for key in pos:
                if key in values:pos[key]=values[key]
        else:
            old=dict(pos)
            for key in pos:
                if key in values:
                    pos[key]=pos[key]+values[key] if rel_xyz and pos[key] is not None else (
                        None if rel_xyz else values[key])
            if "E" not in values:continue
            delta=values["E"] if rel_e else values["E"]-e
            e=e+values["E"] if rel_e else values["E"]
            if (model_local and active not in (0,1) and
                    op in ("G1","G01") and delta>1e-6 and
                    role=="external perimeter" and
                    all(n is not None for n in (*old.values(),*pos.values())) and
                    abs(old["X"]-pos["X"])+abs(old["Y"]-pos["Y"])>1e-7 and
                    footprint[0]<=old["X"]<=footprint[1] and
                    footprint[2]<=old["Y"]<=footprint[3] and
                    footprint[0]<=pos["X"]<=footprint[1] and
                    footprint[2]<=pos["Y"]<=footprint[3]):
                raise WorkerError(
                    "Other native tool deposited inside signed seam ModelPart: "+
                    repr({"tool":active,"before":old,"after":pos,
                          "footprint":footprint,"role":role}))
            if (not captured and active==0 and op in ("G1","G01") and
                    delta>1e-6 and role=="external perimeter" and
                    all(n is not None for n in (*old.values(),*pos.values())) and
                    abs(old["X"]-pos["X"])+abs(old["Y"]-pos["Y"])>1e-7):
                if (footprint is not None and
                        not (footprint[0]<=old["X"]<=footprint[1] and
                             footprint[2]<=old["Y"]<=footprint[3] and
                             footprint[0]<=pos["X"]<=footprint[1] and
                             footprint[2]<=pos["Y"]<=footprint[3])):
                    continue
                captured=True
                if box[4]<=pos["Z"]<=box[5]:
                    sampled+=1
                    if box[0]<=old["X"]<=box[1] and box[2]<=old["Y"]<=box[3]:
                        matching+=1
    if sampled<5 or matching<5 or matching<math.ceil(sampled*.75):
        raise WorkerError("Native Prusa T0 seam did not follow the selected source wall.")
    return {"sampled_layers":sampled,"matching_layers":matching,"offline_only":True}
