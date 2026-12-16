"""
utils/subscription_renewal.py — LexAmplify auto-renew engine (IST).

Daily jobs that drive the UPI-AutoPay subscription lifecycle. Designed to run
from a system cron (like cron_form_indexer.py) OR an admin trigger — NOT as a
Celery-beat dependency (no beat is configured). All timing is IST.

Jobs (run_all order):
  1. run_renewal_reminders   non-autopay subs expiring in 7/3/1 days -> drip email
  2. run_predebit_notices    autopay mandates due in N days -> RBI pre-debit notice
  3. run_renewal_charges     autopay subs due today -> charge_si -> extend/dunning
  4. run_expiry_downgrade    lapsed subs -> downgrade User.plan to free

Idempotent: every side-effect is guarded by an autopay_events row
(mandate_id, kind, period_end) so a re-run in the same day never double-acts.
"""

import os
import json
import uuid
import logging
import calendar
from datetime import datetime, timedelta

import utils.access as _access
import utils.subscription_plans as PLANS
from utils.payu_service import get_payu_service
from utils import billing_emails as BE
from utils.ist_time import now_ist, today_ist, ist_date_str, now_ist_naive

logger = logging.getLogger(__name__)

PREDEBIT_DAYS = int(os.getenv("AUTOPAY_PREDEBIT_DAYS", "2"))     # notify this many days ahead
MAX_RETRIES = int(os.getenv("AUTOPAY_MAX_RETRIES", "3"))
GRACE_DAYS = int(os.getenv("AUTOPAY_GRACE_DAYS", "3"))           # grace after a failed autopay
REMINDER_DAYS = [7, 3, 1]
GST_RATE = 18.0


def _add_months(dt: datetime, n: int) -> datetime:
    month = dt.month - 1 + n
    year = dt.year + month // 12
    month = month % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _parse_date(s):
    if not s:
        return None
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def _new_txnid() -> str:
    return f"lex-r-{uuid.uuid4().hex[:16]}"


def _user_fields(uid):
    try:
        from models.user import User
        u = User.query.get(int(uid))
        if not u:
            return "", "", ""
        name = getattr(u, "name", None) or getattr(u, "full_name", None) or ""
        return str(name), str(getattr(u, "email", "") or ""), str(getattr(u, "phone", None) or "")
    except Exception:
        return "", "", ""


def _grant_plan(uid, plan, status, period_end=None):
    try:
        from database import db
        from models.user import User
        u = User.query.get(int(uid))
        if not u:
            return
        u.plan = plan
        u.plan_status = status
        try:
            u.plan_updated_at = now_ist_naive()
        except Exception:
            pass
        db.session.commit()
    except Exception as e:
        logger.error("renewal grant_plan failed uid=%s: %s", uid, e)
        try:
            from database import db
            db.session.rollback()
        except Exception:
            pass


def _event_done(conn, mandate_id, kind, period_end) -> bool:
    row = conn.execute(
        "SELECT 1 FROM autopay_events WHERE mandate_id=? AND kind=? AND period_end=?",
        (mandate_id, kind, period_end or ""),
    ).fetchone()
    return bool(row)


def _record_event(conn, mandate_id, kind, period_end, status="done", detail=""):
    try:
        conn.execute(
            "INSERT INTO autopay_events (mandate_id, kind, period_end, status, detail) "
            "VALUES (?,?,?,?,?) ON CONFLICT(mandate_id, kind, period_end) DO NOTHING",
            (mandate_id, kind, period_end or "", status, (detail or "")[:1000]),
        )
        conn.commit()
    except Exception as e:
        logger.error("record_event failed: %s", e)


# ── 1. renewal reminders (non-autopay) ───────────────────────────────────────
def run_renewal_reminders(conn):
    today = today_ist()
    for days in REMINDER_DAYS:
        target = (today + timedelta(days=days)).strftime("%Y-%m-%d")
        rows = conn.execute(
            "SELECT id, user_id, plan, amount_inr, current_period_end, mandate_id "
            "FROM subscriptions WHERE status='active' AND autopay=0 "
            "AND cancel_at_period_end=0 AND current_period_end=?",
            (target,),
        ).fetchall()
        for r in rows:
            sub_id, uid, plan, amount, pend, mandate_id = r[0], r[1], r[2], r[3], r[4], r[5]
            key_mandate = mandate_id or -sub_id  # non-autopay: key events by -sub_id
            if _event_done(conn, key_mandate, f"reminder_{days}", pend):
                continue
            name, email, _ = _user_fields(uid)
            if email:
                BE.send_renewal_reminder(email, name=name, plan=plan, renew_date=pend,
                                         amount=amount, autopay=False, days_left=days)
            _record_event(conn, key_mandate, f"reminder_{days}", pend)
            logger.info("renewal reminder T-%s sent sub=%s", days, sub_id)


