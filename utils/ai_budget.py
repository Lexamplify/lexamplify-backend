"""
utils/ai_budget.py — AI cost-governance guardrails (the metering "enforcement" leg).

Reads the per-call telemetry that utils/ai_events.py already collects in the
`ai_events` table (one row per LLM call: user_id / est_cost_usd / created_at)
and answers ONE question for a route: "should this AI request be blocked right
now?" — because of a global kill switch, a global cost spike, or a per-user
daily budget.

DEFAULT-OFF BY DESIGN
---------------------
Every control is driven by an env flag that is UNSET by default:
  * AI_KILL_SWITCH            — unset/false  => kill switch OFF
  * AI_SPIKE_USD_15M          — unset/0      => spike guard OFF
  * AI_BUDGET_DAILY_USD       — unset/0      => per-user daily budget OFF
  * AI_BUDGET_DAILY_USD_BY_PLAN — unset      => no per-plan override
With NO flags set, `ai_block_reason()` ALWAYS returns None, so importing this
module and stacking `@enforce_ai_budget` on a route changes NOTHING in
production until an operator opts in by setting a flag. Deploying it is inert.

CONTRACT (mirrors utils/ai_events.py)
-------------------------------------
* Read-only + metadata-only. Never reads prompt/response text; only SUM/created_at.
* Best-effort. Every DB read is wrapped; any error fails OPEN (cost treated as
  0.0, guard not tripped) so a metering hiccup can never 500 or wrongly block a
  legitimate AI request. The one thing that CAN block is an explicitly-set flag.
* Reuses the same shimmed connection the ai_events rows live on
  (utils.access._conn), so it hits Postgres via pg_compat in prod, sqlite in tests.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from functools import wraps
from typing import Optional, Tuple

import utils.access as _access

# HTTP codes used when a guard trips.
_HTTP_BUDGET = 429   # per-user daily budget exhausted (client-attributable)
_HTTP_HALT = 503     # kill switch or global spike (service-wide halt)
_HTTP_CREDITS = 402  # firm credit allocation exhausted (payment-required)

_TRUTHY = {"1", "true", "yes", "on"}


# ── env helpers ───────────────────────────────────────────────────────────────
def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _env_float(name: str) -> float:
    """Parse env `name` as a float; 0.0 on unset/blank/garbage (=> OFF)."""
    raw = _env(name)
    if not raw:
        return 0.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


# ── kill switch ─────────────────────────────────────────────────────────────
def kill_switch_active() -> bool:
    """True only when env AI_KILL_SWITCH is an explicit truthy value. Default OFF."""
    return _env("AI_KILL_SWITCH").lower() in _TRUTHY


# ── cost reads (best-effort; fail-open to 0.0) ────────────────────────────────
def _sum_cost_since(cutoff_iso: str, user_id=None) -> float:
    """SUM(est_cost_usd) from ai_events since `cutoff_iso` (UTC ISO string),
    optionally scoped to one user. Any error -> 0.0 (fail open)."""
    try:
        conn = _access._conn()
        try:
            if user_id is None:
                row = conn.execute(
                    "SELECT COALESCE(SUM(est_cost_usd), 0) FROM ai_events "
                    "WHERE created_at >= ?",
                    (cutoff_iso,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COALESCE(SUM(est_cost_usd), 0) FROM ai_events "
                    "WHERE user_id = ? AND created_at >= ?",
                    (int(user_id), cutoff_iso),
                ).fetchone()
            return float(row[0] or 0.0) if row else 0.0
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[ai_budget] cost read failed: {exc}")
        return 0.0


def daily_cost_usd(user_id) -> float:
    """This user's total est_cost_usd since UTC midnight today. 0.0 on any error.

    Uses the ix_ai_events_user_created (user_id, created_at) index on ai_events.
    """
    if user_id is None:
        return 0.0
    midnight = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    return _sum_cost_since(midnight.isoformat(), user_id=int(user_id))


# ── per-plan budget resolution (best-effort) ──────────────────────────────────
def _plan_budget_for(user_id) -> Optional[float]:
    """Per-plan daily budget (USD) for this user from AI_BUDGET_DAILY_USD_BY_PLAN
    (JSON plan->usd), or None when the map is unset / unparsable / the plan is
    not resolvable / the plan has no entry. Best-effort; never raises."""
    raw = _env("AI_BUDGET_DAILY_USD_BY_PLAN")
    if not raw or user_id is None:
        return None
    try:
        import json
        table = json.loads(raw)
        if not isinstance(table, dict):
            return None
    except Exception:
        return None
    try:
        from utils.plan_gate import current_plan
        plan = current_plan(int(user_id))
    except Exception:
        return None
    if plan is None or plan not in table:
        return None
    try:
        val = float(table[plan])
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def _effective_daily_budget(user_id) -> float:
    """The daily budget (USD) in force for this user: the per-plan value when a
    usable one resolves, else the flat AI_BUDGET_DAILY_USD. 0.0 => unlimited/OFF."""
    plan_budget = _plan_budget_for(user_id)
    if plan_budget is not None:
        return plan_budget
    return _env_float("AI_BUDGET_DAILY_USD")


def over_daily_budget(user_id) -> Tuple[bool, Optional[str]]:
    """(tripped, reason). Tripped only when a positive daily budget is configured
    (per-plan or flat) AND this user's spend since UTC midnight has reached it.
    Budget unset/0 => unlimited => always (False, None)."""
    budget = _effective_daily_budget(user_id)
    if budget <= 0:
        return (False, None)
    spent = daily_cost_usd(user_id)
    if spent >= budget:
        return (True, f"daily AI budget reached (${spent:.4f} of ${budget:.2f})")
    return (False, None)


# ── global spike guard ────────────────────────────────────────────────────────
def spike_tripped() -> Tuple[bool, Optional[str]]:
    """(tripped, reason). Tripped only when AI_SPIKE_USD_15M is set to a positive
    value AND total est_cost_usd across ALL users in the last 15 minutes has
    reached it. Unset/0 => always (False, None)."""
    threshold = _env_float("AI_SPIKE_USD_15M")
    if threshold <= 0:
        return (False, None)
    cutoff = (datetime.utcnow() - timedelta(minutes=15)).isoformat()
    spent = _sum_cost_since(cutoff, user_id=None)
    if spent >= threshold:
        return (True, f"AI spend spike (${spent:.4f} in 15m, limit ${threshold:.2f})")
    return (False, None)


# ── combined decision ─────────────────────────────────────────────────────────
def ai_block_reason(user_id) -> Optional[str]:
    """None when nothing should block this AI request, else a short reason string.

    Order of precedence: kill switch > global spike > per-user daily budget.
    With NO flags set every branch is OFF, so this ALWAYS returns None — the
    default-off guarantee. Never raises.
    """
    try:
        if kill_switch_active():
            return "AI temporarily disabled (kill switch)"
        tripped, reason = spike_tripped()
        if tripped:
            return reason
        tripped, reason = over_daily_budget(user_id)
        if tripped:
            return reason
        # Firm credit allocation (utils/ai_credits.py), lowest precedence. Its own
        # CREDITS_ENABLED/CREDITS_ENFORCE flags make it a no-op until flipped, and
        # it fails open; this one hook gives every @enforce_ai_budget route credit
        # enforcement with no further wiring.
        try:
            from utils import ai_credits
            credit_reason = ai_credits.block_reason(user_id)
            if credit_reason:
                return credit_reason
        except Exception:
            pass
    except Exception as exc:  # noqa: BLE001 — fail open: a guard error must not block.
        print(f"[ai_budget] ai_block_reason failed open: {exc}")
        return None
    return None


def _status_for(reason: str) -> int:
    """402 for a firm credit block; 429 for a per-user budget block; 503 for a
    service-wide halt (kill/spike)."""
    if reason and reason.startswith("AI credit allocation"):
        return _HTTP_CREDITS
    return _HTTP_BUDGET if reason and reason.startswith("daily AI budget") else _HTTP_HALT


def _current_uid():
    try:
        from utils.tenancy import current_uid
        return current_uid()
    except Exception:
        return None


def ai_guard():
    """Helper for routes that prefer an explicit early-return over a decorator.

    Returns a Flask (response, status) tuple when the current caller's AI
    request must be blocked, or None to proceed. Usage:

        blocked = ai_guard()
        if blocked:
            return blocked
        ... do the AI work ...

    Never raises.
    """
    try:
        reason = ai_block_reason(_current_uid())
    except Exception:
        reason = None
    if not reason:
        return None
    try:
        from flask import jsonify
        status = _status_for(reason)
        _code = {
            _HTTP_CREDITS: "ai_credits",
            _HTTP_BUDGET: "ai_budget",
        }.get(status, "ai_unavailable")
        body = {
            "error": True,
            "code": _code,
            "message": reason,
        }
        if status == _HTTP_HALT:
            body["retry_after"] = 900  # advisory: spike window / operator action
        return jsonify(body), status
    except Exception:
        # If we cannot even build a response, fail open rather than 500.
        return None


def enforce_ai_budget(fn):
    """Decorator: block the request with 429 (budget) / 503 (kill or spike) when
    a guard is tripped, else pass through unchanged. A NO-OP when no flag is set.

    Place it BELOW @jwt_required() (so the caller's identity is resolvable via
    utils.tenancy.current_uid). Safe to stack on existing routes — when nothing
    is tripped it simply calls the wrapped view.
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        blocked = ai_guard()
        if blocked is not None:
            return blocked
        return fn(*args, **kwargs)
    return wrapper


__all__ = [
    "kill_switch_active",
    "daily_cost_usd",
    "over_daily_budget",
    "spike_tripped",
    "ai_block_reason",
    "ai_guard",
    "enforce_ai_budget",
]
