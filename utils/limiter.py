"""
utils/limiter.py
Shared Flask-Limiter instance — separate module so both app.py and route
blueprints can import it without a circular import through create_app().

Storage: in-memory by default (single process). To make rate limits hold
across every gunicorn worker and box, point the limiter at the shared Redis
you already run for Celery by setting RATELIMIT_STORAGE_URI (or REDIS_URL /
CELERY_BROKER_URL) to a redis:// URL. Without it, behaviour is unchanged —
per-process in-memory counters, as before.
"""
import os
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address


def _storage_uri():
    for var in ("RATELIMIT_STORAGE_URI", "REDIS_URL", "CELERY_BROKER_URL"):
        val = os.getenv(var)
        if val and val.startswith(("redis://", "rediss://")):
            return val
    return None


def _default_limits():
    """
    Global per-IP ceiling applied to every /api route that doesn't set its own.
    Explicit per-route limits still apply and win when stricter. Generous by
    design — it only trips on abusive floods, not normal dashboard use.
    Override with LEX_GLOBAL_RATE_LIMIT (a flask-limiter string); set it empty
    ("") to disable the global ceiling entirely.
    """
    raw = (os.getenv("LEX_GLOBAL_RATE_LIMIT", "1200 per minute") or "").strip()
    return [raw] if raw else []


# `storage_uri=None` keeps Flask-Limiter's in-memory default; a redis:// URL
# switches it to shared storage with no other code change.
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=_default_limits(),
    storage_uri=_storage_uri(),
)


@limiter.request_filter
def _global_rate_exempt():
    """
    Keep machine / health / payment-callback paths OUT of the global default so
    a PayU retry burst, uptime pings, or anonymous funnel pixels are never
    throttled. These paths set no explicit per-route limit, so exempting them
    here removes rate limiting for them entirely (intended). Routes with their
    own limiter.limit(...) are unaffected — they return False here.
    """
    try:
        from flask import request
        p = request.path or ""
    except Exception:
        return False
    if not p.startswith("/api/"):
        return True  # non-API (static is served by Caddy anyway)
    return (
        p == "/api/ping"
        or p.startswith("/api/subscription/callback/")
        or p == "/api/subscription/webhook"
        or p.startswith("/internal/")
    )
    # NOTE: /api/track/visit is intentionally NOT exempt — it now carries its
    # own @limiter.limit (20/min, 300/hr) to blunt anonymous write-floods.
