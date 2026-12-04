"""
Tests for the operator visibility endpoints (routes/admin_platform_routes.py):
/api/admin/platform/health, /dlq, /circuit. Read-only + admin-gated. Mounts the
REAL app (full create_app on throwaway sqlite, real JWT auth) via the shared
vault-workspace fixtures.

The guarantees that matter: (1) unreachable without admin, (2) a stable JSON shape
an operator/UI can rely on, (3) no secret (REDIS_URL/DSN/token) is ever echoed.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402

from tests.test_vault_workspace import (  # noqa: E402
    Browser,
    real as _real_fixture,
    fresh_allowances as _fresh_allowances,
)

pytest_plugins = ("tests.test_vault_workspace",)
_ = (_real_fixture, _fresh_allowances)

HEALTH = "/api/admin/platform/health"
DLQ = "/api/admin/platform/dlq"
CIRCUIT = "/api/admin/platform/circuit"


def _admin(flask_app, monkeypatch):
    a = Browser(flask_app, name="Platform Admin")
    monkeypatch.setenv("ADMIN_EMAILS", a.email)
    return a


# ── auth gate ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("path", [HEALTH, DLQ, CIRCUIT])
def test_unsigned_request_is_rejected(real, path):
    flask_app, _ = real
    assert flask_app.test_client().get(path).status_code == 401


@pytest.mark.parametrize("path", [HEALTH, DLQ, CIRCUIT])
def test_non_admin_is_forbidden(real, monkeypatch, path):
    flask_app, _ = real
    monkeypatch.setenv("ADMIN_EMAILS", "")  # nobody is admin
    user = Browser(flask_app, name="Ordinary Advocate")
    assert user.send("get", path).status_code == 403


# ── shape + content ───────────────────────────────────────────────────────────
def test_health_shape_and_flags(real, monkeypatch):
    flask_app, _ = real
    monkeypatch.setenv("AI_OTEL_ENABLED", "0")
    monkeypatch.setenv("AI_CIRCUIT_BREAKER_ENABLED", "0")
    admin = _admin(flask_app, monkeypatch)

    r = admin.send("get", HEALTH)
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is True
    # flags block present with the expected keys + types
    for k in ("ai_events", "circuit_breaker", "dead_letter", "otel", "sentry"):
        assert isinstance(body["flags"][k], bool)
    assert body["flags"]["otel"] is False
    assert body["flags"]["circuit_breaker"] is False
    # vector backend defaults to sqlite_json in tests
    assert body["vector_backend"]["active"] == "sqlite_json"
    # probe fields exist (values may be None/False in a test env — not asserted)
    assert "redis_reachable" in body and "celery_worker_reachable" in body


def test_health_never_leaks_secrets(real, monkeypatch):
    flask_app, _ = real
    monkeypatch.setenv("REDIS_URL", "redis://:supersecretpassword@127.0.0.1:6379/0")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:dbpass@host/db")
    admin = _admin(flask_app, monkeypatch)
    raw = admin.send("get", HEALTH).get_data(as_text=True)
    assert "supersecretpassword" not in raw
    assert "dbpass" not in raw


def test_dlq_shape(real, monkeypatch):
    flask_app, _ = real
    admin = _admin(flask_app, monkeypatch)
    r = admin.send("get", DLQ + "?limit=10")
    assert r.status_code == 200
    body = r.get_json()
    assert "count" in body and "entries" in body
    assert isinstance(body["entries"], list)


def test_circuit_shape(real, monkeypatch):
    flask_app, _ = real
    admin = _admin(flask_app, monkeypatch)
    r = admin.send("get", CIRCUIT)
    assert r.status_code == 200
    body = r.get_json()
    assert "enabled" in body
    # both provider keys reported, each a known breaker state
    for key in ("ai:groq", "ai:openai"):
        assert body["providers"][key] in ("closed", "open", "half_open")
