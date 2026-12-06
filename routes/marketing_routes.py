"""
routes/marketing_routes.py
HTTP surface for the internal outreach CRM + email tracking:

  Public (no login — see app.py's sign-in gate allow-list):
    POST /api/webhooks/resend     Resend (Svix-signed) engagement webhook
    GET  /unsubscribe?token=...   one-click unsubscribe + branded confirm page

  Admin only (@admin_required — ADMIN_EMAILS):
    GET   /api/admin/marketing/leads            list + per-lead engagement
    GET   /api/admin/marketing/leads/<id>       detail + full event timeline
    POST  /api/admin/marketing/leads            add / import (JSON array or CSV)
    PATCH /api/admin/marketing/leads/<id>       update stage / notes / mark replied
    GET   /api/admin/marketing/stats            totals + open/click/reply rates + per-step funnel

Storage is utils.marketing_store (lex_assistant.db). Nothing here ever
writes an email body; only metadata + engagement signals.
"""
import os
import csv
import io
import json
import hmac
import base64
import hashlib

from flask import Blueprint, request, jsonify, Response

from utils import marketing_store as store
from utils.admin import admin_required

marketing_bp = Blueprint("marketing", __name__)


# ── helpers ──────────────────────────────────────────────────────────────
def _norm_email(v):
    return (v or "").strip().lower()


def _norm_segment(v):
    v = (v or "").strip().lower()
    return v if v in store.SEGMENTS else None


def _lead_row_to_dict(row):
    d = dict(row)
    return d


# ── Resend webhook (Svix-signed) ──────────────────────────────────────────
_EVENT_MAP = {
    "email.sent": "sent",
    "email.delivered": "delivered",
    "email.opened": "opened",
    "email.clicked": "clicked",
    "email.bounced": "bounced",
    "email.complained": "complained",
}


def _verify_svix(raw_body, headers):
    """Verify a Svix (Resend) webhook signature. Returns True/False.

    Secret format is 'whsec_<base64>'. Signed content is
    '{svix-id}.{svix-timestamp}.{raw-body}', HMAC-SHA256 with the base64-
    decoded secret, base64-encoded. The svix-signature header is a space-
    delimited list of 'v1,<sig>' entries — any match passes. Implemented
    by hand (no svix dependency) to keep the install footprint unchanged.

    If RESEND_WEBHOOK_SECRET is unset we return True (accept) — the caller
    logs a loud warning — so the endpoint works end-to-end in dev before the
    founder registers the webhook and sets the secret.
    """
    secret = os.getenv("RESEND_WEBHOOK_SECRET", "")
    if not secret:
        print("[resend-webhook] RESEND_WEBHOOK_SECRET not set — accepting UNVERIFIED (dev mode).")
        return True
    svix_id = headers.get("svix-id") or headers.get("webhook-id")
    svix_ts = headers.get("svix-timestamp") or headers.get("webhook-timestamp")
    svix_sig = headers.get("svix-signature") or headers.get("webhook-signature")
    if not (svix_id and svix_ts and svix_sig):
        print("[resend-webhook] missing svix-* headers — rejecting.")
        return False
    try:
        key = base64.b64decode(secret.split("_", 1)[1] if secret.startswith("whsec_") else secret)
    except Exception:
        print("[resend-webhook] secret not valid base64 — rejecting.")
        return False
    signed = f"{svix_id}.{svix_ts}.".encode("utf-8") + (raw_body or b"")
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode("utf-8")
    for part in svix_sig.split():
        _, _, sig = part.partition(",")
        if sig and hmac.compare_digest(sig, expected):
            return True
    print("[resend-webhook] signature mismatch — rejecting.")
    return False


def _extract_ref_header(data):
    """Pull our X-Entity-Ref-ID ('lead:<id>:seq:<n>') out of the event's
    headers, which Resend echoes back in several shapes."""
    headers = data.get("headers")
    candidates = []
    if isinstance(headers, list):
        for h in headers:
            if isinstance(h, dict):
                name = (h.get("name") or h.get("key") or "").lower()
                if name == "x-entity-ref-id":
                    candidates.append(h.get("value"))
    elif isinstance(headers, dict):
        for k, v in headers.items():
            if k.lower() == "x-entity-ref-id":
                candidates.append(v)
    for c in candidates:
        if c and isinstance(c, str) and c.startswith("lead:"):
            try:
                _, lead_id, _, seq = c.split(":")
                return int(lead_id), int(seq)
            except Exception:
                continue
    return None, None


