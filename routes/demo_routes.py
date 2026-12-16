"""
routes/demo_routes.py

Public "Book a demo" endpoint for the landing pages (/v1, /v2).

The landing DemoModal posts here with:
  name, email, phone, firm, firm_size, practice_area, city,
  preferred_time, message, source  (source = landing_v1 | landing_v2)

On submit we:
  1. email the LexAmplify team an internal lead alert (demo_booking_admin),
     with Reply-To set to the lead so a reply reaches them directly;
  2. email the lead a confirmation (demo_booking_client, "request received"
     variant — we schedule by hand, so no slot is asserted).

No auth: this is a public marketing form. It is registered on the public API
allowlist in app.py (_PUBLIC_API_EXACT) so the global JWT gate lets it through,
which makes it the one endpoint a bot can hit without a session. It is defended
in layers:

  * Per-IP rate limits (Flask-Limiter decorators below): burst, hourly, daily.
  * Identity + content layers (utils/form_guard): honeypot, submit-timing,
    link/URL spam, disposable-email block, and per-email/per-phone caps that a
    rotating-IP bot can't dodge. The per-key cap is what stops this form being
    used as an open relay — it emails whatever address it's handed, so without
    it a bot could mail-bomb a victim with "request received" confirmations.
  * Every rejection is logged (prefix ``demo_abuse``) with a redacted email so
    the pattern is visible in Grafana/Loki without leaking PII.

Bots are dropped SILENTLY with the same 200 a real submission gets (minus the
emails), so they can't tell a defense fired and adapt. Only genuinely
user-facing problems (missing fields, a throwaway email) return a 4xx the human
can act on.

OPTIONAL hard upgrade (off by default, needs keys): set ``TURNSTILE_SECRET`` in
the backend env and render a Cloudflare Turnstile widget on the landing forms;
this route will then verify the ``cf-turnstile-response`` token. Turnstile adds
a tiny bit of friction, so it's the one layer kept opt-in — the invisible
layers above handle the normal bot traffic on their own.
"""
from __future__ import annotations

import os
import re
import json
import threading
import urllib.request
import urllib.parse

from flask import Blueprint, current_app, request, jsonify

from utils.limiter import limiter
from utils.mailer import send_email
from utils import email_templates as _mail_tpl
from utils import form_guard as _guard

