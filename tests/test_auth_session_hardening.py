"""
tests/test_auth_session_hardening.py

Regression suite for the session-hardening pass on routes/auth_routes.py +
the JWT revocation hot path in app.py:

  A2  — password change AND password reset stamp users.password_changed_at,
        and the blocklist loader rejects any token issued before it.
  Enumeration — register rejects a duplicate with a single generic,
        field-agnostic response (does not confirm which of email/phone
        collided); login runs a dummy password hash for unknown users so an
        unknown email is indistinguishable from a wrong password.
  Logout CSRF — logout is CSRF double-submit protected like the other
        mutating auth routes, while still letting a cookieless client sign out.

Drives the real Flask app through app.test_client() so the real JWT cookies +
CSRF double-submit are exercised, not mocked away.
"""
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

PASSWORD = "TestPass123!"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-for-session-hardening-tests")
    monkeypatch.setenv("GROQ_API_KEY", "dummy")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'hardening_test.db'}")
    monkeypatch.setenv("PHONE_OTP_REQUIRED", "false")
    # Send the reset email synchronously so the captured body is readable.
    monkeypatch.setenv("AUTH_EMAIL_ASYNC", "false")

    import app as app_module
    importlib.reload(app_module)
    flask_app = app_module.create_app()
    flask_app.config.update(TESTING=True)

    from utils.limiter import limiter
    limiter.enabled = False

    with flask_app.test_client() as c:
        yield c


def _csrf(client):
    ck = client.get_cookie("csrf_access_token")
    return ck.value if ck else None


def _register(client, email, name="Adv Test", password=PASSWORD):
    return client.post("/api/auth/register", json={"email": email, "password": password, "name": name})


def _user(client, email):
    from models.user import User
    with client.application.app_context():
        return User.query.filter_by(email=email).first()


# ── Item 2: account-enumeration hardening ────────────────────────────────────

def test_register_duplicate_email_response_is_generic(client):
    """A second signup with an existing email must not confirm WHICH field
    collided: same generic 409 body for every duplicate, no "email"/"phone"."""
    assert _register(client, "dup@example.com").status_code == 201
    r = client.post("/api/auth/register",
                    json={"email": "dup@example.com", "password": PASSWORD, "name": "Someone Else"})
    assert r.status_code == 409
    body = r.get_json()
    assert body.get("code") == "ACCOUNT_EXISTS"
    msg = (body.get("error") or "").lower()
    assert "email" not in msg and "mobile" not in msg and "phone" not in msg
    assert "already exists" in msg          # still tells the person to sign in


def test_login_unknown_user_runs_dummy_hash_and_is_indistinguishable(client):
    """An unknown email and a wrong password must return the identical 401, and
    the unknown-email path must still spend a password-hash verification so
    response timing cannot enumerate which emails are registered."""
    assert _register(client, "real@example.com").status_code == 201
    client.post("/api/auth/logout", headers={"X-CSRF-TOKEN": _csrf(client) or ""})

    import routes.auth_routes as ar
    calls = {"n": 0}
    real_check = ar.check_password_hash

    def counting_check(pw_hash, pw):
        calls["n"] += 1
        return real_check(pw_hash, pw)

    ar.check_password_hash = counting_check
    try:
        unknown = client.post("/api/auth/login",
                              json={"email": "nobody@example.com", "password": "whatever-x"})
        after_unknown = calls["n"]
        wrong = client.post("/api/auth/login",
                            json={"email": "real@example.com", "password": "wrong-password-x"})
    finally:
        ar.check_password_hash = real_check

    assert unknown.status_code == 401 and wrong.status_code == 401
    # Identical message: no distinguishing "no such account" text.
    assert unknown.get_json().get("error") == wrong.get_json().get("error")
    # The dummy hash ran for the unknown email (hash verification was NOT skipped).
    assert after_unknown >= 1


# ── Item 1 (A2): password change / reset stamp password_changed_at ───────────

def test_change_password_stamps_password_changed_at(client):
    """The in-session change-password route must set password_changed_at (the
    value the blocklist loader compares token iat against)."""
    assert _register(client, "chg@example.com").status_code == 201
    assert _user(client, "chg@example.com").password_changed_at is None
    r = client.post("/api/auth/change-password",
                    headers={"X-CSRF-TOKEN": _csrf(client) or ""},
                    json={"current_password": PASSWORD, "new_password": "BrandNewPass1!"})
    assert r.status_code == 200, r.get_json()
    assert _user(client, "chg@example.com").password_changed_at is not None


def test_reset_password_stamps_password_changed_at(client, monkeypatch):
    """The signed-out forgot/reset flow must also stamp password_changed_at so a
    reset evicts a compromised live session, not only a signed-in change."""
    import routes.auth_routes as ar
    mails = []
    # send_email's signature is send_email(to, subject, text, html=None, inline=None);
    # capture the plain-text body (the arg that carries the resetToken link).
    monkeypatch.setattr(ar, "send_email", lambda to, subj, body, *a, **k: mails.append(body) or True)

    assert _register(client, "rst@example.com").status_code == 201
    assert _user(client, "rst@example.com").password_changed_at is None

    client.post("/api/auth/forgot-password", json={"email": "rst@example.com"})
    assert mails, "reset email was not captured"
    token = mails[-1].split("resetToken=")[1].split()[0]
    r = client.post("/api/auth/reset-password", json={"token": token, "password": "ResetPass123!"})
    assert r.status_code == 200, r.get_json()
    assert _user(client, "rst@example.com").password_changed_at is not None


def test_token_issued_before_password_change_is_revoked(client):
    """End-to-end A2: a live session whose token predates password_changed_at is
    rejected by the blocklist loader (not left valid for the refresh lifetime)."""
    import time as _t
    from database import db
    from models.user import User
    assert _register(client, "evict2@example.com").status_code == 201
    assert client.get("/api/auth/me").status_code == 200          # session is live
    with client.application.app_context():
        u = User.query.filter_by(email="evict2@example.com").first()
        u.password_changed_at = int(_t.time()) + 1000             # strictly after this token's iat
        db.session.commit()
    assert client.get("/api/auth/me").status_code == 401          # evicted


# ── Item 3: logout CSRF ──────────────────────────────────────────────────────

def test_logout_rejects_missing_and_wrong_csrf(client):
    """A cross-site auto-submitting POST (cookie present, no readable CSRF token)
    must not be able to force-logout the user."""
    assert _register(client, "lo@example.com").status_code == 201
    assert _csrf(client), "a logged-in client must have a csrf_access_token cookie"

    # No header: rejected, session still alive.
    r = client.post("/api/auth/logout")
    assert r.status_code == 403 and r.get_json().get("code") == "CSRF"
    assert client.get("/api/auth/me").status_code == 200

    # Wrong header: rejected.
    r = client.post("/api/auth/logout", headers={"X-CSRF-TOKEN": "not-the-token"})
    assert r.status_code == 403
    assert client.get("/api/auth/me").status_code == 200

    # Correct header: signs out and the token is revoked.
    r = client.post("/api/auth/logout", headers={"X-CSRF-TOKEN": _csrf(client)})
    assert r.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_logout_without_session_cookie_succeeds(client):
    """With no csrf cookie there is nothing to protect, so a cookieless client
    (e.g. an already-expired session) can still sign out cleanly."""
    fresh = client.application.test_client()
    r = fresh.post("/api/auth/logout")
    assert r.status_code == 200
