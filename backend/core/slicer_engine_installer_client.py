"""Fixed-origin client for the isolated optional engine installer.

Only the server environment can select the installer endpoint and secret.
Browser users choose an engine and version, never arbitrary URLs or commands.
"""
import json
import os
from urllib.parse import urlsplit
import requests

from .slicer_cura_preview_contract import MAX_ARTWORK_REPLY


class EngineInstallerUnavailable(ValueError):
    pass


def _connection():
    url = os.environ.get("MAKERVAULT_SLICER_INSTALLER_URL", "").rstrip("/")
    token = os.environ.get("MAKERVAULT_SLICER_INSTALLER_TOKEN", "")
    parsed = urlsplit(url)
    if (len(token) < 32 or parsed.scheme != "http" or
            parsed.hostname not in {"makervault-slicer", "slicer-worker", "slicer-engine-installer"} or parsed.port != 8091 or
            parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise EngineInstallerUnavailable("Engine installer is not configured.")
    return url, token


def installer_request(method, endpoint, payload=None):
    if (method, endpoint) not in {
        ("GET", "/catalog"), ("GET", "/catalog?refresh=1"), ("GET", "/status"), ("GET", "/cura-preview-releases"), ("POST", "/install"),
        ("POST", "/github-token"), ("POST", "/profile-metadata"), ("POST", "/rollback"), ("POST", "/activate"), ("POST", "/uninstall"),
        ("POST", "/native-profiles"), ("POST", "/cura-profiles"), ("POST", "/cura-preview-install"), ("POST", "/cura-preview-select"),
        ("POST", "/cura-remove"), ("POST", "/cura-removal-status")
    }:
        raise EngineInstallerUnavailable("Unsupported installer operation.")
    url, token = _connection()
    session = requests.Session()
    session.trust_env = False
    try:
        artwork = endpoint == "/cura-profiles" and isinstance(payload, dict) and payload.get("action") == "artwork"
        cura_import = endpoint == "/cura-profiles" and isinstance(payload, dict) and (
            payload.get("action"), payload.get("operation")) == ("official-profiles", "import")
        response = session.request(method, url + endpoint,
            headers={"Authorization": "Bearer " + token},
            json=payload, timeout=(3, 30), allow_redirects=False,
            **({"stream": True} if artwork or cura_import else {}))
        if artwork or cura_import:
            with response:
                if response.status_code != 200:
                    raise EngineInstallerUnavailable("Engine installer request was rejected.")
                body = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    if len(body) + len(chunk) > (MAX_ARTWORK_REPLY if artwork else 1500 * 1024):
                        raise EngineInstallerUnavailable("Cura installer reply exceeds its byte limit.")
                    body.extend(chunk)
                data = json.loads(body)
        else:
            if response.status_code not in {200, 202} or len(response.content) > (
                    6 * 1024 * 1024 if endpoint == "/native-profiles"
                    else 512 * 1024 if endpoint in {"/cura-profiles", "/catalog", "/catalog?refresh=1"} else 128 * 1024):
                raise EngineInstallerUnavailable("Engine installer request was rejected.")
            data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Unexpected installer response.")
        return data
    except (requests.RequestException, ValueError) as exc:
        raise EngineInstallerUnavailable("Engine installer is unavailable.") from exc
    finally:
        session.close()
