"""Admin-provisioned routes. Never pass credentials to Celery or include response bodies in errors."""
import base64
import hashlib
import http.client
import json
import os
import re
from urllib.parse import urlsplit

from allauth.account.models import EmailAddress
from cryptography.fernet import Fernet
from django.conf import settings
from django.core.mail import send_mail

CHANNELS = {"inbox": "In-app inbox", "email": "Email", "gotify": "Gotify",
            "apprise": "Apprise API", "ntfy": "ntfy", "home_assistant": "Home Assistant",
            "push": "Browser / PWA push"}


def routes(user):
    try:
        config = json.loads(os.getenv("MAKERVAULT_NOTIFICATION_ROUTES", "{}"))
        row = config.get(str(user.pk), {})
        return row if isinstance(row, dict) else {}
    except (ValueError, AttributeError):
        return {}


def verified(user):
    return bool(user.email and EmailAddress.objects.filter(
        user=user, email__iexact=user.email, verified=True).exists())


def available(prefs):
    result = ["inbox"]
    config = routes(prefs.owner)
    for name in ("gotify", "apprise", "ntfy", "home_assistant"):
        if isinstance(config.get(name), dict) and config[name].get("url"):
            result.append(name)
    if verified(prefs.owner):
        if "mailconfig" in settings.INSTALLED_APPS:
            from mailconfig.backend import configuration
            configured = configuration()["host"]
        else:
            configured = settings.EMAIL_HOST
        if configured:
            result.append("email")
    if all(os.getenv("MAKERVAULT_VAPID_" + key) for key in ("PUBLIC", "PRIVATE", "CONTACT")):
        result.append("push")
    return result


def subscription_cipher(user):
    key = hashlib.sha256(f"mv-push-v1:{user.pk}:{settings.SECRET_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_subscription(user, sub):
    if not isinstance(sub, dict) or len(json.dumps(sub)) > 4096:
        raise ValueError
    if not re.fullmatch(r"https://(?:fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|"
                        r"(?:[a-z0-9-]+\.)?push\.apple\.com|[a-z0-9-]+\.notify\.windows\.com)/[^\s#]+",
                        str(sub.get("endpoint", ""))):
        raise ValueError
    keys = sub.get("keys")
    if not isinstance(keys, dict) or not all(re.fullmatch(r"[A-Za-z0-9_-]{16,128}", str(keys.get(k, "")))
                                             for k in ("auth", "p256dh")):
        raise ValueError
    return subscription_cipher(user).encrypt(json.dumps(sub).encode()).decode()


def push(prefs):
    from pywebpush import webpush
    from requests import Session

    class Direct(Session):
        def post(self, *args, **kwargs):
            kwargs["allow_redirects"] = False
            return super().post(*args, **kwargs)

    info = json.loads(subscription_cipher(prefs.owner).decrypt(prefs.subscription.encode()))
    with Direct() as session:
        session.trust_env = False
        response = webpush(subscription_info=info, data="New MakerVault notification",
                           vapid_private_key=os.environ["MAKERVAULT_VAPID_PRIVATE"],
                           vapid_claims={"sub": os.environ["MAKERVAULT_VAPID_CONTACT"]},
                           requests_session=session, ttl=600, timeout=8)
        return 200 <= response.status_code < 300


def send(prefs, channel, message):
    if channel == "email":
        return verified(prefs.owner) and send_mail("MakerVault notification", message, None,
                                                   [prefs.owner.email]) == 1
    if channel == "push":
        return push(prefs)
    route = routes(prefs.owner)[channel]
    url = urlsplit(route["url"])
    if url.scheme != "https" or not url.hostname or url.username or url.fragment:
        return False
    headers = {"Content-Type": "application/json"}
    token = route.get("token")
    if token:
        if channel == "gotify":
            headers["X-Gotify-Key"] = token
        else:
            headers["Authorization"] = "Bearer " + token
    body = {"title": "MakerVault", "message": message}
    if channel == "apprise":
        body = {"title": "MakerVault", "body": message}
    if channel == "ntfy":
        headers.update({"Title": "MakerVault", "Content-Type": "text/plain; charset=utf-8"})
        payload = message.encode()
    else:
        payload = json.dumps(body).encode()
    connection = http.client.HTTPSConnection(url.hostname, url.port, timeout=8)
    try:
        connection.request("POST", (url.path or "/") + ("?" + url.query if url.query else ""),
                           body=payload, headers=headers)
        return 200 <= connection.getresponse().status < 300
    finally:
        connection.close()
