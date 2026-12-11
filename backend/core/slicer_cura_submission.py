"""Machine-bound admission to the existing printer submission workflow."""
from decimal import Decimal, InvalidOperation
import re

from .models import SliceJob


def cura_target_review(asset, printer=None, *, job=None):
    """Trust only an immutable output of the owner's completed signed job."""
    meta = asset.metadata or {}

    def reject(reason):
        return {"status": "mismatch", "reason": reason, "blocking": True}

    if (meta.get("generated_by") != "makervault-slicer"
            or meta.get("engine") != "cura" or meta.get("cura_offline_native") is not True):
        return reject("The Cura file is not a saved MakerVault slice with verified provenance.")
    if job is None:
        job = SliceJob.objects.filter(
            owner_id=asset.owner_id, output_asset_id=asset.pk, engine="cura", status="completed",
        ).select_related("printer", "printer__catalog_model", "printer__printer_manufacturer",
                         "printer__manufacturer").first()
    if (not job or job.engine != "cura" or job.status != "completed" or job.output_asset_id != asset.pk
            or job.owner_id != asset.owner_id or meta.get("slice_job_id") != str(job.pk)):
        return reject("The completed Cura job for this file could not be verified.")
    signed = (job.settings or {}).get("cura_offline")
    recipe = meta.get("cura_recipe")
    if (not isinstance(signed, dict) or not isinstance(recipe, dict) or not signed.get("receipt")
            or meta.get("cura_source_receipt") != signed["receipt"]
            or recipe.get("machine") != job.printer_preset
            or recipe.get("version") != job.engine_version
            or not isinstance(signed.get("selection"), dict)
            or any(recipe.get(k) != v for k, v in signed["selection"].items())):
        return reject("The Cura file does not match its saved signed printer profile.")
    if "material_2" in recipe or "cura_visualisation" in meta:
        return reject("This Cura slice uses multiple tools. Printer submission requires verified tool mapping.")
    printer = printer if printer is not None else job.printer
    if (printer.pk != job.printer_id or printer.owner_id != asset.owner_id or not printer.is_active
            or meta.get("printer_id") != str(printer.pk)):
        return reject("Submit this Cura slice only to the printer selected when slicing.")

    def canon(value):
        return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())

    # Profile IDs and labels come from the verified engine, not job titles,
    # imported display names or the printer's user-editable nickname.
    names = {canon(printer.model), canon(getattr(printer.catalog_model, "name", ""))}
    names.discard("")
    makers = {canon(getattr(printer.printer_manufacturer, "name", "")),
              canon(getattr(printer.manufacturer, "name", "")),
              canon(meta.get("cura_machine_manufacturer"))}
    makers.discard("")
    profile = canon(recipe["machine"])
    labels = {profile, *map(canon, str(meta.get("cura_machine_name") or "").split("/"))}
    labels.discard("")
    # A short model name without its vendor can still agree with the
    # verified machine identifier, e.g. the exact model portion of a slug.
    model_part = canon(recipe["machine"].partition("_")[2])
    if not (names & labels or model_part in names
            or any(maker + name in labels for maker in makers for name in names)):
        return reject("The selected printer model does not match the signed Cura profile. Choose the matching profile and slice again.")
    nozzle_record = meta.get("cura_nozzle")
    if nozzle_record is not None and not isinstance(nozzle_record, dict):
        return reject("The saved Cura nozzle could not be verified.")
    nozzle = (nozzle_record or {}).get("diameter_mm")
    # A catalogue-default recipe has no exact nozzle provenance. It still
    # requires the original model; an explicit signed nozzle must also match.
    try:
        if nozzle is not None and Decimal(str(nozzle)) != printer.nozzle_mm:
            return reject("The registered nozzle size does not match this signed Cura slice.")
    except InvalidOperation:
        return reject("The saved Cura nozzle could not be verified.")
    return {"status": "metadata_match", "reason": "The signed Cura profile matches the selected printer model.",
            "blocking": False}
