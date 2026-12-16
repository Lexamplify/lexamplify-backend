"""
tasks/marketing_tasks.py
The outreach drip scheduler.

HARD SAFETY RULE: nothing in here sends a single email unless the env flag
MARKETING_DRIP_ENABLED is truthy (1/true/yes/on). It defaults OFF, so on
this review branch — and on production until the founder flips it — the
scheduler is completely inert: run_drip() returns immediately with
{'enabled': False} and touches no lead, makes no SMTP connection.

How it runs. The repo has no Celery beat schedule wired up (celery_app.py
sets up the worker only), and its established pattern for periodic/one-off
maintenance is a Flask CLI management command invoked by external cron (see
app.py's @app.cli.command seed/scrape/sync-district commands, and
court_routes' token-gated GET endpoints hit by GitHub Actions cron). So the
primary entrypoint is the CLI command `flask marketing-drip-run` (registered
in app.py), meant to run once daily. A @shared_task wrapper is also provided
so a future Celery-beat deployment can schedule the same function with zero
code change.

What it does each run: for every lead still in an ACTIVE stage (not
replied/booked/unsubscribed/bounced), work out the next un-sent step in the
0/3/7/14/21/30 cadence, and if that step is due (days since the lead was
created >= the step's cadence day), render the branded template, send it via
utils.mailer.send_html_email with the logo inline as cid:att0, record a
marketing_sends row with the returned Resend id, and set an
X-Entity-Ref-ID header carrying lead_id+seq so the webhook can map events.
At most one email per lead per run.
"""
import os
import json
from datetime import datetime

from utils import marketing_store as store

# tasks/ sits at the repo root, so its parent dir is the repo root.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_DIR = os.path.join(_REPO_ROOT, "templates", "outreach")
LOGO_PATH = os.path.join(TEMPLATE_DIR, "logo.png")

UTM = "utm_source=lexamplify&utm_medium=email&utm_campaign=outreach_drip"

# On-file TEST recipients for the "Send test drip" button. HARD-CODED here on
# the server: send_test_drip() only ever emails these addresses and the caller
# cannot override them, so a test send can never reach a real lead. These are
# the founder's own inboxes used to preview the branded email before go-live.
TEST_RECIPIENTS = ("sharan.sociovia@gmail.com", "sharan1114411@gmail.com")


def drip_enabled():
    return (os.getenv("MARKETING_DRIP_ENABLED", "") or "").strip().lower() in ("1", "true", "yes", "on")


def base_url():
    """Public origin the unsubscribe link (and anything else external) points
    at. The founder's production value is https://app.lexamplify.com."""
    return (os.getenv("MARKETING_BASE_URL") or os.getenv("APP_BASE_URL")
            or "https://app.lexamplify.com").rstrip("/")


def unsubscribe_url(token):
    return f"{base_url()}/unsubscribe?token={token}"


def first_name_of(name):
    """First token of the lead's name, else the respectful fallback 'Counsel'."""
    if not name:
        return "Counsel"
    first = name.strip().split()[0] if name.strip() else ""
    return first or "Counsel"


def render_template(seq_no, first_name, unsub_url):
    """Load templates/outreach/email_<n>.html and substitute the two merge
    fields. Plain string replacement (NOT Jinja) — the templates use literal
    {{first_name}} / {{unsubscribe}} placeholders and nothing else."""
    path = os.path.join(TEMPLATE_DIR, f"email_{seq_no}.html")
    with open(path, "r", encoding="utf-8") as fh:
        html = fh.read()
    return (html
            .replace("{{first_name}}", first_name)
            .replace("{{unsubscribe}}", unsub_url))


def _days_since(created_at, now):
    """Whole days between a stored CURRENT_TIMESTAMP ('YYYY-MM-DD HH:MM:SS',
    UTC) and `now`. Returns 0 if it can't be parsed (so a malformed row is
    treated as brand-new — step 1 due — rather than crashing the run)."""
    if not created_at:
        return 0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(str(created_at)[:26], fmt)
            return max(0, (now - dt).days)
        except ValueError:
            continue
    return 0


def _next_due_seq(max_sent, days_elapsed):
    """The next sequence step to send given the highest step already sent and
    how many days the lead has existed. Steps go out in order; the next one
    (max_sent+1) is due once its cadence day has passed. Returns None when
    nothing is due or the sequence is finished."""
    nxt = (max_sent or 0) + 1
    if nxt > 7:
        return None
    if days_elapsed >= store.CADENCE_DAYS.get(nxt, 9999):
        return nxt
    return None


