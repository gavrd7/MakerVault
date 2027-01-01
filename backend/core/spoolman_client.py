"""Server-side Spoolman HTTP client. Never expose bearer/session credentials."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import socket
from urllib.parse import quote_plus, urlsplit

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.cache import cache


class SpoolmanError(ValueError):
    pass


class SpoolmanConnectionError(SpoolmanError):
    pass


AUTH_METHODS = (("none", "None"), ("bearer", "API key / Bearer token"),
                ("password", "Username and password"), ("oauth", "OIDC / OAuth 2.0"))
OPTION_FIELDS = {"password": ("username",), "oauth": ("issuer_url", "client_id", "scopes", "audience")}
_PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "::1/128", "fc00::/7"))


def _private(ip):
    return any(ip.version == n.version and ip in n for n in _PRIVATE)


def _cipher():
    key = hashlib.sha256(("makervault-spoolman-v1:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(value):
    if not isinstance(value, str) or not value or len(value) > 8192 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise SpoolmanError("Enter a valid credential (up to 8192 characters).")
    return _cipher().encrypt(value.encode()).decode("ascii")


def decrypt_secret(value):
    if not value:
        raise SpoolmanError("Configure and save the Spoolman credential first.")
    try:
        return _cipher().decrypt(value.encode("ascii")).decode()
    except (InvalidToken, ValueError, UnicodeError):
        raise SpoolmanError("Saved Spoolman credential cannot be decrypted. Replace it.") from None


def validate_url(value, *, authenticated=False, issuer=False, resolve=True):
    value = str(value or "").strip()
    if not issuer:
        value = value.rstrip("/")
    try:
        parsed = urlsplit(value)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise SpoolmanError("Invalid server or issuer URL.") from None
    if not value or len(value) > 500 or parsed.scheme not in {"http", "https"} or not host:
        raise SpoolmanError("Enter a valid HTTP or HTTPS service URL.")
    if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment or "\\" in value or any(ord(c) <= 32 for c in value):
        raise SpoolmanError("Use a service URL without credentials, query parameters or fragments.")
    if any(p in (".", "..") for p in parsed.path.split("/")) or "%" in parsed.path:
        raise SpoolmanError("Use a normal service URL or reverse-proxy subpath.")
    if issuer and parsed.scheme != "https":
        raise SpoolmanError("OIDC issuer URLs require HTTPS.")
    if not authenticated and not issuer:
        return value
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None and not _private(literal):
        raise SpoolmanError("Use a private IP address or a trusted HTTPS hostname.")
    if parsed.scheme == "http" and (literal is None or not _private(literal)):
        raise SpoolmanError("Authenticated HTTP requires an explicit private network IP. Use HTTPS for hostnames and remote connections.")
    if resolve:
        try:
            addresses = {ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(host, port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
        except (OSError, ValueError):
            raise SpoolmanConnectionError("The server or issuer hostname could not be resolved.") from None
        if not addresses or not (all(_private(ip) for ip in addresses) or all(ip.is_global for ip in addresses)):
            raise SpoolmanError("The server or issuer resolves to mixed or restricted addresses.")
    return value


def update_auth_settings(item, payload, previous_url):
    method = payload.get("auth_method", item.auth_method)
    if not isinstance(method, str) or method not in dict(AUTH_METHODS):
        raise SpoolmanError("Unsupported Spoolman authentication method.")
    changed = method != item.auth_method
    old_options = dict(item.auth_options or {})
    options = {} if changed else dict(old_options)
    fields = OPTION_FIELDS.get(method, ())
    for field in fields:
        if field in payload:
            value = payload[field]
            if not isinstance(value, str) or len(value) > 500 or any(ord(c) < 32 for c in value):
                raise SpoolmanError("Invalid Spoolman authentication settings.")
            options[field] = value.strip()
    options = {k: options.get(k, "") for k in fields}
    if item.endpoint_url:
        item.endpoint_url = validate_url(item.endpoint_url, authenticated=method != "none", resolve=False)
    if method == "oauth":
        if options["issuer_url"]:
            options["issuer_url"] = validate_url(options["issuer_url"], authenticated=True, issuer=True, resolve=False)
    identity_changed = changed or (previous_url.rstrip("/") != item.endpoint_url.rstrip("/")) or any(
        options.get(k) != (item.auth_options or {}).get(k, "") for k in ("username", "issuer_url", "client_id") if k in fields
    )
    secret = "" if identity_changed or method == "none" else item.auth_secret
    if method != "none" and payload.get("auth_secret"):
        if payload.get("clear_auth_secret") is True:
            raise SpoolmanError("Choose either replace or clear the saved credential.")
        secret = encrypt_secret(payload["auth_secret"])
    elif payload.get("clear_auth_secret") is True:
        secret = ""
    item.auth_method, item.auth_options, item.auth_secret = method, options, secret
    return identity_changed or options != old_options or bool(payload.get("auth_secret")) or payload.get("clear_auth_secret") is True


def auth_configured(item):
    if item.auth_method == "none":
        return bool(item.endpoint_url)
    required = ("username",) if item.auth_method == "password" else ("issuer_url", "client_id") if item.auth_method == "oauth" else ()
    return bool(item.endpoint_url and item.auth_secret and all((item.auth_options or {}).get(k) for k in required))


def _http(method, url, *, authenticated=False, **kwargs):
    # A generic environment proxy must not receive credentials intended for a
    # private LAN service. Explicit reverse proxies remain ordinary endpoints.
    if authenticated:
        kwargs["proxies"] = {"http": "", "https": "", "all": ""}
    try:
        return getattr(requests, method.lower())(url, timeout=(4, 20), allow_redirects=False, **kwargs)
    except requests.exceptions.SSLError:
        raise SpoolmanConnectionError("TLS certificate validation failed. Check the server certificate and trust chain.") from None
    except requests.RequestException:
        raise SpoolmanConnectionError("MakerVault could not reach the Spoolman server or identity provider.") from None


def _status(response, *, authenticating=False):
    status = response.status_code
    if 300 <= status < 400:
        raise SpoolmanError("The server redirected the request. Check the URL or reverse-proxy login configuration.")
    if status == 401:
        raise SpoolmanError("Invalid or expired Spoolman credentials. Check and replace the saved credential.")
    if status == 403:
        raise SpoolmanError("Spoolman denied permission. Check account permissions and sync direction.")
    if status == 429:
        raise SpoolmanError("Authentication or API rate limit reached. Try again later.")
    if authenticating and status in {400, 404, 405, 422}:
        raise SpoolmanError("Authentication rejected or unsupported. Check the method, credentials and server URL.")
    if authenticating and status != 200:
        raise SpoolmanError(f"Authentication failed (HTTP {status}).")


def _json(response, expected):
    try:
        result = response.json()
    except ValueError:
        raise SpoolmanError("The server returned invalid JSON. Check the API URL or reverse-proxy login configuration.") from None
    if not isinstance(result, expected):
        raise SpoolmanError("The server returned an unexpected API response.")
    return result


class SpoolmanClient:
    def __init__(self, endpoint_url, *, method="none", options=None, encrypted_secret="", cache_identity=""):
        if not isinstance(method, str) or method not in dict(AUTH_METHODS):
            raise SpoolmanError("Unsupported Spoolman authentication method.")
        self.method = method
        self.base = validate_url(endpoint_url, authenticated=method != "none")
        self.root = self.base if self.base.endswith("/api/v1") else self.base + "/api/v1"
        self.options = options or {}
        self.secret = decrypt_secret(encrypted_secret) if method != "none" else ""
        # A fresh Fernet ciphertext for the same credential must not reset login
        # backoff. Key the cache by a domain-separated, keyed digest instead.
        identity = json.dumps([cache_identity, self.base, method, self.options, self.secret], sort_keys=True)
        self.key = "spoolman-auth:" + hmac.new(
            ("makervault-spoolman-cache-v1:" + settings.SECRET_KEY).encode(),
            identity.encode(), hashlib.sha256,
        ).hexdigest()

    @classmethod
    def from_setting(cls, item):
        if not auth_configured(item):
            raise SpoolmanError("Spoolman authentication is not configured. Save the required settings first.")
        return cls(item.endpoint_url, method=item.auth_method, options=item.auth_options,
                   encrypted_secret=item.auth_secret, cache_identity=str(item.pk))

    def _login(self):
        if self.method == "password":
            response = _http("POST", self.root + "/auth/login", authenticated=True, json={"username": self.options["username"], "password": self.secret})
            _status(response, authenticating=True)
            data = _json(response, dict)
            # Verified NG 2026.12.1 sessions last seven days; renew earlier, or once on 401.
            ttl = 6 * 24 * 60 * 60
        else:
            issuer = validate_url(self.options["issuer_url"], authenticated=True, issuer=True)
            discovery = _http("GET", issuer.rstrip("/") + "/.well-known/openid-configuration", authenticated=True)
            _status(discovery, authenticating=True)
            metadata = _json(discovery, dict)
            if metadata.get("issuer") != issuer:
                raise SpoolmanError("OIDC discovery issuer does not match the configured issuer.")
            token_url = validate_url(metadata.get("token_endpoint"), authenticated=True, issuer=True)
            def origin(url):
                p = urlsplit(url)
                return p.scheme, p.hostname, p.port or 443
            if origin(token_url) != origin(issuer):
                raise SpoolmanError("OIDC token endpoint must share the verified issuer origin.")
            grants = metadata.get("grant_types_supported")
            if grants is not None and "client_credentials" not in grants:
                raise SpoolmanError("This identity provider does not advertise client credentials.")
            methods = metadata.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
            form = {"grant_type": "client_credentials"}
            for option, name in (("scopes", "scope"), ("audience", "audience")):
                if self.options.get(option):
                    form[name] = self.options[option]
            headers = {}
            if "client_secret_basic" in methods:
                encoded = base64.b64encode((quote_plus(self.options["client_id"]) + ":" + quote_plus(self.secret)).encode()).decode()
                headers["Authorization"] = "Basic " + encoded
            elif "client_secret_post" in methods:
                form.update(client_id=self.options["client_id"], client_secret=self.secret)
            else:
                raise SpoolmanError("Unsupported OAuth client authentication method.")
            response = _http("POST", token_url, authenticated=True, data=form, headers=headers)
            _status(response, authenticating=True)
            data = _json(response, dict)
            expires = data.get("expires_in", 300)
            if isinstance(expires, bool) or not isinstance(expires, (int, float)) or not 0 < expires < 31536000:
                raise SpoolmanError("OAuth provider returned an invalid token expiry.")
            ttl = max(1, min(86400, int(expires * 0.9)))
        token = data.get("access_token")
        if not isinstance(token, str) or not token or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,8192}", token) or str(data.get("token_type", "")).lower() != "bearer":
            raise SpoolmanError("Authentication did not return a supported bearer token.")
        return token, ttl

    def _token(self, rejected=None):
        if self.method == "bearer":
            if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,8192}", self.secret):
                raise SpoolmanError("Invalid bearer token format.")
            return self.secret
        try:
            if cache.get(self.key + ":failed"):
                raise SpoolmanError("Recent authentication failed. Check credentials or wait five minutes before retrying.")
            cached = cache.get(self.key)
            token = decrypt_secret(cached) if cached else None
            if token and token != rejected:
                return token
            if not cache.add(self.key + ":lock", True, timeout=90):
                raise SpoolmanError("Authentication is already in progress. Try again shortly.")
            try:
                token, ttl = self._login()
                cache.set(self.key, encrypt_secret(token), timeout=ttl)
                return token
            except SpoolmanError:
                cache.set(self.key + ":failed", True, timeout=300)
                raise
            finally:
                cache.delete(self.key + ":lock")
        except SpoolmanError:
            raise
        except Exception:
            raise SpoolmanError("Secure authentication cache is unavailable. Check MakerVault's cache service.") from None

    def request(self, method, path, **kwargs):
        if not re.fullmatch(r"/[A-Za-z0-9_/-]+", path) or "//" in path:
            raise SpoolmanError("Invalid Spoolman API path.")
        headers = {"User-Agent": "MakerVault (Spoolman integration)", "Accept": "application/json"}
        token = self._token() if self.method != "none" else None
        if token:
            headers["Authorization"] = "Bearer " + token
        response = _http(method, self.root + path, authenticated=self.method != "none", headers=headers, **kwargs)
        if response.status_code == 401 and self.method in {"password", "oauth"}:
            headers["Authorization"] = "Bearer " + self._token(rejected=token)
            response = _http(method, self.root + path, authenticated=self.method != "none", headers=headers, **kwargs)
            if response.status_code == 401:
                try:
                    cache.set(self.key + ":failed", True, timeout=300)
                except Exception:
                    pass
        _status(response)
        return response

    def probe(self):
        response = self.request("GET", "/spool", params={"allow_archived": "false", "limit": 1})
        if response.status_code != 200:
            raise SpoolmanError(f"Inventory probe failed (HTTP {response.status_code}). Check the Spoolman API URL.")
        _json(response, list)
        response = self.request("GET", "/info")
        if response.status_code != 200:
            raise SpoolmanError(f"Spoolman info probe failed (HTTP {response.status_code}).")
        info = _json(response, dict)
        # Only retain the documented version field; arbitrary response bodies may contain secrets.
        version = info.get("version")
        result = {"version": version} if isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9.+_-]{1,80}", version) else {}
        if self.method == "password":
            # NG's native /auth/me confirms that the session really identifies
            # the configured built-in user and reports its current role.
            principal = self.request("GET", "/auth/me")
            if principal.status_code != 200:
                raise SpoolmanError("Could not verify the native Spoolman account session.")
            account = _json(principal, dict)
            if account.get("built_in") is not True or account.get("username") != self.options["username"] or account.get("role") not in {"admin", "readonly"}:
                raise SpoolmanError("Spoolman did not confirm the configured native account session.")
            result["role"] = account["role"]
        return {"endpoint_url": self.base, "info": result}