def _recipients(data):
    to = data.get("to")
    if isinstance(to, str):
        return [_norm_email(to)]
    if isinstance(to, list):
        return [_norm_email(x) for x in to if x]
    return []


def _map_event(conn, data):
    """Resolve (lead_id, seq_no) for a webhook event, in priority order:
    1) the Resend message id we stored at send time (marketing_sends),
    2) our X-Entity-Ref-ID header,
    3) the recipient email -> lead, with seq = that lead's latest send.
    Any step may fail; an unmapped event is still recorded (lead_id NULL)."""
    msg_id = data.get("email_id") or data.get("id")
    if msg_id:
        row = conn.execute(
            "SELECT lead_id, seq_no FROM marketing_sends WHERE provider_message_id = ? "
            "ORDER BY id DESC LIMIT 1", (msg_id,)
        ).fetchone()
        if row:
            return row["lead_id"], row["seq_no"]

    lead_id, seq = _extract_ref_header(data)
    if lead_id is not None:
        return lead_id, seq

    for email in _recipients(data):
        lead = conn.execute("SELECT id FROM marketing_leads WHERE email = ?", (email,)).fetchone()
        if lead:
            srow = conn.execute(
                "SELECT seq_no FROM marketing_sends WHERE lead_id = ? AND status='sent' "
                "ORDER BY seq_no DESC LIMIT 1", (lead["id"],)
            ).fetchone()
            return lead["id"], (srow["seq_no"] if srow else None)
    return None, None


def _apply_stage(conn, lead_id, event_type):
    """Advance the lead's funnel stage from an engagement signal. Never
    downgrades; never disturbs a replied/booked outcome except for the hard
    terminal signals bounced/complained."""
    if lead_id is None:
        return
    row = conn.execute("SELECT stage FROM marketing_leads WHERE id = ?", (lead_id,)).fetchone()
    if not row:
        return
    current = row["stage"]
    new_stage = current
    if event_type == "opened":
        new_stage = store.advanced_stage(current, "opened")
    elif event_type == "clicked":
        new_stage = store.advanced_stage(current, "engaged")
    elif event_type == "delivered":
        new_stage = store.advanced_stage(current, "contacted")
    elif event_type == "bounced":
        if current not in ("replied", "booked", "unsubscribed"):
            new_stage = "bounced"
    elif event_type == "complained":
        if current not in ("replied", "booked"):
            new_stage = "unsubscribed"
    if new_stage != current:
        conn.execute("UPDATE marketing_leads SET stage = ? WHERE id = ?", (new_stage, lead_id))


@marketing_bp.route("/api/webhooks/resend", methods=["POST"])
def resend_webhook():
    """Public, Svix-verified, best-effort, ALWAYS returns 200 (so Resend never
    disables the endpoint for retries) and never raises."""
    raw = request.get_data() or b""
    # Normalize header lookup to lower-case keys.
    headers = {k.lower(): v for k, v in request.headers.items()}
    if not _verify_svix(raw, headers):
        # Still 200 so a misconfigured secret during setup doesn't trip
        # Resend's auto-disable; we simply don't record anything.
        return jsonify({"ok": False, "reason": "signature"}), 200
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except Exception:
        return jsonify({"ok": False, "reason": "parse"}), 200

    try:
        etype_raw = payload.get("type") or ""
        event_type = _EVENT_MAP.get(etype_raw)
        if not event_type:
            return jsonify({"ok": True, "ignored": etype_raw}), 200
        data = payload.get("data") or {}

        conn = store._conn()
        try:
            lead_id, seq_no = _map_event(conn, data)

            url = None
            if event_type == "clicked":
                click = data.get("click") or {}
                url = click.get("link") or data.get("link")

            # Metadata only — user agent + ip, nothing else, never body content.
            src = data.get("click") or data.get("open") or {}
            meta = {}
            ua = src.get("userAgent") or data.get("userAgent")
            ip = src.get("ipAddress") or data.get("ipAddress")
            if ua:
                meta["user_agent"] = str(ua)[:400]
            if ip:
                meta["ip"] = str(ip)[:64]

            conn.execute(
                "INSERT INTO marketing_email_events "
                "(lead_id, seq_no, event_type, url, provider_message_id, meta) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (lead_id, seq_no, event_type, url,
                 data.get("email_id") or data.get("id"),
                 json.dumps(meta) if meta else None),
            )
            _apply_stage(conn, lead_id, event_type)
            conn.commit()
        finally:
            conn.close()
        return jsonify({"ok": True}), 200
    except Exception as e:
        print(f"[resend-webhook] error (swallowed, returning 200): {e}")
        return jsonify({"ok": False}), 200


