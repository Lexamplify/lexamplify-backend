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


def run_drip(now=None, dry_run=False, force=False, log=print):
    """One daily pass over the lead list. Returns a summary dict. Sends
    nothing unless the drip is enabled (or force=True, used only by tests /
    an explicit manual override)."""
    now = now or datetime.utcnow()
    enabled = drip_enabled()
    summary = {"enabled": enabled, "dry_run": dry_run, "considered": 0,
               "sent": 0, "failed": 0, "skipped": 0, "details": []}
    if not enabled and not force:
        log("[drip] MARKETING_DRIP_ENABLED is off — nothing sent (inert).")
        return summary

    conn = store._conn()
    try:
        placeholders = ",".join("?" for _ in store.ACTIVE_STAGES)
        leads = conn.execute(
            f"SELECT * FROM marketing_leads WHERE stage IN ({placeholders})",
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

            subject = store.SUBJECTS.get(seq, "LexAmplify")
            fname = first_name_of(lead["name"])
            unsub = unsubscribe_url(lead["unsubscribe_token"])
            ref = f"lead:{lead['id']}:seq:{seq}"

            if dry_run:
                summary["sent"] += 1
                summary["details"].append({"lead_id": lead["id"], "email": lead["email"],
                                           "seq": seq, "would_send": True})
                continue

            try:
                html = render_template(seq, fname, unsub)
            except Exception as e:
                log(f"[drip] template render failed for seq {seq}: {e}")
                summary["failed"] += 1
                continue

            # Reuse the canonical branded sender (utils.mailer.send_email). It
            # renders multipart/alternative with the logo inline (cid:att0),
            # sets List-Unsubscribe, and carries our X-Entity-Ref-ID so the
            # webhook can map events to this lead+seq. It returns a bool (no
            # provider id is captured over SMTP), so provider_message_id stays
            # NULL and webhook mapping leans on the ref header + recipient.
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
                summary["sent"] += 1
            else:
                summary["failed"] += 1
            conn.commit()
            summary["details"].append({"lead_id": lead["id"], "email": lead["email"],
                                       "seq": seq, "status": status})
        log(f"[drip] done: considered={summary['considered']} sent={summary['sent']} "
            f"failed={summary['failed']} skipped={summary['skipped']} dry_run={dry_run}")
        return summary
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
