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

No auth: this is a public marketing form. It is rate-limited per IP and
validated server-side. It is registered on the public API allowlist in app.py
(_PUBLIC_API_EXACT) so the global JWT gate lets it through.
"""
from __future__ import annotations

import os
import re
import threading

from flask import Blueprint, current_app, request, jsonify

from utils.limiter import limiter
from utils.mailer import send_email
from utils import email_templates as _mail_tpl

demo_bp = Blueprint("demo", __name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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
@limiter.limit("8/hour")
@limiter.limit("30/day")
def create_demo_request():
    data = request.get_json(silent=True) or {}

    name  = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip()
    phone = (data.get("phone") or "").strip()
    if not name or not _EMAIL_RE.match(email) or not phone:
        return jsonify({"error": "name, a valid email and phone are required"}), 400

    firm          = (data.get("firm") or "").strip()
    firm_size     = (data.get("firm_size") or "").strip()
    practice_area = (data.get("practice_area") or "").strip()
    city          = (data.get("city") or "").strip()
    preferred     = (data.get("preferred_time") or "").strip()
    message       = (data.get("message") or "").strip()
    source        = (data.get("source") or "website").strip()[:60]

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

    return jsonify({"ok": True, "message": "Demo request received."}), 200