def _within_send_window(settings, now):
    """True if `now` (UTC) falls inside the configured send window, or if no
    window is configured. A window that wraps midnight (start > end) is honored
    (e.g. 22–6 means 22:00–05:59 UTC)."""
    start = settings.get("send_window_start")
    end = settings.get("send_window_end")
    if start is None or end is None:
        return True
    hour = now.hour
    if start == end:
        return True  # degenerate full-day window
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def _send_lead_email(conn, lead, seq, now, log=print):
    """Render + send one outreach email to `lead` for sequence step `seq`,
    then record the send, the 'sent' event, and advance 'new' -> 'contacted'.
    Shared by the daily drip and the manual "send next now" nudge so both use
    the identical branded send path + X-Entity-Ref-ID mapping header. Caller
    opens/commits the connection. Returns a details dict with 'status'."""
    subject = store.SUBJECTS.get(seq, "LexAmplify")
    fname = first_name_of(lead["name"])
    unsub = unsubscribe_url(lead["unsubscribe_token"])
    ref = f"lead:{lead['id']}:seq:{seq}"

    try:
        html = render_template(seq, fname, unsub)
    except Exception as e:
        log(f"[drip] template render failed for seq {seq}: {e}")
        return {"lead_id": lead["id"], "email": lead["email"], "seq": seq,
                "status": "failed", "reason": "template"}

    # Reuse the canonical branded sender (utils.mailer.send_email). It renders
    # multipart/alternative with the logo inline (cid:att0), sets
    # List-Unsubscribe, and carries our X-Entity-Ref-ID so the webhook can map
    # events to this lead+seq. It returns a bool (no provider id is captured
    # over SMTP), so provider_message_id stays NULL and webhook mapping leans
    # on the ref header + recipient.
    from utils.mailer import send_email
    ok = send_email(
        lead["email"], subject,
        body=f"{fname}, this email is best viewed in an HTML-capable client. "
             f"To stop receiving these, unsubscribe: {unsub}",
        html=html,
        inline_images={"att0": LOGO_PATH} if os.path.exists(LOGO_PATH) else None,
        list_unsubscribe=unsub,
        extra_headers={"X-Entity-Ref-ID": ref},
    )
    provider_id = None
    status = "sent" if ok else "failed"
    conn.execute(
        "INSERT INTO marketing_sends (lead_id, seq_no, subject, provider_message_id, status) "
        "VALUES (?, ?, ?, ?, ?)",
        (lead["id"], seq, subject, provider_id, status),
    )
    if ok:
        conn.execute(
            "INSERT INTO marketing_email_events (lead_id, seq_no, event_type, provider_message_id, meta) "
            "VALUES (?, ?, 'sent', ?, ?)",
            (lead["id"], seq, provider_id, json.dumps({"via": "drip"})),
        )
        # First contact moves 'new' -> 'contacted'. Never downgrades.
        if lead["stage"] == "new":
            conn.execute("UPDATE marketing_leads SET stage = 'contacted' WHERE id = ?", (lead["id"],))
    return {"lead_id": lead["id"], "email": lead["email"], "seq": seq, "status": status}


