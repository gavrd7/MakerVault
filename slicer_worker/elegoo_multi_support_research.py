"""Extra fail-closed guard for the offline Elegoo two-model support probe.

This research-only mode is not exposed by the worker transport. The standard
3MF validator must run first with its bounded single-material plate rules.
"""
import io
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError
from .three_mf_validation import CORE_NS, PLATE_MANIFEST


def validate_elegoo_multi_support_research(project):
    if not isinstance(project, bytes):
        raise WorkerError("Invalid Elegoo research project.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
            manifest = ET.fromstring(archive.read(PLATE_MANIFEST))
    except (ValueError, KeyError, zipfile.BadZipFile, ET.ParseError):
        raise WorkerError("Invalid Elegoo multi-support research project.") from None
    models = root.findall(f"./{{{CORE_NS}}}resources/{{{CORE_NS}}}object")
    if len(models) != 2:
        raise WorkerError("Elegoo support research requires exactly two separate objects.")
    for model in models:
        facets = model.findall(
            f"./{{{CORE_NS}}}mesh/{{{CORE_NS}}}triangles/{{{CORE_NS}}}triangle")
        if not facets or not any(facet.get("paint_supports") == "4" for facet in facets):
            raise WorkerError("Every Elegoo research object needs native support enforcers.")
        if any(set(facet.attrib) - {"v1", "v2", "v3", "paint_supports"}
               for facet in facets):
            raise WorkerError("Elegoo research rejects colour, seam and fuzzy combinations.")
        if any(facet.get("paint_supports") not in (None, "4") for facet in facets):
            raise WorkerError("Elegoo research supports only manual support enforcers.")
    # Ordinary object records may carry identity and allowlisted native controls,
    # but this experiment intentionally uses identity-only records, not a
    # second hidden source of slicer process overrides.
    object_records = [item for item in manifest if item.tag == "object"]
    if len(object_records) != 2 or any(len(record) for record in object_records):
        raise WorkerError("Elegoo research does not allow per-object process overrides.")
    return {"native_objects": 2, "native_support_research": True}
