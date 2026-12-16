"""
routes/admin_subscription_routes.py — admin console backend for LexAmplify's own
subscription revenue (not client billing).

Admin-gated via utils.admin.admin_required. Reads the subscription ledger from
the SQLite sidecar (utils.access._conn) and enriches with user identity from the
SQLAlchemy User model (separate store). All timing IST.
"""

import logging

from flask import Blueprint, request, jsonify

import utils.access as _access
from utils.admin import admin_required, current_admin
from utils.payu_service import get_payu_service
from utils.ist_time import now_ist

logger = logging.getLogger(__name__)

admin_subscription_bp = Blueprint("admin_subscription_bp", __name__)


def _users_map(user_ids):
    out = {}
    try:
        from models.user import User
        ids = [int(u) for u in user_ids if u is not None]
        if not ids:
            return out
        for u in User.query.filter(User.id.in_(ids)).all():
            out[int(u.id)] = {
                "email": getattr(u, "email", ""),
                "name": getattr(u, "name", None) or getattr(u, "full_name", None) or "",
                "plan": getattr(u, "plan", "free"),
                "plan_status": getattr(u, "plan_status", "none"),
            }
    except Exception as e:
        logger.error("users_map failed: %s", e)
    return out


@admin_subscription_bp.route("/api/admin/subscriptions", methods=["GET"])
@admin_required
def list_subscriptions():
    status = (request.args.get("status") or "").strip().lower()
    limit = min(int(request.args.get("limit", 100) or 100), 500)
    offset = int(request.args.get("offset", 0) or 0)

    conn = _access._conn()
    try:
        where = ""
        params = []
        if status:
            where = "WHERE status=?"
            params.append(status)
        params += [limit, offset]
        rows = conn.execute(
            f"SELECT id, user_id, plan, period, status, amount_inr, autopay, mandate_id, "
            f"current_period_start, current_period_end, cancel_at_period_end, created_at "
            f"FROM subscriptions {where} ORDER BY id DESC LIMIT ? OFFSET ?", params
        ).fetchall()
        total = conn.execute(
            f"SELECT COUNT(*) FROM subscriptions {where}", params[:-2] if status else []
        ).fetchone()[0]
    finally:
        conn.close()

    umap = _users_map([r[1] for r in rows])
    items = []
    for r in rows:
        u = umap.get(int(r[1]), {})
        items.append({
            "id": r[0], "user_id": r[1], "user_email": u.get("email", ""), "user_name": u.get("name", ""),
            "plan": r[2], "period": r[3], "status": r[4], "amount_inr": r[5], "autopay": bool(r[6]),
            "mandate_id": r[7], "current_period_start": r[8], "current_period_end": r[9],
            "cancel_at_period_end": bool(r[10]), "created_at": r[11],
        })
    return jsonify({"ok": True, "items": items, "total": total, "limit": limit, "offset": offset})


@admin_subscription_bp.route("/api/admin/subscriptions/metrics", methods=["GET"])
@admin_required
def metrics():
    conn = _access._conn()
    try:
        active = conn.execute("SELECT COUNT(*) FROM subscriptions WHERE status='active'").fetchone()[0]
        by_status = {row[0]: row[1] for row in conn.execute(
            "SELECT status, COUNT(*) FROM subscriptions GROUP BY status").fetchall()}
        by_plan = {row[0]: row[1] for row in conn.execute(
            "SELECT plan, COUNT(*) FROM subscriptions WHERE status='active' GROUP BY plan").fetchall()}

        # MRR: monthly-normalised sum of active subscription amounts.
        mrr = 0.0
        for amt, period in conn.execute(
            "SELECT amount_inr, period FROM subscriptions WHERE status='active'").fetchall():
            a = float(amt or 0)
            mrr += (a / 12.0) if period == "annual" else a

        total_collected = conn.execute(
            "SELECT COALESCE(SUM(amount_inr),0) FROM payment_transactions WHERE status='success'").fetchone()[0]
        month_start = now_ist().replace(day=1).strftime("%Y-%m-%d")
        collected_month = conn.execute(
            "SELECT COALESCE(SUM(amount_inr),0) FROM payment_transactions "
            "WHERE status='success' AND created_at>=?", (month_start,)).fetchone()[0]
        active_mandates = conn.execute(
            "SELECT COUNT(*) FROM payu_mandates WHERE status='active'").fetchone()[0]

        recent = conn.execute(
            "SELECT txnid, user_id, kind, amount_inr, status, created_at "
            "FROM payment_transactions ORDER BY id DESC LIMIT 20").fetchall()
    finally:
        conn.close()

    umap = _users_map([r[1] for r in recent])
    recent_txns = [{
        "txnid": r[0], "user_email": umap.get(int(r[1]), {}).get("email", ""),
        "kind": r[2], "amount_inr": r[3], "status": r[4], "created_at": r[5],
    } for r in recent]

    return jsonify({
        "ok": True,
        "active_subscriptions": active,
        "active_mandates": active_mandates,
        "mrr_inr": round(mrr, 2),
        "total_collected_inr": round(float(total_collected or 0), 2),
        "collected_this_month_inr": round(float(collected_month or 0), 2),
        "by_status": by_status,
        "by_plan": by_plan,
        "recent_transactions": recent_txns,
    })


