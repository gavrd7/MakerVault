"""Version-scoped installed Anycubic native profiles, without public-source fallback.

The optional isolated engine installer is the sole party allowed to read its
verified versioned store. Browser input never selects URLs, paths or refs.
"""
import base64
import hashlib
import json
import re

from .slicer_engine_installer_client import installer_request, EngineInstallerUnavailable

_VERSION = re.compile(r"^[0-9]+(?:\.[0-9]+){3}$")
VENDOR = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_ -]{0,79}$")
_SHA = re.compile(r"^[a-f0-9]{64}$")
_KINDS = {"printer", "filament", "process"}
SOURCE = "installed-official-anycubic"


class AnycubicInstalledProfileError(ValueError):
    pass


def _header(version, kind, vendor="Anycubic"):
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise AnycubicInstalledProfileError("Select the exact installed Anycubic application version.")
    if kind not in _KINDS:
        raise AnycubicInstalledProfileError("Invalid native Anycubic profile kind.")
    if not isinstance(vendor, str) or not VENDOR.fullmatch(vendor):
        raise AnycubicInstalledProfileError("Invalid installed vendor.")
    return {"engine": "anycubicslicernext", "version": version, "kind": kind, "vendor": vendor}


def _read(payload, expected):
    try:
        reply = installer_request("POST", "/native-profiles", payload)
    except EngineInstallerUnavailable as exc:
        raise AnycubicInstalledProfileError("Verified installed Anycubic profile source is unavailable.") from exc
    if (not isinstance(reply, dict) or reply.get("engine") != "anycubicslicernext"
            or reply.get("engine_version") != expected["version"]
            or reply.get("kind") != expected["kind"]
            or ("vendor" in expected and reply.get("vendor", "Anycubic") != expected["vendor"])
            or reply.get("source") not in {
                "installed-official-vendor-runtime", "installed-native-slicer-runtime",
                "official-anycubic-apt", "community-anycubic-appimage",
            }
            or reply.get("import_status") != "candidate_only"):
        raise AnycubicInstalledProfileError("Native profile source identity does not match the requested engine.")
    return reply


def search_installed_anycubic(version, kind, *, query="", offset=0, vendor="Anycubic"):
    expected = _header(version, kind, vendor)
    if (not isinstance(query, str) or len(query) > 80
            or type(offset) is not int or not 0 <= offset <= 5000):
        raise AnycubicInstalledProfileError("Invalid native Anycubic search.")
    reply = _read({**expected, "action": "search", "query": query, "offset": offset}, expected)
    rows = reply.get("profiles")
    if (not isinstance(rows, list) or len(rows) > 40
            or type(reply.get("total_matches")) is not int
            or not 0 <= reply["total_matches"] <= 5000):
        raise AnycubicInstalledProfileError("Unexpected installed profile index size.")
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"name", "sub_path", "sha256"}
                or not isinstance(row["name"], str) or not 0 < len(row["name"]) <= 200
                or not isinstance(row["sub_path"], str) or len(row["sub_path"]) > 300
                or not isinstance(row["sha256"], str)
                or not _SHA.fullmatch(row["sha256"])):
            raise AnycubicInstalledProfileError("Invalid installed native preset identity.")
    return reply


def fetch_installed_anycubic_chain(version, kind, *, name, sub_path, vendor="Anycubic"):
    expected = _header(version, kind, vendor)
    if (not isinstance(name, str) or not 0 < len(name) <= 200 or
            not isinstance(sub_path, str) or not 0 < len(sub_path) <= 300):
        raise AnycubicInstalledProfileError("Invalid native preset selection.")
    reply = _read({**expected, "action": "chain", "name": name, "sub_path": sub_path}, expected)
    entries = reply.get("profiles")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 12:
        raise AnycubicInstalledProfileError("Invalid native inheritance chain.")
    result = []
    seen = set()
    for index, row in enumerate(entries):
        if (not isinstance(row, dict)
                or set(row) != {"name", "sub_path", "sha256", "base64"}
                or not isinstance(row["name"], str) or len(row["name"]) > 200
                or not isinstance(row["sub_path"], str) or len(row["sub_path"]) > 300
                or not isinstance(row["sha256"], str) or not _SHA.fullmatch(row["sha256"])
                or not isinstance(row["base64"], str)
                or len(row["base64"]) > (1024 * 1024 + 2) // 3 * 4 + 8
                or row["name"] in seen):
            raise AnycubicInstalledProfileError("Untrusted native inheritance record.")
        seen.add(row["name"])
        try:
            raw = base64.b64decode(row["base64"], validate=True)
            parsed = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError, base64.binascii.Error) as exc:
            raise AnycubicInstalledProfileError("Native preset is not valid encoded JSON.") from exc
        if (not 0 < len(raw) <= 1024 * 1024 or
                hashlib.sha256(raw).hexdigest() != row["sha256"]
                or not isinstance(parsed, dict)
                or parsed.get("name") != row["name"]):
            raise AnycubicInstalledProfileError("Native preset bytes do not match installed identity.")
        if index > 0 and parsed.get("inherits") != entries[index - 1]["name"]:
            raise AnycubicInstalledProfileError("Native preset parent-chain order is not verified.")
        result.append((row["name"], row["sub_path"], raw))
    if result[-1][0] != name or result[-1][1] != sub_path:
        raise AnycubicInstalledProfileError("Native preset selection changed during retrieval.")
    return result


def installed_anycubic_vendors(version, kind):
    expected = _header(version, kind)
    expected.pop("vendor")
    reply = _read({**expected,"action":"vendors"}, expected)
    vendors = reply.get("vendors")
    if (not isinstance(vendors, list) or len(vendors) > 256
            or any(not isinstance(v, str) or not VENDOR.fullmatch(v) for v in vendors)):
        raise AnycubicInstalledProfileError("Invalid installed vendor catalogue.")
    return vendors
