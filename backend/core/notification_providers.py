"""Administrator-managed notification destinations with write-only tokens."""
import base64
import hashlib
import json
import os
import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from .models import NotificationPushKey

HTTP_PROVIDERS = ("gotify", "apprise", "ntfy", "home_assistant")


def cipher(scope):
    digest = hashlib.sha256(f"mv-notify-v1:{scope}:{settings.SECRET_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def environment_routes(user):
    try:
        config = json.loads(os.getenv("MAKERVAULT_NOTIFICATION_ROUTES", "{}"))
        row = config.get(str(user.pk), {})
        return row if isinstance(row, dict) else {}
    except (ValueError, AttributeError):
        return {}


def stored_routes(prefs):
    if not prefs.encrypted_routes or not prefs.owner.is_superuser:
        return {}
    return json.loads(cipher(prefs.owner_id).decrypt(prefs.encrypted_routes.encode()))


class DestinationError(ValueError):
    """Safe field guidance. Never include user-supplied URLs or credentials."""


def valid_route(row):
    if not isinstance(row, dict):
        return False
    url, token = row.get("url"), row.get("token", "")
    if not all(isinstance(v, str) and len(v) <= 4096 and v.isascii() and
               all(32 < ord(c) < 127 for c in v) for v in (url, token)):
        return False
    try:
        parsed = urlsplit(url)
        return bool(parsed.scheme == "https" and parsed.hostname and parsed.port != 0
                    and parsed.username is None and not parsed.fragment and "\\" not in url)
    except ValueError:
        return False


def destination_field(channel, path):
    if channel == "apprise" and path in ("", "/", "/notify", "/notify/"):
        return "config_key"
    if channel == "ntfy" and path in ("", "/"):
        return "topic"
    return None


def request_target(channel, route):
    """Expand bare server URLs at delivery time, including pre-existing encrypted routes."""
    url = urlsplit(route["url"])
    path = url.path or "/"
    field = destination_field(channel, path)
    if field:
        value = route.get(field)
        pattern = r"[A-Za-z0-9_-]{1,64}" if field == "topic" else r"[A-Za-z0-9._~-]{1,512}"
        if not isinstance(value, str) or not re.fullmatch(pattern, value) or value in (".", ".."):
            if field == "topic":
                raise DestinationError("Private topic must be 1–64 letters (A–Z, a–z), digits, underscores or hyphens.")
            raise DestinationError("Enter the Apprise configuration key without the server URL or /notify/ prefix.")
        path = ("/notify/" if field == "config_key" else "/") + value
    elif path == "/" and channel == "gotify":
        path = "/message"
    elif path == "/" and channel == "home_assistant":
        service = route.get("service", "notify")
        if not isinstance(service, str) or not re.fullmatch(r"[a-z0-9_]{1,255}", service):
            raise DestinationError("Enter a notification service name such as mobile_app_phone.")
        path = "/api/services/notify/" + service
    return path + ("?" + url.query if url.query else "")


def routes(prefs):
    try:
        config = {**environment_routes(prefs.owner), **stored_routes(prefs)}
    except InvalidToken:
        return {}
    return {key: config[key] for key in HTTP_PROVIDERS if valid_route(config.get(key))}


def change_route(prefs, data):
    name = data.get("provider")
    if name not in HTTP_PROVIDERS or not prefs.owner.is_superuser:
        raise ValueError
    config = stored_routes(prefs)
    if data["action"] == "remove":
        if name not in config:
            raise ValueError
        del config[name]
    else:
        row = {"url": data.get("url"), "token": data.get("token", "")}
        if data.get("keep_token") is True:
            previous = config.get(name)
            if not previous or row["url"] != previous["url"] or row["token"]:
                raise ValueError
            row["token"] = previous["token"]
        if isinstance(row["url"], str) and row["url"].strip().lower().startswith("http://"):
            raise DestinationError("This server uses HTTP. Enter an HTTPS URL for the server or its reverse proxy, even on a local network.")
        if not valid_route({"url": row["url"]}):
            raise DestinationError("Enter a valid HTTPS server URL without embedded credentials or a fragment.")
        if not valid_route(row):
            raise DestinationError("Check the token for spaces, line breaks or invalid characters.")
        if name == "home_assistant" and urlsplit(row["url"]).path in ("", "/"):
            service = data.get("service", "notify")
            if not isinstance(service, str):
                raise ValueError
            row["service"] = service.strip().removeprefix("notify.")
            request_target(name, row)
        field = destination_field(name, urlsplit(row["url"]).path)
        if field:
            previous = config.get(name, {})
            value = data.get(field)
            if not value and previous.get("url") == row["url"]:
                value = previous.get(field)
            row[field] = value
            request_target(name, row)
        config[name] = row
    prefs.encrypted_routes = cipher(prefs.owner_id).encrypt(json.dumps(config).encode()).decode() if config else ""
    prefs.save()


def push_environment():
    return {name: os.getenv("MAKERVAULT_VAPID_" + name, "") for name in ("PUBLIC", "PRIVATE", "CONTACT")}


def push_public():
    env = push_environment()
    if any(env.values()):
        return env["PUBLIC"] if all(env.values()) else ""
    return NotificationPushKey.objects.filter(pk=1).values_list("public_key", flat=True).first() or ""


def push_credentials():
    env = push_environment()
    if any(env.values()):
        return env["PRIVATE"], env["CONTACT"]
    row = NotificationPushKey.objects.get(pk=1)
    return json.loads(cipher("vapid").decrypt(row.encrypted_credentials.encode()))


def provision_push(contact, *, edit=False):
    if any(push_environment().values()) or not isinstance(contact, str):
        raise ValueError
    try:
        validate_email(contact)
    except ValidationError as exc:
        raise ValueError from exc

    if edit:
        row = NotificationPushKey.objects.select_for_update().get(pk=1)
        private, _ = push_credentials()
        payload = json.dumps([private, "mailto:" + contact]).encode()
        row.encrypted_credentials = cipher("vapid").encrypt(payload).decode()
        row.save(update_fields=["encrypted_credentials"])
        return

    def encode(value):
        return base64.urlsafe_b64encode(value).decode().rstrip("=")

    key = ec.generate_private_key(ec.SECP256R1())
    public = encode(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    private = encode(key.private_numbers().private_value.to_bytes(32, "big"))
    payload = json.dumps([private, "mailto:" + contact]).encode()
    NotificationPushKey.objects.get_or_create(pk=1, defaults={
        "public_key": public, "encrypted_credentials": cipher("vapid").encrypt(payload).decode(),
    })