def send_test_drip(seq=1, log=print):
    """Send ONE outreach email (sequence step `seq`, default 1) to the on-file
    TEST_RECIPIENTS ONLY — never a real lead.

    Hard safety properties:
      * The recipient list is the server-side TEST_RECIPIENTS constant. There
        is no parameter to override it, so this can never email a real lead.
      * It touches NO rows in marketing_leads/marketing_sends/..._events — it
        is a pure render + send, not a drip step.
      * It is intentionally INDEPENDENT of MARKETING_DRIP_ENABLED and
        campaign_active: its whole purpose is to let the founder preview the
        branded email while the real drip stays OFF for everyone else.

    Uses a placeholder unsubscribe token ('test-preview') that matches no lead,
    and prefixes the subject with "[TEST]" so it is never mistaken for a live
    send. Returns a summary dict. Requires SMTP to be configured on the host
    (else send_email returns False and each address is reported under
    'failed' with reason 'smtp')."""
    try:
        seq = int(seq)
    except (TypeError, ValueError):
        seq = 1
    if seq < 1 or seq > 7:
        seq = 1

    subject = store.SUBJECTS.get(seq, "LexAmplify")
    fname = "there"
    unsub = unsubscribe_url("test-preview")

    try:
        html = render_template(seq, fname, unsub)
    except Exception as e:
        log(f"[test-drip] template render failed for seq {seq}: {e}")
        return {"ok": False, "seq": seq, "subject": subject,
                "recipients": list(TEST_RECIPIENTS),
                "sent": [], "failed": list(TEST_RECIPIENTS), "reason": "template"}

    from utils.mailer import send_email
    sent, failed = [], []
    for addr in TEST_RECIPIENTS:
        ref = f"test:seq:{seq}"
        ok = send_email(
            addr, f"[TEST] {subject}",
            body=f"{fname}, this is a TEST of the LexAmplify outreach email "
                 f"(step {seq}). Best viewed in an HTML-capable client. "
                 f"Unsubscribe (inert for this test): {unsub}",
            html=html,
            inline_images={"att0": LOGO_PATH} if os.path.exists(LOGO_PATH) else None,
            list_unsubscribe=unsub,
            extra_headers={"X-Entity-Ref-ID": ref},
        )
        (sent if ok else failed).append(addr)
        log(f"[test-drip] seq {seq} -> {addr}: {'sent' if ok else 'FAILED'}")

    return {"ok": bool(sent) and not failed, "seq": seq, "subject": subject,
            "recipients": list(TEST_RECIPIENTS),
            "sent": sent, "failed": failed,
            "reason": None if (sent and not failed) else "smtp"}


def run_drip(now=None, dry_run=False, force=False, log=print):
    """One daily pass over the lead list. Returns a summary dict. Sends
    nothing unless the drip is enabled (or force=True, used only by tests /
    an explicit manual override)."""
    now = now or datetime.utcnow()
    enabled = drip_enabled()
    summary = {"enabled": enabled, "dry_run": dry_run, "considered": 0,
               "sent": 0, "failed": 0, "skipped": 0, "details": []}

    # OUTER GATE (server level): MARKETING_DRIP_ENABLED. If off, the engine is
    # fully inert no matter what the in-app campaign toggle says — the only way
    # past it here is an explicit force=True (tests / manual override).
    if not enabled and not force:
        log("[drip] MARKETING_DRIP_ENABLED is off — nothing sent (inert).")
        return summary

    conn = store._conn()
    try:
        # INNER GATE (app level): the founder's Start/Pause toggle + daily cap +
        # optional send window, all persisted in marketing_settings. A dry_run
        # previews the schedule regardless of these (so the founder can see what
        # *would* go out); a real run honors every one of them.
        settings = store.get_settings(conn)
        summary["campaign_active"] = settings["campaign_active"]
        summary["daily_send_cap"] = settings["daily_send_cap"]

        if not dry_run:
            if not settings["campaign_active"]:
                log("[drip] campaign is PAUSED (campaign_active=0) — nothing sent.")
                summary["paused"] = True
                return summary
            if not _within_send_window(settings, now):
                log(f"[drip] outside send window "
                    f"{settings['send_window_start']}–{settings['send_window_end']} UTC "
                    f"(hour={now.hour}) — nothing sent.")
                summary["outside_window"] = True
                return summary

        # Daily cap: count what already went out today (UTC) and only send up to
        # the remaining budget. dry_run ignores the cap (it's a schedule preview).
        cap = settings["daily_send_cap"]
        # Count sends from midnight UTC today. A range comparison (not substr on
        # the column) is portable across the local sqlite file and the
        # pg_compat/Postgres shim, where created_at is a real timestamp.
        day_start = now.strftime("%Y-%m-%d 00:00:00")
        sent_today = conn.execute(
            "SELECT COUNT(*) AS c FROM marketing_sends WHERE status='sent' AND created_at >= ?",
            (day_start,),
        ).fetchone()["c"]
        remaining = max(0, cap - sent_today) if not dry_run else 10 ** 9
        summary["sent_today_before_run"] = sent_today
        summary["cap_remaining_at_start"] = (None if dry_run else remaining)

        placeholders = ",".join("?" for _ in store.ACTIVE_STAGES)
        # Only 'active' drip_status leads in an active funnel stage, AND that
        # actually have a real (deliverable) email, are eligible. Paused/stopped
        # leads and email-less person rows (has_real_email=0) are never sent to.
        leads = conn.execute(
            f"SELECT * FROM marketing_leads "
            f"WHERE stage IN ({placeholders}) AND drip_status = 'active' "
            f"AND has_real_email = 1",
            store.ACTIVE_STAGES,
        ).fetchall()
        for lead in leads:
            summary["considered"] += 1
            row = conn.execute(
                "SELECT MAX(seq_no) AS mx FROM marketing_sends "
                "WHERE lead_id = ? AND status = 'sent'",
                (lead["id"],),
            ).fetchone()
            max_sent = row["mx"] if row and row["mx"] is not None else 0
            days = _days_since(lead["created_at"], now)
            seq = _next_due_seq(max_sent, days)
            if seq is None:
                summary["skipped"] += 1
                continue

            if dry_run:
                summary["sent"] += 1
                summary["details"].append({"lead_id": lead["id"], "email": lead["email"],
                                           "seq": seq, "would_send": True})
                continue

            # Enforce the daily cap on real sends.
            if summary["sent"] >= remaining:
                summary["skipped"] += 1
                summary["details"].append({"lead_id": lead["id"], "email": lead["email"],
                                           "seq": seq, "skipped": "daily_cap"})
                continue

            result = _send_lead_email(conn, lead, seq, now, log=log)
            if result["status"] == "sent":
                summary["sent"] += 1
            else:
                summary["failed"] += 1
            conn.commit()
            summary["details"].append(result)
        log(f"[drip] done: considered={summary['considered']} sent={summary['sent']} "
            f"failed={summary['failed']} skipped={summary['skipped']} dry_run={dry_run} "
            f"campaign_active={summary.get('campaign_active')} cap={cap}")
        return summary
    finally:
        conn.close()


