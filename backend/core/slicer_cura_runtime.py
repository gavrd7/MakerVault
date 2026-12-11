"""Coordinate version-bound queue admissions with installer removal.

The database protects queued work; the worker's shared filesystem lease
protects the actual runtime even if a task is marked stale or loses its client.
"""
import re
import uuid

from django.db import connection, transaction

from .models import CuraRuntimeGate, SliceJob

_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
_RECEIPT = re.compile(r"[a-f0-9]{64}")


class CuraRuntimeConflict(ValueError):
    """The requested runtime transition cannot safely proceed."""


def _validate_version(version):
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise CuraRuntimeConflict("Choose an exact installed Cura version.")


def _valid_receipt(receipt):
    return isinstance(receipt, str) and _RECEIPT.fullmatch(receipt) is not None


def _require_postgresql():
    if connection.vendor != "postgresql":
        raise CuraRuntimeConflict("Safe Cura removal requires PostgreSQL.")


def _locked_gate(version):
    _validate_version(version)
    if not connection.in_atomic_block:
        raise RuntimeError("Cura runtime coordination requires a database transaction.")
    # The primary key also serialises first use when no gate exists yet.
    gate, _ = CuraRuntimeGate.objects.select_for_update().get_or_create(version=version)
    return gate


def cura_draft_runtime_available(job, cache):
    """Best-effort display check; admission still rechecks under the gate."""
    from .slicer_cura_preview_api import _approved_plate

    settings = job.settings
    private = settings.get("cura_offline") if isinstance(settings, dict) else None
    expected = private.get("receipt") if isinstance(private, dict) else None
    if not _valid_receipt(expected):
        return False
    key = (job.engine_version, job.printer_preset)
    if key not in cache:
        cache[key] = None
        if not CuraRuntimeGate.objects.filter(version=key[0], removal_token__isnull=False).exists():
            try:
                cache[key], _ = _approved_plate(dict(version=key[0], machine=key[1]))
            except (ValueError, OSError):
                pass
    return cache[key] == expected


def admit_cura_job(job):
    """Call inside the same transaction that writes the job's queued state."""
    from .slicer_cura_preview_api import _approved_nozzle, _approved_plate

    gate = _locked_gate(job.engine_version)
    if gate.removal_token is not None:
        raise CuraRuntimeConflict("Removal of this Cura version is pending. The saved draft has not changed.")
    try:
        receipt, _ = _approved_plate({"version": job.engine_version, "machine": job.printer_preset})
    except (ValueError, OSError) as exc:
        raise CuraRuntimeConflict(
            "The saved Cura version is unavailable or no longer qualified. "
            "Reinstall it or choose qualified profiles and create a new slice."
        ) from exc
    private = job.settings["cura_offline"]
    if receipt != private["receipt"]:
        raise CuraRuntimeConflict("The installed Cura qualification changed; create a new slice.")
    if "nozzle" in private:
        try:
            candidate = _approved_nozzle(private["selection"], receipt)
        except (ValueError, OSError) as exc:
            raise CuraRuntimeConflict("The saved Cura nozzle is no longer qualified. Choose its profiles again.") from exc
        if candidate != private["nozzle"]:
            raise CuraRuntimeConflict("The saved Cura nozzle recipe changed; create a new slice.")


def begin_cura_removal(version, receipt):
    """Atomically persist the installer receipt with the fence before IPC."""
    _require_postgresql()
    _validate_version(version)
    if not _valid_receipt(receipt):
        raise CuraRuntimeConflict("Invalid Cura removal receipt.")
    with transaction.atomic(durable=True):
        gate = _locked_gate(version)
        if gate.removal_token is not None:
            raise CuraRuntimeConflict("Removal of this Cura version is already pending.")
        if SliceJob.objects.filter(engine="cura", engine_version=version, status__in=("queued", "running")).exists():
            raise CuraRuntimeConflict("This Cura version has queued or running slices. Finish or cancel them first.")
        gate.removal_token = uuid.uuid4()
        gate.removal_receipt = receipt
        gate.save(update_fields=["removal_token", "removal_receipt"])
        return gate.removal_token


def pending_cura_removal(version):
    """Return (receipt, token) from the original operation, never from inventory."""
    _require_postgresql()
    _validate_version(version)
    identity = (CuraRuntimeGate.objects.filter(version=version, removal_token__isnull=False)
                .values_list("removal_receipt", "removal_token").first())
    if identity is not None and not _valid_receipt(identity[0]):
        raise CuraRuntimeConflict(
            "Pending Cura removal lacks its original receipt. The runtime remains fenced."
        )
    return identity


def finish_cura_removal(version, token, receipt):
    """Release only the exact fence confirmed terminal by the installer.

    An unknown result (including timeout or app restart) retains the fence.
    A status response must not release a newer operation for the same version.
    """
    _require_postgresql()
    _validate_version(version)
    if not isinstance(token, uuid.UUID) or not _valid_receipt(receipt):
        raise CuraRuntimeConflict("Invalid Cura removal identity.")
    with transaction.atomic(durable=True):
        gate = _locked_gate(version)
        if gate.removal_token != token or gate.removal_receipt != receipt:
            raise CuraRuntimeConflict("The Cura removal identity no longer matches.")
        gate.removal_token = None
        gate.removal_receipt = None
        gate.save(update_fields=["removal_token", "removal_receipt"])