# ── 2. RBI pre-debit notices (autopay) ────────────────────────────────────────
def run_predebit_notices(conn):
    payu = get_payu_service()
    today = today_ist()
    window_end = (today + timedelta(days=PREDEBIT_DAYS)).strftime("%Y-%m-%d")
    today_str = today.strftime("%Y-%m-%d")
    rows = conn.execute(
        "SELECT s.id, s.user_id, s.plan, s.amount_inr, s.current_period_end, s.mandate_id, "
        "m.si_reference FROM subscriptions s JOIN payu_mandates m ON m.id=s.mandate_id "
        "WHERE s.status='active' AND s.autopay=1 AND s.cancel_at_period_end=0 "
        "AND m.status='active' AND s.current_period_end>=? AND s.current_period_end<=?",
        (today_str, window_end),
    ).fetchall()
    for r in rows:
        sub_id, uid, plan, amount, pend, mandate_id, si_ref = r[0], r[1], r[2], r[3], r[4], r[5], r[6]
        if _event_done(conn, mandate_id, "predebit_notice", pend):
            continue
        detail = ""
        if si_ref and payu.is_configured:
            try:
                resp = payu.pre_debit_notify(si_ref, amount, pend)
                detail = json.dumps(resp)[:500] if resp else "no_response"
            except Exception as e:
                detail = f"error:{e}"
                logger.error("pre_debit_notify failed sub=%s: %s", sub_id, e)
        name, email, _ = _user_fields(uid)
        if email:
            BE.send_predebit_notice(email, name=name, amount=amount, charge_date=pend, plan=plan)
        _record_event(conn, mandate_id, "predebit_notice", pend, detail=detail)
        logger.info("pre-debit notice sent sub=%s charge_date=%s", sub_id, pend)


# ── 3. renewal charges (autopay due today) ────────────────────────────────────
def _failed_attempts(conn, sub_id, period_start) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM payment_transactions WHERE subscription_id=? AND kind='renewal' "
        "AND status='failed' AND created_at>=?",
        (sub_id, period_start or "1970-01-01"),
    ).fetchone()
    return int(row[0]) if row else 0


def run_renewal_charges(conn):
    payu = get_payu_service()
    today_str = today_ist().strftime("%Y-%m-%d")
    rows = conn.execute(
        "SELECT s.id, s.user_id, s.plan, s.period, s.amount_inr, s.current_period_start, "
        "s.current_period_end, s.mandate_id, m.si_reference "
        "FROM subscriptions s JOIN payu_mandates m ON m.id=s.mandate_id "
        "WHERE s.status IN ('active','past_due') AND s.autopay=1 AND s.cancel_at_period_end=0 "
        "AND m.status='active' AND s.current_period_end<=?",
        (today_str,),
    ).fetchall()
    for r in rows:
        (sub_id, uid, plan, period, amount, pstart, pend, mandate_id, si_ref) = r
        if _event_done(conn, mandate_id, "charge", pend):
            continue  # already renewed for this cycle
        # RBI: never charge without a delivered pre-debit notice for this cycle.
        if not _event_done(conn, mandate_id, "predebit_notice", pend):
            logger.info("skip charge sub=%s — no pre-debit notice yet for %s", sub_id, pend)
            continue
        if not si_ref or not payu.is_configured:
            continue

        attempts = _failed_attempts(conn, sub_id, pstart)
        if attempts >= MAX_RETRIES:
            # give up: past_due; expiry job downgrades after grace
            conn.execute("UPDATE subscriptions SET status='past_due', updated_at=CURRENT_TIMESTAMP WHERE id=?", (sub_id,))
            conn.commit()
            name, email, _ = _user_fields(uid)
            if email:
                BE.send_autopay_result(email, name=name, success=False, amount=amount, plan=plan, retry=False)
            _record_event(conn, mandate_id, "charge", pend, status="failed", detail="max_retries")
            logger.warning("autopay gave up sub=%s after %s attempts", sub_id, attempts)
            continue

        txnid = _new_txnid()
        name, email, phone = _user_fields(uid)
        conn.execute(
            "INSERT INTO payment_transactions (user_id, subscription_id, mandate_id, txnid, kind, "
            "amount_inr, status, is_autopay) VALUES (?,?,?,?,?,?,?,1)",
            (uid, sub_id, mandate_id, txnid, "renewal", float(amount), "pending"),
        )
        conn.commit()

        try:
            resp = payu.charge_si(si_ref, txnid, amount,
                                  mandate_meta={"email": email, "phone": phone, "invoiceDisplayNumber": txnid})
        except Exception as e:
            resp = None
            logger.error("charge_si exception sub=%s: %s", sub_id, e)

        if payu.si_charge_succeeded(resp):
            now = now_ist()
            old_end = _parse_date(pend) or now.date()
            new_end = _add_months(datetime(old_end.year, old_end.month, old_end.day), PLANS.months_for(period))
            conn.execute(
                "UPDATE payment_transactions SET status='success', raw=?, updated_at=CURRENT_TIMESTAMP WHERE txnid=?",
                (json.dumps(resp)[:4000] if resp else "", txnid),
            )
            conn.execute(
                "UPDATE subscriptions SET status='active', current_period_start=?, current_period_end=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (pend, new_end.strftime("%Y-%m-%d"), sub_id),
            )
            # invoice
            gross = float(amount)
            taxable = round(gross / (1 + GST_RATE / 100.0), 2)
            gst = round(gross - taxable, 2)
            txn_row = conn.execute("SELECT id FROM payment_transactions WHERE txnid=?", (txnid,)).fetchone()
            txn_id = txn_row[0] if txn_row else 0
            inv_no = f"LEX-{now.year}-{txn_id:06d}"
            try:
                conn.execute(
                    "INSERT INTO subscription_invoices (user_id, subscription_id, transaction_id, invoice_number, "
                    "plan, period, amount_inr, gst_inr, total_inr, gst_rate, status, period_start, period_end) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(invoice_number) DO NOTHING",
                    (uid, sub_id, txn_id, inv_no, plan, period, taxable, gst, gross, GST_RATE, "paid",
                     pend, new_end.strftime("%Y-%m-%d")),
                )
            except Exception as e:
                logger.error("renewal invoice insert failed: %s", e)
            conn.commit()
            _grant_plan(uid, plan, "active", new_end.strftime("%Y-%m-%d"))
            if email:
                BE.send_autopay_result(email, name=name, success=True, amount=amount, plan=plan,
                                       period_end=new_end.strftime("%Y-%m-%d"))
                BE.send_invoice_email(email, name=name, invoice_number=inv_no, amount=taxable,
                                      gst=gst, total=gross, plan=plan, period=period)
            _record_event(conn, mandate_id, "charge", pend, status="success", detail=txnid)
            logger.info("autopay renewed sub=%s new_end=%s", sub_id, new_end)
        else:
            conn.execute(
                "UPDATE payment_transactions SET status='failed', error_message=?, raw=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE txnid=?",
                ("charge_not_succeeded", json.dumps(resp)[:4000] if resp else "", txnid),
            )
            conn.commit()
            if email:
                BE.send_autopay_result(email, name=name, success=False, amount=amount, plan=plan, retry=True)
            logger.warning("autopay charge failed sub=%s attempt=%s", sub_id, attempts + 1)


