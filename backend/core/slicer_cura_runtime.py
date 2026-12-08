"""Coordinate version-bound queue admissions with installer removal.

The database protects queued work; the worker's shared filesystem lease
protects the actual runtime even if a task is marked stale or loses its client.
"""
import re
import uuid

from django.db import connection, transaction

from .models import CuraRuntimeGate, SliceJob

_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")


class CuraRuntimeConflict(ValueError):
    """The requested runtime transition cannot safely proceed."""


def _locked_gate(version):
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise CuraRuntimeConflict("Choose an exact installed Cura version.")
    if not connection.in_atomic_block:
        raise RuntimeError("Cura runtime coordination requires a database transaction.")
    # The primary key also serialises first use when no gate exists yet.
    gate, _ = CuraRuntimeGate.objects.select_for_update().get_or_create(version=version)
    return gate


def admit_cura_job(job):
    """Call inside the same transaction that writes the job's queued state."""
    from .slicer_cura_preview_api import _approved_plate

    gate = _locked_gate(job.engine_version)
    if gate.removal_token is not None:
        raise CuraRuntimeConflict("Removal of this Cura version is pending. The saved draft has not changed.")
    try:
        receipt, _ = _approved_plate({"version": job.engine_version, "machine": job.printer_preset})
    except ValueError as exc:
        raise CuraRuntimeConflict(
            "The saved Cura version is unavailable or no longer qualified. "
            "Reinstall it or choose qualified profiles and create a new slice."
        ) from exc
    if receipt != job.settings["cura_offline"]["receipt"]:
        raise CuraRuntimeConflict("The installed Cura qualification changed; create a new slice.")


def begin_cura_removal(version):
    """Commit a fence before installer IPC. Return the operation's unique token.

    Requires the production PostgreSQL database and must not be nested in a
    transaction. No owner filter: installed runtimes are shared by all users.
    """
    if connection.vendor != "postgresql":
        raise CuraRuntimeConflict("Safe Cura removal requires PostgreSQL.")
    with transaction.atomic(durable=True):
        gate = _locked_gate(version)
        if gate.removal_token is not None:
            raise CuraRuntimeConflict("Removal of this Cura version is already pending.")
        if SliceJob.objects.filter(engine="cura", engine_version=version, status__in=("queued", "running")).exists():
            raise CuraRuntimeConflict("This Cura version has queued or running slices. Finish or cancel them first.")
        gate.removal_token = uuid.uuid4()
        gate.save(update_fields=["removal_token"])
        return gate.removal_token


def finish_cura_removal(version, token):
    """Release only after the installer confirms a terminal result for this token.

    An unknown result (including timeout or app restart) retains the fence.
    The caller must reconcile using authoritative installer operation status.
    """
    if connection.vendor != "postgresql":
        raise CuraRuntimeConflict("Safe Cura removal requires PostgreSQL.")
    if not isinstance(token, uuid.UUID):
        raise CuraRuntimeConflict("Invalid Cura removal token.")
    with transaction.atomic(durable=True):
        gate = _locked_gate(version)
        if gate.removal_token != token:
            raise CuraRuntimeConflict("The Cura removal token no longer matches.")
        gate.removal_token = None
        gate.save(update_fields=["removal_token"])
