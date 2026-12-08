"""Internal app-side Cura removal orchestration; not exposed to browsers yet."""
import re
import uuid

from .slicer_cura_runtime import begin_cura_removal, finish_cura_removal
from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable
from .slicer_cura_catalogue_api import _checked_versions


def _checked_outcome(result, identity):
    if (not isinstance(result, dict) or set(result) != {*identity, "status"}
            or any(result.get(key) != value for key, value in identity.items())
            or result.get("status") not in {"unknown", "pending", "busy", "removed"}):
        raise EngineInstallerUnavailable("Unverified Cura removal outcome.")
    return result


def _exchange(version, receipt, token, endpoint):
    identity = {"version": version, "receipt": receipt, "token": str(token)}
    result = _checked_outcome(installer_request("POST", endpoint, identity), identity)
    if result["status"] in {"busy", "removed"}:
        finish_cura_removal(version, token)
    return result


def remove_version(version):
    """Resolve trusted receipt, commit fence, then issue exactly one mutation.

    Any uncertain response leaves the fence intact. Never call in an atomic block.
    """
    inventory = installer_request("POST", "/cura-profiles", {
        "engine": "cura", "action": "versions",
    })
    _checked_versions(inventory)
    row = next((row for row in inventory["versions"]
                if row["version"] == version and row["status"] == "baseline_qualified"), None)
    if row is None:
        raise ValueError("Qualified Cura version unavailable.")
    token = begin_cura_removal(version)
    return _exchange(version, row["source_receipt_sha256"], token, "/cura-remove")


def reconcile_version(version, receipt, token):
    """Read authoritative status only; never retry an uncertain mutation."""
    if (not isinstance(token, uuid.UUID) or not isinstance(receipt, str)
            or not re.fullmatch(r"[a-f0-9]{64}", receipt)):
        raise ValueError("Invalid removal identity.")
    return _exchange(version, receipt, token, "/cura-removal-status")
