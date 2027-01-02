"""Use the authenticated installer as the sole source of reviewed Creality 8 profiles."""
import base64
import json
from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable
from .slicer_official_profiles import OfficialProfileError

VERSION = "8.0.0"
REF = "installed-8.0.0.7764"

def _read(action, **fields):
    try:
        reply = installer_request("POST", "/native-profiles", {
            "engine": "crealityprint", "version": VERSION, "action": action, **fields,
        })
    except EngineInstallerUnavailable as exc:
        raise OfficialProfileError("Verified installed Creality 8 profile source is unavailable.") from exc
    if (reply.get("engine"), reply.get("engine_version"), reply.get("ref")) != ("crealityprint", VERSION, REF):
        raise OfficialProfileError("Installed Creality profile source identity changed.")
    if "vendor" in fields and reply.get("vendor") != fields["vendor"]:
        raise OfficialProfileError("Installed Creality vendor identity changed.")
    return reply

def installed_vendors():
    import re
    values = _read("vendors").get("vendors")
    if not isinstance(values, list) or not 0 < len(values) <= 256 or any(
        not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_ -]{0,79}", v) for v in values
    ):
        raise OfficialProfileError("Installed Creality vendor catalogue is invalid.")
    return values

def _raw(action, limit, **fields):
    try:
        data = base64.b64decode(_read(action, **fields)["base64"], validate=True)
        if not 0 < len(data) <= limit:
            raise ValueError("Oversized preset.")
        parsed = json.loads(data.decode("utf-8-sig"))
        if not isinstance(parsed, dict):
            raise ValueError("Unexpected preset type.")
        return parsed, data
    except (KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise OfficialProfileError("Installed Creality profile source is invalid.") from exc

def installed_manifest(vendor):
    return _raw("manifest", 512 * 1024, vendor=vendor)[0]

def installed_preset(kind, name, subpath, vendor):
    return _raw("preset", 1024 * 1024, vendor=vendor, kind=kind, name=name, sub_path=subpath)
