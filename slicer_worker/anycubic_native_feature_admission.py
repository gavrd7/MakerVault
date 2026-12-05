"""Minimum exact-binary feature evidence for an already validated Anycubic 3MF.

A future vendor version can qualify basic multi-material output without
claiming that painted negatives, directional flushing, or 16 ACE channels
work. Detect *actual source semantics*, not browser-supplied feature flags.
The caller must first validate the trusted-source 3MF topology.
"""
import io
import zipfile
from xml.etree import ElementTree as ET

from .runner import WorkerError

FEATURES_BY_FACET = {
    "paint_color": "colour_painting",
    "paint_seam": "seam_painting",
    "paint_supports": "support_painting",
    "paint_fuzzy_skin": "fuzzy_painting",
}
CORE_NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
MAX_XML = 32 * 1024 * 1024


def required_anycubic_native_features(project):
    """Derive version-scoped feature gates from validated project content.

    Nonprinting parts, painted facets, and layer profiles require independent
    native effects; more than one advanced feature needs a combined receipt.
    This function does not approve physical printer/ACE submission.
    """
    if not isinstance(project, bytes) or not 0 < len(project) <= 48 * 1024 * 1024:
        raise WorkerError("Invalid verified Anycubic project for feature qualification.")
    try:
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            names = set(archive.namelist())
            required = {"single_material_gcode", "multi_material_gcode"}
            def read(name):
                info = archive.getinfo(name)
                if not 0 < info.file_size <= MAX_XML:
                    raise WorkerError("Anycubic feature metadata exceeds XML budget.")
                return archive.read(info)
            root = ET.fromstring(read("3D/3dmodel.model"))
            for triangle in root.iter(CORE_NS + "triangle"):
                for attribute, feature in FEATURES_BY_FACET.items():
                    if triangle.get(attribute) is not None:
                        required.add(feature)
            if "Metadata/layer_config_ranges.xml" in names:
                required.add("variable_layers")
            if "Metadata/model_settings.config" in names:
                manifest = ET.fromstring(read("Metadata/model_settings.config"))
                for part in manifest.findall("./object/part"):
                    subtype = part.get("subtype")
                    if subtype == "negative_part":
                        required.add("negative_volumes")
                    elif subtype == "modifier_part":
                        required.add("positive_modifiers")
            advanced = required - {"single_material_gcode", "multi_material_gcode"}
            if len(advanced) > 1:
                required.add("combined_features")
            return frozenset(required)
    except WorkerError:
        raise
    except (ValueError, KeyError, OSError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise WorkerError("Cannot derive Anycubic native feature qualification.") from exc
