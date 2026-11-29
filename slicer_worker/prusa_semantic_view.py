"""Read-only semantic paint views of a signed native Prusa 3MF.

The genuine source sent to PrusaSlicer is never rewritten here. Channel
specific audit functions can validate simultaneous colour, seam, support
and fuzzy paint independently against the exact same resulting G-code.
No channel is silently removed from the actual slicer input.
"""
import io
import zipfile
from xml.etree import ElementTree as ET
from defusedxml import ElementTree as SafeET

from .runner import WorkerError

MODEL="3D/3dmodel.model"
CORE="{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
NATIVE="{http://schemas.slic3r.org/3mf/2017/06}"
CHANNELS={
    "support":("slic3rpe:FdmSupportsPaintingVersion",NATIVE+"custom_supports"),
    "seam":("slic3rpe:SeamPaintingVersion",NATIVE+"custom_seam"),
    "fuzzy":("slic3rpe:FuzzySkinPaintingVersion",NATIVE+"fuzzy_skin"),
}


def semantic_view(project, keep):
    """Isolate one semantic channel *for validation only*; preserve colour."""
    if keep not in CHANNELS or not isinstance(project,bytes) or not 0<len(project)<=32*1024*1024:
        raise WorkerError("Invalid Prusa semantic channel audit input.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            parts=archive.infolist()
            if (len(parts)>8 or len({item.filename for item in parts})!=len(parts) or
                    any(item.is_dir() or item.file_size<1 or
                        item.file_size>(80*1024*1024 if item.filename==MODEL else 65536)
                        for item in parts)):
                raise ValueError("Invalid semantic project bounds.")
            source=archive.read(MODEL)
            root=SafeET.fromstring(source)
            other={channel:pair for channel,pair in CHANNELS.items() if channel!=keep}
            changed=False
            for node in list(root.findall(CORE+"metadata")):
                if node.get("name") in {pair[0] for pair in other.values()}:
                    root.remove(node)
                    changed=True
            for facet in root.findall("./"+CORE+"resources/"+CORE+"object/"+
                                      CORE+"mesh/"+CORE+"triangles/"+CORE+"triangle"):
                for _,key in other.values():
                    if key in facet.attrib:
                        del facet.attrib[key]
                        changed=True
            if not changed:
                return project
            output=io.BytesIO()
            with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED,
                                 allowZip64=False) as destination:
                for part in parts:
                    data=ET.tostring(root,encoding="utf-8",xml_declaration=True) if part.filename==MODEL else archive.read(part.filename)
                    destination.writestr(part.filename,data)
            return output.getvalue()
    except (zipfile.BadZipFile,KeyError):
        # Leave malformed archive handling to each existing channel auditor.
        # Those return False or reject the source according to their original
        # contracts; the mandatory material validator still fails closed.
        return project
    except WorkerError:
        raise
    except (OSError,ValueError,TypeError,IndexError,AttributeError,
            SafeET.ParseError,OverflowError):
        raise WorkerError("Cannot independently validate native Prusa semantic paint.") from None