@admin_subscription_bp.route("/api/admin/subscriptions/<int:sub_id>", methods=["GET"])
@admin_required
def subscription_detail(sub_id):
    conn = _access._conn()
    try:
        s = conn.execute(
            "SELECT id, user_id, plan, period, status, amount_inr, autopay, mandate_id, "
            "current_period_start, current_period_end, cancel_at_period_end, created_at "
            "FROM subscriptions WHERE id=?", (sub_id,)).fetchone()
        if not s:
            return jsonify({"ok": False, "error": "not_found"}), 404
        mandate = None
        if s[7]:
            m = conn.execute(
                "SELECT id, registration_txnid, si_reference, status, amount_inr, billing_cycle, "
                "start_date, end_date, activated_at, revoked_at FROM payu_mandates WHERE id=?", (s[7],)).fetchone()
            if m:
                mandate = {"id": m[0], "registration_txnid": m[1], "si_reference": m[2], "status": m[3],
                           "amount_inr": m[4], "billing_cycle": m[5], "start_date": m[6], "end_date": m[7],
                           "activated_at": m[8], "revoked_at": m[9]}
        txns = [{"txnid": t[0], "kind": t[1], "amount_inr": t[2], "status": t[3], "mihpayid": t[4],
                 "created_at": t[5]} for t in conn.execute(
            "SELECT txnid, kind, amount_inr, status, mihpayid, created_at FROM payment_transactions "
            "WHERE subscription_id=? ORDER BY id DESC", (sub_id,)).fetchall()]
        invs = [{"invoice_number": i[0], "amount_inr": i[1], "gst_inr": i[2], "total_inr": i[3],
                 "status": i[4], "issued_at": i[5]} for i in conn.execute(
            "SELECT invoice_number, amount_inr, gst_inr, total_inr, status, issued_at FROM subscription_invoices "
            "WHERE subscription_id=? ORDER BY id DESC", (sub_id,)).fetchall()]
    finally:
        conn.close()

    u = _users_map([s[1]]).get(int(s[1]), {})
    return jsonify({"ok": True, "subscription": {
        "id": s[0], "user_id": s[1], "user_email": u.get("email", ""), "user_name": u.get("name", ""),
        "plan": s[2], "period": s[3], "status": s[4], "amount_inr": s[5], "autopay": bool(s[6]),
        "current_period_start": s[8], "current_period_end": s[9],
        "cancel_at_period_end": bool(s[10]), "created_at": s[11],
    }, "mandate": mandate, "transactions": txns, "invoices": invs})


@admin_subscription_bp.route("/api/admin/subscriptions/<int:sub_id>/cancel", methods=["POST"])
@admin_required
def admin_cancel(sub_id):
    payu = get_payu_service()
    conn = _access._conn()
    try:
        s = conn.execute("SELECT user_id, plan, mandate_id, current_period_end FROM subscriptions WHERE id=?",
                         (sub_id,)).fetchone()
        if not s:
            return jsonify({"ok": False, "error": "not_found"}), 404
        uid, plan, mandate_id, pend = s[0], s[1], s[2], s[3]
        si_ref = None
        if mandate_id:
            m = conn.execute("SELECT si_reference, status FROM payu_mandates WHERE id=?", (mandate_id,)).fetchone()
            if m and m[1] == "active":
                si_ref = m[0]
        if si_ref:
            try:
                payu.cancel_si(si_ref)
            except Exception as e:
                logger.error("admin cancel_si failed: %s", e)
        conn.execute("UPDATE subscriptions SET cancel_at_period_end=1, updated_at=CURRENT_TIMESTAMP WHERE id=?", (sub_id,))
        if mandate_id:
            conn.execute("UPDATE payu_mandates SET status='revoked', revoked_at=CURRENT_TIMESTAMP WHERE id=?", (mandate_id,))
        conn.commit()
    finally:
        conn.close()
    return jsonify({"ok": True, "access_until": pend})


