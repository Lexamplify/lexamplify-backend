"""
routes/referral_routes.py — API for the referral suite.

Member endpoints (signed-in user):
    GET  /api/referrals/me            → my code, link, funnel, rewards, milestone
    POST /api/referrals/apply-credits → apply my unlocked credit months (if enabled)

Admin endpoints (@admin_required):
    GET  /api/admin/referrals/overview?days=90   → economics + funnel + virality
    GET  /api/admin/referrals/list?status=&limit= → referral rows
    GET  /api/admin/referrals/payouts            → pending cash payouts
    POST /api/admin/referrals/payouts/<id>       → {status: applied|pending|clawed_back}
    POST /api/admin/referrals/config             → {program_mode, campaign_multiplier, extra}

All reads/writes are best-effort via utils.referrals; the engine is dormant
unless REFERRALS_ENABLED is on.
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request
from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity

from utils import referrals
from utils.admin import admin_required

referral_bp = Blueprint("referral_bp", __name__)


def _uid():
    try:
        verify_jwt_in_request()
        uid = get_jwt_identity()
        return int(uid) if uid is not None else None
    except Exception:
        return None


# ── member ────────────────────────────────────────────────────────────────────
@referral_bp.route("/api/referrals/me", methods=["GET"])
def my_referrals():
    uid = _uid()
    if not uid:
        return jsonify({"error": True, "code": "unauthorized", "message": "Sign in required."}), 401
    return jsonify(referrals.my_summary(uid)), 200


@referral_bp.route("/api/referrals/apply-credits", methods=["POST"])
def apply_credits():
    uid = _uid()
    if not uid:
        return jsonify({"error": True, "code": "unauthorized", "message": "Sign in required."}), 401
    applied = referrals.apply_unlocked_credits(uid)
    return jsonify({"applied_months": applied}), 200


# ── admin ─────────────────────────────────────────────────────────────────────
@referral_bp.route("/api/admin/referrals/overview", methods=["GET"])
@admin_required
def admin_overview():
    try:
        days = int(request.args.get("days", 90))
    except Exception:
        days = 90
    return jsonify(referrals.admin_overview(days=days)), 200


@referral_bp.route("/api/admin/referrals/list", methods=["GET"])
@admin_required
def admin_list():
    status = request.args.get("status") or None
    try:
        limit = int(request.args.get("limit", 200))
    except Exception:
        limit = 200
    return jsonify({"referrals": referrals.list_referrals(limit=limit, status=status)}), 200


@referral_bp.route("/api/admin/referrals/payouts", methods=["GET"])
@admin_required
def admin_payouts():
    return jsonify({"payouts": referrals.list_pending_payouts()}), 200


@referral_bp.route("/api/admin/referrals/payouts/<int:reward_id>", methods=["POST"])
@admin_required
def admin_set_payout(reward_id):
    data = request.get_json(silent=True) or {}
    status = (data.get("status") or "").strip()
    ok = referrals.set_payout_status(reward_id, status)
    if not ok:
        return jsonify({"error": True, "message": "Invalid status or update failed."}), 400
    return jsonify({"ok": True, "id": reward_id, "status": status}), 200


def _resolve_referee(data):
    """Return a referee user_id from either referee_user_id or referee_email."""
    uid = data.get("referee_user_id")
    if uid:
        try:
            return int(uid)
        except Exception:
            return None
    email = (data.get("referee_email") or "").strip().lower()
    if email:
        try:
            from models.user import User
            u = User.query.filter_by(email=email).first()
            return int(u.id) if u else None
        except Exception:
            return None
    return None


@referral_bp.route("/api/admin/referrals/mark-paid", methods=["POST"])
@admin_required
def admin_mark_paid():
    """Fire the qualifying (paid) event for a referral by hand — for testing and
    for manual reconciliation until the billing engine calls mark_paid itself."""
    data = request.get_json(silent=True) or {}
    rid = _resolve_referee(data)
    if not rid:
        return jsonify({"error": True, "message": "Provide referee_user_id or a known referee_email."}), 400
    try:
        amount = float(data.get("amount") or 0)
    except Exception:
        amount = 0.0
    referrals.mark_paid(referee_user_id=rid, amount=amount)
    return jsonify({"ok": True, "referee_user_id": rid, "amount": amount}), 200


@referral_bp.route("/api/admin/referrals/clawback", methods=["POST"])
@admin_required
def admin_clawback():
    """Void a referral and claw back its not-yet-applied rewards (refund/chargeback)."""
    data = request.get_json(silent=True) or {}
    rid = _resolve_referee(data)
    if not rid:
        return jsonify({"error": True, "message": "Provide referee_user_id or a known referee_email."}), 400
    referrals.clawback_for_referee(rid, reason=(data.get("reason") or "refund"))
    return jsonify({"ok": True, "referee_user_id": rid}), 200


@referral_bp.route("/api/admin/referrals/config", methods=["GET", "POST"])
@admin_required
def admin_config():
    if request.method == "GET":
        return jsonify(referrals.get_config()), 200
    data = request.get_json(silent=True) or {}
    cfg = referrals.set_config(
        program_mode=data.get("program_mode"),
        campaign_multiplier=data.get("campaign_multiplier"),
        extra=data.get("extra") if isinstance(data.get("extra"), dict) else None,
    )
    return jsonify({"ok": True, "config": cfg}), 200
