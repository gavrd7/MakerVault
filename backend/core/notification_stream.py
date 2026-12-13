"""Best-effort inbox invalidations. Only the authenticated inbox returns content."""
from functools import lru_cache
from os import getenv
from threading import BoundedSemaphore
from time import monotonic

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import StreamingHttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from redis import Redis
from redis.exceptions import RedisError

# Leave normal requests capacity on each of the bundled four-thread workers.
_slots = BoundedSemaphore(min(2, max(0, int(getenv("HTTPS_WEB_THREADS") or 4) - 1)))


@lru_cache(maxsize=1)
def broker():
    return Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=12)


def topic(owner_id):
    return f"makervault:inbox:{owner_id}"


def changed(owner_id):
    transaction.on_commit(lambda: broker().publish(topic(owner_id), "refresh"), robust=True)


def updates(owner_id, threaded):
    if not threaded or not _slots.acquire(blocking=False):
        yield b"retry: 60000\n\n"
        return
    try:
        with broker().pubsub() as stream:
            stream.subscribe(topic(owner_id))
            # Refresh after subscription acknowledgement to cover connection gaps.
            yield b"retry: 3000\n\n"
            end = monotonic() + 55
            while monotonic() < end:
                event = stream.get_message(timeout=8)
                yield b"data: refresh\n\n" if event else b": heartbeat\n\n"
    except RedisError:
        yield b"retry: 60000\n\n"
    finally:
        _slots.release()


@login_required
@never_cache
@require_GET
def events(request):
    return StreamingHttpResponse(
        updates(request.user.pk, request.META.get("wsgi.multithread", False)),
        content_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
