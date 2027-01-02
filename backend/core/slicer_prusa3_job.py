"""Reviewed Prusa 3 beta stock-only job admission and private execution.

This is deliberately separate from Prusa 2.x INI/project and print-dispatch
paths. The permanent release policy is still unset. No transformed plate,
physical tool assignment, or unsupported setting is silently dropped.
"""
import hashlib
import math
import re
from decimal import Decimal

from .slicer_prusa3_stock import (
    ENGINE, VERSION, BINARY_SHA256, SOURCE, decode_descriptor, source_scope,
    stock_job_request,
)

_PRESENTATION = {"plate_label", "project_name", "save_gcode_to_library", "workflow",
                 "process_overrides", "plate_objects", "plates", "active_plate_id",
                 "plate_volumes"}
_OBJECT_FIELDS = {"instance_id", "asset_id", "x_mm", "y_mm", "z_mm", "rotation_deg",
                  "rotation_xyz_deg", "scale_percent", "scale_xyz_percent", "color",
                  "display_color_override"}


def is_stock_job(job):
    return job.engine == ENGINE and job.engine_version == VERSION


def read_stock_reference(profile, owner_id, kind, name):
    if (not profile or profile.owner_id != owner_id or profile.engine != ENGINE
            or profile.engine_version != VERSION or profile.kind != kind
            or profile.name != name or profile.provenance != SOURCE):
        raise ValueError("Select matching Prusa 3 stock profiles.")
    asset = profile.file_asset
    if asset.owner_id != owner_id or not asset.file:
        raise ValueError("Prusa 3 stock reference is unavailable.")
    with asset.file.storage.open(asset.file.name, "rb") as stream:
        raw = stream.read(4097)
    chosen = decode_descriptor(raw)
    if (chosen["kind"] != kind or chosen["name"] != name
            or source_scope(chosen) != profile.source_scope
            or hashlib.sha256(raw).hexdigest() != profile.content_sha256):
        raise ValueError("Prusa 3 stock reference changed after import.")
    return chosen


def validate_stock_plate(settings, input_id):
    """Permit a native-arranged single unchanged STL; preserve all other drafts."""
    if not isinstance(settings, dict) or set(settings) - _PRESENTATION or settings.get("plate_volumes"):
        raise ValueError("Prusa 3 beta supports only one unchanged stock STL, without tool or volume settings.")
    if type(settings.get("save_gcode_to_library", False)) is not bool:
        raise ValueError("Invalid G-code library preference.")
    workflow = settings.get("workflow", "interactive")
    if workflow not in ("setup", "quick", "interactive"):
        raise ValueError("Invalid Prusa 3 slicing workflow.")
    rows = settings.get("plate_objects")
    project = settings.get("plates")
    if rows is None and project is None and not settings.get("active_plate_id"):
        if workflow in ("setup", "quick"):
            return  # Native default arrange, with no saved placement to lose.
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("Prusa 3 beta requires one unchanged STL.")
    item = rows[0]
    if set(item) - _OBJECT_FIELDS or str(item.get("asset_id")) != str(input_id):
        raise ValueError("Prusa 3 beta does not support modified or mapped model objects.")
    def exact(value, expected):
        return type(value) in (int,float) and math.isfinite(value) and value == expected
    if (not all(exact(item.get(key, 0), 0) for key in ("x_mm","y_mm","z_mm","rotation_deg"))
            or not exact(item.get("scale_percent",100),100)
            or not isinstance(item.get("rotation_xyz_deg",[0,0]),list)
            or len(item.get("rotation_xyz_deg",[0,0])) != 2
            or not all(exact(v,0) for v in item.get("rotation_xyz_deg",[0,0]))
            or not isinstance(item.get("scale_xyz_percent",[100,100,100]),list)
            or len(item.get("scale_xyz_percent",[100,100,100])) != 3
            or not all(exact(v,100) for v in item.get("scale_xyz_percent",[100,100,100]))):
        raise ValueError("Prusa 3 beta requires the unscaled model at the centre of the bed.")
    if project is not None:
        if not isinstance(project,list) or len(project)!=1 or not isinstance(project[0],dict):
            raise ValueError("Prusa 3 beta does not yet support multi-plate projects.")
        plate=project[0]
        if (set(plate)-{"id","name","objects","volumes"} or plate.get("volumes")
                or plate.get("id") != settings.get("active_plate_id")
                or plate.get("objects") != rows):
            raise ValueError("Prusa 3 active stock plate does not match the saved model.")


