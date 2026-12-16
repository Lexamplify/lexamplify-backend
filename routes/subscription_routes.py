"""
routes/subscription_routes.py — LexAmplify's own subscription + PayU SI (UPI
AutoPay) billing.

Flow:
  GET  /api/subscription/plans              public plan catalog + flags
  GET  /api/subscription/status             current user's plan/subscription
  POST /api/subscription/checkout           create pending sub + PayU form data
  POST /api/subscription/callback/success   PayU surl (browser POST) -> activate
  POST /api/subscription/callback/failure   PayU furl (browser POST) -> redirect
  POST /api/subscription/webhook            PayU S2S webhook -> idempotent activate
  POST /api/subscription/cancel             cancel auto-renewal (keep until period end)

Everything is gated by PAYMENTS_ENABLED (env). The authoritative plan is set on
User.plan / User.plan_status (RDS); the subscription/mandate/transaction/invoice
ledger lives in the SQLite sidecar (utils.access._conn).
"""

import os
import json
import uuid
import logging
from datetime import datetime, timedelta

from flask import Blueprint, request, jsonify, redirect
from flask_jwt_extended import jwt_required, get_jwt_identity, verify_jwt_in_request

import utils.access as _access
import utils.subscription_plans as PLANS
from utils.payu_service import get_payu_service
from utils import billing_emails as BE
from utils.ist_time import now_ist, now_ist_naive

logger = logging.getLogger(__name__)

subscription_bp = Blueprint("subscription_bp", __name__)

APP_URL = os.getenv("APP_PUBLIC_URL", "https://app.lexamplify.com")
BACKEND_BASE = os.getenv("BACKEND_PUBLIC_URL", "https://app.lexamplify.com")
GST_RATE = 18.0


# ── helpers ──────────────────────────────────────────────────────────────────
def _payments_enabled() -> bool:
    return (os.getenv("PAYMENTS_ENABLED", "") or "").strip().lower() in ("1", "true", "yes", "on")


def _new_txnid() -> str:
    return f"lex-{uuid.uuid4().hex[:18]}"


# Valid GST state/UT codes (01–38 + 97 Other Territory) — buyer place of supply,
# used so invoices split CGST/SGST (intra-state) vs IGST (inter-state).
_GST_STATE_CODES = {f"{i:02d}" for i in range(1, 39)} | {"97"}


def _clean_state_code(raw) -> str:
    sc = (str(raw or "")).strip()
    return sc if sc in _GST_STATE_CODES else ""


def _price_override(uid, period):
    """Admin-set per-customer price for this period, or None. Best-effort."""
    col = "annual_inr" if period == "annual" else "monthly_inr"
    try:
        conn = _access._conn()
        try:
            row = conn.execute(
                f"SELECT {col} FROM user_price_overrides WHERE user_id=?", (uid,)
            ).fetchone()
        finally:
            conn.close()
        if row and row[0] is not None:
            v = float(row[0])
            return v if v > 0 else None
    except Exception:
        pass
    return None


def _fe_return(status: str, reason: str = "", extra: dict = None) -> str:
    url = f"{APP_URL}/#/billing?status={status}"
    if reason:
        url += f"&reason={reason}"
    if extra:
        from urllib.parse import urlencode
        q = urlencode({k: v for k, v in extra.items() if v not in (None, "")})
        if q:
            url += f"&{q}"
    return url


def _add_months(dt: datetime, n: int) -> datetime:
    month = dt.month - 1 + n
    year = dt.year + month // 12
    month = month % 12 + 1
    # clamp day to end of month
    import calendar
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _user(uid):
    try:
        from models.user import User
        return User.query.get(int(uid))
    except Exception:
        return None


def _user_fields(u):
    name = getattr(u, "name", None) or getattr(u, "full_name", None) or getattr(u, "firstname", None) or ""
    email = getattr(u, "email", "") or ""
    phone = getattr(u, "phone", None) or getattr(u, "mobile", None) or ""
    return str(name), str(email), str(phone)


def _grant_plan(uid, plan, status, period_end=None):
    """Set the authoritative plan on the RDS User row."""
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
        logger.error("grant_plan failed uid=%s plan=%s: %s", uid, plan, e)
        try:
            from database import db
            db.session.rollback()
        except Exception:
            pass


