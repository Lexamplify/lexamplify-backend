"""The sign-in "Remember me" box must control cookie persistence.

flask_jwt_extended defaults to SESSION cookies (JWT_SESSION_COOKIE=True), which
the browser drops on close — so a "remembered" user was silently logged out on
every restart. _issue_session_response(remember=True) must instead write
PERSISTENT cookies (an explicit Max-Age/Expires), and remember=False must keep
the session-cookie default.
"""
from datetime import timedelta

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager


@pytest.fixture
def app():
    a = Flask("test-remember")
    a.config.update(
        JWT_SECRET_KEY="test-secret-key-that-is-long-enough-for-hs256",
        JWT_TOKEN_LOCATION=["cookies"],
        JWT_ACCESS_TOKEN_EXPIRES=timedelta(hours=1),
        JWT_REFRESH_TOKEN_EXPIRES=timedelta(days=30),
        JWT_COOKIE_CSRF_PROTECT=False,
        JWT_COOKIE_SECURE=False,
    )
    JWTManager(a)
    return a


def _set_cookie_lines(resp):
    return [v for (k, v) in resp.headers if k == "Set-Cookie"]


def test_remember_true_writes_persistent_cookies(app):
    from routes.auth_routes import _issue_session_response
    with app.test_request_context():
        resp, status = _issue_session_response({"user": {"id": 7}}, 7, remember=True)
    assert status == 200
    lines = _set_cookie_lines(resp)
    access = next(l for l in lines if l.startswith("access_token_cookie="))
    refresh = next(l for l in lines if l.startswith("refresh_token_cookie="))
    # Persistent = carries Expires/Max-Age. The refresh cookie (30d) is the one
    # that survives a restart and re-mints access on next load.
    assert "Expires=" in access or "Max-Age=" in access
    assert "Expires=" in refresh or "Max-Age=" in refresh
    # Refresh cookie's lifetime must be the 30-day one, not the 1-hour access TTL.
    import re
    m = re.search(r"Max-Age=(\d+)", refresh)
    if m:
        assert int(m.group(1)) >= 29 * 24 * 3600  # ~30 days


def test_remember_false_keeps_session_cookies(app):
    from routes.auth_routes import _issue_session_response
    with app.test_request_context():
        resp, status = _issue_session_response({"user": {"id": 7}}, 7, remember=False)
    assert status == 200
    lines = _set_cookie_lines(resp)
    access = next(l for l in lines if l.startswith("access_token_cookie="))
    refresh = next(l for l in lines if l.startswith("refresh_token_cookie="))
    # Session cookie = NO Expires/Max-Age → browser clears it on close.
    assert "Expires=" not in access and "Max-Age=" not in access
    assert "Expires=" not in refresh and "Max-Age=" not in refresh


def test_default_is_session_cookie(app):
    """Callers that don't pass remember (register, OTP, Clerk) keep the old,
    safe session-cookie behavior — the change is opt-in via login only."""
    from routes.auth_routes import _issue_session_response
    with app.test_request_context():
        resp, _ = _issue_session_response({"user": {"id": 7}}, 7)
    access = next(l for l in _set_cookie_lines(resp) if l.startswith("access_token_cookie="))
    assert "Expires=" not in access and "Max-Age=" not in access