def validate_stock_job(job, installed):
    from .slicer_engines import validate_engine_selection
    if not is_stock_job(job) or job.output_asset_id or job.plate != "default":
        raise ValueError("Invalid Prusa 3 stock job.")
    validate_engine_selection(ENGINE, VERSION, installed)
    if installed[ENGINE].get("binary_sha256") != BINARY_SHA256:
        raise ValueError("The selected Prusa 3 runtime is not the reviewed binary.")
    if (not job.printer.is_active or job.printer.owner_id != job.owner_id
            or job.input_asset.owner_id != job.owner_id or job.input_asset.category != "mesh"
            or (job.spool_id and job.spool.owner_id != job.owner_id)):
        raise ValueError("Prusa 3 job sources are no longer available.")
    if Decimal(str(job.nozzle_mm)) != Decimal("0.4"):
        raise ValueError("This Prusa 3 beta is qualified only for stock 0.4 mm profiles.")
    settings = job.settings or {}
    validate_stock_plate(settings,job.input_asset_id)
    refs = {kind:read_stock_reference(getattr(job,f"{kind}_profile"),job.owner_id,
                kind,getattr(job,f"{kind}_preset"))
            for kind in ("printer","filament","process")}
    return stock_job_request(refs["printer"],refs["filament"],refs["process"],
                             settings.get("process_overrides",{}))


_WORD = re.compile(r"(?:^|\s)([XYZE])\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)",re.I)


def audit_centred_stock_walls(data, size, bed):
    """Cross-check native model wall extents, not purge or skirt movements."""
    if not isinstance(data,bytes) or not 0 < len(data) <= 64*1024*1024:
        raise ValueError("Invalid Prusa 3 output.")
    lower=[math.inf]*2
    upper=[-math.inf]*2
    x=y=None
    e=0.
    relative=False
    relative_xy=False
    external=False
    count=0
    for i,line in enumerate(data.decode("utf-8").splitlines()):
        if i>=2_000_000 or len(line)>16384:
            raise ValueError("Prusa 3 placement audit exceeds limits.")
        if line.startswith(";TYPE:"):
            external=line.strip()==";TYPE:External perimeter"
        command=line.split(";",1)[0].strip()
        if not command:
            continue
        op=command.split(None,1)[0].upper()
        words={k.upper():float(v) for k,v in _WORD.findall(command)}
        if any(not math.isfinite(v) or abs(v)>1e9 for v in words.values()):
            raise ValueError("Invalid Prusa 3 motion coordinates.")
        if op=="M82": relative=False
        elif op=="M83": relative=True
        elif op=="G90": relative_xy=False
        elif op=="G91": relative_xy=True
        elif op=="G92":
            if "X" in words or "Y" in words:
                raise ValueError("Prusa 3 output uses an unsupported coordinate reset.")
            e=words.get("E",e)
        elif op in ("G0","G00","G1","G01","G2","G02","G3","G03"):
            if relative_xy and ("X" in words or "Y" in words):
                raise ValueError("Prusa 3 output uses unqualified relative XY motion.")
            previous=(x,y)
            x,y=words.get("X",x),words.get("Y",y)
            if "E" not in words: continue
            delta=words["E"] if relative else words["E"]-e
            e=e+words["E"] if relative else words["E"]
            if not external or delta<=1e-5 or not ("X" in words or "Y" in words):
                continue
            if op in ("G2","G02","G3","G03") or None in (*previous,x,y):
                raise ValueError("Prusa 3 output has unqualified model-wall motion.")
            count+=1
            for axis,value in enumerate((x,y)):
                lower[axis]=min(lower[axis],previous[axis],value)
                upper[axis]=max(upper[axis],previous[axis],value)
    if count<4:
        raise ValueError("Prusa 3 output lacks audited model wall placement.")
    for dim in range(2):
        # Native wall centreline is inside the model envelope by about 0.2mm.
        # Fail closed rather than silently approve shifted, scaled or rotated
        # models when the new native arrangement differs from the editor.
        expected_lo=(bed[dim]-size[dim])/2
        expected_hi=(bed[dim]+size[dim])/2
        if abs(lower[dim]-expected_lo)>1.25 or abs(upper[dim]-expected_hi)>1.25:
            raise ValueError("Prusa 3 native wall placement does not match the centred model.")


def execute_stock_job(job, installed):
    from .slicer_execution import _read_owned_file
    from .slicer_resource_budget import input_model_budget
    from .slicer_mesh import inspect_stl
    from .slicer_worker_client import read_prusa3_stock_profiles, run_remote_prusa3_stock_job
    from .slicer_output import store_generated_gcode
    request=validate_stock_job(job, installed)
    catalogue=read_prusa3_stock_profiles(request["printer"])
    row=next((r for r in catalogue["processes"] if r["name"]==request["process"]),None)
    if (not row or request["tool"] not in row["tools"] or request["material"] not in row["materials"]):
        raise ValueError("The selected Prusa 3 stock profiles are not compatible.")
    bed=catalogue["bed_size_mm"]
    model=_read_owned_file(job.input_asset,job.owner_id,input_model_budget(),"Model")
    if job.input_asset.sha256 and hashlib.sha256(model).hexdigest()!=job.input_asset.sha256:
        raise ValueError("Prusa 3 source model changed since import.")
    size=inspect_stl(model)["size_mm"]
    if any(not 0 < d <= b for d,b in zip(size,bed)):
        raise ValueError("The stock model exceeds the native Prusa 3 bed.")
    output=run_remote_prusa3_stock_job(job.pk,model,request)
    audit_centred_stock_walls(output,size,bed)
    return store_generated_gcode(job.pk,output)
