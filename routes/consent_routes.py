"""
routes/consent_routes.py

Best-effort persistence of a visitor's cookie-consent choice (DPDP Act, 2023).

POST /api/consent
  Body (JSON): {version, necessary, analytics, ts}  — the same shape the
  frontend writes to localStorage under `lx_cookie_consent_v1`.

This endpoint is deliberately tolerant and NON-critical:

  * It accepts the choice from anonymous visitors (the banner shows before a
    user signs in), so it must be on the public API allowlist in app.py
    (_PUBLIC_API_EXACT) — see the registration note in that file's owner task.
  * If the user IS signed in, we attach their user id (read optionally — a
    missing/invalid token is fine, never an error).
  * Storage is a single tiny table created on demand. Any DB failure is logged
    and swallowed; the client's localStorage is the source of truth, so a failed
    write must never surface to the UI. The route therefore always returns 200.

No secrets, no config, no migrations required — the table is created lazily with
CREATE TABLE IF NOT EXISTS using the app's existing SQLITE_DB_PATH, mirroring the
pattern in routes/billing_routes.py.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from flask import Blueprint, current_app, request, jsonify

consent_bp = Blueprint("consent", __name__)


_DDL = """
CREATE TABLE IF NOT EXISTS cookie_consents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER,
    version     INTEGER,
    necessary   INTEGER NOT NULL DEFAULT 1,
    analytics   INTEGER NOT NULL DEFAULT 0,
    client_ts   TEXT,
    user_agent  TEXT,
    ip          TEXT,
    created_at  TEXT NOT NULL
)
"""


def _optional_uid():
    """The signed-in user's id, or None. Never raises — the route is public."""
    try:
        from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity
        verify_jwt_in_request(optional=True)
        ident = get_jwt_identity()
        return int(ident) if ident is not None else None
    except Exception:
        return None


def _client_ip() -> str:
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr or ""


@consent_bp.route("/api/consent", methods=["POST"])
def record_consent():
    data = request.get_json(silent=True) or {}

    # Normalise — necessary is always true; analytics is a plain bool.
    analytics = 1 if data.get("analytics") is True else 0
    try:
        version = int(data.get("version") or 0)
    except (TypeError, ValueError):
        version = 0
    client_ts = str(data.get("ts") or "")[:40]

    try:
        conn = sqlite3.connect(current_app.config["SQLITE_DB_PATH"])
        try:
            conn.execute(_DDL)
            conn.execute(
                """INSERT INTO cookie_consents
                   (user_id, version, necessary, analytics, client_ts, user_agent, ip, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    _optional_uid(),
                    version,
                    1,
                    analytics,
                    client_ts,
                    (request.headers.get("User-Agent") or "")[:300],
                    _client_ip(),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        # Non-critical: localStorage already holds the choice. Log and move on.
        try:
            current_app.logger.warning("consent_store failed", exc_info=True)
        except Exception:
            pass

    return jsonify({"ok": True}), 200