# ── public: plans ────────────────────────────────────────────────────────────
@subscription_bp.route("/api/subscription/plans", methods=["GET"])
def list_plans():
    uid = None
    try:
        verify_jwt_in_request(optional=True)
        ident = get_jwt_identity()
        uid = int(ident) if ident is not None else None
    except Exception:
        uid = None

    current = None
    if uid is not None:
        u = _user(uid)
        if u:
            current = {"plan": getattr(u, "plan", "free"), "status": getattr(u, "plan_status", "none")}

    return jsonify({
        "ok": True,
        "plans": PLANS.public_plans(),
        "periods": list(PLANS.PERIODS.keys()),
        "currency": "INR",
        "payments_enabled": _payments_enabled(),
        "test_amount_inr": PLANS.test_mode_amount(),
        "current": current,
    })


# ── status ───────────────────────────────────────────────────────────────────
@subscription_bp.route("/api/subscription/status", methods=["GET"])
@jwt_required()
def subscription_status():
    uid = int(get_jwt_identity())
    u = _user(uid)
    plan = getattr(u, "plan", "free") if u else "free"
    plan_status = getattr(u, "plan_status", "none") if u else "none"

    sub = None
    mandate = None
    conn = _access._conn()
    try:
        row = conn.execute(
            "SELECT id, plan, period, status, amount_inr, autopay, mandate_id, "
            "current_period_start, current_period_end, cancel_at_period_end "
            "FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid,)
        ).fetchone()
        if row:
            sub = {
                "id": row[0], "plan": row[1], "period": row[2], "status": row[3],
                "amount_inr": row[4], "autopay": bool(row[5]), "mandate_id": row[6],
                "current_period_start": row[7], "current_period_end": row[8],
                "cancel_at_period_end": bool(row[9]),
            }
            if row[6]:
                m = conn.execute(
                    "SELECT status, si_reference, amount_inr, billing_cycle, end_date "
                    "FROM payu_mandates WHERE id=?", (row[6],)
                ).fetchone()
                if m:
                    mandate = {"status": m[0], "amount_inr": m[2], "billing_cycle": m[3], "end_date": m[4]}
    finally:
        conn.close()

    return jsonify({
        "ok": True, "plan": plan, "plan_status": plan_status,
        "subscription": sub, "mandate": mandate,
    })


