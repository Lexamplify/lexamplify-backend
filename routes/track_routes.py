"""
routes/track_routes.py — anonymous marketing-funnel capture.

A single public, best-effort endpoint the public pricing page (and any landing
surface) posts to for pageviews, plan clicks and checkout intent. It is the
server half of the "server capture + GA/GTM" visitor tracking; the client also
pushes the same events to dataLayer/gtag.

Privacy by design: we store a client-generated anonymous id and a SALTED HASH of
the IP (never the raw IP), the UTM/referrer/device, and the plan clicked. No
personal data. user_id is attached only when a valid session cookie is present.
The handler never raises — tracking must never break a page load.
"""

import os
import hashlib
import logging

from flask import Blueprint, request, jsonify

import utils.access as _access
from utils.limiter import limiter

logger = logging.getLogger(__name__)

track_bp = Blueprint("track", __name__)

_ALLOWED_EVENTS = {"pageview", "plan_click", "checkout_start", "purchase"}


def _clip(v, n=300):
    if v is None:
        return None
    s = str(v)
    return s[:n] if len(s) > n else s


def _device(ua: str) -> str:
    ua = (ua or "").lower()
    if "ipad" in ua or ("tablet" in ua and "mobile" not in ua):
        return "tablet"
    if any(k in ua for k in ("mobi", "android", "iphone", "ipod")):
        return "mobile"
    return "desktop"


def _client_ip() -> str:
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr or ""


@track_bp.route("/api/track/visit", methods=["POST"])
@limiter.limit("20 per minute; 300 per hour")
def track_visit():
    try:
        d = request.get_json(silent=True) or {}

        event = (str(d.get("event") or "pageview")).strip().lower()
        if event not in _ALLOWED_EVENTS:
            event = "pageview"

        ua = request.headers.get("User-Agent", "")
        ip = _client_ip()
        # Fail-closed: without a configured salt we do NOT store a weakly-salted
        # (de-anonymizable) IP hash — we store nothing for the IP instead.
        salt = os.environ.get("VISITOR_IP_SALT", "")
        ip_hash = hashlib.sha256((ip + salt).encode("utf-8")).hexdigest()[:32] if (ip and salt) else None

        # Best-effort: attach user_id only if a valid session rides along.
        uid = None
        try:
            from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity
            verify_jwt_in_request(optional=True)
            ident = get_jwt_identity()
            uid = int(ident) if ident is not None else None
        except Exception:
            uid = None

        row = (
            _clip(d.get("visitor_id"), 64),
            event,
            _clip(d.get("path"), 300),
            _clip(d.get("referrer"), 500),
            _clip(d.get("utm_source"), 120),
            _clip(d.get("utm_medium"), 120),
            _clip(d.get("utm_campaign"), 160),
            _clip(d.get("utm_term"), 120),
            _clip(d.get("utm_content"), 160),
            _clip(d.get("plan"), 40),
            _clip(d.get("period"), 20),
            _device(ua),
            _clip(ua, 400),
            uid,
            ip_hash,
        )

        conn = _access._conn()
        try:
            conn.execute(
                "INSERT INTO visitor_events "
                "(visitor_id, event, path, referrer, utm_source, utm_medium, "
                " utm_campaign, utm_term, utm_content, plan, period, device, "
                " user_agent, user_id, ip_hash) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                row,
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as e:  # never break a page load
        logger.debug("track_visit swallowed: %s", e)

    return jsonify({"ok": True}), 200
