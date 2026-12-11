"""Internal app-side Cura removal orchestration; not exposed to browsers yet."""
from .slicer_cura_runtime import begin_cura_removal, finish_cura_removal, pending_cura_removal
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
        finish_cura_removal(version, token, receipt)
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
    receipt = row["source_receipt_sha256"]
    token = begin_cura_removal(version, receipt)
    return _exchange(version, receipt, token, "/cura-remove")


def reconcile_version(version):
    """Reconcile the database's exact pending operation without retrying removal.

    No browser or current inventory values are needed, including after restart
    or after the original version has disappeared from the installed catalogue.
    """
    pending = pending_cura_removal(version)
    if pending is None:
        return None
    receipt, token = pending
    return _exchange(version, receipt, token, "/cura-removal-status")
