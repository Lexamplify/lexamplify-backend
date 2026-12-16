"""utils.access.guard — the observe-first authorization decorator.

Pins the rollout contract:
  * ALLOW  → request proceeds, no log noise.
  * DENY + no flag (observe)   → request STILL proceeds, denial logged.
  * DENY + ACCESS_ENFORCE=1    → 404.
So wiring `@guard` onto a route changes nothing until the firm flips the flag —
exactly what makes a fleet-wide authorization rollout safe to deploy first and
enforce later.
"""
import pytest
from flask import Flask, jsonify

from utils import access


@pytest.fixture
def app(monkeypatch):
    app = Flask("guard-test")

    @app.route("/thing/<int:id>")
    @access.guard(access.MATTER, access.VIEW)
    def thing(id):
        return jsonify({"ok": True, "id": id})

    # Control the two inputs guard depends on, so the test is about the
    # decorator's branching, not the full can_access stack (covered elsewhere).
    monkeypatch.setattr(access, "_uid", lambda: 7)
    return app


def _decide(monkeypatch, allowed):
    monkeypatch.setattr(access, "can_access", lambda *a, **k: allowed)


def test_allow_proceeds(app, monkeypatch):
    _decide(monkeypatch, True)
    monkeypatch.delenv("ACCESS_ENFORCE", raising=False)
    r = app.test_client().get("/thing/5")
    assert r.status_code == 200 and r.get_json()["id"] == 5


def test_deny_observe_lets_through(app, monkeypatch):
    _decide(monkeypatch, False)
    monkeypatch.delenv("ACCESS_ENFORCE", raising=False)   # default = observe
    r = app.test_client().get("/thing/5")
    assert r.status_code == 200          # observe mode: request proceeds despite deny
    assert r.get_json()["ok"] is True


def test_deny_enforce_404s(app, monkeypatch):
    _decide(monkeypatch, False)
    monkeypatch.setenv("ACCESS_ENFORCE", "1")
    r = app.test_client().get("/thing/5")
    assert r.status_code == 404 and r.get_json()["code"] == "not_found"


def test_allow_under_enforce_proceeds(app, monkeypatch):
    _decide(monkeypatch, True)
    monkeypatch.setenv("ACCESS_ENFORCE", "1")
    r = app.test_client().get("/thing/5")
    assert r.status_code == 200


def test_no_identity_is_denied(app, monkeypatch):
    _decide(monkeypatch, True)                 # even if can_access would allow,
    monkeypatch.setattr(access, "_uid", lambda: None)   # no identity → deny
    monkeypatch.setenv("ACCESS_ENFORCE", "1")
    r = app.test_client().get("/thing/5")
    assert r.status_code == 404