@admin_subscription_bp.route("/api/admin/subscriptions/<int:sub_id>/extend", methods=["POST"])
@admin_required
def admin_extend(sub_id):
    """Goodwill / comp extension: add N days to the current period and re-grant the plan."""
    import datetime as _dt
    data = request.get_json(silent=True) or {}
    try:
        days = int(data.get("days", 0))
    except Exception:
        days = 0
    if days <= 0:
        return jsonify({"ok": False, "error": "invalid_days"}), 400

    conn = _access._conn()
    try:
        s = conn.execute("SELECT user_id, plan, current_period_end FROM subscriptions WHERE id=?", (sub_id,)).fetchone()
        if not s:
            return jsonify({"ok": False, "error": "not_found"}), 404
        uid, plan, pend = s[0], s[1], s[2]
        base = now_ist().date()
        try:
            cur_end = _dt.datetime.strptime(str(pend)[:10], "%Y-%m-%d").date()
            if cur_end > base:
                base = cur_end
        except Exception:
            pass
        new_end = (base + _dt.timedelta(days=days)).strftime("%Y-%m-%d")
        conn.execute("UPDATE subscriptions SET status='active', current_period_end=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (new_end, sub_id))
        conn.commit()
    finally:
        conn.close()

    try:
        from database import db
        from models.user import User
        u = User.query.get(int(uid))
        if u:
            u.plan = plan
            u.plan_status = "active"
            db.session.commit()
    except Exception as e:
        logger.error("admin_extend grant failed: %s", e)

    adm = current_admin()
    logger.info("admin %s extended sub=%s by %sd -> %s", getattr(adm, "id", "?"), sub_id, days, new_end)
    return jsonify({"ok": True, "current_period_end": new_end})


@admin_subscription_bp.route("/api/admin/transactions/<txnid>/refund", methods=["POST"])
@admin_required
def admin_refund(txnid):
    payu = get_payu_service()
    data = request.get_json(silent=True) or {}
    conn = _access._conn()
    try:
        t = conn.execute("SELECT mihpayid, amount_inr FROM payment_transactions WHERE txnid=? AND status='success'",
                         (txnid,)).fetchone()
    finally:
        conn.close()
    if not t or not t[0]:
        return jsonify({"ok": False, "error": "txn_not_refundable"}), 404
    mihpayid, amount = t[0], t[1]
    refund_amount = data.get("amount") or amount
    token = data.get("token_id") or f"refund-{txnid}"
    try:
        resp = payu.refund_transaction(mihpayid, token, refund_amount)
    except Exception as e:
        logger.error("admin refund failed: %s", e)
        return jsonify({"ok": False, "error": "refund_failed", "detail": str(e)}), 502
    return jsonify({"ok": True, "payu_response": resp})


@admin_subscription_bp.route("/api/admin/subscriptions/<int:sub_id>/charge-now", methods=["POST"])
@admin_required
def admin_charge_now(sub_id):
    """
    On-demand recurring-debit TEST: fire PayU si_transaction on this subscription's
    registered mandate RIGHT NOW — bypassing the date + pre-debit schedule — and
    return PayU's raw response. This is the exact debit path the monthly engine
    uses (utils.subscription_renewal.run_renewal_charges -> payu.charge_si), so it
    verifies UPI AutoPay end-to-end without waiting for the cycle. A
    payment_transactions row is recorded so the charge shows in the ledger/metrics.
    NOTE: live UPI AutoPay may still require a ~24h pre-debit notice; PayU's raw
    response (returned here) tells you exactly what happened.
    """
    import json as _json
    import uuid as _uuid
    payu = get_payu_service()
    data = request.get_json(silent=True) or {}

    conn = _access._conn()
    try:
        s = conn.execute(
            "SELECT user_id, plan, period, amount_inr, mandate_id FROM subscriptions WHERE id=?",
            (sub_id,)).fetchone()
        if not s:
            return jsonify({"ok": False, "error": "not_found"}), 404
        uid, plan, period, sub_amount, mandate_id = s[0], s[1], s[2], s[3], s[4]
        if not mandate_id:
            return jsonify({"ok": False, "error": "no_mandate",
                            "message": "This subscription has no AutoPay mandate."}), 400
        m = conn.execute("SELECT si_reference, status, amount_inr FROM payu_mandates WHERE id=?",
                         (mandate_id,)).fetchone()
        if not m or not m[0]:
            return jsonify({"ok": False, "error": "no_si_reference",
                            "message": "Mandate has no si_reference yet (registration not completed)."}), 400
        si_ref, m_status, m_amount = m[0], m[1], m[2]
        if m_status != "active":
            return jsonify({"ok": False, "error": "mandate_not_active",
                            "message": f"Mandate status is '{m_status}', not 'active'."}), 400

        # amount: body override > subscription amount > mandate amount. PayU enforces the mandate cap.
        try:
            amount = float(data.get("amount") or sub_amount or m_amount or 0)
        except Exception:
            amount = float(sub_amount or 0)
        if amount <= 0:
            return jsonify({"ok": False, "error": "invalid_amount"}), 400
        if not payu.is_configured:
            return jsonify({"ok": False, "error": "payu_not_configured"}), 503

        txnid = f"lex-t-{_uuid.uuid4().hex[:16]}"
        name, email, phone = "", "", ""
        try:
            from models.user import User
            u = User.query.get(int(uid))
            if u:
                name = getattr(u, "name", None) or getattr(u, "full_name", None) or ""
                email = getattr(u, "email", "") or ""
                phone = getattr(u, "phone", None) or ""
        except Exception:
            pass

        conn.execute(
            "INSERT INTO payment_transactions (user_id, subscription_id, mandate_id, txnid, kind, "
            "amount_inr, status, is_autopay) VALUES (?,?,?,?,?,?,?,1)",
            (uid, sub_id, mandate_id, txnid, "renewal", amount, "pending"))
        conn.commit()
    finally:
        conn.close()

    # Fire the debit (server-to-server; may take a few seconds).
    try:
        resp = payu.charge_si(si_ref, txnid, amount,
                              mandate_meta={"email": email, "phone": phone, "invoiceDisplayNumber": txnid})
    except Exception as e:
        resp = None
        logger.error("admin charge-now exception sub=%s: %s", sub_id, e)

    success = payu.si_charge_succeeded(resp)
    conn = _access._conn()
    try:
        conn.execute(
            "UPDATE payment_transactions SET status=?, raw=?, updated_at=CURRENT_TIMESTAMP WHERE txnid=?",
            ("success" if success else "failed", _json.dumps(resp)[:4000] if resp else "", txnid))
        conn.commit()
    finally:
        conn.close()

    adm = current_admin()
    logger.info("admin %s charge-now sub=%s amount=%s success=%s",
                getattr(adm, "id", "?"), sub_id, amount, success)
    return jsonify({
        "ok": True, "charged": bool(success), "txnid": txnid, "amount_inr": amount,
        "si_reference": si_ref, "payu_response": resp,
    })


@admin_subscription_bp.route("/api/admin/billing/users", methods=["GET"])
@admin_required
def billing_by_user():
    """
    Customer-centric billing view: every paying/attempting user with their
    subscriptions, mandate state, full transaction history and lifetime collected
    — grouped by user (one row per customer, drill into the detail).
    """
    conn = _access._conn()
    try:
        subs = conn.execute(
            "SELECT id, user_id, plan, period, status, amount_inr, autopay, mandate_id, "
            "current_period_start, current_period_end, cancel_at_period_end, created_at "
            "FROM subscriptions ORDER BY id DESC").fetchall()
        txns = conn.execute(
            "SELECT user_id, txnid, kind, amount_inr, status, mihpayid, created_at "
            "FROM payment_transactions ORDER BY id DESC").fetchall()
        mandates = {m[0]: m[1] for m in conn.execute(
            "SELECT id, status FROM payu_mandates").fetchall()}
        overrides = {}
        try:
            for o in conn.execute(
                "SELECT user_id, monthly_inr, annual_inr, note FROM user_price_overrides").fetchall():
                overrides[int(o[0])] = {"monthly_inr": o[1], "annual_inr": o[2], "note": o[3]}
        except Exception:
            pass
    finally:
        conn.close()

    by_user = {}

    def _b(uid):
        uid = int(uid)
        if uid not in by_user:
            by_user[uid] = {"user_id": uid, "subscriptions": [], "transactions": [],
                            "total_collected": 0.0, "active_mandates": 0, "last_txn_at": None}
        return by_user[uid]

    for s in subs:
        b = _b(s[1])
        mstatus = mandates.get(s[7]) if s[7] else None
        if mstatus == "active":
            b["active_mandates"] += 1
        b["subscriptions"].append({
            "id": s[0], "plan": s[2], "period": s[3], "status": s[4], "amount_inr": s[5],
            "autopay": bool(s[6]), "mandate_status": mstatus, "current_period_end": s[9],
            "cancel_at_period_end": bool(s[10]), "created_at": s[11],
        })
    for t in txns:
        b = _b(t[0])
        if t[4] == "success":
            b["total_collected"] += float(t[3] or 0)
        if b["last_txn_at"] is None:
            b["last_txn_at"] = t[6]  # txns are ordered DESC so first seen is latest
        if len(b["transactions"]) < 100:
            b["transactions"].append({
                "txnid": t[1], "kind": t[2], "amount_inr": t[3], "status": t[4],
                "mihpayid": t[5], "created_at": t[6],
            })

    umap = _users_map(list(by_user.keys()))
    users = []
    for uid, b in by_user.items():
        u = umap.get(uid, {})
        users.append({
            "user_id": uid, "email": u.get("email", ""), "name": u.get("name", ""),
            "plan": u.get("plan", "free"), "plan_status": u.get("plan_status", "none"),
            "subscriptions": b["subscriptions"], "transactions": b["transactions"],
            "subscription_count": len(b["subscriptions"]),
            "active_mandates": b["active_mandates"],
            "total_collected": round(b["total_collected"], 2),
            "last_txn_at": b["last_txn_at"],
            "price_override": overrides.get(uid),
        })
    users.sort(key=lambda x: (-x["total_collected"], -x["active_mandates"], x["email"]))
    return jsonify({"ok": True, "users": users, "count": len(users)})


@admin_subscription_bp.route("/api/admin/billing/users/<int:uid>/price", methods=["POST"])
@admin_required
def admin_set_price(uid):
    """
    Set (or clear) a per-customer price override. Body: {monthly, annual, note}.
    A null/blank amount for a period clears that override (falls back to plan
    price). Send both blank to remove the override entirely. Applied at the
    user's next checkout.
    """
    data = request.get_json(silent=True) or {}

    def _num(v):
        if v in (None, "", "null"):
            return None
        try:
            f = float(v)
            return f if f > 0 else None
        except Exception:
            return None

    monthly = _num(data.get("monthly") if "monthly" in data else data.get("monthly_inr"))
    annual = _num(data.get("annual") if "annual" in data else data.get("annual_inr"))
    note = (str(data.get("note") or "")).strip()[:300]
    adm = current_admin()
    set_by = getattr(adm, "id", None)

    conn = _access._conn()
    try:
        if monthly is None and annual is None:
            conn.execute("DELETE FROM user_price_overrides WHERE user_id=?", (uid,))
            conn.commit()
            logger.info("admin %s cleared price override for uid=%s", set_by, uid)
            return jsonify({"ok": True, "price_override": None})
        # upsert
        conn.execute(
            "INSERT INTO user_price_overrides (user_id, monthly_inr, annual_inr, note, set_by, updated_at) "
            "VALUES (?,?,?,?,?,CURRENT_TIMESTAMP) "
            "ON CONFLICT(user_id) DO UPDATE SET monthly_inr=excluded.monthly_inr, "
            "annual_inr=excluded.annual_inr, note=excluded.note, set_by=excluded.set_by, "
            "updated_at=CURRENT_TIMESTAMP",
            (uid, monthly, annual, note, set_by),
        )
        conn.commit()
    finally:
        conn.close()
    logger.info("admin %s set price override uid=%s monthly=%s annual=%s", set_by, uid, monthly, annual)
    return jsonify({"ok": True, "price_override": {"monthly_inr": monthly, "annual_inr": annual, "note": note}})


@admin_subscription_bp.route("/api/admin/subscriptions/run-renewals", methods=["POST"])
@admin_required
def run_renewals():
    """Manually trigger the IST renewal engine (same as the daily cron)."""
    try:
        from utils.subscription_renewal import run_all
        summary = run_all()
        return jsonify({"ok": True, "summary": summary})
    except Exception as e:
        logger.exception("run-renewals failed: %s", e)
        return jsonify({"ok": False, "error": str(e)}), 500