# ── checkout ─────────────────────────────────────────────────────────────────
@subscription_bp.route("/api/subscription/checkout", methods=["POST"])
@jwt_required()
def checkout():
    if not _payments_enabled():
        return jsonify({"ok": False, "error": "payments_disabled"}), 503
    payu = get_payu_service()
    if not payu.is_configured:
        return jsonify({"ok": False, "error": "payu_not_configured"}), 503

    uid = int(get_jwt_identity())
    u = _user(uid)
    if not u:
        return jsonify({"ok": False, "error": "user_not_found"}), 404
    name, email, phone = _user_fields(u)
    if not email:
        return jsonify({"ok": False, "error": "email_required"}), 400

    data = request.get_json(silent=True) or {}
    plan_key = (data.get("plan") or "").strip().lower()
    period = (data.get("period") or "monthly").strip().lower()
    autopay = bool(data.get("autopay", True))
    state_code = _clean_state_code(data.get("state_code"))  # place of supply (GST)

    if not PLANS.get_plan(plan_key) or not PLANS.get_plan(plan_key).get("purchasable"):
        return jsonify({"ok": False, "error": "invalid_plan"}), 400
    if not PLANS.is_valid_period(period):
        return jsonify({"ok": False, "error": "invalid_period"}), 400

    # Test payments are removed — checkout always uses the real plan price.
    amount = PLANS.resolve_checkout_amount(plan_key, period, test=False)
    # Admin per-customer price override (negotiated deals): takes precedence.
    override = _price_override(uid, period)
    if override is not None and override > 0:
        amount = override
    if amount is None or amount <= 0:
        return jsonify({"ok": False, "error": "invalid_amount"}), 400

    txnid = _new_txnid()
    productinfo = f"LexAmplify {plan_key.title()} {period}"

    # Persist pending ledger rows.
    conn = _access._conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO subscriptions (user_id, plan, period, status, amount_inr, autopay, buyer_state_code) "
            "VALUES (?,?,?,?,?,?,?)",
            (uid, plan_key, period, "pending", float(amount), 1 if autopay else 0, state_code or None),
        )
        sub_id = cur.lastrowid
        mandate_id = None
        if autopay:
            start = now_ist()
            end = _add_months(start, 120)  # 10-year mandate validity window
            cur.execute(
                "INSERT INTO payu_mandates (user_id, subscription_id, registration_txnid, "
                "status, amount_inr, billing_cycle, start_date, end_date) VALUES (?,?,?,?,?,?,?,?)",
                (uid, sub_id, txnid, "pending", float(amount), "MONTHLY",
                 start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")),
            )
            mandate_id = cur.lastrowid
            cur.execute("UPDATE subscriptions SET mandate_id=? WHERE id=?", (mandate_id, sub_id))
        cur.execute(
            "INSERT INTO payment_transactions (user_id, subscription_id, mandate_id, txnid, "
            "kind, amount_inr, status, is_autopay, buyer_state_code) VALUES (?,?,?,?,?,?,?,?,?)",
            (uid, sub_id, mandate_id, txnid, "registration", float(amount), "pending",
             1 if autopay else 0, state_code or None),
        )
        conn.commit()
    finally:
        conn.close()

    surl = f"{BACKEND_BASE}/api/subscription/callback/success"
    furl = f"{BACKEND_BASE}/api/subscription/callback/failure"
    udf5 = str(sub_id)

    if autopay:
        start = now_ist()
        end = _add_months(start, 120)
        si_details = payu.build_si_details(amount, start, end, billing_cycle="MONTHLY")
        hash_value, amount_str, si_json = payu.generate_si_payment_hash(
            txnid, amount, productinfo, name or "Advocate", email,
            udf1=str(uid), udf2=f"{plan_key}:{period}", udf3=str(amount),
            udf4="1", udf5=udf5, si_details=si_details,
        )
        fields = {
            "key": payu.key, "txnid": txnid, "amount": amount_str, "productinfo": productinfo,
            "firstname": name or "Advocate", "email": email, "phone": phone or "",
            "surl": surl, "furl": furl,
            "udf1": str(uid), "udf2": f"{plan_key}:{period}", "udf3": str(amount),
            "udf4": "1", "udf5": udf5, "hash": hash_value,
            # Matches Sociovia's proven-working LIVE SI flow exactly: si + si_details
            # + SI hash, and NO api_version (sending api_version=7 makes PayU expect a
            # v7-specific hash and rejects our standard hash as "incorrectly calculated").
            "si": "1", "si_details": si_json,
        }
    else:
        fields = payu.get_payment_form_data(
            txnid, amount, productinfo, name or "Advocate", email, phone or "", surl, furl,
            udf1=str(uid), udf2=f"{plan_key}:{period}", udf3=str(amount), udf4="", udf5=udf5,
        )

    return jsonify({
        "ok": True, "checkout_url": payu.checkout_url(), "fields": fields,
        "txnid": txnid, "amount_inr": amount, "autopay": autopay,
    })


# ── activation (shared by success callback + webhook) ────────────────────────
def _already_finalized(conn, txnid) -> bool:
    row = conn.execute(
        "SELECT status FROM payment_transactions WHERE txnid=?", (txnid,)
    ).fetchone()
    return bool(row and row[0] == "success")


def _finalize_success(data) -> bool:
    """Idempotent activation from a verified PayU success payload."""
    payu = get_payu_service()
    txnid = (data.get("txnid") or "").strip()
    if not txnid:
        return False
    status = (data.get("status") or "").strip().lower()
    mihpayid = data.get("mihpayid") or data.get("payuMoneyId") or ""
    mode = data.get("mode") or ""
    bank_ref = data.get("bank_ref_num") or data.get("bankRefNum") or ""

    udf1 = str(data.get("udf1") or "")
    udf2 = str(data.get("udf2") or "")
    udf4 = str(data.get("udf4") or "")
    udf5 = str(data.get("udf5") or "")

    try:
        uid = int(udf1)
    except Exception:
        uid = None
    plan_key = udf2.split(":")[0] if udf2 else ""
    period = udf2.split(":")[1] if ":" in udf2 else "monthly"
    autopay = (udf4 == "1")
    grant_plan_key = PLANS.test_grant_plan() if plan_key == "" else plan_key

    conn = _access._conn()
    try:
        if _already_finalized(conn, txnid):
            logger.info("subscription: txnid=%s already finalized", txnid)
            return True

        txn = conn.execute(
            "SELECT id, subscription_id, mandate_id, amount_inr, buyer_state_code "
            "FROM payment_transactions WHERE txnid=?",
            (txnid,)
        ).fetchone()
        if not txn:
            logger.warning("subscription: no transaction for txnid=%s", txnid)
            return False
        txn_id, sub_id, mandate_id, amount = txn[0], txn[1], txn[2], float(txn[3] or 0)
        buyer_state = (txn[4] or "") if len(txn) > 4 else ""

        cur = conn.cursor()
        if status != "success":
            cur.execute(
                "UPDATE payment_transactions SET status='failed', mihpayid=?, mode=?, "
                "error_message=?, updated_at=CURRENT_TIMESTAMP, raw=? WHERE id=?",
                (mihpayid, mode, data.get("error_Message") or data.get("error") or status,
                 json.dumps(dict(data))[:4000], txn_id),
            )
            if sub_id:
                cur.execute("UPDATE subscriptions SET status='past_due', updated_at=CURRENT_TIMESTAMP WHERE id=?", (sub_id,))
            conn.commit()
            return False

        # success
        now = now_ist()
        period_end = _add_months(now, PLANS.months_for(period))
        cur.execute(
            "UPDATE payment_transactions SET status='success', mihpayid=?, mode=?, "
            "bank_ref_num=?, updated_at=CURRENT_TIMESTAMP, raw=? WHERE id=?",
            (mihpayid, mode, bank_ref, json.dumps(dict(data))[:4000], txn_id),
        )
        if sub_id:
            cur.execute(
                "UPDATE subscriptions SET status='active', amount_inr=?, "
                "current_period_start=?, current_period_end=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (amount, now.strftime("%Y-%m-%d"), period_end.strftime("%Y-%m-%d"), sub_id),
            )
        # A mandate_id is only ever set on an autopay registration, so gate on it —
        # NOT on udf4: PayU overwrites udf4 in the SI callback (e.g. "Executed
        # Callback"), so `autopay = (udf4 == "1")` is unreliable at finalize time.
        # si_reference falls back to the registration mihpayid (the authpayuid used
        # for recurring si_transaction debits).
        if mandate_id:
            si_ref = data.get("si_reference") or data.get("siRef") or mihpayid
            cur.execute(
                "UPDATE payu_mandates SET status='active', si_reference=?, activated_at=CURRENT_TIMESTAMP, "
                "raw_callback=? WHERE id=?",
                (si_ref, json.dumps(dict(data))[:4000], mandate_id),
            )

        # invoice (GST back-calculated from gross)
        gross = amount
        taxable = round(gross / (1 + GST_RATE / 100.0), 2)
        gst = round(gross - taxable, 2)
        inv_no = f"LEX-{now.year}-{txn_id:06d}"
        try:
            cur.execute(
                "INSERT INTO subscription_invoices (user_id, subscription_id, transaction_id, "
                "invoice_number, plan, period, amount_inr, gst_inr, total_inr, gst_rate, status, "
                "period_start, period_end, buyer_state_code) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(invoice_number) DO NOTHING",
                (uid, sub_id, txn_id, inv_no, grant_plan_key, period, taxable, gst, gross, GST_RATE,
                 "paid", now.strftime("%Y-%m-%d"), period_end.strftime("%Y-%m-%d"), buyer_state or None),
            )
        except Exception as e:
            logger.error("invoice insert failed txnid=%s: %s", txnid, e)
        conn.commit()
    finally:
        conn.close()

    # authoritative plan grant (RDS)
    if uid is not None:
        _grant_plan(uid, grant_plan_key, "active", period_end.strftime("%Y-%m-%d"))

    # emails (best-effort)
    try:
        u = _user(uid) if uid is not None else None
        name, email, _ = _user_fields(u) if u else ("", data.get("email", ""), "")
        if email:
            BE.send_payment_received(email, name=name, amount=amount, txnid=txnid,
                                     plan=grant_plan_key, period=period)
            BE.send_account_activated(email, name=name, plan=grant_plan_key,
                                      period_end=period_end.strftime("%Y-%m-%d"))
            BE.send_invoice_email(email, name=name, invoice_number=inv_no, amount=taxable,
                                  gst=gst, total=gross, plan=grant_plan_key, period=period,
                                  invoice_date=now.strftime("%d %b %Y"), buyer_state_code=buyer_state)
    except Exception as e:
        logger.error("billing emails failed txnid=%s: %s", txnid, e)
    return True


# ── callbacks ────────────────────────────────────────────────────────────────
@subscription_bp.route("/api/subscription/callback/success", methods=["POST", "GET"])
def callback_success():
    payu = get_payu_service()
    data = request.form.to_dict() if request.form else request.args.to_dict()
    if not payu.verify_response_hash(data):
        logger.warning("subscription callback: hash verify failed txnid=%s", data.get("txnid"))
        return redirect(_fe_return("failed", "verify_failed"))
    ok = _finalize_success(data)
    if not ok:
        return redirect(_fe_return("failed"))
    # Pass the purchase details back so the Billing page can fire a GA4
    # `purchase` conversion (amount/plan are not sensitive).
    udf2 = str(data.get("udf2") or "")
    extra = {
        "txnid": (data.get("txnid") or "").strip(),
        "amount": data.get("amount") or "",
        "plan": udf2.split(":")[0] if udf2 else "",
        "period": udf2.split(":")[1] if ":" in udf2 else "monthly",
    }
    return redirect(_fe_return("success", extra=extra))


@subscription_bp.route("/api/subscription/callback/failure", methods=["POST", "GET"])
def callback_failure():
    data = request.form.to_dict() if request.form else request.args.to_dict()
    txnid = (data.get("txnid") or "").strip()
    if txnid:
        conn = _access._conn()
        try:
            conn.execute(
                "UPDATE payment_transactions SET status='failed', updated_at=CURRENT_TIMESTAMP "
                "WHERE txnid=? AND status!='success'", (txnid,)
            )
            conn.commit()
        except Exception:
            pass
        finally:
            conn.close()
    return redirect(_fe_return("failed", data.get("error") or "payment_failed"))


@subscription_bp.route("/api/subscription/webhook", methods=["POST"])
def webhook():
    payu = get_payu_service()
    data = request.form.to_dict() if request.form else (request.get_json(silent=True) or {})
    # This PayU MID is shared with other products (e.g. Sociovia), so this
    # account-wide webhook also receives their transactions. Our txnids are
    # namespaced `lex-`; ignore anything else so we never record or touch
    # another product's transaction. Return 200 so PayU marks delivery OK.
    txnid = (data.get("txnid") or "").strip()
    if not txnid.startswith("lex-"):
        return jsonify({"ok": True, "ignored": True}), 200
    if not payu.verify_response_hash(data):
        return jsonify({"ok": False, "error": "verify_failed"}), 400
    status = (data.get("status") or "").strip().lower()
    if status == "success":
        _finalize_success(data)
    return jsonify({"ok": True}), 200


# ── cancel ───────────────────────────────────────────────────────────────────
@subscription_bp.route("/api/subscription/cancel", methods=["POST"])
@jwt_required()
def cancel():
    uid = int(get_jwt_identity())
    payu = get_payu_service()

    conn = _access._conn()
    sub = None
    mandate = None
    try:
        row = conn.execute(
            "SELECT id, plan, mandate_id, current_period_end FROM subscriptions "
            "WHERE user_id=? AND status='active' ORDER BY id DESC LIMIT 1", (uid,)
        ).fetchone()
        if not row:
            return jsonify({"ok": False, "error": "no_active_subscription"}), 404
        sub = {"id": row[0], "plan": row[1], "mandate_id": row[2], "period_end": row[3]}
        if row[2]:
            m = conn.execute(
                "SELECT si_reference, status FROM payu_mandates WHERE id=?", (row[2],)
            ).fetchone()
            if m:
                mandate = {"si_reference": m[0], "status": m[1]}
    finally:
        conn.close()

    # Revoke at PayU (best-effort; local cancel is authoritative — we never debit again).
    if mandate and mandate.get("si_reference") and mandate.get("status") == "active":
        try:
            payu.cancel_si(mandate["si_reference"])
        except Exception as e:
            logger.error("cancel_si failed uid=%s: %s", uid, e)

    conn = _access._conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE subscriptions SET cancel_at_period_end=1, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (sub["id"],)
        )
        if sub.get("mandate_id"):
            cur.execute(
                "UPDATE payu_mandates SET status='revoked', revoked_at=CURRENT_TIMESTAMP WHERE id=?",
                (sub["mandate_id"],)
            )
        conn.commit()
    finally:
        conn.close()

    # mark status canceled for display; access continues until period_end (scheduler downgrades)
    _grant_plan(uid, sub["plan"], "canceled", sub.get("period_end"))

    try:
        u = _user(uid)
        name, email, _ = _user_fields(u) if u else ("", "", "")
        if email:
            BE.send_subscription_canceled(email, name=name, plan=sub["plan"],
                                          access_until=sub.get("period_end"))
    except Exception:
        pass

    return jsonify({"ok": True, "access_until": sub.get("period_end")})