# ── Unsubscribe (public) ───────────────────────────────────────────────────
_UNSUB_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Unsubscribed — LexAmplify</title>
<style>
  body{{margin:0;background:#f5f6f7;color:#1c2024;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;}}
  .wrap{{max-width:520px;margin:12vh auto;padding:0 20px;text-align:center;}}
  .card{{background:#ffffff;border:1px solid #e6e8ea;border-radius:14px;padding:40px 32px;}}
  h1{{font-size:20px;margin:18px 0 8px;}}
  p{{font-size:15px;line-height:1.55;color:#5c6366;margin:0 0 6px;}}
  .mark{{width:44px;height:44px;border-radius:10px;background:#eafaef;display:inline-flex;align-items:center;justify-content:center;}}
  .accent{{color:#34b233;font-weight:600;}}
  .foot{{margin-top:22px;font-size:12px;color:#9aa0a6;}}
</style></head>
<body><div class="wrap"><div class="card">
  <div class="mark"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#34b233" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg></div>
  <h1>{heading}</h1>
  <p>{body}</p>
  <div class="foot">LexAmplify · <span class="accent">You will not receive further outreach emails.</span></div>
</div></div></body></html>"""


@marketing_bp.route("/unsubscribe", methods=["GET"])
def unsubscribe():
    token = (request.args.get("token") or "").strip()
    heading, body = "You're unsubscribed", "We've removed you from the LexAmplify outreach sequence. Sorry to see you go."
    if not token:
        heading, body = "Link incomplete", "This unsubscribe link is missing its token. Please use the link from the email."
        return Response(_UNSUB_PAGE.format(heading=heading, body=body), mimetype="text/html")
    try:
        conn = store._conn()
        try:
            row = conn.execute("SELECT id, stage FROM marketing_leads WHERE unsubscribe_token = ?", (token,)).fetchone()
            if row:
                conn.execute("UPDATE marketing_leads SET stage = 'unsubscribed' WHERE id = ?", (row["id"],))
                conn.execute(
                    "INSERT INTO marketing_email_events (lead_id, event_type, meta) VALUES (?, 'complained', ?)",
                    (row["id"], json.dumps({"via": "unsubscribe_link"})),
                )
                conn.commit()
            else:
                heading, body = "Already handled", "This link has already been used, or the address was not found. You will not receive further outreach emails."
        finally:
            conn.close()
    except Exception as e:
        print(f"[unsubscribe] error (swallowed): {e}")
    return Response(_UNSUB_PAGE.format(heading=heading, body=body), mimetype="text/html")


# ── Admin: leads list ───────────────────────────────────────────────────────
@marketing_bp.route("/api/admin/marketing/leads", methods=["GET"])
@admin_required
def list_leads():
    stage = (request.args.get("stage") or "").strip().lower()
    segment = (request.args.get("segment") or "").strip().lower()
    where, params = [], []
    if stage in store.ALL_STAGES:
        where.append("l.stage = ?")
        params.append(stage)
    if segment in store.SEGMENTS:
        where.append("l.segment = ?")
        params.append(segment)
    clause = ("WHERE " + " AND ".join(where)) if where else ""

    conn = store._conn()
    try:
        rows = conn.execute(f"""
            SELECT l.*,
              (SELECT COUNT(*) FROM marketing_email_events e WHERE e.lead_id=l.id AND e.event_type='opened')  AS opens,
              (SELECT COUNT(*) FROM marketing_email_events e WHERE e.lead_id=l.id AND e.event_type='clicked') AS clicks,
              (SELECT MAX(e.created_at) FROM marketing_email_events e WHERE e.lead_id=l.id)                    AS last_activity,
              (SELECT MAX(s.seq_no) FROM marketing_sends s WHERE s.lead_id=l.id AND s.status='sent')          AS last_sent_seq
            FROM marketing_leads l
            {clause}
            ORDER BY l.created_at DESC, l.id DESC
        """, params).fetchall()
        return jsonify({"leads": [_lead_row_to_dict(r) for r in rows], "count": len(rows)}), 200
    finally:
        conn.close()


# ── Admin: lead detail + timeline ───────────────────────────────────────────
@marketing_bp.route("/api/admin/marketing/leads/<int:lead_id>", methods=["GET"])
@admin_required
def lead_detail(lead_id):
    conn = store._conn()
    try:
        lead = conn.execute("SELECT * FROM marketing_leads WHERE id = ?", (lead_id,)).fetchone()
        if not lead:
            return jsonify({"error": True, "message": "Lead not found."}), 404
        sends = conn.execute(
            "SELECT id, created_at, seq_no, subject, provider_message_id, status "
            "FROM marketing_sends WHERE lead_id = ? ORDER BY seq_no ASC, id ASC", (lead_id,)
        ).fetchall()
        events = conn.execute(
            "SELECT id, created_at, seq_no, event_type, url, meta "
            "FROM marketing_email_events WHERE lead_id = ? ORDER BY created_at DESC, id DESC", (lead_id,)
        ).fetchall()
        timeline = []
        for e in events:
            d = dict(e)
            if d.get("meta"):
                try:
                    d["meta"] = json.loads(d["meta"])
                except Exception:
                    pass
            timeline.append(d)
        return jsonify({
            "lead": _lead_row_to_dict(lead),
            "sends": [dict(s) for s in sends],
            "timeline": timeline,
        }), 200
    finally:
        conn.close()


# ── Admin: add / import leads ───────────────────────────────────────────────
def _parse_csv(text):
    """Parse pasted CSV with a header row. Recognized columns (case-
    insensitive): email, name, firm, phone, segment, source. Unknown columns
    are ignored; 'email' is required per row."""
    out = []
    reader = csv.DictReader(io.StringIO(text))
    for raw in reader:
        if not raw:
            continue
        rec = { (k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k }
        if rec.get("email"):
            out.append(rec)
    return out


@marketing_bp.route("/api/admin/marketing/leads", methods=["POST"])
@admin_required
def add_leads():
    """Accepts either:
       {"leads": [ {email,name,firm,phone,segment,source}, ... ]}  (JSON array), or
       {"csv": "email,name,firm,...\\n..."}                        (CSV paste), or
       a single {email, name, ...} object.
    Existing emails are skipped (not overwritten). Returns per-row outcome."""
    data = request.get_json(silent=True) or {}
    records = []
    if isinstance(data, list):
        records = data
    elif data.get("csv"):
        records = _parse_csv(data["csv"])
    elif isinstance(data.get("leads"), list):
        records = data["leads"]
    elif data.get("email"):
        records = [data]

    if not records:
        return jsonify({"error": True, "message": "No leads provided. Send a JSON array, a {csv} string, or a single lead object."}), 400

    added, skipped, errors = [], [], []
    conn = store._conn()
    try:
        for rec in records:
            email = _norm_email(rec.get("email"))
            if not email or "@" not in email:
                errors.append({"email": rec.get("email"), "reason": "invalid email"})
                continue
            existing = conn.execute("SELECT id FROM marketing_leads WHERE email = ?", (email,)).fetchone()
            if existing:
                skipped.append(email)
                continue
            token = store.new_unsubscribe_token()
            conn.execute(
                "INSERT INTO marketing_leads (email, name, firm, phone, segment, source, stage, notes, unsubscribe_token) "
                "VALUES (?, ?, ?, ?, ?, ?, 'new', ?, ?)",
                (email, (rec.get("name") or "").strip() or None,
                 (rec.get("firm") or "").strip() or None,
                 (rec.get("phone") or "").strip() or None,
                 _norm_segment(rec.get("segment")),
                 (rec.get("source") or "").strip() or None,
                 (rec.get("notes") or "").strip() or None,
                 token),
            )
            added.append(email)
        conn.commit()
    finally:
        conn.close()
    return jsonify({"added": added, "added_count": len(added),
                    "skipped": skipped, "skipped_count": len(skipped),
                    "errors": errors}), 200


# ── Admin: update lead (stage / notes / mark replied) ───────────────────────
@marketing_bp.route("/api/admin/marketing/leads/<int:lead_id>", methods=["PATCH"])
@admin_required
def update_lead(lead_id):
    data = request.get_json(silent=True) or {}
    conn = store._conn()
    try:
        lead = conn.execute("SELECT * FROM marketing_leads WHERE id = ?", (lead_id,)).fetchone()
        if not lead:
            return jsonify({"error": True, "message": "Lead not found."}), 404

        sets, params = [], []

        # Mark replied: sets stage=replied and records which email # prompted it.
        if data.get("mark_replied"):
            sets.append("stage = 'replied'")
            seq = data.get("replied_from_seq")
            if seq is None:
                srow = conn.execute(
                    "SELECT MAX(seq_no) AS mx FROM marketing_sends WHERE lead_id=? AND status='sent'",
                    (lead_id,)).fetchone()
                seq = srow["mx"] if srow else None
            sets.append("replied_from_seq = ?")
            params.append(int(seq) if seq is not None else None)
        elif "stage" in data:
            new_stage = (data.get("stage") or "").strip().lower()
            if new_stage not in store.ALL_STAGES:
                return jsonify({"error": True, "message": f"Invalid stage. One of: {', '.join(store.ALL_STAGES)}"}), 400
            sets.append("stage = ?")
            params.append(new_stage)
            if new_stage == "replied" and data.get("replied_from_seq") is not None:
                sets.append("replied_from_seq = ?")
                params.append(int(data["replied_from_seq"]))

        if "notes" in data:
            sets.append("notes = ?")
            params.append((data.get("notes") or "").strip() or None)
        for col in ("name", "firm", "phone", "source"):
            if col in data:
                sets.append(f"{col} = ?")
                params.append((data.get(col) or "").strip() or None)
        if "segment" in data:
            sets.append("segment = ?")
            params.append(_norm_segment(data.get("segment")))

        if not sets:
            return jsonify({"error": True, "message": "Nothing to update."}), 400

        params.append(lead_id)
        conn.execute(f"UPDATE marketing_leads SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
        updated = conn.execute("SELECT * FROM marketing_leads WHERE id = ?", (lead_id,)).fetchone()
        return jsonify({"lead": _lead_row_to_dict(updated)}), 200
    finally:
        conn.close()


# ── Admin: stats + funnel ───────────────────────────────────────────────────
@marketing_bp.route("/api/admin/marketing/stats", methods=["GET"])
@admin_required
def stats():
    conn = store._conn()
    try:
        total_leads = conn.execute("SELECT COUNT(*) AS c FROM marketing_leads").fetchone()["c"]
        by_stage = {s: 0 for s in store.ALL_STAGES}
        for r in conn.execute("SELECT stage, COUNT(*) AS c FROM marketing_leads GROUP BY stage").fetchall():
            by_stage[r["stage"]] = r["c"]

        # Unique-lead denominators give honest rates on a small list.
        leads_sent = conn.execute(
            "SELECT COUNT(DISTINCT lead_id) AS c FROM marketing_sends WHERE status='sent'").fetchone()["c"]
        leads_opened = conn.execute(
            "SELECT COUNT(DISTINCT lead_id) AS c FROM marketing_email_events WHERE event_type='opened' AND lead_id IS NOT NULL").fetchone()["c"]
        leads_clicked = conn.execute(
            "SELECT COUNT(DISTINCT lead_id) AS c FROM marketing_email_events WHERE event_type='clicked' AND lead_id IS NOT NULL").fetchone()["c"]
        replied = by_stage.get("replied", 0) + by_stage.get("booked", 0)
        sends_total = conn.execute("SELECT COUNT(*) AS c FROM marketing_sends WHERE status='sent'").fetchone()["c"]

        def rate(num, den):
            return round((num / den) * 100, 1) if den else 0.0

        # Per-step funnel (1..7).
        funnel = []
        for seq in range(1, 8):
            sent = conn.execute("SELECT COUNT(*) AS c FROM marketing_sends WHERE seq_no=? AND status='sent'", (seq,)).fetchone()["c"]
            opened = conn.execute("SELECT COUNT(DISTINCT lead_id) AS c FROM marketing_email_events WHERE seq_no=? AND event_type='opened' AND lead_id IS NOT NULL", (seq,)).fetchone()["c"]
            clicked = conn.execute("SELECT COUNT(DISTINCT lead_id) AS c FROM marketing_email_events WHERE seq_no=? AND event_type='clicked' AND lead_id IS NOT NULL", (seq,)).fetchone()["c"]
            bounced = conn.execute("SELECT COUNT(*) AS c FROM marketing_email_events WHERE seq_no=? AND event_type='bounced'", (seq,)).fetchone()["c"]
            funnel.append({
                "seq": seq, "subject": store.SUBJECTS.get(seq),
                "sent": sent, "opened": opened, "clicked": clicked, "bounced": bounced,
                "open_rate": rate(opened, sent), "click_rate": rate(clicked, sent),
            })

        return jsonify({
            "total_leads": total_leads,
            "by_stage": by_stage,
            "sends_total": sends_total,
            "leads_sent": leads_sent,
            "leads_opened": leads_opened,
            "leads_clicked": leads_clicked,
            "replied": replied,
            "open_rate": rate(leads_opened, leads_sent),
            "click_rate": rate(leads_clicked, leads_sent),
            "reply_rate": rate(replied, leads_sent),
            "funnel": funnel,
            "drip_enabled": (os.getenv("MARKETING_DRIP_ENABLED", "") or "").strip().lower() in ("1", "true", "yes", "on"),
        }), 200
    finally:
        conn.close()
