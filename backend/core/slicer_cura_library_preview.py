"""Model-coordinate Library rendering of signed Cura carriage-coordinate G-code."""
import math


def _vectors(value, rows, lower, upper):
    return (isinstance(value, list) and len(value) == rows
            and all(isinstance(vector, list) and len(vector) == 2
                    and all(type(n) in (int, float) and math.isfinite(n) and lower <= n <= upper
                            for n in vector) for vector in value))


def validate_tool_offsets(offsets):
    if not _vectors(offsets, 2, -100, 100):
        raise ValueError("Cura preview lacks verified nozzle offsets.")
    return offsets


def validate_visualisation(value):
    if (not isinstance(value, dict) or set(value) != {"bed_size_mm", "tool_offsets"}
            or not _vectors([value["bed_size_mm"]], 1, 1, 1000)):
        raise ValueError("Invalid signed Cura visualisation data.")
    validate_tool_offsets(value["tool_offsets"])
    return value


def library_visualisation(asset):
    metadata = asset.metadata or {}
    if (metadata.get("generated_by") == "makervault-slicer"
            and metadata.get("engine") == "cura" and metadata.get("cura_offline_native") is True
            and "cura_visualisation" in metadata):
        return validate_visualisation(metadata["cura_visualisation"])
    return None


def orient_layer(layer, offsets):
    """Copy just the rendered arrays; never mutate shared cached coordinates."""
    oriented = []
    for row in layer.get("segments", []):
        tool = row[7]
        if tool is None:
            oriented.append(row)
            continue
        if type(tool) is not int or tool not in (0, 1):
            raise ValueError("Unexpected tool in signed Cura Library preview.")
        dx, dy = offsets[tool]
        oriented.append([round(row[i] + offset, 3) for i, offset in enumerate((dx, dy, dx, dy))] + list(row[4:]))
    return {**layer, "segments": oriented}


def orient_batch(batch, offsets):
    return {**batch, "layers": [orient_layer(layer, offsets) for layer in batch["layers"]]}


def is_offline_cura_asset(asset):
    metadata = asset.metadata or {}
    if metadata.get("engine") == "cura" or metadata.get("cura_offline_native") is True:
        return True
    from .models import FileAsset, SliceJob

    # Only persisted FileAsset rows have trustworthy relational provenance.
    return (isinstance(asset, FileAsset) and asset.pk is not None
            and SliceJob.objects.filter(owner_id=asset.owner_id, output_asset_id=asset.pk, engine="cura").exists())
