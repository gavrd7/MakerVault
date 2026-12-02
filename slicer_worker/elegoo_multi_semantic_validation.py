"""Additional signed native 3MF contract for independently painted Elegoo sources.

The common 3MF validator handles archive limits and geometry first. This
validator requires two or three source meshes, one qualified paint channel
per source and no material or modifier component metadata.
"""
import io
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError
from .three_mf_validation import CORE_NS

ALLOWED = {
    ("paint_seam", "paint_seam"),
    ("paint_fuzzy_skin", "paint_fuzzy_skin"),
    ("paint_supports", "paint_seam"),
    ("paint_seam", "paint_supports"),
    ("paint_seam", "paint_supports", "paint_fuzzy_skin"),
}


def validate_elegoo_multi_semantic_3mf(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
        objects = root.findall("./{%s}resources/{%s}object" % (CORE_NS, CORE_NS))
        if len(objects) not in (2, 3):
            raise WorkerError("Elegoo independent painting needs two or three meshes.")
        channels = []
        for obj in objects:
            triangles = obj.findall("./{%s}mesh/{%s}triangles/{%s}triangle" %
                                    (CORE_NS, CORE_NS, CORE_NS))
            if not triangles:
                raise WorkerError("Elegoo independent painting needs printable meshes.")
            observed = {
                key for face in triangles
                for key in ("paint_seam", "paint_fuzzy_skin", "paint_supports")
                if key in face.attrib
            }
            if len(observed) != 1 or any(
                    "paint_color" in face.attrib for face in triangles):
                raise WorkerError("Elegoo independent painting needs one semantic channel per source.")
            channels.append(next(iter(observed)))
        if tuple(channels) not in ALLOWED:
            raise WorkerError("Unverified Elegoo independent painted model combination.")
    except WorkerError:
        raise
    except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError, OSError) as exc:
        raise WorkerError("Invalid isolated Elegoo semantic project.") from exc
    return tuple(channels)
