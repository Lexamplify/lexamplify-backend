"""
routes/admin_routes.py

LexAmplify operator console — /api/admin/*.

Admins are defined by the ADMIN_EMAILS allowlist (utils/admin.py). Every route
here is @admin_required (401 if not signed in, 403 if signed in but not an
admin) EXCEPT /api/admin/stop-impersonation, which is reached *as the
impersonated user* and authorizes off the token's imp_by claim.

Capabilities: list/search/inspect users, edit profile, change account status
(block/suspend/activate), assign/override plan, "log in as user"
(impersonation) + stop, platform analytics, and an admin-action audit feed.
System health is read from the existing GET /api/status.

Nothing here is on the public API allowlist, so the global JWT gate in app.py
already requires a valid session before any of these run.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta

from flask import Blueprint, request, jsonify, current_app
from sqlalchemy import func

from database import db
from models.user import User
from utils.admin import admin_required, current_admin, is_admin_email
from utils.audit_log import record as audit_record, events_for
import utils.access as _access

admin_bp = Blueprint("admin", __name__)

PLANS = {"free", "pro", "firm"}
PLAN_STATUSES = {"none", "trialing", "active", "past_due", "canceled"}
STATUSES = {"active", "blocked", "suspended"}


# ── helpers ──────────────────────────────────────────────────────────────────
def _iso(dt):
    return (dt.isoformat() + "Z") if dt else None


def _row(u: User) -> dict:
    return {
        "id": u.id,
        "name": u.name,
        "email": u.email,
        "phone": u.phone,
        "role": u.role,
        "status": getattr(u, "status", "active") or "active",
        "status_reason": getattr(u, "status_reason", None),
        "plan": getattr(u, "plan", "free") or "free",
        "plan_status": getattr(u, "plan_status", "none") or "none",
        "trial_ends_at": _iso(getattr(u, "trial_ends_at", None)),
        "created_at": _iso(u.created_at),
        "last_login_at": _iso(getattr(u, "last_login_at", None)),
        "last_login_ip": getattr(u, "last_login_ip", None),
        "phone_verified": bool(getattr(u, "phone_verified", False)),
        "is_admin": is_admin_email(u.email),
    }


def _firm_names_for(user_ids: list[int]) -> dict:
    """Map user_id -> first active firm name, in one raw-sqlite query (the
    lpms_* family lives on the shimmed sqlite connection, not the ORM)."""
    out: dict[int, str] = {}
    if not user_ids:
        return out
    try:
        conn = _access._conn()
        try:
            qmarks = ",".join("?" for _ in user_ids)
            rows = conn.execute(
                f"SELECT m.user_id, f.name FROM lpms_members m "
                f"LEFT JOIN lpms_firms f ON f.id = m.firm_id "
                f"WHERE m.user_id IN ({qmarks}) AND m.active = 1",
                tuple(int(x) for x in user_ids),
            ).fetchall()
            for r in rows:
                out.setdefault(int(r[0]), r[1])
        finally:
            conn.close()
    except Exception:
        pass
    return out


def _user_firms_and_counts(uid: int) -> dict:
    """Firms the user belongs to + a count of the data under those firms."""
    info = {"firms": [], "counts": {}}
    try:
        conn = _access._conn()
        try:
            rows = conn.execute(
                "SELECT m.firm_id, m.role, f.name, f.owner_user_id "
                "FROM lpms_members m LEFT JOIN lpms_firms f ON f.id = m.firm_id "
                "WHERE m.user_id = ? AND m.active = 1",
                (int(uid),),
            ).fetchall()
            firm_ids = []
            for r in rows:
                firm_ids.append(int(r[0]))
                info["firms"].append({
                    "firm_id": int(r[0]), "role": r[1], "name": r[2],
                    "is_owner": (r[3] is not None and int(r[3]) == int(uid)),
                })

            def _count(sql, params):
                try:
                    rr = conn.execute(sql, params).fetchone()
                    return int(rr[0]) if rr else 0
                except Exception:
                    return 0

            if firm_ids:
                qm = ",".join("?" for _ in firm_ids)
                fp = tuple(firm_ids)
                info["counts"]["clients"] = _count(f"SELECT COUNT(*) FROM lpms_clients WHERE firm_id IN ({qm})", fp)
                info["counts"]["cases"] = _count(f"SELECT COUNT(*) FROM lpms_cases WHERE firm_id IN ({qm})", fp)
                info["counts"]["hearings"] = _count(f"SELECT COUNT(*) FROM lpms_hearings WHERE firm_id IN ({qm})", fp)
            # Drafts are per-user (best-effort; schema varies by environment).
            info["counts"]["drafts"] = _count("SELECT COUNT(*) FROM draft_sessions WHERE user_id = ?", (int(uid),))
        finally:
            conn.close()
    except Exception:
        pass
    return info


def _forbidden_self_or_admin(target: User, admin: User, verb: str):
    """Guard: an admin cannot act destructively on themselves or on another
    admin account (admins are protected from block/impersonate)."""
    if target.id == admin.id:
        return jsonify({"error": True, "code": "self_action",
                        "message": f"You cannot {verb} your own account."}), 400
    if is_admin_email(target.email):
        return jsonify({"error": True, "code": "target_is_admin",
                        "message": f"You cannot {verb} another admin account."}), 400
    return None


# ── users ────────────────────────────────────────────────────────────────────
@admin_bp.route("/api/admin/users", methods=["GET"])
@admin_required
def list_users():
    q = (request.args.get("q") or "").strip()
    f_status = (request.args.get("status") or "").strip().lower()
    f_plan = (request.args.get("plan") or "").strip().lower()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except Exception:
        page = 1
    try:
        per_page = min(100, max(1, int(request.args.get("per_page", 25))))
    except Exception:
        per_page = 25

    query = User.query
    if q:
        like = f"%{q}%"
        query = query.filter(db.or_(User.email.ilike(like), User.name.ilike(like), User.phone.ilike(like)))
    if f_status in STATUSES:
        query = query.filter(User.status == f_status)
    if f_plan in PLANS:
        query = query.filter(User.plan == f_plan)

    total = query.count()
    rows = (query.order_by(User.id.desc())
            .offset((page - 1) * per_page).limit(per_page).all())
    firm_names = _firm_names_for([u.id for u in rows])
    users = []
    for u in rows:
        d = _row(u)
        d["firm_name"] = firm_names.get(u.id)
        users.append(d)
    return jsonify({
        "users": users, "total": total, "page": page, "per_page": per_page,
        "pages": max(1, (total + per_page - 1) // per_page),
    }), 200


@admin_bp.route("/api/admin/users/<int:uid>", methods=["GET"])
@admin_required
def get_user(uid):
    u = User.query.get(uid)
    if not u:
        return jsonify({"error": True, "message": "User not found."}), 404
    detail = _row(u)
    detail.update(_user_firms_and_counts(uid))
    detail["recent_activity"] = events_for(uid, 50)
    return jsonify({"user": detail}), 200


@admin_bp.route("/api/admin/users/<int:uid>", methods=["PATCH"])
@admin_required
def edit_user(uid):
    admin = current_admin()
    u = User.query.get(uid)
    if not u:
        return jsonify({"error": True, "message": "User not found."}), 404
    data = request.get_json(silent=True) or {}
    changed = []
    if "name" in data:
        v = (data.get("name") or "").strip()
        if v and v != u.name:
            u.name = v[:120]; changed.append("name")
    if "phone" in data:
        v = (data.get("phone") or "").strip()
        if v != (u.phone or ""):
            u.phone = v[:20] or None; changed.append("phone")
    if "role" in data:
        v = (data.get("role") or "").strip()
        if v and v != u.role:
            u.role = v[:30]; changed.append("role")
    if not changed:
        return jsonify({"user": _row(u), "changed": []}), 200
    db.session.commit()
    audit_record("admin_user_edit", admin.id,
                 detail=f"edited {', '.join(changed)} on {u.email}",
                 target_type="user", target_id=str(uid))
    return jsonify({"user": _row(u), "changed": changed}), 200


@admin_bp.route("/api/admin/users/<int:uid>/status", methods=["POST"])
@admin_required
def set_status(uid):
    admin = current_admin()
    u = User.query.get(uid)
    if not u:
        return jsonify({"error": True, "message": "User not found."}), 404
    data = request.get_json(silent=True) or {}
    status = (data.get("status") or "").strip().lower()
    reason = (data.get("reason") or "").strip()[:300] or None
    if status not in STATUSES:
        return jsonify({"error": True, "message": "status must be active, blocked or suspended."}), 400
    if status in ("blocked", "suspended"):
        guard = _forbidden_self_or_admin(u, admin, "block/suspend")
        if guard:
            return guard
    u.status = status
    u.status_reason = reason
    # Blocking/suspending evicts every live session: bump password_changed_at,
    # which the JWT blocklist loader uses to reject tokens issued before now.
    if status in ("blocked", "suspended"):
        u.password_changed_at = int(time.time())
    db.session.commit()
    audit_record("admin_user_status", admin.id,
                 detail=f"set {u.email} -> {status}" + (f" ({reason})" if reason else ""),
                 target_type="user", target_id=str(uid))
    return jsonify({"user": _row(u)}), 200


@admin_bp.route("/api/admin/users/<int:uid>/revoke-sessions", methods=["POST"])
@admin_required
def revoke_sessions(uid):
    """Force sign-out: invalidate every live session for the user WITHOUT
    changing their account status (unlike block). Bumps password_changed_at,
    which the JWT blocklist loader uses to reject tokens issued before now; the
    user simply signs in again."""
    admin = current_admin()
    u = User.query.get(uid)
    if not u:
        return jsonify({"error": True, "message": "User not found."}), 404
    u.password_changed_at = int(time.time())
    db.session.commit()
    audit_record("admin_revoke_sessions", admin.id,
                 detail=f"forced sign-out of {u.email}",
                 target_type="user", target_id=str(uid))
    return jsonify({"ok": True, "user": _row(u)}), 200


@admin_bp.route("/api/admin/users/<int:uid>/plan", methods=["POST"])
@admin_required
def set_plan(uid):
    admin = current_admin()
    u = User.query.get(uid)
    if not u:
        return jsonify({"error": True, "message": "User not found."}), 404
    data = request.get_json(silent=True) or {}
    plan = (data.get("plan") or u.plan or "free").strip().lower()
    plan_status = (data.get("plan_status") or u.plan_status or "none").strip().lower()
    if plan not in PLANS:
        return jsonify({"error": True, "message": f"plan must be one of {sorted(PLANS)}."}), 400
    if plan_status not in PLAN_STATUSES:
        return jsonify({"error": True, "message": f"plan_status must be one of {sorted(PLAN_STATUSES)}."}), 400
    u.plan = plan
    u.plan_status = plan_status
    # trial_ends_at: accept an ISO date, or null to clear.
    if "trial_ends_at" in data:
        raw = data.get("trial_ends_at")
        if not raw:
            u.trial_ends_at = None
        else:
            try:
                u.trial_ends_at = datetime.fromisoformat(str(raw).replace("Z", "").split("T")[0])
            except Exception:
                try:
                    u.trial_ends_at = datetime.fromisoformat(str(raw).replace("Z", ""))
                except Exception:
                    return jsonify({"error": True, "message": "trial_ends_at must be an ISO date."}), 400
    u.plan_updated_at = datetime.utcnow()
    u.plan_updated_by = admin.id
    db.session.commit()
    note = (data.get("note") or "").strip()
    audit_record("admin_user_plan", admin.id,
                 detail=f"{u.email} -> {plan}/{plan_status}" + (f" ({note})" if note else ""),
                 target_type="user", target_id=str(uid))
    # Referral engine: an admin setting a paid, active plan is a subscription
    # confirmation — fire the referral qualifying event so any referrer reward
    # unlocks. An explicit cancel+clawback voids not-yet-applied rewards. Both are
    # best-effort and dormant unless REFERRALS_ENABLED. (This is also the seam a
    # real billing/PayU success handler should call once that lands.)
    try:
        from utils import referrals as _ref
        if plan in ("pro", "firm") and plan_status == "active":
            _ref.mark_paid(referee_user_id=uid, amount=float(data.get("amount") or 0))
        elif plan_status == "canceled" and data.get("clawback"):
            _ref.clawback_for_referee(uid, reason="canceled")
    except Exception:
        pass
    return jsonify({"user": _row(u)}), 200


# ── impersonation ("log in as user") ─────────────────────────────────────────
@admin_bp.route("/api/admin/users/<int:uid>/impersonate", methods=["POST"])
@admin_required
def impersonate(uid):
    admin = current_admin()
    target = User.query.get(uid)
    if not target:
        return jsonify({"error": True, "message": "User not found."}), 404
    guard = _forbidden_self_or_admin(target, admin, "impersonate")
    if guard:
        return guard
    if (getattr(target, "status", "active") or "active") != "active":
        return jsonify({"error": True, "message": "Cannot impersonate a blocked or suspended account."}), 400

    from routes.auth_routes import _issue_session_response
    audit_record("admin_impersonate_start", admin.id,
                 detail=f"{admin.email} -> {target.email}",
                 target_type="user", target_id=str(uid))
    # Mint the TARGET's session, tagged with who is driving it (imp_by/imp_email)
    # so GET /api/auth/me can render the "Viewing as …" banner and
    # stop-impersonation can restore the admin.
    return _issue_session_response(
        {"ok": True, "impersonating": {"id": target.id, "email": target.email, "name": target.name}},
        target.id,
        additional_claims={"imp_by": admin.id, "imp_email": admin.email},
    )


@admin_bp.route("/api/admin/stop-impersonation", methods=["POST"])
def stop_impersonation():
    """Reached AS the impersonated user — authorizes off the imp_by claim, not
    admin_required. Restores the admin's own (clean) session."""
    from flask_jwt_extended import verify_jwt_in_request, get_jwt
    try:
        verify_jwt_in_request()
        claims = get_jwt() or {}
    except Exception:
        return jsonify({"error": True, "code": "unauthorized", "message": "Sign in required."}), 401
    imp_by = claims.get("imp_by")
    if not imp_by:
        return jsonify({"error": True, "code": "not_impersonating",
                        "message": "This session is not an impersonation session."}), 400
    admin = User.query.get(int(imp_by))
    if not admin or not is_admin_email(admin.email):
        return jsonify({"error": True, "code": "admin_gone",
                        "message": "The original admin account is no longer valid. Please sign in again."}), 403
    from routes.auth_routes import _issue_session_response
    audit_record("admin_impersonate_stop", admin.id,
                 detail=f"restored {admin.email}",
                 target_type="user", target_id=str(imp_by))
    return _issue_session_response(
        {"ok": True, "user": {"id": admin.id, "email": admin.email, "name": admin.name}},
        admin.id,
    )