demo_bp = Blueprint("demo", __name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _client_ip() -> str:
    """Real client IP behind Caddy (remote_addr is 127.0.0.1 there)."""
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr or "?"


def _accepted():
    """The single 200 shape used for BOTH a real submission and a silent bot
    drop, so a bot can't distinguish success from rejection."""
    return jsonify({"ok": True, "message": "Demo request received."}), 200


_TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def _turnstile_ok(token: str) -> bool:
    """Verify a Cloudflare Turnstile token. If TURNSTILE_SECRET is unset the
    layer is OFF and we pass through (the invisible layers still apply). On a
    Cloudflare outage we FAIL OPEN — a real lead must not be lost because
    Cloudflare blinked; the other layers remain. Only a present-but-invalid or
    a missing token (when the secret IS configured) is treated as a failure."""
    secret = os.getenv("TURNSTILE_SECRET", "").strip()
    if not secret:
        return True
    if not token:
        return False
    try:
        body = urllib.parse.urlencode({
            "secret": secret, "response": token, "remoteip": _client_ip(),
        }).encode()
        req = urllib.request.Request(_TURNSTILE_VERIFY_URL, data=body)
        with urllib.request.urlopen(req, timeout=5) as resp:
            out = json.loads(resp.read().decode() or "{}")
        return bool(out.get("success"))
    except Exception:
        current_app.logger.warning("demo_turnstile verify_error (failing open)")
        return True


def _log_abuse(reason: str, email: str, source: str) -> None:
    try:
        current_app.logger.warning(
            "demo_abuse reason=%s ip=%s email=%s src=%s",
            reason, _client_ip(), _guard.redact_email(email), source,
        )
    except Exception:
        pass


def _notify_recipients() -> list[str]:
    """Team inbox(es) that receive the lead alert. Comma-separated env override,
    defaulting to the brand contact inbox."""
    raw = os.getenv("DEMO_NOTIFY_EMAILS", "") or _mail_tpl.SUPPORT_EMAIL
    return [e.strip() for e in raw.split(",") if e.strip()]


def _first_name(full: str) -> str:
    full = (full or "").strip()
    if not full:
        return ""
    # drop an honorific so "Adv. Rohan Mehta" greets as "Rohan"
    parts = [p for p in full.replace(".", ". ").split() if p]
    skip = {"adv", "adv.", "mr", "mr.", "ms", "ms.", "mrs", "mrs.", "dr", "dr."}
    for p in parts:
        if p.lower() not in skip:
            return p
    return parts[0] if parts else ""


def _send_async(fn_args_list: list[tuple]) -> None:
    """Send each email in a daemon thread with the app context, so the HTTP
    response returns immediately and a slow SMTP hop never blocks the lead."""
    app = current_app._get_current_object()

    def _run():
        with app.app_context():
            for args, kwargs in fn_args_list:
                try:
                    send_email(*args, **kwargs)
                except Exception:
                    app.logger.exception("demo-request email failed")

    threading.Thread(target=_run, daemon=True).start()


@demo_bp.route("/api/demo-requests", methods=["POST"])
@limiter.limit("3/minute")
@limiter.limit("8/hour")
@limiter.limit("30/day")
def create_demo_request():
    data = request.get_json(silent=True) or {}

    name   = (data.get("name") or "").strip()
    email  = (data.get("email") or "").strip()
    phone  = (data.get("phone") or "").strip()
    source = (data.get("source") or "website").strip()[:60]

    # --- Layer 1: invisible bot checks (silent 200 so the bot can't adapt) ---
    if _guard.honeypot_tripped(data):
        _log_abuse("honeypot", email, source)
        return _accepted()
    if _guard.timing_suspicious(data):
        _log_abuse("timing", email, source)
        return _accepted()
    if _guard.link_spam(data):
        _log_abuse("link_spam", email, source)
        return _accepted()

    # --- Layer 2: real user-facing validation (actionable 4xx) ---------------
    if not name or not _EMAIL_RE.match(email) or not phone:
        return jsonify({"error": "name, a valid email and phone are required"}), 400
    if _guard.disposable_email(email):
        _log_abuse("disposable_email", email, source)
        return jsonify({
            "error": "Please use a permanent work email so we can reach you.",
            "code": "disposable_email",
        }), 400

    # --- Layer 2b: Cloudflare Turnstile (only if TURNSTILE_SECRET is set) -----
    if not _turnstile_ok((data.get("cf_turnstile") or "").strip()):
        _log_abuse("turnstile", email, source)
        return jsonify({
            "error": "Please complete the verification and try again.",
            "code": "turnstile_failed",
        }), 400

    # --- Layer 3: per-identity caps a rotating-IP bot can't dodge ------------
    if not _guard.email_limiter.allow(email.lower()):
        _log_abuse("email_rate", email, source)
        return _accepted()          # silent: don't let a bot mail-bomb a victim
    phone_key = _guard.digits_only(phone)
    if phone_key and not _guard.phone_limiter.allow(phone_key):
        _log_abuse("phone_rate", email, source)
        return _accepted()

    firm          = (data.get("firm") or "").strip()
    firm_size     = (data.get("firm_size") or "").strip()
    practice_area = (data.get("practice_area") or "").strip()
    city          = (data.get("city") or "").strip()
    preferred     = (data.get("preferred_time") or "").strip()
    message       = (data.get("message") or "").strip()

    # Compose the display fields for the internal alert.
    firm_display = firm + (f" ({firm_size})" if firm and firm_size else "") or (firm_size or None)
    pref_display = " · ".join(x for x in (preferred, city) if x) or None
    src_display  = {"landing_v1": "Landing (v1)", "landing_v2": "Landing (v2)"}.get(source, source)

    admin = _mail_tpl.demo_booking_admin(
        lead_name=name, email=email, phone=phone,
        firm=firm_display, practice_area=(practice_area or None),
        preferred=pref_display, message=(message or None), source=src_display,
    )
    client = _mail_tpl.demo_booking_client(name=_first_name(name) or None)

    jobs: list[tuple] = []
    for to in _notify_recipients():
        # Reply-To the lead so the team can respond to them directly.
        jobs.append(((to, admin["subject"], admin["text"], admin["html"]),
                     {"reply_to": email}))
    jobs.append(((email, client["subject"], client["text"], client["html"]), {}))
    _send_async(jobs)

    return _accepted()
