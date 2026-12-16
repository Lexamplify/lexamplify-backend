"""
routes/admin_platform_routes.py
-------------------------------
Operator visibility for the platform-hardening layer. The reliability pieces
(dead-letter store, circuit breaker) RECORD state but nothing surfaced it; these
read-only, admin-gated endpoints close that loop so an operator can see health,
failed jobs, and breaker state without SSHing to the box.

All routes are @admin_required (401 if signed out, 403 if not an admin) and
read-only (no audit entry needed, mirroring the analytics GETs). Every probe is
best-effort and bounded — a dead Redis or missing Celery worker degrades to a
"down"/"unknown" field, never a 500.

No secrets are returned: REDIS_URL, tokens, and DSNs are never echoed — only
booleans/counts/states.
"""
from __future__ import annotations

import os

from flask import Blueprint, jsonify, request, current_app

from utils.admin import admin_required

admin_platform_bp = Blueprint("admin_platform", __name__)


def _flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default) == "1"


def _redis_reachable() -> bool | None:
    """True/False if we could probe, None if the client couldn't be built."""
    try:
        from utils import scale_cache
        c = scale_cache._client()
        if c is None:
            return None
        c.ping()
        return True
    except Exception:
        return False


def _celery_worker_reachable(redis_ok=None) -> bool | None:
    """Bounded Celery control ping. None if Celery isn't wired; False if no worker
    answered. `redis_ok` short-circuits the probe: the broker IS Redis, so if Redis
    is known-unreachable a worker can't be reachable either — return False without
    calling inspect().ping(), whose broker-connection attempt can block well past
    its reply timeout against a dead broker."""
    if redis_ok is False:
        return False
    try:
        celery_app = (current_app.extensions or {}).get("celery")
        if celery_app is None:
            return None
        replies = celery_app.control.inspect(timeout=1.0).ping()
        return bool(replies)
    except Exception:
        return False


def _vector_backend() -> dict:
    try:
        from utils import vector_store
        requested = (os.getenv("RAG_VECTOR_BACKEND", "sqlite_json") or "sqlite_json").strip().lower()
        return {"requested": requested, "active": vector_store.active_backend(),
                "dim": vector_store.vector_dim()}
    except Exception as e:
        return {"requested": "unknown", "active": "unknown", "error": type(e).__name__}


@admin_platform_bp.route("/api/admin/platform/health", methods=["GET"])
@admin_required
def platform_health():
    """A single snapshot of the hardening layer's runtime state."""
    dlq_depth = None
    try:
        from utils import dead_letter
        dlq_depth = len(dead_letter.recent(500))
    except Exception:
        pass

    # Probe Redis first, then pass the result into the Celery probe so a dead
    # broker can't make this endpoint hang (see _celery_worker_reachable).
    redis_ok = _redis_reachable()
    return jsonify({
        "ok": True,
        "flags": {
            "ai_events": _flag("AI_EVENTS_ENABLED", "1"),
            "circuit_breaker": _flag("AI_CIRCUIT_BREAKER_ENABLED", "0"),
            "dead_letter": os.getenv("AI_DLQ_ENABLED", "1") == "1",
            "otel": _flag("AI_OTEL_ENABLED", "0"),
            "sentry": bool((os.getenv("SENTRY_DSN") or "").strip()),
        },
        "redis_reachable": redis_ok,
        "celery_worker_reachable": _celery_worker_reachable(redis_ok),
        "vector_backend": _vector_backend(),
        "dead_letter_depth": dlq_depth,
    }), 200


@admin_platform_bp.route("/api/admin/platform/dlq", methods=["GET"])
@admin_required
def platform_dlq():
    """Most-recent dead-lettered tasks (metadata only — no args/contract text)."""
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 500))
    except (TypeError, ValueError):
        limit = 50
    try:
        from utils import dead_letter
        rows = dead_letter.recent(limit)
    except Exception:
        rows = []
    return jsonify({"count": len(rows), "entries": rows}), 200


@admin_platform_bp.route("/api/admin/platform/circuit", methods=["GET"])
@admin_required
def platform_circuit():
    """Circuit-breaker state per AI provider key."""
    out = {"enabled": _flag("AI_CIRCUIT_BREAKER_ENABLED", "0"), "providers": {}}
    try:
        from utils import circuit_breaker
        for key in ("ai:groq", "ai:openai"):
            out["providers"][key] = circuit_breaker.state(key)
    except Exception as e:
        out["error"] = type(e).__name__
    return jsonify(out), 200
