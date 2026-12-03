"""
utils/admin.py

Platform-admin identity + gate for the LexAmplify admin portal.

Admins are defined by an email allowlist in the ADMIN_EMAILS env var
(comma/space separated), NOT by a DB flag — so admin rights are controlled
from the server config, instantly revocable, and carry zero DB attack surface.
A person is an admin iff they are signed in AND their account email is on the
allowlist.

    ADMIN_EMAILS="founder@firm.com, ops@firm.com"

Usage:
    from utils.admin import admin_required, is_admin_user, current_admin

    @admin_bp.route("/api/admin/users")
    @admin_required
    def list_users():
        admin = current_admin()   # the User row of the acting admin
        ...
"""
from __future__ import annotations

import os
from functools import wraps

from flask import jsonify
from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity


def admin_emails() -> set[str]:
    """The lowercased admin allowlist from ADMIN_EMAILS. Re-read each call so a
    box env change takes effect on restart without code changes; cheap enough."""
    raw = os.getenv("ADMIN_EMAILS", "") or ""
    out = set()
    for chunk in raw.replace(";", ",").replace(" ", ",").split(","):
        e = chunk.strip().lower()
        if e:
            out.add(e)
    return out


def is_admin_email(email: str | None) -> bool:
    if not email:
        return False
    return email.strip().lower() in admin_emails()


def is_admin_user(user) -> bool:
    """True if this User (or a dict/obj with .email) is on the allowlist."""
    if user is None:
        return False
    email = getattr(user, "email", None)
    if email is None and isinstance(user, dict):
        email = user.get("email")
    return is_admin_email(email)


def current_admin():
    """Resolve the signed-in user and return their User row iff they are an
    admin, else None. Assumes a verified JWT is present (the global gate runs
    verify_jwt_in_request on every /api/ request)."""
    try:
        from models.user import User
        uid = get_jwt_identity()
        if uid is None:
            return None
        user = User.query.get(int(uid))
        return user if is_admin_user(user) else None
    except Exception:
        return None


def admin_required(fn):
    """Decorator: 401 if not signed in, 403 if signed in but not an admin.
    Stashes the acting admin on flask.g for the handler via current_admin()."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            verify_jwt_in_request()
        except Exception:
            return jsonify({"error": True, "code": "unauthorized",
                            "message": "Sign in required."}), 401
        admin = current_admin()
        if admin is None:
            return jsonify({"error": True, "code": "forbidden_admin",
                            "message": "Admin access required."}), 403
        return fn(*args, **kwargs)
    return wrapper
