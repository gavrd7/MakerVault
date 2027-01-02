"""Explicitly gated queue/execution lifecycle for one isolated engine.

Nothing in this module starts a printer, changes spool stock or installs engines.
Execution requires a digest-pinned, healthy isolated worker and owner-scoped
native profiles with validated content and intact inheritance chains.
"""
import hashlib
import json
import logging
import math
import time
import uuid
import os
import re
from datetime import timedelta
from django.db import transaction
from django.utils import timezone

from .models import SliceJob, FileAsset, SlicerProfile
from .slicer_engines import validate_engine_selection
from .slicer_output import store_generated_gcode
from .slicer_native_resolution import resolved_native_profile
from .slicer_bed_dimensions import trusted_plate_dimensions, independent_plate_geometry
from .slicer_independent_plate import (
    ENGINES as INDEPENDENT_ENGINES, plain_placement, enable_object_labels,
    audit_independent_objects, plain_multifilament_models,
)
from .slicer_material_routing import single_material_slice_assignment, MaterialRoutingError
from .slicer_creality_qualification import EXPANDED_MODEL_LIMIT
from .slicer_multimaterial_execution import (plan_native_multimaterial, prepare_job_multimaterial,
                                             prepare_creality_multistl, prepare_creality_positioned_project)
from .slicer_material_gcode_audit import audit_native_tool_usage, MaterialGcodeAuditError
from .slicer_gcode_bounds import audit_extrusion_xy_bounds, GcodeExtrusionBoundsError
from .slicer_flush_settings import apply_orca_flush_settings, apply_bambu_flush_settings
from .slicer_native_overrides import apply_orca_job_overrides
from .slicer_plate_types import (
    NATIVE_PLATE_ENGINES, apply_creality_plate, effective_creality_plate,
    inspect_engine_plates, validate_plate_temperature,
)
from .slicer_variable_layers import audit_orca_variable_layers, audit_bambu_variable_layers, validate_orca_variable_support_compatibility
from .slicer_paint_assets import expand_painted_settings
from .slicer_process_settings import apply_process_overrides
from .slicer_profiles import SlicerProfileError
from .slicer_plate_3mf import build_plate_3mf, build_compound_plate_3mf
from .slicer_resource_budget import input_model_budget, slicer_task_time_limits
from .slicer_modifier_volumes import (validate_native_modifier_execution,
                                      assert_native_plate_volume_coverage)
from .slicer_plate_validation import validate_plate_collisions, PlateCollisionError
from .slicer_worker_client import SlicerWorkerError, health, run_remote_job


logger = logging.getLogger(__name__)

MAX_INPUT = 32 * 1024 * 1024
MAX_PROFILE = 1024 * 1024


class SlicerExecutionError(ValueError):
    pass


def _apply_orca_prime_tower_position(process_bytes, tower, printer_profile):
    """Reuse the verified per-plate Orca X/Y process mapping for native forks.

    Only job-local process bytes are changed; no uploaded G-code or firmware
    commands are synthesized. The engine owns the final tower geometry.
    """
    profiles = [None, None, process_bytes]
    if tower is not None:
        try:
            if not isinstance(tower, dict) or set(tower) != {"x", "y"}:
                raise ValueError("Invalid position")
            x, y = (tower[axis] for axis in ("x", "y"))
            if any(isinstance(v, bool) or not isinstance(v, (int, float))
                   or not math.isfinite(v) for v in (x, y)):
                raise ValueError("Invalid coordinate")
            if printer_profile.engine == "anycubicslicernext":
                # The strict shared dimensions helper does not admit Anycubic.
                # Reuse the resolved native geometry already used for its plain
                # plate, but do not map an excluded region onto the tower's
                # approximate footprint.
                width, depth, _origin, exclusions = independent_plate_geometry(printer_profile)
                if exclusions:
                    raise ValueError("Custom tower placement requires a bed without exclusions")
            else:
                width, depth = trusted_plate_dimensions(printer_profile)
            native = json.loads(profiles[2])
            raw_width = native.get("prime_tower_width", "35")
            native_width = float(raw_width[0] if isinstance(raw_width, list) else raw_width)
            if not math.isfinite(native_width) or native_width <= 0:
                raise ValueError("Invalid native tower width")
            # The tower's exact depth is engine-computed after slice.
            # The preview is explicitly approximate; use conservative
            # border bounds here and retain Orca's own final checks.
            if not (0 <= x <= width - native_width and 0 <= y < depth):
                raise ValueError("Tower lies beyond the printable bed")
            native["wipe_tower_x"] = [str(round(x, 3))]
            native["wipe_tower_y"] = [str(round(y, 3))]
            profiles[2] = json.dumps(native, ensure_ascii=False,
                                      separators=(",", ":")).encode("utf-8")
        except (ValueError, TypeError, KeyError, UnicodeDecodeError) as exc:
            raise SlicerExecutionError("Invalid prime tower position for this printer.") from exc
    return profiles[2]


_MACHINE_IDENTITY_FIELDS = (
    "printer_model", "printer_variant", "nozzle_diameter",
    "printable_area", "printable_height", "bed_exclude_area",
)