# ── analytics ────────────────────────────────────────────────────────────────
@admin_bp.route("/api/admin/analytics", methods=["GET"])
@admin_required
def analytics():
    now = datetime.utcnow()
    d7 = now - timedelta(days=7)
    d30 = now - timedelta(days=30)

    total_users = User.query.count()
    new_7d = User.query.filter(User.created_at >= d7).count()
    new_30d = User.query.filter(User.created_at >= d30).count()
    active_7d = User.query.filter(User.last_login_at >= d7).count()
    active_30d = User.query.filter(User.last_login_at >= d30).count()

    def _group(col):
        out = {}
        try:
            for val, n in db.session.query(col, func.count(User.id)).group_by(col).all():
                out[(val or "unknown")] = int(n)
        except Exception:
            pass
        return out

    plans = _group(User.plan)
    statuses = _group(User.status)

    # 30-day daily signups, bucketed in Python (DB-portable).
    signups = {}
    try:
        for (ts,) in db.session.query(User.created_at).filter(User.created_at >= d30).all():
            if ts:
                signups[ts.strftime("%Y-%m-%d")] = signups.get(ts.strftime("%Y-%m-%d"), 0) + 1
    except Exception:
        pass
    series = []
    for i in range(29, -1, -1):
        day = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        series.append({"date": day, "count": signups.get(day, 0)})

    # Firm/data totals from the lpms_* family (raw sqlite).
    firms = clients = cases = 0
    try:
        conn = _access._conn()
        try:
            def _c(sql):
                try:
                    r = conn.execute(sql).fetchone(); return int(r[0]) if r else 0
                except Exception:
                    return 0
            firms = _c("SELECT COUNT(*) FROM lpms_firms")
            clients = _c("SELECT COUNT(*) FROM lpms_clients")
            cases = _c("SELECT COUNT(*) FROM lpms_cases")
        finally:
            conn.close()
    except Exception:
        pass

    return jsonify({
        "totals": {
            "users": total_users,
            "blocked": statuses.get("blocked", 0),
            "suspended": statuses.get("suspended", 0),
            "firms": firms, "clients": clients, "cases": cases,
        },
        "new_users": {"last_7d": new_7d, "last_30d": new_30d},
        "active_users": {"last_7d": active_7d, "last_30d": active_30d},
        "plan_distribution": plans,
        "status_distribution": statuses,
        "signups_30d": series,
        "generated_at": _iso(now),
    }), 200


