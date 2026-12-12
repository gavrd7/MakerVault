import base64
import hashlib
import json
import re
from email.utils import parseaddr

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.smtp import EmailBackend as SMTP
from django.core.validators import validate_email

from .models import MailConfiguration


def cipher():
    key = hashlib.sha256(("makervault-smtp-v1:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def configuration():
    row = MailConfiguration.objects.filter(pk=1).first()
    if row:
        try:
            return dict(json.loads(cipher().decrypt(row.encrypted.encode())), source="settings")
        except Exception:
            # Never silently switch the destination after key rotation.
            return dict(host="", port=587, transport="STARTTLS", timeout=15,
                        from_email="", source="unreadable")
    return dict(host=settings.EMAIL_HOST, port=settings.EMAIL_PORT if settings.EMAIL_HOST else 587,
                username=settings.EMAIL_HOST_USER, password=settings.EMAIL_HOST_PASSWORD,
                transport="SSL" if settings.EMAIL_USE_SSL else "STARTTLS" if settings.EMAIL_USE_TLS or not settings.EMAIL_HOST else "Plain",
                timeout=settings.EMAIL_TIMEOUT or 15, from_email=settings.DEFAULT_FROM_EMAIL,
                source="environment")


def save_configuration(data):
    if data == {"action": "environment"}:
        MailConfiguration.objects.filter(pk=1).delete()
        return
    if not isinstance(data, dict) or set(data) != {
        "host", "port", "username", "password", "transport", "timeout", "from_email"
    }:
        raise ValueError
    for key in ("host", "username", "password", "transport", "from_email"):
        value = data[key]
        if not isinstance(value, str) or len(value) > 1024 or any(ord(c) < 32 for c in value):
            raise ValueError
    if (not re.fullmatch(r"[a-zA-Z0-9._-]{1,253}", data["host"])
            or type(data["port"]) is not int or not 1 <= data["port"] <= 65535
            or type(data["timeout"]) is not int or not 1 <= data["timeout"] <= 60
            or data["transport"] not in ("SSL", "STARTTLS", "Plain")
            or bool(data["username"]) != bool(data["password"])
            or (data["username"] and data["transport"] == "Plain")):
        raise ValueError
    try:
        validate_email(parseaddr(data["from_email"])[1])
    except ValidationError as exc:
        raise ValueError from exc
    encrypted = cipher().encrypt(json.dumps(data).encode()).decode()
    MailConfiguration.objects.update_or_create(pk=1, defaults={"encrypted": encrypted})


class EmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        config = configuration()
        if not config["host"]:
            return 0
        connection = SMTP(
            host=config["host"], port=config["port"], username=config["username"],
            password=config["password"], use_tls=config["transport"] == "STARTTLS",
            use_ssl=config["transport"] == "SSL", timeout=config["timeout"],
            fail_silently=self.fail_silently,
        )
        messages = list(email_messages)
        for message in messages:
            if config["source"] == "settings":
                message.from_email = config["from_email"]
        return connection.send_messages(messages)
