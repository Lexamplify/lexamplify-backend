"""
utils/plan_gate.py — request-time plan enforcement helpers for routes.

Ties together: the tier limits (utils.plan_limits), usage metering
(utils.usage), live row counts (lpms_* via utils.access._conn), and a standard
402 response. Routes call one of the `gate_*` helpers before a gate-able action;
each returns None when allowed, or a ready-to-return (response, 402) tuple when
the plan's limit is hit.

Enforcement is OFF unless PLAN_ENFORCEMENT is truthy (see utils.plan_limits),
so every gate is a pass-through until the founder reviews the limits and flips
the flag. Usage is still recorded while off, so the Billing page shows real
numbers before enforcement goes live.
"""
from __future__ import annotations

from flask import jsonify
from flask_jwt_extended import get_jwt_identity

import utils.access as _access
import utils.plan_limits as PL
import utils.usage as usage


# ── plan resolution ──────────────────────────────────────────────────────────
def current_plan(uid=None) -> str:
    """The signed-in user's own plan (defaults to free on any failure)."""
    try:
        from models.user import User
        uid = uid if uid is not None else int(get_jwt_identity())
        u = User.query.get(int(uid))
        return PL.normalize_plan(getattr(u, "plan", "free")) if u else "free"
    except Exception:
        return "free"


def firm_governing_plan(firm_id) -> str:
    """Firm-scoped resources are governed by the firm OWNER's plan."""
    try:
        conn = _access._conn()
        try:
            row = conn.execute(
                "SELECT owner_user_id FROM lpms_firms WHERE id = ?", (int(firm_id),)
            ).fetchone()
        finally:
            conn.close()
        if row and row[0]:
            return current_plan(int(row[0]))
    except Exception:
        pass
    return "free"


# ── counts ───────────────────────────────────────────────────────────────────
def _count_firm(table: str, firm_id, extra_sql: str = "") -> int:
    try:
        conn = _access._conn()
        try:
            row = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE firm_id = ? {extra_sql}",
                (int(firm_id),),
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()
    except Exception:
        return 0


# ── response ─────────────────────────────────────────────────────────────────
def _blocked(result: dict):
    """A 402 Payment Required carrying the structured limit info the frontend
    uses to raise the upgrade prompt."""
    return jsonify({
        "error": True,
        "code": "plan_limit",
        "message": result.get("message"),
        "plan_limit": result,
    }), 402


# ── gates (return None if allowed, else (resp, 402)) ─────────────────────────
def firm_count_result(firm_id, feature: str, table: str, extra_sql: str = "") -> dict:
    """The raw check_limit result for a firm-scoped create — for callers (LPMS
    routes) that raise their own error (e.g. ApiError) instead of returning a
    Flask response."""
    plan = firm_governing_plan(firm_id)
    count = _count_firm(table, firm_id, extra_sql)
    return PL.check_limit(plan, feature, count)


def gate_firm_count(firm_id, feature: str, table: str, extra_sql: str = ""):
    """Gate a firm-scoped create (matters, clients, members) by row count."""
    res = firm_count_result(firm_id, feature, table, extra_sql)
    return None if res["allowed"] else _blocked(res)


def gate_ai(uid=None, kind: str = "ai_action"):
    """Gate a metered AI action against the rolling monthly quota, then record
    it. Records only when allowed (or when enforcement is off, so usage still
    accrues for display). Returns None if allowed, else (resp, 402)."""
    try:
        uid = uid if uid is not None else int(get_jwt_identity())
    except Exception:
        uid = None
    plan = current_plan(uid)
    used = usage.count_since(uid, "ai_action", days=30)
    res = PL.check_limit(plan, "ai_actions_month", used)
    if not res["allowed"]:
        return _blocked(res)
    usage.record(uid, "ai_action")
    return None


def usage_snapshot(uid=None) -> dict:
    """Plan + current usage for the Billing/Settings page."""
    try:
        uid = uid if uid is not None else int(get_jwt_identity())
    except Exception:
        uid = None
    plan = current_plan(uid)
    summary = PL.plan_summary(plan)
    summary["usage"] = {"ai_actions_month": usage.count_since(uid, "ai_action", days=30)}
    return summary