# ── admin audit feed ─────────────────────────────────────────────────────────
@admin_bp.route("/api/admin/audit", methods=["GET"])
@admin_required
def admin_audit():
    from models.audit_event import AuditEvent
    try:
        limit = min(500, max(1, int(request.args.get("limit", 100))))
    except Exception:
        limit = 100
    rows = (AuditEvent.query
            .filter(AuditEvent.action.like("admin_%"))
            .order_by(AuditEvent.id.desc()).limit(limit).all())
    # Resolve actor emails in one pass.
    actor_ids = {r.user_id for r in rows if r.user_id}
    actors = {}
    if actor_ids:
        for u in User.query.filter(User.id.in_(actor_ids)).all():
            actors[u.id] = u.email
    out = [{
        "id": r.id,
        "action": r.action,
        "detail": r.detail or "",
        "actor_id": r.user_id,
        "actor_email": actors.get(r.user_id),
        "target_type": getattr(r, "target_type", None),
        "target_id": getattr(r, "target_id", None),
        "ip": r.ip or "",
        "at": (r.at.isoformat() + "Z") if r.at else "",
    } for r in rows]
    return jsonify({"events": out, "count": len(out)}), 200


@admin_bp.route("/api/admin/ai-usage", methods=["GET"])
@admin_required
def admin_ai_usage():
    """AI gateway telemetry for operators: cost + token aggregates from ai_events
    (per-call metering). Read-only; metadata only (no prompt/response text)."""
    try:
        days = int(request.args.get("days", 30))
    except (TypeError, ValueError):
        days = 30
    days = max(1, min(days, 365))
    from utils import ai_events
    return jsonify(ai_events.usage_summary(days=days)), 200
