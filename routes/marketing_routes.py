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
def _truthy(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on") if not isinstance(v, bool) else v


def _env_drip_enabled():
    """The OUTER server-level master gate. The in-app Start/Pause is layered
    on top of this; if this is off, the engine is fully inert regardless."""
    return (os.getenv("MARKETING_DRIP_ENABLED", "") or "").strip().lower() in ("1", "true", "yes", "on")


def _norm_email(v):
    return (v or "").strip().lower()


def _norm_segment(v):
    v = (v or "").strip().lower()
    return v if v in store.SEGMENTS else None


def _nonempty(v):
    return bool(v) and str(v).strip() != ""


def _lead_row_to_dict(row):
    d = dict(row)
    # Don't leak the non-deliverable surrogate address for email-less people —
    # present it as having no email. has_real_email / verified carry the signal.
    if "has_real_email" in d:
        d["verified"] = bool(d.get("has_real_email"))
        if not d["verified"] or store.is_surrogate_email(d.get("email")):
            d["email"] = None
            d["verified"] = False
    # "Reachable" = we have a DIRECT way to reach the person (direct email OR a
    # phone/mobile) — distinct from a generic firm inbox. For the founder's
    # manual outreach; the email drip is unaffected (it uses has_real_email).
    d["reachable"] = _nonempty(d.get("direct_email")) or _nonempty(d.get("phone")) or _nonempty(d.get("mobile"))
    return d


def _csv_params(name):
    """Comma-separated multi-value query param -> list of trimmed non-empty
    strings (for multi-select chip filters)."""
    raw = request.args.get(name) or ""
    return [v.strip() for v in raw.split(",") if v.strip()]


# Whitelist of sortable columns -> SQL expression (SELECT aliases included).
# ORDER BY on an alias works on both sqlite and the pg_compat/Postgres shim.
_SORT_COLUMNS = {
    "name": "l.name", "email": "l.email", "firm": "l.firm", "org": "org_name",
    "segment": "l.segment", "tier": "l.tier", "stage": "l.stage", "role": "l.role",
    "title": "l.title", "drip_status": "l.drip_status", "created_at": "l.created_at",
    "opens": "opens", "clicks": "clicks", "sends": "sends",
    "last_activity": "last_activity", "last_sent_seq": "last_sent_seq",
}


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
    """Leads with per-lead engagement already aggregated, plus comprehensive
    filtering, sorting and search. Query params (all optional):

      Multi-select (comma-separated): segment, stage, drip_status, role, tier
      Single:   org_id, firm (substring), verified (true|false),
                engaged (opened|clicked|none), q (search name/email/firm/role)
      Sort:     sort=<col> dir=asc|desc   (col in _SORT_COLUMNS)
    """
    where, params = [], []

    segs = [s for s in _csv_params("segment") if s in store.SEGMENTS]
    if segs:
        where.append(f"l.segment IN ({','.join('?' for _ in segs)})"); params += segs

    stages = [s for s in _csv_params("stage") if s in store.ALL_STAGES]
    if stages:
        where.append(f"l.stage IN ({','.join('?' for _ in stages)})"); params += stages

    drips = [s for s in _csv_params("drip_status") if s in store.LEAD_DRIP_STATUSES]
    if drips:
        where.append(f"l.drip_status IN ({','.join('?' for _ in drips)})"); params += drips

    roles = _csv_params("role")  # free text — exact match against provided list
    if roles:
        where.append(f"l.role IN ({','.join('?' for _ in roles)})"); params += roles

    tiers = _csv_params("tier")  # free text
    if tiers:
        where.append(f"l.tier IN ({','.join('?' for _ in tiers)})"); params += tiers

    org_id = request.args.get("org_id")
    if org_id and str(org_id).isdigit():
        where.append("l.org_id = ?"); params.append(int(org_id))

    firm = (request.args.get("firm") or "").strip().lower()
    if firm:
        where.append("lower(l.firm) LIKE ?"); params.append(f"%{firm}%")

    verified = (request.args.get("verified") or "").strip().lower()
    if verified in ("true", "1", "yes"):
        where.append("l.has_real_email = 1")
    elif verified in ("false", "0", "no"):
        where.append("l.has_real_email = 0")

    # Direct-reachability filter (person-level contact, not a firm inbox).
    contact = (request.args.get("contact") or "").strip().lower()
    if contact == "reachable":
        where.append("(COALESCE(TRIM(l.direct_email),'') <> '' OR COALESCE(TRIM(l.phone),'') <> '' OR COALESCE(TRIM(l.mobile),'') <> '')")
    elif contact == "direct_email":
        where.append("COALESCE(TRIM(l.direct_email),'') <> ''")
    elif contact == "phone":
        where.append("(COALESCE(TRIM(l.phone),'') <> '' OR COALESCE(TRIM(l.mobile),'') <> '')")

    engaged = (request.args.get("engaged") or "").strip().lower()
    if engaged == "opened":
        where.append("EXISTS (SELECT 1 FROM marketing_email_events e WHERE e.lead_id=l.id AND e.event_type='opened')")
    elif engaged == "clicked":
        where.append("EXISTS (SELECT 1 FROM marketing_email_events e WHERE e.lead_id=l.id AND e.event_type='clicked')")
    elif engaged == "none":
        where.append("NOT EXISTS (SELECT 1 FROM marketing_email_events e WHERE e.lead_id=l.id AND e.event_type IN ('opened','clicked'))")

    q = (request.args.get("q") or "").strip().lower()
    if q:
        where.append("(lower(l.name) LIKE ? OR lower(l.email) LIKE ? OR lower(l.firm) LIKE ? "
                     "OR lower(l.role) LIKE ? OR lower(l.title) LIKE ? OR lower(l.direct_email) LIKE ?)")
        params += [f"%{q}%"] * 6

    clause = ("WHERE " + " AND ".join(where)) if where else ""

    sort = (request.args.get("sort") or "created_at").strip().lower()
    sort_col = _SORT_COLUMNS.get(sort, "l.created_at")
    direction = "ASC" if (request.args.get("dir") or "").strip().lower() == "asc" else "DESC"

    conn = store._conn()
    try:
        rows = conn.execute(f"""
            SELECT l.*,
              o.name AS org_name, o.type AS org_type,
              (SELECT COUNT(*) FROM marketing_email_events e WHERE e.lead_id=l.id AND e.event_type='opened')  AS opens,
              (SELECT COUNT(*) FROM marketing_email_events e WHERE e.lead_id=l.id AND e.event_type='clicked') AS clicks,
              (SELECT MAX(e.created_at) FROM marketing_email_events e WHERE e.lead_id=l.id)                    AS last_activity,
              (SELECT MAX(s.seq_no) FROM marketing_sends s WHERE s.lead_id=l.id AND s.status='sent')          AS last_sent_seq,
              (SELECT COUNT(*) FROM marketing_sends s WHERE s.lead_id=l.id AND s.status='sent')               AS sends
            FROM marketing_leads l
            LEFT JOIN marketing_orgs o ON o.id = l.org_id
            {clause}
            ORDER BY {sort_col} {direction}, l.id DESC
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
            name = (rec.get("name") or "").strip() or None
            firm = (rec.get("firm") or "").strip() or None
            role = (rec.get("role") or "").strip() or None
            tier = (rec.get("tier") or "").strip() or None
            segment = _norm_segment(rec.get("segment"))

            # Resolve organization: explicit org_id, else org/firm name (created
            # if new). A lead is a person; the org groups people.
            org_id = None
            if str(rec.get("org_id") or "").isdigit():
                org_id = int(rec["org_id"])
            else:
                org_name = (rec.get("org") or firm or "").strip()
                if org_name:
                    org_id = store.find_or_create_org(conn, org_name, segment, "firm")

            email = _norm_email(rec.get("email"))
            has_email = bool(email) and "@" in email and not store.is_surrogate_email(email)

            if has_email:
                existing = conn.execute("SELECT id FROM marketing_leads WHERE email = ?", (email,)).fetchone()
                if existing:
                    skipped.append(email)
                    continue
                store_email, has_real = email, 1
            else:
                # Email-less person (LinkedIn/phone-only). Dedup on name+org so a
                # re-import doesn't duplicate the same person; otherwise mint a
                # unique surrogate so the NOT NULL UNIQUE email column is satisfied.
                if not name:
                    errors.append({"email": rec.get("email"), "reason": "no email and no name"})
                    continue
                if org_id is None:
                    dup = conn.execute(
                        "SELECT id FROM marketing_leads WHERE has_real_email = 0 "
                        "AND lower(trim(name)) = ? AND org_id IS NULL",
                        (name.strip().lower(),),
                    ).fetchone()
                else:
                    dup = conn.execute(
                        "SELECT id FROM marketing_leads WHERE has_real_email = 0 "
                        "AND lower(trim(name)) = ? AND org_id = ?",
                        (name.strip().lower(), org_id),
                    ).fetchone()
                if dup:
                    skipped.append(name)
                    continue
                store_email, has_real = store.surrogate_email(name or firm), 0

            token = store.new_unsubscribe_token()
            conn.execute(
                "INSERT INTO marketing_leads "
                "(email, name, firm, phone, mobile, direct_email, linkedin_url, title, "
                " segment, source, role, tier, org_id, has_real_email, "
                " stage, drip_status, notes, unsubscribe_token) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', 'active', ?, ?)",
                (store_email, name, firm,
                 (rec.get("phone") or "").strip() or None,
                 (rec.get("mobile") or "").strip() or None,
                 (rec.get("direct_email") or "").strip() or None,
                 (rec.get("linkedin_url") or rec.get("linkedin") or "").strip() or None,
                 (rec.get("title") or "").strip() or None,
                 segment, (rec.get("source") or "").strip() or None,
                 role, tier, org_id, has_real,
                 (rec.get("notes") or "").strip() or None,
                 token),
            )
            if role:
                store.add_role(conn, role)   # keep the dynamic role list growing
            added.append(email or name)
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

        # Per-lead drip control (active | paused | stopped), independent of the
        # funnel stage. Pause/Resume/Stop row actions patch this.
        if "drip_status" in data:
            ds = (data.get("drip_status") or "").strip().lower()
            if ds not in store.LEAD_DRIP_STATUSES:
                return jsonify({"error": True, "message": f"Invalid drip_status. One of: {', '.join(store.LEAD_DRIP_STATUSES)}"}), 400
            sets.append("drip_status = ?")
            params.append(ds)

        if "notes" in data:
            sets.append("notes = ?")
            params.append((data.get("notes") or "").strip() or None)
        # Free-text fields incl. direct, person-level contact + enrichment source.
        for col in ("name", "firm", "phone", "source", "role", "tier",
                    "mobile", "direct_email", "linkedin_url", "title",
                    "enrichment_source", "enriched_at"):
            if col in data:
                sets.append(f"{col} = ?")
                params.append((str(data.get(col)).strip() if data.get(col) is not None else "") or None)
        # Verification flags (0/1) — typically written by the enrichment job.
        for col in ("email_verified", "mobile_verified"):
            if col in data:
                sets.append(f"{col} = ?")
                params.append(1 if _truthy(data.get(col)) else 0)
        # Raw enrichment blob — store JSON text as-is (dict/list -> json string).
        if "enrichment_raw" in data:
            raw = data.get("enrichment_raw")
            if isinstance(raw, (dict, list)):
                raw = json.dumps(raw)
            sets.append("enrichment_raw = ?")
            params.append(raw if (raw is None or isinstance(raw, str)) else str(raw))
        if "segment" in data:
            sets.append("segment = ?")
            params.append(_norm_segment(data.get("segment")))

        # Organization assignment: explicit org_id (or null to unlink), or an
        # org/firm name resolved to an org (created if new).
        if "org_id" in data:
            v = data.get("org_id")
            sets.append("org_id = ?")
            params.append(int(v) if str(v).isdigit() else None)
        elif data.get("org"):
            oid = store.find_or_create_org(conn, data["org"], _norm_segment(data.get("segment")), "firm")
            if oid:
                sets.append("org_id = ?")
                params.append(oid)

        # Setting a real email on a previously email-less person promotes it.
        if "email" in data:
            new_email = _norm_email(data.get("email"))
            if new_email and "@" in new_email and not store.is_surrogate_email(new_email):
                dupe = conn.execute(
                    "SELECT id FROM marketing_leads WHERE email = ? AND id <> ?",
                    (new_email, lead_id)).fetchone()
                if dupe:
                    return jsonify({"error": True, "message": "Another lead already has that email."}), 400
                sets.append("email = ?"); params.append(new_email)
                sets.append("has_real_email = ?"); params.append(1)

        if not sets:
            return jsonify({"error": True, "message": "Nothing to update."}), 400

        params.append(lead_id)
        conn.execute(f"UPDATE marketing_leads SET {', '.join(sets)} WHERE id = ?", params)
        # Keep the dynamic role list growing when a new label is used.
        if data.get("role") and (data.get("role") or "").strip():
            store.add_role(conn, data["role"].strip())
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
            "drip_enabled": _env_drip_enabled(),
        }), 200
    finally:
        conn.close()


# ── Admin: campaign settings (Start/Pause, cap, window) ──────────────────────
def _settings_payload(conn):
    """The campaign-control snapshot the UI renders: the two-level gate state
    (server-enabled + campaign active/paused) plus cap + window, and how many
    drip emails already went out today against the cap."""
    from datetime import datetime
    s = store.get_settings(conn)
    # Range comparison (not substr on the column) so it works both on the local
    # sqlite file and through the pg_compat/Postgres shim (timestamp column).
    day_start = datetime.utcnow().strftime("%Y-%m-%d 00:00:00")
    sent_today = conn.execute(
        "SELECT COUNT(*) AS c FROM marketing_sends WHERE status='sent' AND created_at >= ?",
        (day_start,),
    ).fetchone()["c"]
    return {
        "settings": s,
        "server_enabled": _env_drip_enabled(),   # MARKETING_DRIP_ENABLED (outer gate)
        "sent_today": sent_today,
        "cap_remaining": max(0, s["daily_send_cap"] - sent_today),
    }


@marketing_bp.route("/api/admin/marketing/settings", methods=["GET"])
@admin_required
def get_marketing_settings():
    conn = store._conn()
    try:
        return jsonify(_settings_payload(conn)), 200
    finally:
        conn.close()


@marketing_bp.route("/api/admin/marketing/settings", methods=["PATCH"])
@admin_required
def patch_marketing_settings():
    """Patch campaign controls. Accepts any of:
       campaign_active (bool), daily_send_cap (int>=0),
       send_window_start / send_window_end (hour 0–23, or null/'' to clear).
    The env flag MARKETING_DRIP_ENABLED is NOT settable here — it is the
    server-level master gate, set in the environment only."""
    data = request.get_json(silent=True) or {}
    patch = {}

    if "campaign_active" in data:
        patch["campaign_active"] = "1" if _truthy(data.get("campaign_active")) else "0"

    if "daily_send_cap" in data:
        try:
            cap = int(data["daily_send_cap"])
            if cap < 0 or cap > 100000:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify({"error": True, "message": "daily_send_cap must be an integer between 0 and 100000."}), 400
        patch["daily_send_cap"] = str(cap)

    for k in ("send_window_start", "send_window_end"):
        if k in data:
            v = data.get(k)
            if v in (None, ""):
                patch[k] = ""
            else:
                try:
                    h = int(v)
                    if h < 0 or h > 23:
                        raise ValueError
                except (TypeError, ValueError):
                    return jsonify({"error": True, "message": f"{k} must be an hour 0–23, or null to clear."}), 400
                patch[k] = str(h)

    if not patch:
        return jsonify({"error": True, "message": "Nothing to update. Send campaign_active, daily_send_cap, or send_window_start/end."}), 400

    conn = store._conn()
    try:
        store.set_settings(conn, patch)
        conn.commit()
        return jsonify(_settings_payload(conn)), 200
    finally:
        conn.close()


# ── Admin: bulk lead actions ─────────────────────────────────────────────────
@marketing_bp.route("/api/admin/marketing/leads/bulk", methods=["POST"])
@admin_required
def bulk_leads():
    """Apply one action to many leads at once:
       {"ids": [1,2,3], "action": "pause|resume|stop"}        -> set drip_status
       {"ids": [1,2,3], "action": "stage", "stage": "booked"} -> set funnel stage
    """
    data = request.get_json(silent=True) or {}
    ids = data.get("ids")
    action = (data.get("action") or "").strip().lower()
    if not isinstance(ids, list) or not ids:
        return jsonify({"error": True, "message": "Provide a non-empty 'ids' array."}), 400
    try:
        ids = [int(x) for x in ids]
    except (TypeError, ValueError):
        return jsonify({"error": True, "message": "ids must be integers."}), 400

    drip_map = {"pause": "paused", "resume": "active", "stop": "stopped"}
    ph = ",".join("?" for _ in ids)
    conn = store._conn()
    try:
        if action in drip_map:
            conn.execute(f"UPDATE marketing_leads SET drip_status = ? WHERE id IN ({ph})",
                         [drip_map[action], *ids])
        elif action == "stage":
            stage = (data.get("stage") or "").strip().lower()
            if stage not in store.ALL_STAGES:
                return jsonify({"error": True, "message": f"Invalid stage. One of: {', '.join(store.ALL_STAGES)}"}), 400
            conn.execute(f"UPDATE marketing_leads SET stage = ? WHERE id IN ({ph})", [stage, *ids])
        else:
            return jsonify({"error": True, "message": "action must be one of: pause, resume, stop, stage."}), 400
        conn.commit()
        updated = conn.execute(f"SELECT COUNT(*) AS c FROM marketing_leads WHERE id IN ({ph})", ids).fetchone()["c"]
        return jsonify({"ok": True, "action": action, "updated": updated}), 200
    finally:
        conn.close()


# ── Admin: send a lead's next email now (manual nudge) ───────────────────────
@marketing_bp.route("/api/admin/marketing/leads/<int:lead_id>/send-next", methods=["POST"])
@admin_required
def send_next(lead_id):
    """Immediately send this lead's next un-sent sequence step. Honors the
    server-level MARKETING_DRIP_ENABLED gate but bypasses the campaign pause /
    daily cap / send window (it's an explicit manual action)."""
    from tasks.marketing_tasks import send_next_now
    result = send_next_now(lead_id)
    if result.get("reason") == "not_found":
        return jsonify(result), 404
    # Everything else (sent, engine_disabled, stopped, terminal, no_email,
    # failed) comes back 200 with ok=false + a human message the UI toasts.
    return jsonify(result), 200


# ── Admin: dynamic role labels ───────────────────────────────────────────────
@marketing_bp.route("/api/admin/marketing/roles", methods=["GET"])
@admin_required
def list_roles():
    conn = store._conn()
    try:
        return jsonify({"roles": store.list_roles(conn)}), 200
    finally:
        conn.close()


@marketing_bp.route("/api/admin/marketing/roles", methods=["POST"])
@admin_required
def add_role():
    data = request.get_json(silent=True) or {}
    label = (data.get("label") or "").strip()
    if not label:
        return jsonify({"error": True, "message": "A role label is required."}), 400
    conn = store._conn()
    try:
        row = store.add_role(conn, label)
        conn.commit()
        return jsonify({"role": row}), 200
    finally:
        conn.close()


@marketing_bp.route("/api/admin/marketing/roles/<int:role_id>", methods=["DELETE"])
@admin_required
def delete_role(role_id):
    """Remove a role LABEL from the picker. Leads already tagged with that
    label keep their free-text role; only the curated list shrinks."""
    conn = store._conn()
    try:
        conn.execute("DELETE FROM marketing_roles WHERE id = ?", (role_id,))
        conn.commit()
        return jsonify({"ok": True}), 200
    finally:
        conn.close()


# ── Admin: organizations / teams ─────────────────────────────────────────────
@marketing_bp.route("/api/admin/marketing/orgs", methods=["GET"])
@admin_required
def list_orgs():
    """Orgs with per-org people counts + engagement, for the grouped view and
    org management. Honors an optional ?q= name search."""
    q = (request.args.get("q") or "").strip().lower()
    where, params = [], []
    if q:
        where.append("lower(o.name) LIKE ?"); params.append(f"%{q}%")
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    conn = store._conn()
    try:
        rows = conn.execute(f"""
            SELECT o.*,
              (SELECT COUNT(*) FROM marketing_leads l WHERE l.org_id=o.id)                               AS people,
              (SELECT COUNT(*) FROM marketing_leads l WHERE l.org_id=o.id AND l.has_real_email=1)         AS people_with_email,
              (SELECT COUNT(DISTINCT e.lead_id) FROM marketing_email_events e
                 JOIN marketing_leads l ON l.id=e.lead_id
                 WHERE l.org_id=o.id AND e.event_type='opened')                                          AS opened
            FROM marketing_orgs o
            {clause}
            ORDER BY o.name ASC
        """, params).fetchall()
        return jsonify({"orgs": [dict(r) for r in rows], "count": len(rows)}), 200
    finally:
        conn.close()


@marketing_bp.route("/api/admin/marketing/orgs", methods=["POST"])
@admin_required
def create_org():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": True, "message": "An organization name is required."}), 400
    otype = (data.get("type") or "firm").strip().lower()
    if otype not in store.ORG_TYPES:
        otype = "firm"
    conn = store._conn()
    try:
        oid = store.find_or_create_org(conn, name, _norm_segment(data.get("segment")), otype)
        # Apply any extra descriptive fields on first create / update-in-place.
        fields, fp = [], []
        for col in ("website", "city", "notes"):
            if col in data:
                fields.append(f"{col} = ?"); fp.append((data.get(col) or "").strip() or None)
        if "type" in data:
            fields.append("type = ?"); fp.append(otype)
        if fields:
            fp.append(oid)
            conn.execute(f"UPDATE marketing_orgs SET {', '.join(fields)} WHERE id = ?", fp)
        conn.commit()
        row = conn.execute("SELECT * FROM marketing_orgs WHERE id = ?", (oid,)).fetchone()
        return jsonify({"org": dict(row)}), 200
    finally:
        conn.close()


@marketing_bp.route("/api/admin/marketing/orgs/<int:org_id>", methods=["PATCH"])
@admin_required
def update_org(org_id):
    data = request.get_json(silent=True) or {}
    sets, params = [], []
    if "name" in data:
        nm = (data.get("name") or "").strip()
        if not nm:
            return jsonify({"error": True, "message": "Name cannot be empty."}), 400
        sets.append("name = ?"); params.append(nm)
    if "type" in data:
        ot = (data.get("type") or "").strip().lower()
        if ot not in store.ORG_TYPES:
            return jsonify({"error": True, "message": f"type must be one of: {', '.join(store.ORG_TYPES)}"}), 400
        sets.append("type = ?"); params.append(ot)
    if "segment" in data:
        sets.append("segment = ?"); params.append(_norm_segment(data.get("segment")))
    for col in ("website", "city", "notes"):
        if col in data:
            sets.append(f"{col} = ?"); params.append((data.get(col) or "").strip() or None)
    if not sets:
        return jsonify({"error": True, "message": "Nothing to update."}), 400
    conn = store._conn()
    try:
        row = conn.execute("SELECT id FROM marketing_orgs WHERE id = ?", (org_id,)).fetchone()
        if not row:
            return jsonify({"error": True, "message": "Organization not found."}), 404
        params.append(org_id)
        conn.execute(f"UPDATE marketing_orgs SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
        updated = conn.execute("SELECT * FROM marketing_orgs WHERE id = ?", (org_id,)).fetchone()
        return jsonify({"org": dict(updated)}), 200
    finally:
        conn.close()


# ── Admin: idempotent schema migrate (post-deploy trigger) ───────────────────
@marketing_bp.route("/api/admin/marketing/migrate", methods=["POST"])
@admin_required
def migrate_schema():
    """Idempotently create/upgrade the outreach CRM schema (orgs/roles tables,
    lead columns) and backfill orgs from firm text. Safe to re-run; mirrors the
    `flask marketing-migrate` CLI command. Here as an endpoint so the schema can
    be applied post-deploy even if the app.py boot bootstrap didn't persist."""
    return jsonify(store.migrate()), 200