def _execution_printer_profile(printer_profile, resolved_printer, resolved_process):
    """Use an authenticated native source identity for a compatible custom copy.

    A custom preset has a user-facing unique name, while official process
    profiles can list *only* its upstream native machine name under
    compatible_printers. Preserve the copy's settings but use the original
    machine name in the in-memory worker payload, only when the custom and
    upstream machine model/nozzle/build geometry are identical and the
    process was explicitly compatible with that upstream machine.

    No stored profiles, process compatibility lists, or printer hardware
    are modified. Unknown or changed machine geometry fails closed.
    """
    if printer_profile.engine not in {"orcaslicer", "snapmakerorca", "elegooslicer", "anycubicslicernext"}:
        return resolved_printer
    try:
        current = json.loads(resolved_printer)
        process = json.loads(resolved_process)
    except (ValueError, TypeError):
        raise SlicerExecutionError("Selected native printer or process JSON is invalid.") from None
    allowed = process.get("compatible_printers")
    if not isinstance(allowed, list) or not allowed:
        return resolved_printer
    native_name = current.get("name")
    if isinstance(native_name, str) and native_name in allowed:
        return resolved_printer
    metadata = printer_profile.file_asset.metadata or {}
    source_id = metadata.get("slicer_custom_source_profile_id")
    if not isinstance(source_id, str):
        raise SlicerExecutionError(
            "Selected process preset does not recognise this native printer profile. "
            "Select a process preset compatible with the printer."
        )
    try:
        source_uuid = uuid.UUID(source_id)
    except ValueError:
        raise SlicerExecutionError("Custom printer profile has an invalid native source identity.") from None
    source = SlicerProfile.objects.filter(
        pk=source_uuid, owner_id=printer_profile.owner_id,
        engine=printer_profile.engine, engine_version=printer_profile.engine_version,
        kind="printer",
    ).select_related("file_asset").first()
    if not source:
        raise SlicerExecutionError(
            "The original native machine preset for this custom profile is missing. "
            "Restore its official parent chain or choose a matching process preset."
        )
    from .slicer_profiles import SlicerProfileError
    try:
        original = json.loads(resolved_native_profile(source))
    except (SlicerProfileError, ValueError, OSError) as exc:
        raise SlicerExecutionError("Original native printer profile cannot be safely resolved.") from exc
    if (
        not isinstance(original.get("name"), str) or original["name"] not in allowed
        or any(current.get(key) != original.get(key) for key in _MACHINE_IDENTITY_FIELDS)
    ):
        raise SlicerExecutionError(
            "This custom printer changes machine identity, nozzle or build geometry "
            "and cannot use the selected process preset without compatibility review."
        )
    logger.info("Slicing with native source machine identity for compatible custom printer preset")
    return json.dumps(
        {**current, "name": original["name"]}, ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


def approved_worker_image(environ=None):
    """Use the immutable build approval for paired images, not Compose's tag."""
    from pathlib import Path
    env = os.environ if environ is None else environ
    if env.get("MAKERVAULT_SLICER_INSTALLER_URL"):
        try:
            lines = Path("/app/slicer-image-approval").read_text(encoding="ascii").splitlines()
        except FileNotFoundError:
            lines = []
        except (OSError, UnicodeError):
            return "", ""
        if len(lines) == 2 and any(lines):
            return lines[0], lines[1]
    return (env.get("MAKERVAULT_SLICER_WORKER_IMAGE", ""),
            env.get("MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST", ""))


def verified_installation(*, diagnostic=None):
    """Fail closed for each independently approved engine in the shared worker.

    Legacy single-engine settings remain supported. Multi-engine approval requires
    a pinned image reference (registry digest or local image ID) and exact hashes.
    The API only reports an engine available when that exact entry is healthy.
    """
    from .slicer_prusa3_release_policy import prusa3_runtime_admitted
    if diagnostic is not None:
        diagnostic["status"] = "configuration_invalid"
    image_ref, digest = approved_worker_image()
    if (
        not digest.startswith("sha256:") or len(digest) != 71
        or any(c not in "0123456789abcdef" for c in digest[7:])
        or not (image_ref == digest or
                (image_ref.endswith("@" + digest) and image_ref.count("@") == 1))
    ):
        return {}
    # Managed engine installation is selected by the configured installer endpoint,
    # not by a separate environment feature toggle.
    managed_installation = bool(os.environ.get("MAKERVAULT_SLICER_INSTALLER_URL"))
    configured = (os.environ.get("MAKERVAULT_SLICER_ENGINES_JSON", "")
                  if not managed_installation else "")
    if configured:
        try:
            import json
            approvals = json.loads(configured)
        except (ValueError, TypeError):
            return {}
        if not isinstance(approvals, dict) or not approvals or len(approvals) > 3:
            return {}
    else:
        approvals = {os.environ.get("MAKERVAULT_SLICER_ENGINE", "orcaslicer"): {
            "version": os.environ.get("MAKERVAULT_SLICER_ENGINE_VERSION", ""),
            "binary_sha256": os.environ.get("MAKERVAULT_SLICER_ENGINE_BINARY_SHA256", ""),
        }}
    try:
        worker = health()
    except (ValueError, SlicerWorkerError):
        if diagnostic is not None:
            diagnostic["status"] = "unreachable"
        return {}
    if not worker.get("ready"):
        if diagnostic is not None:
            diagnostic["status"] = "not_ready"
        return {}
    if diagnostic is not None:
        diagnostic["status"] = "ready"
    health_engines = worker.get("engines") or {}
    # Compatible with the original single-engine health response.
    if not health_engines and worker.get("engine") and worker.get("version"):
        health_engines = {worker["engine"]: {
            "version": worker["version"],
            "binary_sha256": worker.get("binary_sha256"),
            "ready": True,
        }}
    # When the isolated engine installer is present, the worker reads an
    # atomically activated manifest from its read-only versioned engine store.
    # Each entry is checked by the worker against its actual on-disk digest;
    # no administrator-managed environment approval list is required.
    if managed_installation:
        installed = {}
        for engine, entry in health_engines.items():
            version, checksum = entry.get("version"), entry.get("binary_sha256")
            if not (entry.get("ready") is True and isinstance(version, str)
                    and isinstance(checksum, str)):
                continue
            if not prusa3_runtime_admitted(engine,version,checksum):
                continue
            candidate = {engine: {
                "version": version, "enabled": True, "verified": True,
                "image_digest": digest, "binary_sha256": checksum,
            }}
            try:
                validate_engine_selection(engine, version, candidate)
            except ValueError:
                continue
            installed.update(candidate)
        return installed
    installed = {}
    for engine, entry in approvals.items():
        if not isinstance(entry, dict) or set(entry) != {"version", "binary_sha256"}:
            continue
        version, checksum = entry["version"], entry["binary_sha256"]
        if (not isinstance(version, str) or not 1 <= len(version) <= 80
                or not isinstance(checksum, str) or len(checksum) != 64
                or any(c not in "0123456789abcdef" for c in checksum)):
            continue
        worker_entry = health_engines.get(engine)
        if (not isinstance(worker_entry, dict) or worker_entry.get("ready") is not True
                or worker_entry.get("version") != version
                or worker_entry.get("binary_sha256") != checksum):
            continue
        if not prusa3_runtime_admitted(engine,version,checksum):
            continue
        candidate = {engine: {
            "version": version, "enabled": True, "verified": True,
            "image_digest": digest, "binary_sha256": checksum,
        }}
        try:
            validate_engine_selection(engine, version, candidate)
        except ValueError:
            continue
        installed.update(candidate)
    return installed


def _check_profile_integrity(profile, job, kind):
    """Native profiles need no manual administrator approval.

    Refuse changed, missing or unsupported profile data at queue admission,
    while preserving the pinned worker and explicit user-selected identity.
    """
    from .slicer_profiles import inspect_native_profile, SlicerProfileError
    from .slicer_native_resolution import resolved_native_profile
    if (not profile or profile.owner_id != job.owner_id
            or profile.engine != job.engine or profile.engine_version != job.engine_version
            or profile.kind != kind or profile.name != getattr(job, f"{kind}_preset")):
        raise SlicerExecutionError("Selected native profiles no longer match this slicing job.")
    try:
        inspection = inspect_native_profile(profile.file_asset, profile.engine)
        if inspection["sha256"] != profile.content_sha256:
            raise SlicerExecutionError("Native profile contents changed after import.")
        if profile.engine in {"orcaslicer", "crealityprint", "bambustudio", "prusaslicer", "snapmakerorca", "elegooslicer", "anycubicslicernext"}:
            return resolved_native_profile(profile)
    except (SlicerProfileError, ValueError, OSError) as exc:
        raise SlicerExecutionError("Native profile is invalid or its parent presets are incomplete: " +
                                   str(exc)) from exc


def _plate_builder(objects_with_stl):
    """Select the independent-object path only for saved native overrides.

    Existing global-only multi-model jobs retain the previously verified
    compound geometry path, preserving working K1/K2 single-filament slices.
    Admission still rejects per-object jobs until real-binary proof exists.
    """
    return (build_plate_3mf if any(
        isinstance(item, dict) and (bool(item.get("modifier_volumes")) or bool(item.get("process_overrides")) or
            bool((item.get("variable_layer_profile") or {}).get("bands")) or
            bool((item.get("support_paint") or {}).get("regions")) or
            bool((item.get("seam_paint") or {}).get("regions")) or
            bool((item.get("fuzzy_skin_paint") or {}).get("regions")))
        for item, _raw in objects_with_stl
    ) else build_compound_plate_3mf)


# Real OrcaSlicer 2.4.2 binary acceptance: two separate equal cubes,
# 2 walls/15% infill versus 5 walls/37% infill, both geometry regions and
# distinct measured extrusion in a single G-code job. Other native process
# options remain draft-only until independently verified with the worker.
VERIFIED_OBJECT_PROCESS_KEYS = frozenset({
    "wall_loops", "sparse_infill_density",
})


def _validate_plate_execution(job):
    """An untouched STL or a bounded native-bed-backed multi-object 3MF plate."""
    try:
        settings=expand_painted_settings(getattr(job, "owner", None), job.settings or {})
    except (ValueError, OSError) as exc:
        raise SlicerExecutionError("A referenced private painting asset is missing or invalid.") from exc
    if (job.engine == "prusaslicer" and settings.get("prusa_native_tools") is not None
            and settings.get("multi_material_test") is not True):
        raise SlicerExecutionError("Prusa native tool assignments require audited multi-material slicing.")
    if job.engine == "prusaslicer" and settings.get("multi_material_test") is True:
        # The only qualified material route is offline MMU/XL and requires a
        # complete owner-bound native palette. Never fall through to Orca's
        # different tool / tower dialect or printer submission.
        from .slicer_prusa_job_material import prepare_prusa_workbench_material
        try:
            prepare_prusa_workbench_material(job, settings=settings)
        except (SlicerProfileError, ValueError, TypeError) as exc:
            raise SlicerExecutionError(str(exc)) from exc
        return True
    # The pinned Prusa 2.9.7 runtime is independently approved for one
    # unmodified FFF STL with native printer/filament/print presets. Do not
    # silently discard Orca/Creality/Bambu-style global overrides, or route
    # transformed/multi-object Prusa plates into an unverified 3MF dialect.
    # This conditional does not change those three working engines.
    if job.engine == "prusaslicer":
        if settings.get("process_overrides"):
            from .slicer_prusa_process_settings import apply_prusa_process_overrides
            if not job.process_profile_id:
                raise SlicerExecutionError("Select a native Prusa process profile.")
            try:
                apply_prusa_process_overrides(
                    resolved_native_profile(job.process_profile),
                    settings["process_overrides"])
            except (ValueError, OSError) as exc:
                raise SlicerExecutionError(str(exc)) from exc
        if settings.get("multi_material_test") is True:
            raise SlicerExecutionError(
                "PrusaSlicer multi-material slicing is not yet verified.")
        prusa_objects = settings.get("plate_objects")
        if prusa_objects:
            if not isinstance(prusa_objects, list) or not 1 <= len(prusa_objects) <= 200:
                raise SlicerExecutionError("PrusaSlicer requires 1–200 single-material STL objects within the shared placement budget.")
            for item in prusa_objects:
                if not isinstance(item, dict) or (
                        (item.get("colour_paint") or {}).get("regions") or
                        (item.get("colour_paint") or {}).get("faces")):
                    raise SlicerExecutionError(
                        "PrusaSlicer surface painting is not yet verified.")
                from .slicer_prusa_3mf import OBJECT_KEYS
                from .slicer_prusa_process_settings import apply_prusa_process_overrides
                from .slicer_prusa_3mf import BASE
                overrides = item.get("process_overrides") or {}
                if not isinstance(overrides, dict) or set(overrides) - OBJECT_KEYS:
                    raise SlicerExecutionError("PrusaSlicer per-object settings are not yet verified for these keys.")
                try:
                    apply_prusa_process_overrides(BASE, overrides)
                except ValueError as exc:
                    raise SlicerExecutionError(str(exc)) from exc
                if float(item.get("z_mm", 0)) != 0:
                    raise SlicerExecutionError(
                        "PrusaSlicer elevated or stacked objects are not yet verified.")
    # Do not silently discard native flush / prime-tower preferences when
    # admitting an otherwise single-filament job. They require the future
    # exact-printer, multi-tool worker route and verified CFS bindings.
    if (settings.get("flush_settings") is not None and
            settings.get("multi_material_test") is not True):
        raise SlicerExecutionError(
            "This saved job contains flushing changes but was not marked for native "
            "multi-material slicing. Create a new slice from the draft using Slice "
            "with at least two mapped filaments. Printer submission remains "
            "disabled for offline multi-material test G-code."
        )
    objects=settings.get("plate_objects")
    try:
        if job.engine == "prusaslicer" and objects and any(
                item.get("modifier_volumes") or item.get("process_overrides") or
                (item.get("variable_layer_profile") or {}).get("bands") or
                (item.get("support_paint") or {}).get("regions") or
                (item.get("seam_paint") or {}).get("regions") or
                (item.get("fuzzy_skin_paint") or {}).get("regions")
                for item in objects if isinstance(item, dict)):
            from .slicer_prusa_3mf import validate_prusa_project_admission
            native_modifier_request = validate_prusa_project_admission(
                objects, settings, getattr(job, "engine_version", None))
        else:
            native_modifier_request = validate_native_modifier_execution(
                objects, engine=job.engine, version=getattr(job, "engine_version", None),
                settings=settings)
    except ValueError as exc:
        raise SlicerExecutionError(str(exc)) from exc
    project=settings.get("plates")
    if project is not None:
        active=next((plate for plate in project
                     if plate.get("id")==settings.get("active_plate_id")), None)
        if not active or not active.get("objects"):
            raise SlicerExecutionError(
                "The active build plate is empty. Choose a populated plate before slicing.")
        if "volumes" in active:
            # Canonical project records intentionally separate free regions
            # from printable objects. Check that the active model-local runtime
            # adapter represents the same printable sources and local regions;
            # assert_native_plate_volume_coverage above checks every world
            # region before any native CLI may run.
            stripped = []
            for row in objects or []:
                parts = [v for v in row.get("modifier_volumes", [])
                         if v.get("coordinate_space") != "world"]
                plain = {k: v for k, v in row.items() if k != "modifier_volumes"}
                if parts:
                    plain["modifier_volumes"] = parts
                stripped.append(plain)
            if (stripped != active["objects"] or
                    settings.get("plate_volumes") != active["volumes"]):
                raise SlicerExecutionError(
                    "The active build plate and independent regions do not match the saved project.")
        elif objects!=active["objects"]:
            raise SlicerExecutionError(
                "The active build plate does not match the saved slicing model list.")
    if not objects:
        if settings.get("slot_filament_profiles") or settings.get("material_tool_bindings"):
            raise SlicerExecutionError("Remove unused slot-specific filament profiles and tool bindings before slicing.")
        return True
    # Saved CFS/AMS/head mappings are advisory until the native palette,
    # toolchange commands, and chosen machine topology have passed pinned
    # worker + printer verification. Do NOT silently merge distinct material
    # assignments into a single-filament print.
    if (settings.get("multi_material_test") is not True and
            any(isinstance(item, dict) and isinstance(item.get("colour_paint"), dict)
                and (item["colour_paint"].get("faces") or item["colour_paint"].get("regions"))
                for item in objects)):
        raise SlicerExecutionError(
            "This saved job contains colour painting but was not marked for native "
            "multi-material slicing. Create a new slice from the painted draft using "
            "Slice; one model with two mapped filaments is supported. "
            "Painted colours cannot be discarded by the single-material engine."
        )
    from .slicer_elegoo_combined import (
        eligible_canvas_colour_support, eligible_elegoo_multi_support,
        eligible_elegoo_multi_semantic, eligible_elegoo_combined_semantics, eligible_canvas_colour_semantic,
        eligible_elegoo_paint_layers, eligible_elegoo_paint_infill,
        eligible_elegoo_seam_modifier, eligible_elegoo_colour_layers,
        eligible_elegoo_seam_negative, eligible_elegoo_verified_paint_transform)
    elegoo_canvas_semantic = (eligible_canvas_colour_semantic(
        objects, version=job.engine_version, multimaterial=settings.get("multi_material_test"))
        if job.engine == "elegooslicer" else None)
    elegoo_combined_colour_support = (job.engine == "elegooslicer" and
        eligible_canvas_colour_support(
            objects, version=job.engine_version,
            multimaterial=settings.get("multi_material_test")))
    elegoo_multi_support = (job.engine == "elegooslicer" and
        eligible_elegoo_multi_support(
            objects, version=job.engine_version,
            multimaterial=settings.get("multi_material_test")))
    elegoo_multi_semantic = (job.engine == "elegooslicer" and
        eligible_elegoo_multi_semantic(objects, version=job.engine_version,
            multimaterial=settings.get("multi_material_test")))
    def elegoo_verified_transform(item, channel):
        return (job.engine == "elegooslicer" and len(objects) == 1
                and eligible_elegoo_verified_paint_transform(
                    item, channel=channel, version=job.engine_version,
                    multimaterial=settings.get("multi_material_test")))
    if job.engine == "elegooslicer" and objects:
        from .slicer_support_painting import validate_support_paint
        from .slicer_snapmaker_adapter import semantic_channels
        for item in objects:
            if not isinstance(item, dict):
                continue
            channels = semantic_channels(item)
            if not channels:
                continue
            try:
                if ((len(objects) != 1 and not (elegoo_multi_support or elegoo_multi_semantic))
                        or (settings.get("multi_material_test") is True
                            and not (elegoo_combined_colour_support or elegoo_canvas_semantic))
                        or (len(channels) != 1 and not eligible_elegoo_combined_semantics(
                            item, version=job.engine_version,
                            multimaterial=settings.get("multi_material_test")))
                        or ((item.get("variable_layer_profile") or {}).get("bands")
                            and not eligible_elegoo_paint_layers(
                                objects, version=job.engine_version,
                                multimaterial=settings.get("multi_material_test")))
                        or (item.get("modifier_volumes") and not (
                            eligible_elegoo_seam_modifier(
                                objects, version=job.engine_version,
                                multimaterial=settings.get("multi_material_test")) or
                            eligible_elegoo_seam_negative(
                                objects, version=job.engine_version,
                                multimaterial=settings.get("multi_material_test"))))
                        or (item.get("process_overrides") and not eligible_elegoo_paint_infill(
                            objects, version=job.engine_version,
                            multimaterial=settings.get("multi_material_test")))):
                    raise ValueError("Elegoo semantic paint requires one independently edited single-material model.")
                for kind in channels:
                    if kind == "support_paint":
                        paint = validate_support_paint(item[kind])
                        if paint["version"] != 2 or not paint["regions"] or {
                                r["slot"] for r in paint["regions"]} not in ({0}, {1}):
                            raise ValueError(
                                "Native Elegoo supports one enforcer or blocker mode per source model.")
                    elif kind == "seam_paint":
                        from .slicer_snapmaker_seam_audit import snapmaker_seam_direction
                        paint, _ = snapmaker_seam_direction(item)
                        if paint["version"] != 2 or any(
                                r["slot"] not in (0, 1) for r in paint["regions"]):
                            raise ValueError("Elegoo native seam painting requires fingerprinted V2 enforcer or blocker patches.")
                        # Official unmodified 1.5.3.5 deposits left seams on
                        # the correct wall when native CC2 carriage coordinates
                        # are converted to nozzle/model coordinates for the
                        # strict post-slice audit. No mesh or facet edits needed.
                    elif kind == "fuzzy_skin_paint":
                        from .slicer_snapmaker_combined_audit import _polygon_bounds
                        _polygon_bounds(item, kind, bed_width=0, bed_depth=0)
                    else:
                        raise ValueError("Unsupported Elegoo semantic paint channel.")
            except (ValueError, TypeError, KeyError, MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError("Elegoo native painted source: " + str(exc)) from exc
    # Anycubic shares the native Orca 3MF paint/layer schema, but only the
    # exact offline-qualified runtime may enter it. Do not infer physical
    # ACE routing or unlock future versions merely because the CLI starts.
    anycubic_qualified = False
    if job.engine == "anycubicslicernext":
        from .slicer_native_version_qualification import anycubic_native_3mf_qualified
        anycubic_qualified = anycubic_native_3mf_qualified(job.engine_version)
    # The 2.0.0.7 native A/B changed 15% to 55% sparse infill on model
    # two while model one's source-local extrusion remained identical.
    # This does not certify arbitrary per-object settings, modifiers,
    # layer schedules or support combinations.
    anycubic_object_infill = (
        anycubic_qualified and job.engine_version == "2.0.0.7"
        and isinstance(objects, list) and len(objects) == 2
        and settings.get("multi_material_test") is True
        and not (objects[0].get("process_overrides") or {})
        and set((objects[1].get("process_overrides") or {})) == {"sparse_infill_density"}
        and all(not (row.get("variable_layer_profile") or {}).get("bands")
                and not (row.get("support_paint") or {}).get("regions")
                and not row.get("modifier_volumes") for row in objects))
    if anycubic_object_infill:
        from .slicer_process_settings import validate_process_overrides
        try:
            validate_process_overrides(objects[1]["process_overrides"])
        except ValueError as exc:
            raise SlicerExecutionError("Invalid Anycubic per-model infill density.") from exc
    # The reviewed native two-cube fixture uses distinct painted materials,
    # seam/fuzzy facets and matching layer bands. Opposing layer schedules
    # also passed native source-local G-code audits with prime tower OFF;
    # require that exact explicit user setting rather than disable a tower
    # behind the user's back. Independent manual supports use a separate gate.
    from .slicer_snapmaker_adapter import independent_layer_schedules
    # The reviewed Anycubic 2.0.0.7 native CLI rejects a two-object plate
    # with differing layer schedules and a prime tower (CLI validation 205).
    # Never silently disable the user's tower; explain both supported choices.
    # Newer versions must be qualified against their own exact executable.
    if (job.engine == "anycubicslicernext" and job.engine_version == "2.0.0.7"
            and anycubic_qualified and len(objects) == 2
            and settings.get("multi_material_test") is True
            and all((row.get("colour_paint") or {}).get("regions")
                    for row in objects)
            and independent_layer_schedules(objects)
            and (settings.get("process_overrides") or {}).get("enable_prime_tower") != "0"):
        raise SlicerExecutionError(
            "Anycubic 2.0.0.7 cannot combine two different variable-layer "
            "schedules with its prime tower. Give both models matching layer "
            "schedules or explicitly disable the prime tower in process settings.")
    anycubic_group = (
        anycubic_qualified and len(objects) == 2 and settings.get("multi_material_test") is True
        and all((row.get("colour_paint") or {}).get("regions")
                and not (row.get("support_paint") or {}).get("regions")
                and not row.get("modifier_volumes")
                and (not row.get("process_overrides") or anycubic_object_infill)
                for row in objects)
        and (not independent_layer_schedules(objects)
             or (settings.get("process_overrides") or {}).get("enable_prime_tower") == "0"))
    from .slicer_anycubic_native_process import qualified_two_model_support
    from .slicer_native_version_qualification import anycubic_independent_support_qualified
    anycubic_two_support = (
        anycubic_qualified
        and settings.get("multi_material_test") is True
        and qualified_two_model_support(objects)
        and anycubic_independent_support_qualified(job.engine_version))
    anycubic_painted_palette = (
        anycubic_qualified and settings.get("multi_material_test") is True
        and (anycubic_group or anycubic_two_support or (len(objects) == 1
             and bool((objects[0].get("colour_paint") or {}).get("regions")))))
    snapmaker_group = job.engine == "snapmakerorca" and 2 <= len(objects) <= 200
    if any(isinstance(item, dict) and isinstance(item.get("support_paint"), dict)
           and item["support_paint"].get("regions") for item in objects):
        # Native support enforcers have genuine Elegoo 1.5.3.5 spatial A/B evidence.
        if not ((job.engine == "elegooslicer") or (job.engine == "prusaslicer") or
                (job.engine == "orcaslicer") or
                (job.engine == "snapmakerorca") or
                anycubic_qualified or
                (job.engine == "bambustudio") or
                (job.engine == "crealityprint" and
                 settings.get("multi_material_test") is True)):
            raise SlicerExecutionError(
                "Native support painting test requires OrcaSlicer 2.5.0 or Creality Print 7.3.x CFS test mode.")
        prusa_multi_support = (job.engine == "prusaslicer" and

                               2 <= len(objects) <= 12)
        if ((len(objects) != 1 and not (
                    prusa_multi_support or snapmaker_group or elegoo_multi_support or elegoo_multi_semantic or anycubic_two_support)) or
                (settings.get("multi_material_test") and
                 job.engine not in {"crealityprint", "bambustudio", "snapmakerorca"}
                 and not (elegoo_combined_colour_support or anycubic_painted_palette))):
            raise SlicerExecutionError(
                "Support painting test requires one upright model (Creality: one two-colour CFS model).")
        if prusa_multi_support:
            from .slicer_prusa_support_audit import validate_prusa_multi_support_plate
            try:
                validate_prusa_multi_support_plate(objects)
            except (ValueError, TypeError) as exc:
                raise SlicerExecutionError(str(exc)) from exc
        for item in (objects if (
                prusa_multi_support or snapmaker_group or elegoo_multi_support or elegoo_multi_semantic or anycubic_two_support)
                else objects[:1]):
            overrides = item.get("process_overrides") or {}
            if overrides and job.engine != "snapmakerorca" and not (job.engine == "elegooslicer" and
                    eligible_elegoo_paint_infill(objects, version=job.engine_version,
                                                multimaterial=settings.get("multi_material_test"))):
                raise SlicerExecutionError(
                    "Support painting with per-object overrides is not verified.")
            if (job.engine == "snapmakerorca" and
                    (item.get("support_paint") or {}).get("regions") and
                    str(overrides.get("enable_support", "1")) in ("0", "False")):
                raise SlicerExecutionError(
                    "Per-object support cannot be disabled on a model with painted support regions.")
            if (any(abs(float(value)) > 0.000001 for value in
                    item.get("rotation_xyz_deg", [0, 0]))
                    or abs(float(item.get("z_mm", 0))) > 0.000001):
                raise SlicerExecutionError(
                    "Support painting test requires an upright, non-elevated model.")
            if (job.engine == "elegooslicer" and
                    abs(float(item.get("rotation_deg", 0))) > 0.000001 and
                    not elegoo_verified_transform(item, "support_paint")):
                raise SlicerExecutionError(
                    "Elegoo support rotation requires a qualified source transform.")
            if (abs(float(item.get("scale_percent", 100)) - 100) > 0.000001 or
                   any(abs(float(value) - 100) > 0.000001 for value in
                       item.get("scale_xyz_percent", [item.get("scale_percent", 100)] * 3))):
                raise SlicerExecutionError(
                    "Support painting test requires an unscaled model.")
    if any(isinstance(item, dict) and isinstance(item.get("seam_paint"), dict)
           and item["seam_paint"].get("regions") for item in objects):
        if not ((job.engine == "elegooslicer") or
                (job.engine == "prusaslicer") or
                (job.engine == "orcaslicer") or
                (job.engine == "snapmakerorca") or
                anycubic_qualified or
                (job.engine == "bambustudio") or
                (job.engine == "crealityprint" and
                 settings.get("multi_material_test") is True)):
            raise SlicerExecutionError("Native seam painting requires a compatible native engine and material configuration.")
        prusa_multi_seam = (job.engine == "prusaslicer" and

                            2 <= len(objects) <= 200)
        if ((len(objects) != 1 and not (prusa_multi_seam or snapmaker_group or elegoo_multi_semantic or anycubic_group)) or
                (settings.get("multi_material_test") and
                 job.engine not in {"crealityprint", "bambustudio", "snapmakerorca"} and not (elegoo_canvas_semantic or anycubic_painted_palette))):
            raise SlicerExecutionError(
                "Seam painting requires one model (Prusa supports independent multi-model seam audit).")
        if job.engine == "prusaslicer":
            from .slicer_prusa_seam_audit import prusa_qualified_seam_direction
        for item in (objects if prusa_multi_seam or snapmaker_group or elegoo_multi_semantic or anycubic_group else objects[:1]):
            if not (item.get("seam_paint") or {}).get("regions"):
                continue
            if job.engine == "prusaslicer":
                try:
                    prusa_qualified_seam_direction(item)
                except ValueError as exc:
                    raise SlicerExecutionError(str(exc)) from exc
            if item.get("process_overrides") and not anycubic_object_infill and job.engine != "snapmakerorca" and not (job.engine == "elegooslicer" and
                    eligible_elegoo_paint_infill(objects, version=job.engine_version,
                                                multimaterial=settings.get("multi_material_test"))):
                raise SlicerExecutionError("Seam painting with per-object overrides is not yet verified.")
            if (any(abs(float(value)) > 0.000001 for value in
                    item.get("rotation_xyz_deg", [0, 0]))
                    or abs(float(item.get("z_mm", 0))) > 0.000001):
                raise SlicerExecutionError("Seam painting requires an upright, non-elevated model.")
            if (abs(float(item.get("scale_percent", 100)) - 100) > 0.000001 or
                   any(abs(float(value) - 100) > 0.000001 for value in
                       item.get("scale_xyz_percent", [item.get("scale_percent", 100)] * 3))):
                raise SlicerExecutionError("Seam painting requires an unscaled model.")
    if any(isinstance(item, dict) and isinstance(item.get("fuzzy_skin_paint"), dict)
           and item["fuzzy_skin_paint"].get("regions") for item in objects):
        # Orca 2.5 saves painted fuzzy regions in paint_fuzzy_skin and uses
        # fuzzy_skin=none ("Painted only") to activate them. The distinct
        # disabled_fuzzy value turns the effect off entirely.
        if not ((job.engine == "elegooslicer") or
                (job.engine == "prusaslicer") or
                (job.engine == "orcaslicer") or
                (job.engine == "snapmakerorca") or
                anycubic_qualified or
                (job.engine == "bambustudio") or
                (job.engine == "crealityprint" and
                 settings.get("multi_material_test") is True)):
            raise SlicerExecutionError(
                "Native fuzzy skin painting test requires OrcaSlicer 2.5.0 or Creality Print 7.3.x CFS test mode.")
        prusa_multi_fuzzy = (job.engine == "prusaslicer" and
                            2 <= len(objects) <= 200)
        if ((len(objects) != 1 and not (prusa_multi_fuzzy or snapmaker_group or elegoo_multi_semantic or anycubic_group)) or
                (settings.get("multi_material_test") and
                 job.engine not in {"crealityprint", "bambustudio", "snapmakerorca"} and not (elegoo_canvas_semantic or anycubic_painted_palette))):
            raise SlicerExecutionError(
                "Selective fuzzy skin requires one model (Prusa 2.9.7 allows up to 200 independently audited models).")
        if prusa_multi_fuzzy and not any((row.get("fuzzy_skin_paint") or {}).get("regions")
                                     for row in objects):
            raise SlicerExecutionError(
                "Prusa 2.9.7 multi-model fuzzy skin requires at least one painted model.")
        for item in (objects if prusa_multi_fuzzy or snapmaker_group or elegoo_multi_semantic or anycubic_group else objects[:1]):
            if item.get("process_overrides") and not anycubic_object_infill and job.engine != "snapmakerorca" and not (job.engine == "elegooslicer" and
                    eligible_elegoo_paint_infill(objects, version=job.engine_version,
                                                multimaterial=settings.get("multi_material_test"))):
                raise SlicerExecutionError(
                    "Fuzzy skin painting with per-object overrides is not verified.")
            if (any(abs(float(value)) > 0.000001 for value in
                    item.get("rotation_xyz_deg", [0, 0]))
                    or abs(float(item.get("z_mm", 0))) > 0.000001):
                raise SlicerExecutionError(
                    "Fuzzy skin painting requires upright, non-elevated models.")
            if (abs(float(item.get("scale_percent", 100)) - 100) > 0.000001 or
                   any(abs(float(value) - 100) > 0.000001 for value in
                       item.get("scale_xyz_percent", [item.get("scale_percent", 100)] * 3))):
                if not elegoo_verified_transform(item, "fuzzy_skin_paint"):
                    raise SlicerExecutionError(
                        "Fuzzy skin painting requires unscaled models.")
    if any(isinstance(item, dict) and isinstance(item.get("variable_layer_profile"), dict)
           and item["variable_layer_profile"].get("bands") for item in objects):
        # Native Orca layer_config_ranges.xml export is available for an
        # explicitly offline, single upright model experiment only. Real
        # G-code and firmware checks are still needed for print approval.
        if not ((job.engine == "orcaslicer") or
                (job.engine == "elegooslicer") or
                (job.engine == "snapmakerorca") or
                anycubic_qualified or
                (job.engine == "bambustudio") or
                (job.engine == "prusaslicer") or
                (job.engine == "crealityprint" and
                 settings.get("multi_material_test") is True)):
            raise SlicerExecutionError(
                "Variable layer slicing requires a compatible native engine and profile.")
        prusa_native = job.engine == "prusaslicer"
        independent_layers = prusa_native or job.engine == "snapmakerorca" or anycubic_group
        if (len(objects) != 1 and (not independent_layers or len(objects) > 200)) or (
                settings.get("multi_material_test") and
                job.engine not in {"crealityprint", "bambustudio"} and not anycubic_painted_palette and not (
                    job.engine == "elegooslicer" and eligible_elegoo_colour_layers(
                        objects, version=job.engine_version,
                        multimaterial=settings.get("multi_material_test"))) and not (
                    job.engine == "snapmakerorca" and (len(objects) > 1 or
                    bool((objects[0].get("colour_paint") or {}).get("regions"))))):
            raise SlicerExecutionError(
                "Variable layer slicing requires one model for this engine and material configuration.")
        # Genuine Prusa binary evidence and the existing per-object G-code
        # Z-extrusion audit prove independent layer schedules across the plate.
        # All source models must
        # remain upright and Z-unscaled for that isolated acceptance.
        for item in objects:
            if any(abs(float(x)) > 0.000001 for x in
                   item.get("rotation_xyz_deg", [0, 0])) or abs(float(item.get("z_mm", 0))) > 0.000001:
                raise SlicerExecutionError(
                    "Variable layer test slicing requires upright, non-elevated models.")
            if (abs(float(item.get("scale_percent", 100)) - 100) > 0.000001 or
                   any(abs(float(x) - 100) > 0.000001 for x in
                       item.get("scale_xyz_percent", [item.get("scale_percent", 100)] * 3))):
                raise SlicerExecutionError(
                    "Variable layer test slicing requires unscaled models.")
        if any(item.get("process_overrides") for item in objects):
            raise SlicerExecutionError(
                "Combine variable layer height with Object settings after the native test fixture.")
    if job.engine == "snapmakerorca" and objects:
        # Reuse the original MakerVault native facet exporter. U1 source-native
        # A/B fixtures show 1,079 support-E paths only beneath a painted
        # overhang and 3,283 fuzzy short outer-wall paths on the painted face.
        # The exact full-front-face U1 test with random seam preference
        # relocated 79/80 first outer walls onto the annotated face.
        from .slicer_snapmaker_adapter import semantic_channels
        for obj in objects:
            kinds = semantic_channels(obj)
            if kinds:
                colour_semantic = (settings.get("multi_material_test") is True and
                                bool((obj.get("colour_paint") or {}).get("regions")))
                if (len(objects) > 200 or
                        (settings.get("multi_material_test") and not (colour_semantic or snapmaker_group)) or
                        settings.get("flush_settings") is not None or
                        (obj.get("modifier_volumes") and not colour_semantic and kinds != ("seam_paint",)) or
                        ((obj.get("colour_paint") or {}).get("regions") and not colour_semantic)):
                    raise SlicerExecutionError(
                        "This combination of Snapmaker paint, native volumes and plate settings is unsupported.")
                from .slicer_support_painting import validate_support_paint
                from .slicer_semantic_painting import validate_semantic_paint
                try:
                    for kind in kinds:
                        payload = obj[kind]
                        validated = (validate_support_paint(payload) if kind == "support_paint"
                                     else validate_semantic_paint(
                                         payload, "seam" if kind == "seam_paint" else "fuzzy"))
                        if kind == "seam_paint":
                            from .slicer_snapmaker_seam_audit import snapmaker_seam_direction
                            seam_paint, _ = snapmaker_seam_direction(
                                obj, allow_colour=colour_semantic)
                            if seam_paint != validated:
                                raise ValueError("Invalid native U1 seam enforcer.")
                        mixed_support = (kind == "support_paint" and len(kinds) == 1 and
                                         {r["slot"] for r in validated["regions"]} == {0, 1})
                        if mixed_support:
                            from .slicer_snapmaker_semantic_audit import mixed_support_bounds
                            mixed_support_bounds(obj, bed_width=0, bed_depth=0)
                        if (validated.get("version") != 2 or
                                not validated.get("regions") or
                                (kind != "seam_paint" and {row["slot"] for row in validated["regions"]} != {0} and not mixed_support and
                                 not (kind in ("support_paint", "seam_paint") and len(kinds) == 1 and
                                      {row["slot"] for row in validated["regions"]} == {1}))):
                            raise ValueError("Only native painted enforcers are qualified.")
                except (ValueError, TypeError, KeyError, OverflowError) as exc:
                    raise SlicerExecutionError(
                        "Snapmaker semantic native paint requires validated V2 enforcer patches.") from exc
    if job.engine == "snapmakerorca" and settings.get("multi_material_test") is True:
        # Official Snapmaker Orca 2.4.1 passed actual two- and four-tool
        # spatial deposition tests with the existing MakerVault 3MF builder.
        # Combined native two-tool deposition and independent per-object
        # wall/infill effects also passed the exact U1 official binary A/B
        # fixture (including reversed settings). Painted models, modifiers
        # and physical submission retain their separate qualification gates.
        painted_single = (
            isinstance(objects,list) and len(objects)==1 and
            isinstance(objects[0],dict) and
            bool((objects[0].get("colour_paint") or {}).get("regions")))
        painted_group = (isinstance(objects, list) and 2 <= len(objects) <= 200 and
                        any((row.get("colour_paint") or {}).get("regions") for row in objects))
        if (not isinstance(objects, list) or
                not (painted_single or 2 <= len(objects) <= 200)
                or any(not isinstance(row, dict) for row in objects)):
            raise SlicerExecutionError("Snapmaker native multi-tool test needs two to 200 objects or one painted object.")
        if any(
            (row.get("modifier_volumes") and not (painted_single or (painted_group and len(objects) <= 200))) or
            ((row.get("colour_paint") or {}).get("regions") and not (painted_single or painted_group)) or
            (row.get("colour_paint") or {}).get("faces") or
            ((row.get("support_paint") or {}).get("regions") and not (snapmaker_group or painted_single)) or
            ((row.get("seam_paint") or {}).get("regions") and not (snapmaker_group or painted_single)) or
            ((row.get("fuzzy_skin_paint") or {}).get("regions") and not (snapmaker_group or painted_single)) or
            ((row.get("variable_layer_profile") or {}).get("bands") and not (painted_single or snapmaker_group))
            for row in objects
        ):
            raise SlicerExecutionError(
                "Snapmaker native multi-tool tests cover unpainted independent "
                "models and per-object wall/infill only; save other mixed edits in the draft.")
        if painted_single or painted_group:
            from .slicer_colour_painting import validate_colour_paint
            try:
                paints = [validate_colour_paint(row["colour_paint"]) for row in objects
                          if (row.get("colour_paint") or {}).get("regions")]
                if any(paint["version"] != 2 or not paint["regions"] for paint in paints):
                    raise ValueError("Snapmaker native painting requires fingerprinted surface regions.")
            except (ValueError,TypeError) as exc:
                raise SlicerExecutionError("Snapmaker native painting needs validated source-facet regions.") from exc
        from .slicer_snapmaker_adapter import native_tool_topology, SnapmakerMappingError
        try:
            native = native_tool_topology(resolved_native_profile(job.printer_profile))
            topology, bindings, _palette = plan_native_multimaterial(
                job, settings=settings)
        except (MaterialRoutingError, SnapmakerMappingError, ValueError, OSError) as exc:
            raise SlicerExecutionError(str(exc)) from exc
        if topology != native["topology"] or topology != "independent_toolheads":
            raise SlicerExecutionError(
                "Snapmaker multi-tool slicing requires native independent toolheads "
                "matching the selected printer material connection.")
        if (not 2 <= len(bindings) <= min(4, native["native_tool_count"])):
            raise SlicerExecutionError(
                "Snapmaker 2.4.1 has offline deposition proof for two to four "
                "native independent tools; additional tools need a pinned fixture.")
    from .slicer_anycubic_flush import validate_anycubic_flush_overrides
    try:
        validate_anycubic_flush_overrides(job.engine, settings.get("flush_settings"),
                                          version=getattr(job, "engine_version", None), objects=objects)
        if (job.engine == "anycubicslicernext" and settings.get("flush_settings") is not None
                and (settings.get("process_overrides") or {}).get("enable_prime_tower") in ("0", 0, False)):
            raise ValueError("Anycubic manual tower purge conflicts with Enable prime tower = Off in Process settings.")
    except ValueError as exc:
        raise SlicerExecutionError(str(exc)) from exc
    if job.engine == "snapmakerorca":
        if settings.get("flush_settings") is not None:
            raise SlicerExecutionError(
                "Snapmaker U1 independent-head custom flushing has no verified "
                "native mapping; retain the selected original U1 process.")
        if settings.get("prime_tower") is not None and (
                settings.get("multi_material_test") is not True):
            raise SlicerExecutionError(
                "Snapmaker user-positioned native tower is verified only for "
                "offline 2.4.1 independent multi-tool slicing.")
    if settings.get("multi_material_test") is True:
        if job.engine == "crealityprint":
            single_painted = (len(objects) == 1 and isinstance(objects[0], dict)
                              and bool((objects[0].get("colour_paint") or {}).get("regions")))
            if not (2 <= len(objects) <= EXPANDED_MODEL_LIMIT or single_painted):
                raise SlicerExecutionError(
                    "Creality CFS slicing needs two assigned parts, a qualified expanded plate, or one painted model.")
            if any(item.get("process_overrides") for item in objects):
                raise SlicerExecutionError(
                    "Creality colour test cannot combine unverified per-object overrides.")
            if len(objects) != 1 and any(
                    (item.get("support_paint") or {}).get("regions") or
                    (item.get("seam_paint") or {}).get("regions") or
                    (item.get("fuzzy_skin_paint") or {}).get("regions") or
                    (item.get("variable_layer_profile") or {}).get("bands")
                    for item in objects):
                raise SlicerExecutionError(
                    "Creality native facet painting and variable-layer tests require one colour-painted model.")
            if len(objects) > 1 and any(
                    (item.get("colour_paint") or {}).get("regions") or
                    (item.get("colour_paint") or {}).get("faces")
                    for item in objects):
                raise SlicerExecutionError(
                    "Creality colour painting test is currently limited to one model.")
        elif settings.get("creality_auto_arrange_offline"):
            raise SlicerExecutionError("Creality auto-arrangement is incompatible with this engine.")
        # This admits native G-code generation only. Any printer upload/start
        # remains an independent, explicitly confirmed connection operation;
        # offline tool assignments never certify physical feeder mapping.
        try:
            if job.engine == "elegooslicer":
                topology, _bindings, _palette = plan_native_multimaterial(
                    job, settings=settings)
                if elegoo_canvas_semantic and len(_palette) != 2:
                    raise ValueError("Combined Elegoo CANVAS seam/fuzzy requires two native filaments.")
                if elegoo_combined_colour_support and len(_palette) not in (2, 4):
                    raise ValueError(
                        "Combined Elegoo CANVAS support and colour requires two or four native filaments.")
                if topology != "single_nozzle_changer":
                    raise ValueError(
                        "Native Elegoo CANVAS execution requires "
                        "a single-nozzle MMS printer.")
            elif anycubic_two_support:
                from .slicer_anycubic_native_process import validate_two_model_support_tools
                topology, bindings, _palette = plan_native_multimaterial(job, settings=settings)
                if topology != "single_nozzle_changer":
                    raise ValueError("Anycubic painted supports require the native single-nozzle topology.")
                validate_two_model_support_tools(objects, printer_id=job.printer_id, bindings=bindings)
            else:
                # Preserve the existing planner call contract for the other
                # engines; their admission tests may use independently mocked
                # material planners and must never rely on Elegoo's return
                # shape.
                plan_native_multimaterial(job, settings=settings)
            if (job.engine in {"elegooslicer", "snapmakerorca", "anycubicslicernext"}
                    and plain_multifilament_models(objects)):
                independent_plate_geometry(job.printer_profile)
            else:
                trusted_plate_dimensions(job.printer_profile)
        except (MaterialRoutingError, ValueError, KeyError, TypeError) as exc:
            raise SlicerExecutionError(str(exc)) from exc
        for item in objects:
            overrides = item.get("process_overrides") or {}
            if not isinstance(overrides, dict) or set(overrides) - VERIFIED_OBJECT_PROCESS_KEYS:
                raise SlicerExecutionError(
                    "Only verified per-object wall and infill overrides are supported in multi-colour tests."
                )
        return True
    # One physical bay can annotate an otherwise ordinary single-filament
    # Orca slice. Do not convert the bay number into a native tool index.
    try:
        single_material_slice_assignment(
            objects,
            printer_id=getattr(job, "printer_id", None),
            selected_filament_profile_id=getattr(job, "filament_profile_id", None),
            slot_filament_profiles=settings.get("slot_filament_profiles") or [],
            material_tool_bindings=settings.get("material_tool_bindings") or [],
        )
    except MaterialRoutingError as exc:
        raise SlicerExecutionError(str(exc)) from exc
    if job.engine == "prusaslicer":
        # Only strictly single-material STL geometry is admitted. The plate
        # adapter bakes translations, rotations and scales into native STL
        # vertices; a dedicated worker flag preserves this exact placement.
        if not job.printer_profile_id:
            raise SlicerExecutionError("Select a native printer profile for slicing.")
        if objects and not 1 <= len(objects) <= 200:
            raise SlicerExecutionError("Prusa plate model count is invalid.")
        return True
    if job.engine not in {"orcaslicer", "crealityprint", "bambustudio", "snapmakerorca", "elegooslicer", "anycubicslicernext"}:
        raise SlicerExecutionError("This engine does not yet support native build-plate slicing.")
    # Bambu and Orca both import 3MF per-object extruder settings and native
    # paint_color facets. Other object-specific channels follow the same
    # feature-specific validation below, never an entire-engine ban.
    if job.engine == "crealityprint":
        # Creality receives the same validated STL/3MF geometry route, but
        # Orca-only per-object modifiers must not be silently discarded.
        if (not native_modifier_request and
                any(isinstance(item, dict) and item.get("process_overrides")
                    for item in objects)):
            raise SlicerExecutionError(
                "Per-object process overrides are not yet supported by Creality Print.")
        if settings.get("process_overrides"):
            raise SlicerExecutionError(
                "Custom process overrides are not yet supported by Creality Print.")
        if settings.get("multi_material_test"):
            if len(objects) != 2:
                raise SlicerExecutionError(
                    "Creality Print project slicing requires two assigned models.")
            if any((item.get("colour_paint") or {}).get("regions") or
                   (item.get("colour_paint") or {}).get("faces")
                   for item in objects):
                raise SlicerExecutionError(
                    "Creality colour-painted models require a future native 3MF route.")
    if not isinstance(objects, list) or not 1 <= len(objects) <= 200:
        raise SlicerExecutionError("Plate model list is invalid.")
    for item in objects:
        if not isinstance(item, dict):
            raise SlicerExecutionError("Invalid plate object.")
        overrides = item.get("process_overrides") or {}
        if not isinstance(overrides, dict):
            raise SlicerExecutionError("Invalid per-object process settings.")
        allowed_object_keys = (VERIFIED_OBJECT_PROCESS_KEYS | {"enable_support"}
                               if job.engine == "snapmakerorca"
                               else VERIFIED_OBJECT_PROCESS_KEYS)
        if job.engine == "snapmakerorca":
            from .slicer_process_settings import validate_process_overrides
            try:
                validate_process_overrides(overrides)
            except ValueError as exc:
                raise SlicerExecutionError("Invalid native per-object process setting.") from exc
        if set(overrides) - allowed_object_keys:
            raise SlicerExecutionError(
                "This draft uses per-object settings that have not passed real Orca "
                "G-code verification. Wall loops and sparse infill density are "
                "currently verified; save the draft to retain other settings."
            )
    if not job.printer_profile_id:
        raise SlicerExecutionError("Select a native printer profile for slicing.")
    # The single unchanged STL execution path uses Orca's native arrange
    # rather than producing a 3MF plate. It must not be gated by the stricter
    # geometry validation reserved for generated 3MF placement.
    if _single_unmodified_stl(objects):
        return True
    try:
        if job.engine in INDEPENDENT_ENGINES and plain_placement(objects):
            independent_plate_geometry(job.printer_profile)
        else:
            trusted_plate_dimensions(job.printer_profile)
    except ValueError as exc:
        raise SlicerExecutionError(
            "Edited or multi-model 3MF plate requires supported native rectangular "
            "build dimensions; review the selected printer profile."
        ) from exc
    return True


def validate_scheduling(job, installed=None):
    """Pure admission check; caller must hold a row lock before queueing."""
    if job.engine == "cura":
        from .slicer_cura_jobs import validate_cura_job
        if job.status != "draft":
            raise SlicerExecutionError("Only unscheduled slice drafts can be queued.")
        validate_cura_job(job)
        return True
    from .slicer_prusa3_job import is_stock_job, validate_stock_job
    if is_stock_job(job):
        if job.status != "draft":
            raise SlicerExecutionError("Only unscheduled slice drafts can be queued.")
        try:
            validate_stock_job(job, installed)
        except (ValueError, OSError) as exc:
            raise SlicerExecutionError(str(exc)) from None
        return True
    _validate_plate_execution(job)
    if job.status != "draft" or job.output_asset_id:
        raise SlicerExecutionError("Only unscheduled slice drafts can be queued.")
    if not installed:
        raise SlicerExecutionError("No verified isolated slicing worker is enabled.")
    installation = validate_engine_selection(job.engine, job.engine_version, installed)
    installation["binary_sha256"] = installed[job.engine].get("binary_sha256")
    if not job.printer.is_active or job.printer.owner_id != job.owner_id:
        raise SlicerExecutionError("Selected printer is inactive or unavailable.")
    if job.input_asset.owner_id != job.owner_id or job.input_asset.category != "mesh":
        raise SlicerExecutionError("Input model no longer belongs to this job.")
    resolved = {}
    for kind in ("printer", "filament", "process"):
        profile = getattr(job, f"{kind}_profile", None)
        resolved[kind] = _check_profile_integrity(profile, job, kind)
    if job.engine == "snapmakerorca":
        from .slicer_snapmaker_adapter import check_profile_compatibility, SnapmakerMappingError
        try:
            native_printer = _execution_printer_profile(
                job.printer_profile, resolved["printer"], resolved["process"])
            check_profile_compatibility(native_printer, resolved["process"], resolved["filament"])
        except SnapmakerMappingError as exc:
            raise SlicerExecutionError(str(exc)) from exc
    return True



def validate_queue_plate_geometry(job):
    """Check owned model envelopes before committing any queued state."""
    plate = (job.settings or {}).get("plate_objects") or []
    if len(plate) > 1:
        # The UI disables conflicting plates, but an older saved draft
        # or a direct API call must not bypass the same safety rule.
        owned = {str(row.pk): row for row in FileAsset.objects.filter(
            pk__in=[item["asset_id"] for item in plate],
            owner_id=job.owner_id, category="mesh")}
        try:
            validate_plate_collisions((
                item, _read_owned_file(owned[str(item["asset_id"])],
                                       job.owner_id, input_model_budget(), "Plate STL")
            ) for item in plate)
        except PlateCollisionError as exc:
            raise SlicerExecutionError(
                "Model-envelope overlap check: " + str(exc)
            ) from exc
        except (KeyError, ValueError) as exc:
            raise SlicerExecutionError(
                "Build plate geometry could not be checked. "
                "Please reopen the draft and inspect the model transforms."
            ) from exc
    return plate


def _draft_bed_identity(job):
    return job.engine, job.engine_version, job.printer_profile_id


def queue_draft(job_id, user):
    installed = verified_installation()
    # Older drafts may still store "default". Resolve only those drafts with
    # a matching worker and never fetch upstream metadata under a row lock.
    bed_identity = None
    declared_bed = None
    if installed:
        legacy = SliceJob.objects.select_related("printer_profile").filter(
            pk=job_id, owner=user, status="draft", plate="default",
            engine__in=NATIVE_PLATE_ENGINES & set(installed),
        ).first()
        if (legacy and legacy.printer_profile_id and
                legacy.printer_profile.owner_id == legacy.owner_id):
            bed_identity = _draft_bed_identity(legacy)
            try:
                declared_bed = inspect_engine_plates(legacy.printer_profile)["default"]
            except (SlicerProfileError, ValueError, OSError, TypeError):
                pass
    with transaction.atomic():
        job = SliceJob.objects.select_for_update(of=("self",)).select_related(
            "owner", "printer", "input_asset",
            "printer_profile", "filament_profile", "process_profile",
        ).filter(pk=job_id, owner=user).first()
        if not job:
            raise SlicerExecutionError("Slice draft not found.")
        validate_scheduling(job, installed)
        fields = ["status", "progress", "message", "updated_at"]
        if job.engine in NATIVE_PLATE_ENGINES and job.plate == "default":
            if not declared_bed or bed_identity != _draft_bed_identity(job):
                raise SlicerExecutionError(
                    "No verified default build plate is available. Open the draft and "
                    "choose the fitted build plate or a printer profile that declares one before slicing."
                )
            job.plate = declared_bed
            fields.append("plate")
        plate = validate_queue_plate_geometry(job)
        if job.engine == "cura":
            from .slicer_cura_runtime import admit_cura_job
            admit_cura_job(job)
        job.status = "queued"
        job.progress = 0
        job.message = "Queued for the isolated slicing worker."
        job.save(update_fields=fields)
    try:
        publish_queued_slice(job, model_count=len(plate))
    except Exception:
        restore_unpublished_slice_drafts([job])
        raise SlicerExecutionError("Slicing queue is unavailable.") from None
    return job


def publish_queued_slice(job, *, model_count):
    from .tasks import execute_slice_job_task

    soft, hard = slicer_task_time_limits(model_instances=max(1, model_count))
    execute_slice_job_task.apply_async(args=[str(job.pk)], soft_time_limit=soft, time_limit=hard)


def restore_unpublished_slice_drafts(jobs):
    # Do not undo a job already claimed by the worker after an uncertain broker reply.
    with transaction.atomic():
        SliceJob.objects.filter(pk__in=[job.pk for job in jobs], status="queued").update(
            status="draft", message="Worker queue is unavailable; no slice was started.", updated_at=timezone.now(),
        )


def _read_owned_file(asset, owner_id, maximum, label):
    if asset.owner_id != owner_id or not asset.file:
        raise SlicerExecutionError(f"{label} file is unavailable.")
    try:
        # Open through storage, not FieldFile.open(): the encrypted backend
        # decrypts into a temporary File which FieldFile can cache after close.
        # Reopening that cached File may attempt a filesystem path rather than
        # decrypting the private object afresh.
        with asset.file.storage.open(asset.file.name, "rb") as stream:
            data = stream.read(maximum + 1)
    except (OSError, ValueError) as exc:
        logger.warning("Slicer source read failed (%s, asset=%s): %s: %s",
                       label, asset.pk, type(exc).__name__, exc)
        raise SlicerExecutionError(f"{label} file cannot be read.") from exc
    if not data or len(data) > maximum:
        raise SlicerExecutionError(f"{label} exceeds the size limit.")
    return data


def _single_unmodified_stl(plate):
    """Only bypass 3MF when Orca's native STL arrange preserves user intent.

    Any model repositioning, scaling or rotation remains on the explicit
    project path, where it can be reproduced faithfully.
    """
    if not isinstance(plate, list) or len(plate) != 1 or not isinstance(plate[0], dict):
        return False
    item = plate[0]
    if (item.get("modifier_volumes") or item.get("process_overrides") or (item.get("variable_layer_profile") or {}).get("bands")
            or (item.get("support_paint") or {}).get("regions")
            or (item.get("seam_paint") or {}).get("regions")
            or (item.get("fuzzy_skin_paint") or {}).get("regions")):
        return False  # Native object or variable-layer settings must never fall back to plain STL.
    try:
        if any(float(item.get(key, 0) if key == "z_mm" else item[key]) != expected for key, expected in (
            ("x_mm", 0), ("y_mm", 0), ("z_mm", 0), ("rotation_deg", 0),
            ("scale_percent", 100),
        )):
            return False
        if any(abs(float(v)) > 1e-7 for v in item.get("rotation_xyz_deg", [0, 0])):
            return False
        xyz = item.get("scale_xyz_percent", [100, 100, 100])
        return isinstance(xyz, (list, tuple)) and len(xyz) == 3 and all(
            float(value) == 100 for value in xyz
        )
    except (ValueError, TypeError, KeyError, OverflowError):
        return False


def process_queued_job(job_id):
    """At most one active run; worker loss becomes a failed, never resent job."""
    from .slicer_progress import IN_WORKER, PREPARING, VALIDATING, report_phase

    task_started = time.monotonic()
    installed = verified_installation()
    with transaction.atomic():
        job = SliceJob.objects.select_for_update(of=("self",)).select_related(
            "owner", "input_asset", "printer",
            "printer_profile", "filament_profile", "process_profile",
        ).filter(pk=job_id).first()
        if not job or job.status != "queued":
            return {"status": "skipped"}
        try:
            validate_scheduling_for_worker(job, installed)
        except (SlicerExecutionError, ValueError):
            job.status = "failed"
            job.message = "The verified worker or native profiles are no longer available."
            job.save(update_fields=["status", "message", "updated_at"])
            return {"status": "failed"}
        job.status = "running"
        job.progress = 0
        job.message = PREPARING
        job.save(update_fields=["status", "progress", "message", "updated_at"])
    stage = "reading the source STL"
    try:
        if job.engine == "cura":
            from .slicer_cura_jobs import execute_cura_job
            stage = "qualifying and saving the private Cura slice"
            asset = execute_cura_job(job)
            try:
                from .tasks import warm_gcode_preview_task
                warm_gcode_preview_task.delay(str(asset.pk))
            except Exception:
                logger.warning("Preview warming could not be queued for %s", asset.pk, exc_info=True)
            return {"status": "completed", "asset_id": str(asset.pk)}
        from .slicer_prusa3_job import is_stock_job, execute_stock_job
        if is_stock_job(job):
            stage = "qualifying and saving the private Prusa 3 stock slice"
            asset = execute_stock_job(job, installed)
            try:
                from .tasks import warm_gcode_preview_task
                warm_gcode_preview_task.delay(str(asset.pk))
            except Exception:
                logger.warning("Preview warming could not be queued for %s", asset.pk, exc_info=True)
            return {"status": "completed", "asset_id": str(asset.pk)}
        # Decode immutable private paint assets in memory only. The database
        # job retains compact references and is never overwritten with masks.
        job.settings = expand_painted_settings(job.owner, job.settings or {})
        model = _read_owned_file(job.input_asset, job.owner_id, input_model_budget(), "Model")
        model_format = "stl"
        material_result = None
        from .slicer_display_colours import (
            apply_job_palette, loaded_slot_colours, resolve_loaded_job_palettes,
        )
        slot_colours = None
        prusa_placed_stl = False
        creality_placed_stl = False
        creality_plain_plate = False
        independent_objects = None
        is_multi_test = (job.settings or {}).get("multi_material_test") is True
        plate = (job.settings or {}).get("plate_objects")
        labelled_multifilament = is_multi_test and plain_multifilament_models(plate)
        material_dimensions = None
        elegoo_semantic_channels = set()
        if job.engine == "elegooslicer" and plate:
            from .slicer_snapmaker_adapter import semantic_channels
            elegoo_semantic_channels = {
                channel for obj in plate if isinstance(obj, dict)
                for channel in semantic_channels(obj)
            }
        from .slicer_elegoo_combined import (
            eligible_canvas_colour_support, eligible_elegoo_multi_support,
            eligible_elegoo_multi_semantic, eligible_canvas_colour_semantic, eligible_elegoo_seam_modifier,
            eligible_elegoo_colour_layers, eligible_elegoo_seam_negative,
            eligible_elegoo_verified_paint_transform)
        elegoo_canvas_semantic = (eligible_canvas_colour_semantic(
            plate, version=job.engine_version, multimaterial=is_multi_test)
            if job.engine == "elegooslicer" else None)
        elegoo_combined_colour_support = (
            job.engine == "elegooslicer" and
            eligible_canvas_colour_support(
                plate, version=job.engine_version, multimaterial=is_multi_test))
        elegoo_multi_support = (
            job.engine == "elegooslicer" and
            eligible_elegoo_multi_support(
                plate, version=job.engine_version, multimaterial=is_multi_test))
        elegoo_multi_semantic = (job.engine == "elegooslicer" and
            eligible_elegoo_multi_semantic(plate, version=job.engine_version,
                multimaterial=is_multi_test))
        elegoo_support = "support_paint" in elegoo_semantic_channels
        snapmaker_semantic = None
        if job.engine == "snapmakerorca" and plate:
            from .slicer_snapmaker_adapter import semantic_channels
            if any(semantic_channels(obj) for obj in plate):
                snapmaker_semantic = "plate"
        snapmaker_painted = (job.engine=="snapmakerorca" and is_multi_test
                             and isinstance(plate,list) and 1 <= len(plate) <= 200
                             and any(isinstance(row, dict) and (row.get("colour_paint") or {}).get("regions")
                                     for row in plate))
        from .slicer_modifier_volumes import eligible_anycubic_painted_region
        anycubic_painted_region = eligible_anycubic_painted_region(
            plate, engine=job.engine, version=job.engine_version,
            settings=job.settings or {})
        stage = "verifying independent modifier and negative-volume coverage"
        try:
            assert_native_plate_volume_coverage(plate, job.settings or {})
        except ValueError as exc:
            raise SlicerExecutionError(str(exc)) from exc
        stage = "reading the source STL"
        has_native_modifiers = bool(plate and any(
            item.get("modifier_volumes") for item in plate if isinstance(item, dict)))
        if plate:
            # Every source remains owner-scoped and verified at execution time;
            # arbitrary file paths and external 3MF projects are never accepted.
            source_models = []
            verified_sources = {}
            for item in plate:
                asset_id = item["asset_id"]
                if asset_id not in verified_sources:
                    asset = FileAsset.objects.filter(
                        pk=asset_id, owner_id=job.owner_id, category="mesh",
                    ).first()
                    if not asset:
                        raise SlicerExecutionError("A source STL is no longer available.")
                    raw = _read_owned_file(
                        asset, job.owner_id, input_model_budget(), "Plate STL")
                    if asset.sha256 and hashlib.sha256(raw).hexdigest() != asset.sha256:
                        raise SlicerExecutionError("A plate STL has changed since import.")
                    verified_sources[asset_id] = raw
                source_models.append((item, verified_sources[asset_id]))
            if elegoo_multi_support or elegoo_multi_semantic:
                # Two correct-looking support paths cannot independently
                # certify masks that occupy the same physical source columns.
                # Reuse MakerVault's exact transformed semantic target audit.
                from .slicer_snapmaker_semantic_exclusivity import validate_separate_semantic_targets
                width, depth = trusted_plate_dimensions(job.printer_profile)
                try:
                    validate_separate_semantic_targets(
                        source_models, bed_width=width, bed_depth=depth)
                except (ValueError, TypeError, KeyError) as exc:
                    raise SlicerExecutionError(
                        "Elegoo native two-model support masks must target independent plate regions.") from exc
            if job.engine == "prusaslicer" and is_multi_test:
                # The dedicated owner-bound MMU/XL adapter builds native 3MF
                # directly from these verified sources below.
                pass
            elif job.engine == "prusaslicer" and (has_native_modifiers or any(
                    item.get("process_overrides") or
                    (item.get("variable_layer_profile") or {}).get("bands") or
                    (item.get("support_paint") or {}).get("regions") or
                    (item.get("seam_paint") or {}).get("regions") or
                    (item.get("fuzzy_skin_paint") or {}).get("regions")
                    for item in plate)):
                stage = "building qualified native Prusa project"
                from .slicer_prusa_3mf import build_prusa_native_3mf
                width, depth = trusted_plate_dimensions(job.printer_profile)
                model = build_prusa_native_3mf(source_models, bed_width=width, bed_depth=depth)
                model_format = "3mf"
            elif has_native_modifiers and not snapmaker_painted:
                width, depth = trusted_plate_dimensions(job.printer_profile)
                if is_multi_test and not anycubic_painted_region:
                    raise SlicerExecutionError(
                        "Native modifier and multi-material combinations require separate real-binary acceptance.")
                if anycubic_painted_region:
                    # Reuse the owner-scoped two-tool native material exporter:
                    # it already carries painted base facets and signed native
                    # region component metadata. Never fabricate T0/T1 bindings.
                    stage = "assembling audited Anycubic painted native region"
                    material_result = prepare_job_multimaterial(
                        job, source_models, bed_width=width, bed_depth=depth)
                    if (len(material_result["filament_profiles"]) != 2
                            or set(material_result["expected_tools"]) != {0, 1}):
                        raise SlicerExecutionError(
                            "Anycubic painted regions require exactly two bound native materials.")
                    model = material_result["model_3mf"]
                else:
                    stage = "assembling non-printing native modifier components"
                    from .slicer_modifier_3mf import export_modifier_3mf_fixture
                    # Every source remains owner-scoped and SHA-verified.
                    model = export_modifier_3mf_fixture(
                        source_models, bed_width=width, bed_depth=depth)
                model_format = "3mf"
            elif is_multi_test:
                stage = "preparing the native multi-filament test plate"
                if job.engine == "crealityprint":
                    width, depth = trusted_plate_dimensions(job.printer_profile)
                    slot_colours = loaded_slot_colours(job)
                    material_result = prepare_creality_positioned_project(
                        job, source_models, bed_width=width, bed_depth=depth,
                        slot_colours=slot_colours)
                    model = material_result["project_geometry"]
                    model_format = "3mf"
                else:
                    extra_geometry = {}
                    if (labelled_multifilament and
                            job.engine in {"elegooslicer", "snapmakerorca", "anycubicslicernext"}):
                        width, depth, origin, excluded = independent_plate_geometry(job.printer_profile)
                        extra_geometry = {"bed_origin": origin, "excluded_rects": excluded}
                        material_dimensions = (width, depth)
                    else:
                        width, depth = trusted_plate_dimensions(job.printer_profile)
                    material_result = prepare_job_multimaterial(
                        job, source_models, bed_width=width, bed_depth=depth, **extra_geometry,
                    )
                    model = material_result["model_3mf"]
                    model_format = "3mf"
            elif _single_unmodified_stl(plate):
                # Avoid an unnecessary 3MF round trip for one untransformed
                # model. The validated native STL CLI path performs its own
                # auto-arrangement and uses the same approved profiles.
                model = source_models[0][1]
                model_format = "stl"
                logger.info("Slicing job %s: using direct validated STL path", job.pk)
            elif (job.engine == "crealityprint" and
                  _plate_builder(source_models) is build_compound_plate_3mf):
                # Package this plate after resolving the job's effective
                # profiles. The native project loader preserves placement;
                # the STL CLI arranger can move or rotate the combined mesh.
                creality_plain_plate = True
            elif job.engine in INDEPENDENT_ENGINES and plain_placement(plate):
                stage = "assembling the build plate 3MF"
                width, depth, origin, exclusions = independent_plate_geometry(job.printer_profile)
                if job.engine == "prusaslicer":
                    from .slicer_prusa_3mf import build_prusa_native_3mf
                    model = build_prusa_native_3mf(source_models, bed_width=width, bed_depth=depth)
                else:
                    model = build_plate_3mf(
                        source_models, bed_width=width, bed_depth=depth,
                        bed_origin=origin, excluded_rects=exclusions,
                        preserve_native_object_placement=True)
                model_format = "3mf"
                independent_objects = len(source_models)
            elif job.engine == "prusaslicer":
                stage = "baking verified native Prusa single-material plate geometry"
                from .slicer_prusa_plate import build_prusa_placed_stl
                width, depth = trusted_plate_dimensions(job.printer_profile)
                model = build_prusa_placed_stl(
                    source_models, bed_width=width, bed_depth=depth)
                model_format = "stl"
                prusa_placed_stl = True
            else:
                stage = "resolving native printer bed dimensions"
                width, depth = trusted_plate_dimensions(job.printer_profile)
                stage = "assembling the build plate 3MF"
                if elegoo_semantic_channels or snapmaker_semantic or (job.engine == "snapmakerorca" and any(
                        (item.get("variable_layer_profile") or {}).get("bands")
                        for item, _raw in source_models)):
                    model = build_plate_3mf(
                        source_models, bed_width=width, bed_depth=depth,
                        preserve_native_object_placement=True)
                else:
                    model = _plate_builder(source_models)(
                        source_models, bed_width=width, bed_depth=depth)
                model_format = "3mf"
        if job.engine == "prusaslicer" and is_multi_test:
            stage = "executing qualified offline Prusa MMU/XL material job"
            from .slicer_prusa_job_material import slice_prusa_workbench_material
            output = slice_prusa_workbench_material(job, source_models)
            stage = "validating and storing Prusa offline G-code"
            mesh_pngs = None
            try:
                from .slicer_mesh_thumbnails import prepared_plate_thumbnails
                from .slicer_gcode_thumbnails import THUMBNAIL, _native_thumbnail_replacement
                native_invalid = (THUMBNAIL.search(output)
                                  and _native_thumbnail_replacement(output) != output)
                if not THUMBNAIL.search(output) or native_invalid:
                    from .slicer_prusa_job_material import (
                        prepare_prusa_workbench_material,
                        resolve_prusa_workbench_display_colours,
                    )
                    _kind, plan = prepare_prusa_workbench_material(job)
                    colours = resolve_prusa_workbench_display_colours(
                        job, plan, source_models)
                    mesh_pngs = prepared_plate_thumbnails(
                        source_models, colours,
                        model_tools=[tool - 1 for tool in plan["tools"]],
                        paint_tools=plan.get("colour_tool_indices"),
                        plate_volumes=(job.settings or {}).get("plate_volumes"))
            except Exception:
                logger.warning("Prusa solid thumbnail unavailable for %s",
                               job.pk, exc_info=True)
            # The Prusa path must never substitute extrusion strokes for
            # a solid model. Native images are preserved; unrepresentable
            # modifier/CSG cases remain unthumbnailed until an evaluated
            # surface provider is available.
            asset = store_generated_gcode(
                job.pk, output, mesh_pngs=mesh_pngs, allow_path_fallback=False)
            try:
                from .tasks import warm_gcode_preview_task
                warm_gcode_preview_task.delay(str(asset.pk))
            except Exception:
                logger.warning("Prusa offline preview warm-up failed for %s",
                               asset.pk, exc_info=True)
            return {"status": "completed", "asset_id": str(asset.pk)}
        stage = "resolving native slicing profiles"
        profiles = []
        for kind in ("printer", "filament", "process"):
            stage = "resolving native " + kind + " profile"
            profile = getattr(job, f"{kind}_profile")
            data = _read_owned_file(profile.file_asset, job.owner_id, MAX_PROFILE, "Native profile")
            if hashlib.sha256(data).hexdigest() != profile.content_sha256:
                raise SlicerExecutionError("Native profile contents changed since verification.")
            profiles.append(resolved_native_profile(profile)
                            if job.engine in {"orcaslicer", "crealityprint", "bambustudio", "prusaslicer", "snapmakerorca", "elegooslicer", "anycubicslicernext"} else data)
        if job.engine == "prusaslicer":
            from .slicer_prusa_process_settings import apply_prusa_process_overrides
            stage = "applying verified native Prusa process settings"
            profiles[2] = apply_prusa_process_overrides(
                profiles[2], (job.settings or {}).get("process_overrides") or {})
            if any((item.get("support_paint") or {}).get("regions")
                   for item in (job.settings or {}).get("plate_objects", [])
                   if isinstance(item, dict)):
                from .slicer_prusa_process_settings import enable_prusa_painted_support
                profiles[2] = enable_prusa_painted_support(
                    profiles[2], enforcers_only=len(source_models) >= 2)
            if plate and any((row.get("seam_paint") or {}).get("regions")
                             for row in plate):
                from .slicer_prusa_seam_audit import prusa_qualified_seam_direction
                from .slicer_prusa_process_settings import qualify_prusa_seam_process
                directions = [
                    prusa_qualified_seam_direction(row)[1]
                    for row in plate if (row.get("seam_paint") or {}).get("regions")]
                if len(plate)>1 or any(direction!="front" for direction in directions):
                    profiles[2] = qualify_prusa_seam_process(profiles[2], "random")
        if job.engine == "snapmakerorca":
            # Reuse the MakerVault Orca-family editor-to-native adapters.
            # The isolated worker must still independently approve a pinned
            # Snapmaker binary and its exact CLI/3MF/toolchange fixtures.
            from .slicer_snapmaker_adapter import (
                prepare_job_profiles, SnapmakerMappingError,
            )
            stage = "mapping Snapmaker native settings"
            try:
                profiles[0] = _execution_printer_profile(
                    job.printer_profile, profiles[0], profiles[2]
                )
                profiles[2], profiles[1] = prepare_job_profiles(
                    engine=job.engine, version=job.engine_version,
                    process=profiles[2], filament=profiles[1],
                    printer=profiles[0], plate=job.plate,
                    plate_objects=(job.settings or {}).get("plate_objects") or [],
                    process_overrides=(job.settings or {}).get("process_overrides") or {},
                    printer_profile=job.printer_profile,
                    native_painted=snapmaker_painted,
                    native_multitool=is_multi_test,
                    native_semantic=snapmaker_semantic,
                )
            except (ValueError, SnapmakerMappingError) as exc:
                raise SlicerExecutionError(str(exc)) from exc
        if (job.engine == "snapmakerorca" and (job.settings or {}).get("prime_tower") is not None
                and str(json.loads(profiles[2]).get("enable_prime_tower", "1")) != "0"):
            profiles[2] = _apply_orca_prime_tower_position(
                profiles[2], job.settings["prime_tower"], job.printer_profile)
        if job.engine == "snapmakerorca" and material_result is not None:
            # Reuse the existing ordered MakerVault Orca multi-tool palette.
            # The official U1 fork passed 2- and 4-head *offline* spatial
            # deposition tests. Each user-owned filament still needs an exact
            # native machine compatibility and selected-plate temperature
            # check; T0 must agree with the legacy first-preset payload.
            from .slicer_snapmaker_adapter import prepare_native_multitool_palette
            stage = "mapping verified Snapmaker native tool palette"
            try:
                palette = prepare_native_multitool_palette(
                    profiles[0], profiles[2], material_result["filament_profiles"])
                derived = [
                    apply_orca_job_overrides(
                        profiles[2], item, job.plate,
                        (job.settings or {}).get("plate_objects") or [],
                        printer_profile=job.printer_profile,
                    )[1]
                    for item in palette
                ]
                derived[0] = profiles[1]
                material_result["filament_profiles"] = tuple(derived)
            except (ValueError, TypeError, UnicodeDecodeError, SnapmakerMappingError) as exc:
                raise SlicerExecutionError(
                    "The selected Snapmaker U1 native tool presets or plate temperatures are incompatible: "
                    + str(exc)) from exc
        if job.engine in {"orcaslicer", "elegooslicer", "anycubicslicernext"}:
            stage = "checking native printer/process compatibility"
            profiles[0] = _execution_printer_profile(
                job.printer_profile, profiles[0], profiles[2]
            )
            if job.engine == "elegooslicer":
                from .slicer_elegoo_official_profiles import unavailable_elegoo_machine_reason
                machine = json.loads(profiles[0])
                reason = unavailable_elegoo_machine_reason(machine.get("name"), job.engine_version)
                if reason and machine.get("retraction_distances_when_cut") in ("30", ["30"]):
                    raise SlicerExecutionError(reason)
            stage = "checking native printer/process compatibility"
            try:
                profiles[2], profiles[1] = apply_orca_job_overrides(
                    profiles[2], profiles[1], job.plate,
                    (job.settings or {}).get("plate_objects") or [],
                    printer_profile=job.printer_profile,
                )
            except ValueError as exc:
                # Only server-authored, canonical plate names appear in this
                # diagnostic. Never silently substitute cool-plate settings.
                raise SlicerExecutionError(str(exc)) from exc
            profiles[2] = apply_process_overrides(
                profiles[2], (job.settings or {}).get("process_overrides") or {},
            )
            if elegoo_semantic_channels:
                from .slicer_snapmaker_semantic_process import apply_semantic_modes
                native = json.loads(profiles[2])
                # Official Elegoo 1.5.3.5 A/B verifies native back/right
                # seam-face movement under the shared random preference.
                # Aligned mode fails the back-face source-local acceptance;
                # do not impose an unqualified upstream heuristic on users.
                # Left-face placement remains independently fail-closed.
                apply_semantic_modes(native, plate, elegoo_semantic_channels)
                profiles[2] = json.dumps(native, separators=(",", ":")).encode("utf-8")
            if job.engine == "anycubicslicernext" and plate:
                # All three native facet channels share the Orca-family
                # process settings. Previous code enabled support alone,
                # so a saved seam/fuzzy mask could reach the CLI while its
                # corresponding native process mode was never selected.
                # Admission is exact-version and limited to the reviewed source shapes.
                from .slicer_anycubic_native_process import map_anycubic_native_semantics
                from .slicer_native_version_qualification import anycubic_native_3mf_qualified
                try:
                    profiles[2] = map_anycubic_native_semantics(
                        profiles[2], plate, multi_model_qualified=(
                            anycubic_native_3mf_qualified(job.engine_version)
                            and is_multi_test and len(plate) == 2))
                except ValueError as exc:
                    raise SlicerExecutionError(str(exc)) from exc
            # Orca CLI otherwise exits 205 without identifying the conflicting
            # process setting. Keep the user's preset and requested paint intact.
            has_variable = any(
                isinstance(obj, dict) and
                bool((obj.get("variable_layer_profile") or {}).get("bands"))
                for obj in ((job.settings or {}).get("plate_objects") or [])
            )
            try:
                validate_orca_variable_support_compatibility(profiles[2], has_variable)
            except ValueError as exc:
                raise SlicerExecutionError(str(exc)) from exc
            if (material_result is not None and job.engine != "anycubicslicernext"
                    and (job.settings or {}).get("flush_settings") is not None):
                # Validated native process derivation, never a printer macro.
                # Painted regions can select a tool not used as the model's
                # default extruder, so the full ordered palette must supply
                # the physical slot-to-logical-tool mapping.
                from types import SimpleNamespace
                try:
                    ordered_routes = [
                        SimpleNamespace(slot_id=slot, tool_index=tool)
                        for slot, tool in material_result["tool_bindings"].items()
                    ]
                    profiles[2] = apply_orca_flush_settings(
                        profiles[2], job.settings["flush_settings"],
                        routes=ordered_routes,
                        tool_count=len(material_result["filament_profiles"]),
                        topology=material_result["topology"],
                    )
                except (MaterialRoutingError, ValueError) as exc:
                    raise SlicerExecutionError(str(exc)) from exc
            # Preserve the existing Orca process mapping exactly.
            profiles[2] = _apply_orca_prime_tower_position(
                profiles[2], (job.settings or {}).get("prime_tower"), job.printer_profile)
            if (job.engine == "anycubicslicernext" and is_multi_test and
                    isinstance(plate, list) and len(plate) == 2 and has_variable):
                # The native Kobra X two-model fixture only proved different Z
                # schedules with its shared tower disabled. Do not silently
                # discard a user-requested tower or reenable an untested mix.
                from .slicer_anycubic_native_process import map_anycubic_independent_layer_tower
                requested = (job.settings or {})
                explicit_tower = requested.get("prime_tower") is not None or (
                    (requested.get("process_overrides") or {}).get("enable_prime_tower") in
                    ("1", 1, True))
                try:
                    profiles[2] = map_anycubic_independent_layer_tower(
                        profiles[2], plate, explicit_tower=explicit_tower)
                except ValueError as exc:
                    raise SlicerExecutionError(str(exc)) from exc
            if material_result is not None:
                # The worker protocol checks byte equality between the legacy
                # first preset and the first member of the ordered palette.
                palette = list(material_result["filament_profiles"])
                palette[0] = profiles[1]
                material_result["filament_profiles"] = tuple(palette)
        if job.engine == "bambustudio":
            # Bambu native process keys share the validated slicer process
            # schema. Apply user-selected values to an in-memory copy only,
            # exactly like the existing Orca global process controls.
            try:
                profiles[2] = apply_process_overrides(
                    profiles[2], (job.settings or {}).get("process_overrides") or {})
            except (ValueError, TypeError, UnicodeDecodeError) as exc:
                raise SlicerExecutionError(
                    "Bambu native process settings could not be applied.") from exc
        if job.engine == "bambustudio":
            stage = "validating native Bambu build plate and filament temperatures"
            try:
                # Bambu Studio's native settings share the same named bed
                # temperature vectors and curr_bed_type field. Apply only to
                # worker-bound copies, retaining the original stored presets.
                selected = (material_result["filament_profiles"][0]
                            if material_result is not None else profiles[1])
                profiles[2], profiles[1] = apply_creality_plate(
                    profiles[2], selected, job.plate,
                    printer_profile=job.printer_profile)
                if material_result is not None:
                    resolved = [apply_creality_plate(
                        profiles[2], native, job.plate,
                        printer_profile=job.printer_profile)[1]
                        for native in material_result["filament_profiles"]]
                    material_result["filament_profiles"] = tuple(resolved)
                    # The legacy first-profile field and the first entry
                    # of the ordered palette must match byte-for-byte.
                    profiles[1] = resolved[0]
            except (ValueError, TypeError, UnicodeDecodeError, SlicerProfileError) as exc:
                raise SlicerExecutionError(str(exc)) from exc
        if job.engine == "crealityprint":
            stage = "validating native Creality build plate and filament temperatures"
            try:
                # Multi-material jobs use the assigned tool-0 filament,
                # not an unrelated single-filament Setup selection.
                first_filament = (material_result["filament_profiles"][0]
                                  if material_result is not None else profiles[1])
                profiles[2], profiles[1] = apply_creality_plate(
                    profiles[2], first_filament, job.plate,
                    printer_profile=job.printer_profile)
                if material_result is not None:
                    native_process = json.loads(profiles[2])
                    effective = effective_creality_plate(
                        job.plate, native_process, job.printer_profile)
                    if effective:
                        for native_filament in material_result["filament_profiles"]:
                            validate_plate_temperature(json.loads(native_filament), effective)
            except (ValueError, TypeError, UnicodeDecodeError, SlicerProfileError) as exc:
                raise SlicerExecutionError(str(exc)) from exc
        if job.engine == "crealityprint":
            # Apply the same strictly allowlisted process-only native changes
            # to a worker-bound copy. Never rewrite the imported preset or
            # quietly ignore controls visible in the interactive workbench.
            stage = "applying native Creality process settings"
            try:
                profiles[2] = apply_process_overrides(
                    profiles[2], (job.settings or {}).get("process_overrides") or {},
                )
            except (ValueError, SlicerProfileError) as exc:
                raise SlicerExecutionError(
                    "Creality process changes are not supported by this native profile."
                ) from exc
        if material_result is not None and job.engine == "bambustudio":
            # Bambu processes the 3MF per-object extruder or painted-facet
            # tool number against the same zero-based ordered filament palette.
            # Settings are job-local; never infer a tool from AMS bay position.
            if (job.settings or {}).get("flush_settings") is not None:
                from types import SimpleNamespace
                routes = [SimpleNamespace(slot_id=slot, tool_index=index)
                          for slot, index in material_result["tool_bindings"].items()]
                try:
                    profiles[2] = apply_bambu_flush_settings(
                        profiles[2], job.settings["flush_settings"],
                        routes=routes,
                        tool_count=len(material_result["filament_profiles"]),
                        topology=material_result["topology"])
                except (MaterialRoutingError, ValueError) as exc:
                    raise SlicerExecutionError(
                        "Invalid native Bambu multi-filament flushing settings.") from exc
            if (job.settings or {}).get("prime_tower") is not None:
                from .slicer_bambu_project import apply_bambu_prime_tower_position
                try:
                    bed_width, bed_depth = trusted_plate_dimensions(job.printer_profile)
                    profiles[2] = apply_bambu_prime_tower_position(
                        profiles[2], job.settings["prime_tower"],
                        bed_width=bed_width, bed_depth=bed_depth)
                except (SlicerProfileError, ValueError, TypeError) as exc:
                    raise SlicerExecutionError(
                        "Invalid native Bambu prime tower position.") from exc
        if material_result is not None and job.engine == "crealityprint":
            # Each filament in the palette is resolved from the authenticated
            # model-assigned slot. The legacy single-profile field must match
            # tool 0 for the worker contract; NEVER overwrite the selected
            # slot's native filament with the unrelated Setup default.
            # Preserve the profile copy validated for this specific bed type.
            profiles[1] = apply_creality_plate(
                profiles[2], material_result["filament_profiles"][0],
                job.plate, job.printer_profile)[1]
        # Take one snapshot before the worker runs. Native metadata follows
        # the material actually selected for this job, never the thumbnail.
        if slot_colours is None:
            slot_colours = loaded_slot_colours(job)
        if material_result is None:
            display_colours, physical_colours = resolve_loaded_job_palettes(
                job, plate, slot_colours=slot_colours)
            profiles[1], _ = apply_job_palette(profiles[1], None, physical_colours)
        else:
            display_colours, physical_colours = resolve_loaded_job_palettes(
                job, plate, material_result["tool_bindings"],
                len(material_result["filament_profiles"]), slot_colours=slot_colours)
            if material_result.get("tool_colours"):
                fallback = material_result["tool_colours"]
                display_colours = tuple(value or previous for value, previous in
                                        zip(display_colours, fallback, strict=True))
                physical_colours = tuple(value or previous for value, previous in
                                         zip(physical_colours, fallback, strict=True))
                material_result["tool_colours"] = physical_colours
            profiles[1], material_result["filament_profiles"] = apply_job_palette(
                profiles[1], material_result["filament_profiles"], physical_colours)
        if material_result is not None and job.engine == "elegooslicer":
            stage = "mapping native Elegoo CANVAS material vectors"
            from .slicer_elegoo_adapter import prepare_canvas_process
            try:
                profiles[2] = prepare_canvas_process(
                    profiles[0], profiles[2], material_result["filament_profiles"],
                    physical_colours)
                if len(material_result["filament_profiles"]) == 4 and eligible_elegoo_colour_layers(
                        plate, version=job.engine_version, multimaterial=is_multi_test):
                    if str(json.loads(profiles[2]).get("enable_prime_tower")) != "0":
                        raise SlicerExecutionError(
                            "Elegoo four-colour variable layers require Prime tower to be disabled in Process settings.")
            except (ValueError, TypeError, SlicerProfileError) as exc:
                raise SlicerExecutionError(str(exc)) from exc
        if creality_plain_plate:
            stage = "assembling a positioned Creality single-material project"
            width, depth = trusted_plate_dimensions(job.printer_profile)
            native_machine = json.loads(profiles[0])
            if native_machine.get("gcode_flavor") == "klipper":
                from .slicer_creality_qualification import reviewed_plain_creality_machine

                if not reviewed_plain_creality_machine(job.engine_version, native_machine):
                    raise SlicerExecutionError(
                        "Placed Creality Klipper plates need a reviewed Creality Print version. "
                        "Other versions have not passed placement verification.")
                from .slicer_creality_plate import build_creality_plain_native_project
                model = build_creality_plain_native_project(
                    source_models, printer=profiles[0], process=profiles[2],
                    filament=profiles[1], version=job.engine_version,
                    bed_width=width, bed_depth=depth)
                model_format = "3mf"
            else:
                # Non-Klipper firmware uses different object-exclusion
                # commands; leave its existing route outside this hotfix.
                stage = "baking verified Creality single-filament plate geometry"
                from .slicer_creality_plate import build_creality_single_filament_plate
                model = build_creality_single_filament_plate(
                    source_models, bed_width=width, bed_depth=depth)
                creality_placed_stl = True
                creality_plain_plate = False
        if has_native_modifiers and job.engine == "crealityprint":
            # Preserve the proven native 7.3.1 external-component project
            # structure without ever treating modifier meshes as printables.
            stage = "wrapping bounded modifier geometry in a Creality project"
            from .slicer_creality_modifier_project import (
                build_creality_modifier_native_project,
            )
            width, depth = trusted_plate_dimensions(job.printer_profile)
            model = build_creality_modifier_native_project(
                model, printer=profiles[0], filament=profiles[1],
                process=profiles[2], version=job.engine_version,
                bed_width=width, bed_depth=depth, label=job.pk)
        selected_creality_multicolor = False
        expanded_creality = bool(material_result is not None and material_result.get("creality_expanded"))
        if material_result is not None and job.engine == "crealityprint":
            stage = "building self-contained Creality native 3MF project"
            from .slicer_creality_project import build_creality_project_candidate
            from .slicer_creality_release_gate import selected_creality_multicolor_capability
            selected_creality_multicolor = selected_creality_multicolor_capability(
                profiles[0])
            width, depth = trusted_plate_dimensions(job.printer_profile)
            if expanded_creality:
                process_native = json.loads(profiles[2])
                if str(process_native.get("enable_prime_tower", "1")) != "1":
                    raise SlicerExecutionError(
                        "Expanded Creality slicing requires the native prime tower.")
                process_native["enable_prime_tower"] = "1"
                profiles[2] = json.dumps(process_native, separators=(",", ":")).encode()
            model = build_creality_project_candidate(
                material_result["project_geometry"],
                printer=profiles[0], process=profiles[2],
                filaments=material_result["filament_profiles"],
                tool_colours=material_result["tool_colours"],
                version=job.engine_version,
                prime_tower=(job.settings or {}).get("prime_tower"),
                flush_settings=(job.settings or {}).get("flush_settings"),
                tool_bindings=material_result["tool_bindings"],
                layer_ranges=material_result.get("layer_ranges"),
                bed_width=width, bed_depth=depth,
                require_verified_multicolor_purge=selected_creality_multicolor,
                expanded_material_count=(len(material_result["filament_profiles"])
                                         if expanded_creality else None),
                independent_labels=(labelled_multifilament and
                                    json.loads(profiles[0]).get("gcode_flavor") == "klipper"))
            model_format = "3mf"
        if material_result is not None and job.engine == "bambustudio":
            # Bambu's native 02.09.01.70 CLI requires the 3MF project's
            # filament ID/colour vectors when loading more than one filament.
            # Build these from exact owner-scoped native presets and the
            # already-validated logical tool bindings; never infer them from
            # the numeric CFS/AMS bay index.
            from .slicer_bambu_project import (
                add_bambu_project_settings, selected_bambu_tool_colours,
            )
            try:
                colours = selected_bambu_tool_colours(
                    (job.settings or {}).get("plate_objects") or [],
                    material_result["tool_bindings"],
                    len(material_result["filament_profiles"]), slot_colours=slot_colours)
                # Keep the resolved job palette authoritative; saved swatches
                # are only a fallback for unresolved logical tools.
                colours = tuple(resolved or fallback for resolved, fallback
                                in zip(physical_colours, colours, strict=True))
                model = add_bambu_project_settings(
                    model, printer=profiles[0], process=profiles[2],
                    filaments=material_result["filament_profiles"],
                    tool_colours=colours, version=job.engine_version)
            except (SlicerProfileError, ValueError, TypeError) as exc:
                raise SlicerExecutionError(
                    "Bambu multi-material project settings could not be validated: "
                    + str(exc)) from exc
        if snapmaker_painted:
            # Official v2.4.1 U1 source imports painted facet masks only on
            # component volumes. Preserve all MakerVault source polygons and
            # the selected owned native tool presets, then pin worker transport
            # to the exact component + material-vector contract.
            stage = "assembling source-verified Snapmaker native painted component"
            from .slicer_snapmaker_painted_project import add_snapmaker_painted_components
            try:
                model = add_snapmaker_painted_components(
                    model, printer=profiles[0], process=profiles[2],
                    filaments=material_result["filament_profiles"],
                    colours=physical_colours)
            except (SlicerProfileError,ValueError,TypeError) as exc:
                raise SlicerExecutionError(
                    "Snapmaker painted project could not map owned native components: "
                    + str(exc)) from exc
        if job.engine == "anycubicslicernext" and model_format == "3mf":
            # Admission is scoped to the software-qualified native 2.0.0.7
            # schema; other published engine versions remain installable but
            # need their own native 3MF qualification before using this route.
            # The isolated worker independently checks the signed-internal
            # request contract and refuses arbitrary vendor 3MF uploads.
            from .slicer_native_version_qualification import (
                anycubic_native_3mf_qualified, anycubic_requested_plate_features)
            requested_features = anycubic_requested_plate_features(plate or [])
            from .slicer_anycubic_native_process import qualified_two_model_support
            if qualified_two_model_support(plate or []):
                # The exact independent-support fixture proves this specific
                # colour/support combination; it does not certify other mixes.
                requested_features = tuple(
                    (set(requested_features) - {"combined_features"}) | {"independent_support_models"})
            if not anycubic_native_3mf_qualified(
                    job.engine_version, required_features=requested_features):
                raise SlicerExecutionError(
                    "This Anycubic version has not passed native qualification "
                    "for the requested painting, layers or modifier features.")
            if has_native_modifiers and (
                    (is_multi_test and not anycubic_painted_region)
                    or len(plate or []) != 1):
                raise SlicerExecutionError(
                    "Anycubic combined multi-tool/composite modifier projects require separate qualification.")
        elif job.engine == "anycubicslicernext" and is_multi_test:
            raise SlicerExecutionError("Anycubic multi-material jobs require a native 3MF source plate.")
        check_material_labels = (material_result is not None and labelled_multifilament
                                 and (job.engine == "bambustudio" or
                                      json.loads(profiles[0]).get("gcode_flavor") == "klipper"))
        if check_material_labels and job.engine != "crealityprint":
            profiles[2], _ = enable_object_labels(
                profiles[2], job.engine, filament=profiles[1])
            if job.engine == "anycubicslicernext":
                palette = material_result["filament_profiles"]
                # Apply the same established display-only fallback to any
                # uncoloured slot; respect explicitly selected spool colours.
                material_result["filament_profiles"] = tuple(
                    enable_object_labels(profiles[2], job.engine, filament=filament)[1]
                    for filament in palette)
                profiles[1] = material_result["filament_profiles"][0]
        if independent_objects is not None:
            profiles[2], profiles[1] = enable_object_labels(
                profiles[2], job.engine, filament=profiles[1])
        if model_format == "stl" and not (prusa_placed_stl or creality_placed_stl) and job.input_asset.sha256 and hashlib.sha256(model).hexdigest() != job.input_asset.sha256:
            raise SlicerExecutionError("Model contents changed since the job was prepared.")
        stage = "executing the isolated slicer worker"
        soft, _hard = slicer_task_time_limits(
            model_instances=max(1, len(plate or [])))
        elapsed = max(0, int(time.monotonic() - task_started))
        native_timeout = max(300, min(10800, soft - elapsed - 180))
        tower_flush_request = None
        if job.engine == "anycubicslicernext" and (job.settings or {}).get("flush_settings") is not None:
            from .slicer_anycubic_flush import native_tower_request
            tower_flush_request = native_tower_request(
                job.settings["flush_settings"], material_result["tool_bindings"])
        report_phase(job.pk, IN_WORKER)
        output = run_remote_job(
            job.pk, job.engine, job.engine_version, model,
            profiles[0], profiles[1], profiles[2],
            native_timeout_seconds=native_timeout,
            creality_placed_stl=creality_placed_stl,
            model_format=model_format,
            filament_profiles=(material_result["filament_profiles"]
                               if material_result is not None else None),
            creality_native_project=("plain-v1" if creality_plain_plate else
                                     "expanded-v1" if expanded_creality else
                                     material_result is not None and job.engine == "crealityprint"),
            native_modifier_project=has_native_modifiers and not snapmaker_painted and job.engine != "prusaslicer",
            anycubic_native_project=(job.engine == "anycubicslicernext" and model_format == "3mf"),
            anycubic_painted_region_project=anycubic_painted_region,
            **({"anycubic_tower_flush": tower_flush_request} if tower_flush_request else {}),
            anycubic_region_seam_project=(job.engine == "anycubicslicernext"
                and has_native_modifiers and any(
                    (row.get("seam_paint") or {}).get("regions")
                    for row in (plate or []) if isinstance(row, dict))),
            snapmaker_painted_project=snapmaker_painted,
            **({"elegoo_colour_semantic_project": elegoo_canvas_semantic} if elegoo_canvas_semantic else {}),
            **({"elegoo_colour_support_project": True} if elegoo_combined_colour_support else {}),
            **({"elegoo_colour_layer_project": True} if (
                job.engine == "elegooslicer" and eligible_elegoo_colour_layers(
                    plate, version=job.engine_version, multimaterial=is_multi_test)) else {}),
            **({"elegoo_seam_negative_project": True} if (
                job.engine == "elegooslicer" and has_native_modifiers and
                eligible_elegoo_seam_negative(
                    plate, version=job.engine_version, multimaterial=is_multi_test)) else {}),
            **({"elegoo_multi_support_project": True} if elegoo_multi_support else {}),
            **({"elegoo_multi_semantic_project": True} if elegoo_multi_semantic else {}),
            **({"prusa_placed_stl": True} if prusa_placed_stl else {}),
            **({"independent_objects": independent_objects} if independent_objects is not None else {}),
        )
        report_phase(job.pk, VALIDATING)
        if independent_objects is not None:
            stage = "verifying individual object exclusion controls"
            audit_independent_objects(output, independent_objects)
        if creality_plain_plate:
            stage = "verifying individual Creality exclusion controls"
            from .slicer_creality_plate import audit_creality_plain_object_labels
            audit_creality_plain_object_labels(output, expected=len(source_models))
        if check_material_labels:
            stage = "verifying individual object exclusion controls"
            audit_independent_objects(output, len(source_models))
        if material_result is not None:
            stage = "auditing multi-material tool selections and extrusion"
            try:
                audit_native_tool_usage(
                    output.decode("utf-8"),
                    expected_tools=set(material_result["expected_tools"]),
                )
            except (UnicodeDecodeError, MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError(
                    "Multi-colour test G-code did not pass the native tool/extrusion audit."
                ) from exc
        if (check_material_labels and job.engine == "bambustudio"
                and material_result["topology"] == "single_nozzle_changer"):
            stage = "auditing Bambu assigned model walls"
            from .slicer_bambu_material_audit import audit_bambu_assigned_walls
            width, depth = trusted_plate_dimensions(job.printer_profile)
            audit_bambu_assigned_walls(
                output, source_models, material_result["native_tool_indices"],
                printer=profiles[0], bed_width=width, bed_depth=depth)
        if material_result is not None and job.engine == "anycubicslicernext":
            # A tool appearing in G-code or on the purge tower is not proof
            # that its assigned owner-model actually prints with that tool.
            # Reuse the existing source-local, positive-E spatial auditor.
            stage = "auditing native Anycubic per-model logical filament deposition"
            from .slicer_anycubic_material_audit import audit_anycubic_native_plate
            from .slicer_native_version_qualification import (
                anycubic_expanded_materials_qualified, anycubic_full_materials_qualified,
                anycubic_independent_support_qualified)
            width, depth = material_dimensions or trusted_plate_dimensions(job.printer_profile)
            try:
                audit_anycubic_native_plate(
                    output, source_models, material_result["native_tool_indices"],
                    version=job.engine_version, bed_width=width, bed_depth=depth,
                    tool_bindings=material_result["tool_bindings"],
                    printer_id=job.printer_id,
                    reviewed_schema=anycubic_native_3mf_qualified(job.engine_version),
                    reviewed_independent_support=(len(source_models) == 2
                        and any((item.get("support_paint") or {}).get("regions") for item, _ in source_models)
                        and anycubic_independent_support_qualified(job.engine_version)),
                    reviewed_expansion=(len(material_result["tool_bindings"]) > 4
                                        and anycubic_expanded_materials_qualified(job.engine_version)),
                    reviewed_full_expansion=(len(material_result["tool_bindings"]) > 8
                                             and anycubic_full_materials_qualified(job.engine_version)))
            except (ValueError, MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError(
                    "Anycubic native G-code did not deposit each selected "
                    "logical filament within the assigned model.") from exc
        if material_result is not None and job.engine == "elegooslicer":
            stage = "auditing native Elegoo CANVAS per-model filament deposition"
            from .slicer_elegoo_material_audit import audit_elegoo_canvas_plate
            width, depth = material_dimensions or trusted_plate_dimensions(job.printer_profile)
            try:
                audit_elegoo_canvas_plate(
                    output, source_models, material_result["native_tool_indices"],
                    bed_width=width, bed_depth=depth,
                    tool_bindings=material_result["tool_bindings"],
                    printer_id=job.printer_id)
            except (ValueError, MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError(
                    "Native Elegoo CANVAS G-code does not deposit each assigned "
                    "filament inside its intended model.") from exc
        if (material_result is not None and job.engine == "elegooslicer"
                and (job.settings or {}).get("flush_settings") is not None):
            stage = "auditing selected Elegoo CANVAS firmware purge-length commands"
            from .slicer_elegoo_flush_audit import audit_elegoo_native_flush_commands
            try:
                audit_elegoo_native_flush_commands(
                    output, profiles[2], job.settings["flush_settings"],
                    tool_bindings=material_result["tool_bindings"])
            except (MaterialRoutingError, ValueError) as exc:
                raise SlicerExecutionError(
                    "Elegoo native M6211 commands did not verify the requested "
                    "directional filament flushing amounts.") from exc
        if elegoo_support:
            stage = "auditing native Elegoo support paint source regions"
            width, depth = trusted_plate_dimensions(job.printer_profile)
            try:
                for source in (source_models if (elegoo_multi_support or elegoo_multi_semantic) else source_models[:1]):
                    if not (source[0].get("support_paint") or {}).get("regions"):
                        continue
                    blocked = {region["slot"] for region in
                               (source[0].get("support_paint") or {}).get("regions", [])} == {1}
                    if blocked:
                        from .slicer_elegoo_support_blocker_audit import audit_elegoo_support_blocker
                        audit_elegoo_support_blocker(
                            output, source, bed_width=width, bed_depth=depth)
                    else:
                        from .slicer_elegoo_support_enforcer_audit import audit_elegoo_support_enforcer
                        offset = (0.0, 0.0)
                        if (job.engine == "elegooslicer" and
                                eligible_elegoo_verified_paint_transform(
                                    source[0], channel="support_paint",
                                    version=job.engine_version, multimaterial=is_multi_test)):
                            from .slicer_elegoo_seam_offset import elegoo_seam_tool_offset
                            offset = elegoo_seam_tool_offset(profiles[0])
                        audit_elegoo_support_enforcer(
                            output, source, bed_width=width, bed_depth=depth,
                            nozzle_xy_offset=offset)
            except (ValueError, MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError(
                    "Elegoo native support painting failed source-local G-code verification.") from exc
        if elegoo_semantic_channels & {"seam_paint", "fuzzy_skin_paint"}:
            stage = "auditing native Elegoo painted seam or fuzzy source regions"
            width, depth = trusted_plate_dimensions(job.printer_profile)
            try:
                if "seam_paint" in elegoo_semantic_channels:
                    from .slicer_elegoo_seam_audit import audit_elegoo_seam
                    from .slicer_elegoo_seam_offset import elegoo_seam_tool_offset
                    # Official CC2 JSON extruder_offset=0x1.5 means G-code
                    # tool coordinates lie 1.5mm below nozzle/model Y.
                    # Audit the *printed nozzle* location, not the firmware
                    # carriage coordinate; do not weaken the locality limit.
                    nozzle_offset = elegoo_seam_tool_offset(profiles[0])
                    for index, source in enumerate(source_models if elegoo_multi_semantic else source_models[:1]):
                        if not (source[0].get("seam_paint") or {}).get("regions"):
                            continue
                        audit_elegoo_seam(
                            output, source, bed_width=width, bed_depth=depth,
                            nozzle_xy_offset=nozzle_offset,
                            **({"base_tool": material_result["native_tool_indices"][index]} if elegoo_canvas_semantic else {}))
                if "fuzzy_skin_paint" in elegoo_semantic_channels:
                    from .slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
                    from .slicer_elegoo_seam_offset import elegoo_seam_tool_offset
                    for source in source_models if elegoo_multi_semantic else source_models[:1]:
                        if not (source[0].get("fuzzy_skin_paint") or {}).get("regions"):
                            continue
                        audit_elegoo_fuzzy_region(
                            output, source, bed_width=width, bed_depth=depth,
                            nozzle_xy_offset=elegoo_seam_tool_offset(profiles[0]))
            except (ValueError, MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError(
                    "Native Elegoo G-code failed the painted-source seam/fuzzy audit.") from exc
        if snapmaker_semantic:
            stage = "auditing native U1 localized support, seam or fuzzy deposition"
            width, depth = trusted_plate_dimensions(job.printer_profile)
            try:
                from .slicer_snapmaker_adapter import semantic_channels
                if len(source_models) > 1:
                    from .slicer_snapmaker_semantic_exclusivity import validate_separate_semantic_targets
                    validate_separate_semantic_targets(
                        source_models, bed_width=width, bed_depth=depth)
                for index, source in enumerate(source_models):
                    channels = semantic_channels(source[0])
                    if not channels:
                        continue
                    texture_channels = tuple(key for key in channels if key != "seam_paint")
                    if len(texture_channels) == 2:
                        from .slicer_snapmaker_combined_audit import audit_snapmaker_support_fuzzy
                        audit_snapmaker_support_fuzzy(
                            output, source, bed_width=width, bed_depth=depth)
                    if "seam_paint" in channels:
                        from .slicer_snapmaker_seam_audit import audit_snapmaker_seam
                        audit_snapmaker_seam(
                            output, source, bed_width=width, bed_depth=depth,
                            base_tool=material_result["native_tool_indices"][index] if material_result else None)
                    if len(texture_channels) == 1:
                        from .slicer_snapmaker_semantic_audit import audit_snapmaker_semantic_output
                        audit_snapmaker_semantic_output(
                            output, source, bed_width=width, bed_depth=depth,
                            kind=texture_channels[0])
            except (ValueError, MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError(
                    "Snapmaker 2.4.1 failed the native localized semantic "
                    "model-region deposition audit.") from exc
        if snapmaker_painted:
            stage = "auditing native U1 painted model-region material deposition"
            from .slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate
            width, depth = trusted_plate_dimensions(job.printer_profile)
            try:
                from .slicer_native_material_palette import native_colour_tool_maps
                colour_tools = native_colour_tool_maps(
                    plate, printer_id=job.printer_id, tool_bindings=material_result["tool_bindings"])
                expected = [{base_tool, *colours.values()} for base_tool, colours in
                            zip(material_result["native_tool_indices"], colour_tools)]
                audit_snapmaker_painted_plate(output, source_models, expected,
                                              bed_width=width, bed_depth=depth)
            except (ValueError,MaterialGcodeAuditError) as exc:
                raise SlicerExecutionError(
                    "Snapmaker 2.4.1 did not deposit every painted material on the source model.") from exc
        creality_dispatch = None
        if expanded_creality:
            stage = "auditing expanded Creality purge, extrusion and assigned model walls"
            from .slicer_creality_expanded import (
                audit_expanded_creality_output, audit_creality_assigned_parts)
            from .slicer_creality_release_gate import CrealityCfsGateError
            try:
                width, depth = trusted_plate_dimensions(job.printer_profile)
                audit_expanded_creality_output(
                    output, json.loads(profiles[0]), version=job.engine_version,
                    count=len(material_result["filament_profiles"]), width=width, depth=depth)
                audit_creality_assigned_parts(
                    output, source_models, tuple(
                        material_result["tool_bindings"][item["material_slot"]["slot_id"]]
                        for item, _raw in source_models), width=width, depth=depth)
                # This is an audited tool-to-saved-bay receipt, not physical
                # printer qualification. Only reviewed K2-family profiles
                # with an existing native CFS transport are considered.
                machine = json.loads(profiles[0])
                bindings = material_result["tool_bindings"]
                if machine.get("printer_model") in {"Creality K2", "Creality K2 Plus"}:
                    creality_dispatch = {
                        "schema": 1, "machine": machine["printer_model"],
                        "engine_version": job.engine_version,
                        "slots": [slot for slot, _ in sorted(bindings.items(), key=lambda pair: pair[1])],
                        "colours": list(material_result["tool_colours"]),
                    }
            except (CrealityCfsGateError, SlicerProfileError, ValueError) as exc:
                # This audit has server-authored messages; do not display values
                # from arbitrary parsing exceptions.
                error = SlicerExecutionError(str(exc) if isinstance(exc, CrealityCfsGateError)
                    else "Creality output could not be verified.")
                error.creality_output_check_failed = True
                raise error from exc
        if (material_result is not None and job.engine == "crealityprint"
                and selected_creality_multicolor and not expanded_creality):
            # An operator-selected native machine gate may be accepted only
            # when the real offline worker output contains balanced vendor
            # flushing. A failing candidate must never be stored as a
            # successful CFS slice; this is NOT printer dispatch approval.
            stage = "verifying native Creality multicolour purge evidence"
            from .slicer_creality_release_gate import (
                audit_creality_multicolor_gcode, CrealityCfsGateError)
            try:
                audit_creality_multicolor_gcode(output)
            except CrealityCfsGateError as exc:
                raise SlicerExecutionError(str(exc)) from exc
        if material_result is not None and job.engine == "crealityprint" and not expanded_creality:
            # Multi-STL auto-arrangement is native and cannot be inferred from
            # MakerVault's original plate coordinates. At minimum, prevent
            # extruding off-bed prime towers or auto-arranged parts from being
            # saved as a completed slice.
            stage = "checking Creality multi-material extrusion bounds"
            try:
                width, depth = trusted_plate_dimensions(job.printer_profile)
                audit_extrusion_xy_bounds(
                    output.decode("utf-8"), width=width, depth=depth,
                )
            except GcodeExtrusionBoundsError as exc:
                # The auditor emits only fixed, application-authored reasons.
                if str(exc) == "Generated G-code extrudes outside the native printable rectangle.":
                    raise SlicerExecutionError(
                        "Creality Print generated extrusion outside the native "
                        "printable area. Check model auto-arrangement and the "
                        "prime tower; G-code was not saved."
                    ) from exc
                raise SlicerExecutionError(
                    "Creality multi-material G-code coordinates could not be "
                    "verified; G-code was not saved."
                ) from exc
            except SlicerProfileError as exc:
                raise SlicerExecutionError(
                    "The selected Creality printer profile has no supported, "
                    "trusted rectangular printable area for this audit."
                ) from exc
            except (UnicodeDecodeError, ValueError) as exc:
                raise SlicerExecutionError(
                    "Creality generated G-code could not be decoded or "
                    "validated for printable-area bounds."
                ) from exc
        variable_test = next((
            (item.get("variable_layer_profile") or {}).get("bands")
            for item in (job.settings or {}).get("plate_objects", [])
            if isinstance(item, dict) and (item.get("variable_layer_profile") or {}).get("bands")
        ), None)
        if variable_test:
            stage = "auditing native variable layer height"
            try:
                if job.engine == "anycubicslicernext" and len(source_models) == 2:
                    # Global Z intervals can falsely approve a two-model
                    # project when only the first object's layers were
                    # honoured. Audit positive extrusion in both footprints.
                    from .slicer_anycubic_layer_audit import audit_anycubic_multi_object_layers
                    width, depth = trusted_plate_dimensions(job.printer_profile)
                    audit_anycubic_multi_object_layers(
                        output, source_models, bed_width=width, bed_depth=depth,
                        base_layer_mm=float(json.loads(profiles[2])["layer_height"]))
                elif job.engine in {"elegooslicer", "anycubicslicernext"}:
                    # Single-object deposited-Z audit, not CLI comments.
                    from .slicer_variable_layers import audit_native_positive_e_variable_layers
                    audit_native_positive_e_variable_layers(output, variable_test)
                elif job.engine == "bambustudio":
                    audit_bambu_variable_layers(output.decode("utf-8"), variable_test)
                elif job.engine == "snapmakerorca" and len(source_models) > 1:
                    from .slicer_prusa_spatial_layers import audit_prusa_multi_object_layer_ranges
                    width, depth = trusted_plate_dimensions(job.printer_profile)
                    audit_prusa_multi_object_layer_ranges(
                        output, source_models, bed_width=width, bed_depth=depth,
                        base_layer_mm=float(json.loads(profiles[2])["layer_height"]))
                elif job.engine == "prusaslicer":
                    if len(source_models) > 1:
                        from .slicer_prusa_spatial_layers import audit_prusa_multi_object_layer_ranges
                        from .slicer_prusa_native_resolution import parse_prusa_profile
                        process = parse_prusa_profile(profiles[2], "process")
                        width, depth = trusted_plate_dimensions(job.printer_profile)
                        audit_prusa_multi_object_layer_ranges(
                            output, source_models, bed_width=width, bed_depth=depth,
                            base_layer_mm=float(process["layer_height"]))
                    else:
                        from .slicer_prusa_layer_ranges import audit_prusa_variable_layers
                        audit_prusa_variable_layers(output.decode("utf-8"), variable_test)
                else:
                    audit_orca_variable_layers(output.decode("utf-8"), variable_test)
            except (UnicodeDecodeError, ValueError) as exc:
                engine_name = ("Bambu Studio" if job.engine == "bambustudio"
                               else "PrusaSlicer" if job.engine == "prusaslicer"
                               else "Elegoo Slicer" if job.engine == "elegooslicer"
                               else "Anycubic Slicer Next" if job.engine == "anycubicslicernext"
                               else "Orca")
                raise SlicerExecutionError(
                    engine_name + " did not produce the requested variable layer "
                    "heights. The generated G-code has not been approved or stored."
                ) from exc
        if (job.engine == "prusaslicer" and plate and
                any((row.get("seam_paint") or {}).get("regions") for row in plate)):
            stage = "auditing independent native Prusa selected seams"
            from .slicer_prusa_seam_audit import (
                audit_prusa_seam_enforcer_gcode, audit_prusa_multi_object_seam_gcode)
            width, depth = trusted_plate_dimensions(job.printer_profile)
            try:
                if len(plate)==1:
                    audit_prusa_seam_enforcer_gcode(
                        output,plate[0],bed_width=width,bed_depth=depth)
                else:
                    audit_prusa_multi_object_seam_gcode(
                        output,source_models,bed_width=width,bed_depth=depth)
            except ValueError as exc:
                raise SlicerExecutionError(
                    "Prusa native seam did not follow every painted model's selected face.") from exc
        if job.engine == "prusaslicer":
            painted_enforcers = any(
                any(region.get("slot") == 0 for region in
                    (item.get("support_paint") or {}).get("regions", []))
                for item in (job.settings or {}).get("plate_objects", [])
                if isinstance(item, dict))
            if painted_enforcers:
                stage = "auditing native Prusa painted support toolpaths"
                try:
                    if plate and len(plate) >= 2:
                        from .slicer_prusa_support_audit import audit_prusa_multi_object_support
                        width, depth = trusted_plate_dimensions(job.printer_profile)
                        audit_prusa_multi_object_support(
                            output, source_models, bed_width=width, bed_depth=depth)
                    else:
                        from .slicer_prusa_paint import audit_prusa_support_enforcer_gcode
                        audit_prusa_support_enforcer_gcode(output)
                except ValueError as exc:
                    raise SlicerExecutionError(
                        "Prusa native painted support enforcers produced no verified support paths."
                    ) from exc
        if (job.engine == "prusaslicer" and plate and 2 <= len(plate) <= 200 and
                any((row.get("fuzzy_skin_paint") or {}).get("regions")
                    for row in plate)):
            stage = "auditing independent native Prusa fuzzy skin toolpaths"
            from .slicer_prusa_fuzzy_audit import audit_prusa_multi_object_fuzzy
            width, depth = trusted_plate_dimensions(job.printer_profile)
            try:
                audit_prusa_multi_object_fuzzy(
                    output, source_models, bed_width=width, bed_depth=depth)
            except ValueError as exc:
                raise SlicerExecutionError(
                    "Prusa multi-object fuzzy skin G-code did not preserve "
                    "the selected painted model and smooth neighbour."
                ) from exc
        # Some native engines emit a preset default despite the job palette.
        # Correct declared metadata only, using the pre-slice snapshot.
        from .slicer_display_colours import preserve_generated_filament_colours
        output = preserve_generated_filament_colours(output, physical_colours)
        stage = "validating and storing generated G-code"
        mesh_pngs = None
        try:
            from .slicer_mesh_thumbnails import prepared_plate_thumbnails
            from .slicer_gcode_thumbnails import THUMBNAIL, _native_thumbnail_replacement
            native_invalid = (THUMBNAIL.search(output)
                              and _native_thumbnail_replacement(output) != output)
            if plate and (not THUMBNAIL.search(output) or native_invalid) and not (
                    job.engine == "crealityprint" and
                    (job.settings or {}).get("creality_auto_arrange_offline") is True):
                # Shared source-geometry renderer handles native negative
                # primitives, exact V2 surface patches and the whole plate.
                mesh_pngs = prepared_plate_thumbnails(
                    source_models, display_colours,
                    material_result["tool_bindings"] if material_result is not None else None,
                    plate_volumes=(job.settings or {}).get("plate_volumes"))
        except Exception:
            logger.warning("Solid thumbnail rendering unavailable for job %s", job.pk, exc_info=True)
        asset = store_generated_gcode(
            job.pk, output, mesh_pngs=mesh_pngs,
            allow_path_fallback=not bool(plate),
            **({"creality_dispatch": creality_dispatch} if creality_dispatch is not None else {}))
        # Prepare GPU-friendly overviews outside the HTTP request and outside
        # the slicing transaction. The task is advisory: queue outages must
        # never turn a successfully stored slice into a failed job.
        try:
            from .tasks import warm_gcode_preview_task
            warm_gcode_preview_task.delay(str(asset.pk))
        except Exception:
            logger.warning("Preview warming could not be queued for %s", asset.pk, exc_info=True)
        return {"status": "completed", "asset_id": str(asset.pk)}
    except SlicerWorkerError as exc:
        # SlicerWorkerError uses fixed, sanitized status/stage/reason values;
        # unlike arbitrary worker response bodies these are safe in job status.
        logger.warning("Slicing job %s rejected: %s", job.pk, exc)
        with transaction.atomic():
            row = SliceJob.objects.select_for_update().filter(pk=job.pk).first()
            if row and row.status == "running":
                row.status = "failed"
                row.message = str(exc)[:240]
                row.save(update_fields=["status", "message", "updated_at"])
        return {"status": "failed"}
    except Exception as exc:
        # Only expose explicit, known-safe model-validation messages here.
        # Unrecognised errors still use a generic status; the real traceback
        # remains in MakerVault's application logs, not worker logs.
        diagnostic = None
        if (stage in ("assembling the build plate 3MF",
                      "assembling a positioned Creality single-material project",
                      "verifying individual Creality exclusion controls",
                      "verifying individual object exclusion controls",
                      "auditing Bambu assigned model walls")
                and isinstance(exc, (SlicerProfileError, SlicerExecutionError))):
            diagnostic = str(exc)[:180]
        elif (stage == "building self-contained Creality native 3MF project"
              and isinstance(exc, SlicerProfileError)
              and str(exc).startswith("Creality filament presets disagree on native setting ")):
            # Only expose canonical allowlisted native option names and T0/T1.
            # Other errors remain in application logs: never echo user profile
            # contents, model paths, or private filament start/end G-code.
            diagnostic = str(exc)[:180]
        elif stage == "checking native printer/process compatibility" and isinstance(exc, SlicerExecutionError):
            # All messages in this branch are fixed, server-authored
            # compatibility guidance; no native preset contents are echoed.
            diagnostic = str(exc)[:180]
        elif stage == "auditing native variable layer height" and isinstance(exc, SlicerExecutionError):
            diagnostic = str(exc)[:180]
        elif stage == "verifying native Creality multicolour purge evidence" and isinstance(exc, SlicerExecutionError):
            diagnostic = str(exc)[:180]
        elif stage == "checking Creality multi-material extrusion bounds" and isinstance(exc, SlicerExecutionError):
            # Server-authored, bounded diagnostic only; no G-code or profile
            # contents are returned to the frontend.
            diagnostic = str(exc)[:180]
        elif stage == "auditing expanded Creality purge, extrusion and assigned model walls" and getattr(exc, "creality_output_check_failed", False):
            diagnostic = str(exc)[:180]
        logger.exception("Slicing job %s failed during %s", job.pk, stage)
        with transaction.atomic():
            row = SliceJob.objects.select_for_update().filter(pk=job.pk).first()
            if row and row.status == "running":
                row.status = "failed"
                row.message = (
                    ("Build-plate preparation failed: " + diagnostic)
                    if diagnostic and stage in ("assembling the build plate 3MF",
                                                 "assembling a positioned Creality single-material project",
                                                 "verifying individual Creality exclusion controls",
                                                 "verifying individual object exclusion controls",
                                                 "auditing Bambu assigned model walls")
                    else ("Creality native project: " + diagnostic)
                    if diagnostic and stage == "building self-contained Creality native 3MF project"
                    else ("Native profile compatibility: " + diagnostic)
                    if diagnostic and stage == "checking native printer/process compatibility"
                    else ("Variable layer test failed: " + diagnostic)
                    if diagnostic and stage == "auditing native variable layer height"
                    else ("Creality native CFS validation: " + diagnostic)
                    if diagnostic and stage == "verifying native Creality multicolour purge evidence"
                    else ("Creality multi-material bounds check: " + diagnostic)
                    if diagnostic and stage == "checking Creality multi-material extrusion bounds"
                    else ("Creality output check: " + diagnostic)
                    if diagnostic and stage == "auditing expanded Creality purge, extrusion and assigned model walls"
                    else "Slicing failed during " + stage +
                    ". Check MakerVault application logs for this job."
                )[:240]
                row.save(update_fields=["status", "message", "updated_at"])
        return {"status": "failed"}


def validate_scheduling_for_worker(job, installed):
    """Recheck immediately before entering running state; no separate queueing."""
    if job.status != "queued":
        raise SlicerExecutionError("Job is not queued.")
    if job.engine == "cura":
        from .slicer_cura_jobs import validate_cura_job
        validate_cura_job(job)
        return
    from .slicer_prusa3_job import is_stock_job, validate_stock_job
    if is_stock_job(job):
        try:
            validate_stock_job(job, installed)
        except (ValueError, OSError) as exc:
            raise SlicerExecutionError(str(exc)) from None
        return
    if not installed:
        raise SlicerExecutionError("Isolated slicing worker is no longer approved.")
    installation = validate_engine_selection(job.engine, job.engine_version, installed)
    installation["binary_sha256"] = installed[job.engine].get("binary_sha256")
    _validate_plate_execution(job)
    if job.printer.owner_id != job.owner_id or job.input_asset.owner_id != job.owner_id:
        raise SlicerExecutionError("Job ownership changed.")
    for kind in ("printer", "filament", "process"):
        profile = getattr(job, f"{kind}_profile")
        _check_profile_integrity(profile, job, kind)


def reconcile_stale_jobs(*, now=None, limit=250):
    """Mark abandoned queued/running jobs stale, never redispatch them.

    For a running worker that later finishes, output storage rejects any job
    already marked stale. This avoids duplicate slicing and ghost output.
    Run through the optional admin command or a future supervised scheduler.
    """
    now = now or timezone.now()
    if not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise SlicerExecutionError("Invalid stale-job reconciliation limit.")
    queued_cutoff = now - timedelta(minutes=30)
    message = "Worker outcome is unknown. Review and create a new draft if required."
    counts = {"queued": 0, "running": 0}
    with transaction.atomic():
        queued = list(
            SliceJob.objects.filter(status="queued", updated_at__lt=queued_cutoff)
            .order_by("updated_at").values_list("pk", flat=True)[:limit])
        if queued:
            counts["queued"] = SliceJob.objects.filter(
                pk__in=queued, status="queued", updated_at__lt=queued_cutoff).update(
                    status="stale", message=message, updated_at=now)
        candidates = SliceJob.objects.filter(
            status="running", updated_at__lt=now - timedelta(minutes=25)
        ).order_by("updated_at").values("pk", "settings", "updated_at")[:limit]
        for candidate in candidates:
            count = max(1, len((candidate["settings"] or {}).get("plate_objects") or []))
            _, hard = slicer_task_time_limits(model_instances=count)
            cutoff = now - timedelta(seconds=max(25 * 60, hard + 120))
            if candidate["updated_at"] >= cutoff:
                continue
            counts["running"] += SliceJob.objects.filter(
                pk=candidate["pk"], status="running", updated_at__lt=cutoff
            ).update(status="stale", message=message, updated_at=now)
    return counts