def send_next_now(lead_id, log=print):
    """Immediately send a single lead's next un-sent sequence step — a manual
    nudge for the founder, outside the daily cron and the campaign pause/cap/
    window. Still honors the OUTER server-level gate MARKETING_DRIP_ENABLED
    (so a server with the engine disabled sends nothing), and refuses leads
    that are stopped or in a terminal funnel stage. Returns a result dict."""
    if not drip_enabled():
        return {"ok": False, "reason": "engine_disabled",
                "message": "The outreach engine is disabled at the server level "
                           "(MARKETING_DRIP_ENABLED is off). No email was sent."}
    now = datetime.utcnow()
    conn = store._conn()
    try:
        lead = conn.execute("SELECT * FROM marketing_leads WHERE id = ?", (lead_id,)).fetchone()
        if not lead:
            return {"ok": False, "reason": "not_found", "message": "Lead not found."}
        if lead["stage"] in store.TERMINAL_STAGES:
            return {"ok": False, "reason": "terminal_stage",
                    "message": f"Lead is '{lead['stage']}' — not contacting."}
        if lead["drip_status"] == "stopped":
            return {"ok": False, "reason": "stopped",
                    "message": "This lead's drip is stopped. Resume it first to send."}
        # Email-less person rows (LinkedIn/phone-only) can't be emailed.
        try:
            has_email = lead["has_real_email"]
        except (KeyError, IndexError):
            has_email = 1
        if not has_email or store.is_surrogate_email(lead["email"]):
            return {"ok": False, "reason": "no_email",
                    "message": "This person has no email address on file — nothing to send."}
        row = conn.execute(
            "SELECT MAX(seq_no) AS mx FROM marketing_sends WHERE lead_id = ? AND status = 'sent'",
            (lead_id,),
        ).fetchone()
        max_sent = row["mx"] if row and row["mx"] is not None else 0
        seq = max_sent + 1
        if seq > 7:
            return {"ok": False, "reason": "sequence_complete",
                    "message": "All 7 emails have already been sent to this lead."}

        result = _send_lead_email(conn, lead, seq, now, log=log)
        conn.commit()
        ok = result["status"] == "sent"
        result["ok"] = ok
        if not ok:
            result.setdefault("message",
                              "Send failed (check SMTP configuration / mailer logs).")
        else:
            result["message"] = f"Sent email #{seq} to {lead['email']}."
        return result
    finally:
        conn.close()


# Optional Celery entrypoint — only registers if Celery is importable (it is,
# the app uses it). A future beat schedule can call this with no other change.
try:
    from celery import shared_task

    @shared_task(name="marketing.run_drip")
    def run_drip_task():
        return run_drip()
except Exception:  # pragma: no cover - celery always present in this app
    run_drip_task = None