# ── 4. expiry downgrade ───────────────────────────────────────────────────────
def run_expiry_downgrade(conn):
    today = today_ist()
    today_str = today.strftime("%Y-%m-%d")
    grace_str = (today - timedelta(days=GRACE_DAYS)).strftime("%Y-%m-%d")
    # Lapsed = period ended AND (not autopay, OR canceled, OR autopay past grace).
    rows = conn.execute(
        "SELECT id, user_id, plan, autopay, status, cancel_at_period_end, current_period_end "
        "FROM subscriptions WHERE status!='expired' AND current_period_end IS NOT NULL "
        "AND current_period_end<?",
        (today_str,),
    ).fetchall()
    for r in rows:
        sub_id, uid, plan, autopay, status, cancel_flag, pend = r[0], r[1], r[2], r[3], r[4], r[5], r[6]
        lapsed = False
        if not autopay:
            lapsed = True
        elif cancel_flag or status == "canceled":
            lapsed = True
        elif status == "past_due" and pend and pend < grace_str:
            lapsed = True
        if not lapsed:
            continue
        conn.execute("UPDATE subscriptions SET status='expired', updated_at=CURRENT_TIMESTAMP WHERE id=?", (sub_id,))
        conn.commit()
        _grant_plan(uid, "free", "expired")
        logger.info("subscription expired -> downgraded uid=%s sub=%s", uid, sub_id)


# ── orchestrator ──────────────────────────────────────────────────────────────
def run_all() -> dict:
    """Run every job in order. Must be called within a Flask app context."""
    summary = {}
    conn = _access._conn()
    try:
        for name, fn in (
            ("reminders", run_renewal_reminders),
            ("predebit", run_predebit_notices),
            ("charges", run_renewal_charges),
            ("expiry", run_expiry_downgrade),
        ):
            try:
                fn(conn)
                summary[name] = "ok"
            except Exception as e:
                logger.exception("renewal job %s failed: %s", name, e)
                summary[name] = f"error:{e}"
    finally:
        conn.close()
    summary["ran_at_ist"] = ist_date_str(now_ist()) + " " + now_ist().strftime("%H:%M:%S")
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        from app import create_app
        app = create_app()
        with app.app_context():
            print(json.dumps(run_all(), indent=2))
    except Exception as e:
        logging.exception("renewal CLI failed: %s", e)
        raise
