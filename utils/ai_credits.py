"""
utils/ai_credits.py -- firm-scoped AI credit ledger (the "credit system" leg).

Sits ON TOP of the per-call metering spine (utils/ai_events.py). Every metered
LLM call already writes one `ai_events` row; this module mirrors each call as a
signed `consume` row in a soft, auditable ledger (`ai_credit_ledger`) and answers
one question for a route: "is this firm out of credits?".

PRIVACY (mirrors utils/ai_events.py): METADATA ONLY. The ledger stores token
counts and a signed credit delta per call -- never prompt/response text or any
document content.

TWO FLAGS, two jobs (mirrors AI_EVENTS_ENABLED / ACCESS_ENFORCE precedent):
  * CREDITS_ENABLED  (default ON)  -- gates ledger writes/reads. OFF => no rows,
    no balance, block_reason() always None. The ledger is a NEW side table, so
    writing to it changes no existing behaviour; default-on lets usage accrue.
  * CREDITS_ENFORCE  (default OFF) -- gates the actual block. OFF => a firm past
    its allocation is NOT blocked; a `credits_would_block[OBSERVE]` line is
    logged instead so the real-world block list can be watched first. ON =>
    block_reason() returns a reason when the balance is exhausted.
So shipping is a no-op on the request path until CREDITS_ENFORCE=1.

CONTRACT (mirrors utils/ai_events.py / utils/ai_budget.py):
  * Best-effort. record_consumption NEVER raises into the caller.
  * block_reason FAILS OPEN: any error => None (a credit-ledger hiccup must never
    500 or wrongly block a legitimate AI request).
  * Reuses the same shimmed connection ai_events rows live on
    (utils.access._conn), so it hits Postgres via pg_compat in prod, sqlite in
    tests, and the SAME physical store as lpms_members (so firm lookup is a
    direct query).
"""
from __future__ import annotations

import os
from datetime import datetime

import utils.access as _access

_TRUTHY = {"1", "true", "yes", "on"}

# Default free-trial allocation (credits) seeded once per firm that has never
# been allocated. 1000 credits == 1,000,000 tokens at the default decrement rate.
DEFAULT_FREE_TRIAL = 1000.0

_DDL = (
    "CREATE TABLE IF NOT EXISTS ai_credit_ledger ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  firm_id INTEGER NOT NULL,"
    "  created_at TEXT NOT NULL,"
    "  kind TEXT NOT NULL,"
    "  credits REAL NOT NULL,"
    "  reason TEXT,"
    "  ai_event_id INTEGER,"
    "  model TEXT,"
    "  tokens INTEGER"
    ")"
)
_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_ai_credit_firm ON ai_credit_ledger(firm_id)",
    "CREATE INDEX IF NOT EXISTS ix_ai_credit_firm_created ON ai_credit_ledger(firm_id, created_at)",
)


# ── flags ─────────────────────────────────────────────────────────────────────
def enabled() -> bool:
    """CREDITS_ENABLED, default ON. OFF => the whole subsystem is inert."""
    return (os.getenv("CREDITS_ENABLED") or "1").strip().lower() not in ("0", "false", "no", "off")


def enforcing() -> bool:
    """CREDITS_ENFORCE, default OFF. OFF => observe-only (log would-be-blocks)."""
    return (os.getenv("CREDITS_ENFORCE") or "").strip().lower() in _TRUTHY


def free_trial_credits() -> float:
    raw = (os.getenv("CREDITS_FREE_TRIAL") or "").strip()
    if not raw:
        return DEFAULT_FREE_TRIAL
    try:
        val = float(raw)
        return val if val >= 0 else DEFAULT_FREE_TRIAL
    except (TypeError, ValueError):
        return DEFAULT_FREE_TRIAL


# ── schema ──────────────────────────────────────────────────────────────────
def ensure_table() -> None:
    """Idempotent bootstrap; safe to call lazily. Best-effort."""
    try:
        conn = _access._conn()
        try:
            conn.execute(_DDL)
            for ix in _INDEXES:
                try:
                    conn.execute(ix)
                except Exception:
                    pass
            try:
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[ai_credits] ensure_table failed: {exc}")


def _now() -> str:
    return datetime.utcnow().isoformat()


# ── firm resolution ───────────────────────────────────────────────────────────
def firm_for_user(conn, user_id) -> int | None:
    """The firm this user is charged against: their active lpms_members row
    (current practice first, matching utils.lpms_store.member_for_user). None
    when the user belongs to no practice -- then there is no firm to charge.
    Best-effort; None on any error."""
    if user_id is None:
        return None
    try:
        # Prefer the user's "current" practice if lpms_current exists, else the
        # first active membership. Kept as a single resilient query that degrades
        # if lpms_current is absent (older DBs).
        try:
            r = conn.execute(
                "SELECT m.firm_id FROM lpms_members m "
                "LEFT JOIN lpms_current cur ON cur.user_id = m.user_id "
                "WHERE m.user_id = ? AND m.active = 1 "
                "ORDER BY CASE WHEN cur.member_id = m.id THEN 0 ELSE 1 END, m.id LIMIT 1",
                (int(user_id),),
            ).fetchone()
        except Exception:
            r = conn.execute(
                "SELECT firm_id FROM lpms_members WHERE user_id = ? AND active = 1 ORDER BY id LIMIT 1",
                (int(user_id),),
            ).fetchone()
        if not r:
            return None
        fid = r[0]
        return int(fid) if fid is not None else None
    except Exception:
        return None


# ── allocation / balance ───────────────────────────────────────────────────────
def _has_allocation(conn, firm_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ai_credit_ledger WHERE firm_id = ? AND kind = 'allocation' LIMIT 1",
        (int(firm_id),),
    ).fetchone()
    return row is not None


def ensure_trial_allocation(conn, firm_id: int) -> None:
    """Seed the one-time free-trial allocation row for a firm that has never been
    allocated. Idempotent: a firm with any allocation row is left untouched."""
    if firm_id is None:
        return
    if _has_allocation(conn, int(firm_id)):
        return
    amount = free_trial_credits()
    conn.execute(
        "INSERT INTO ai_credit_ledger (firm_id, created_at, kind, credits, reason, ai_event_id, model, tokens) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (int(firm_id), _now(), "allocation", float(amount), "free_trial", None, None, None),
    )


def balance(conn, firm_id: int) -> dict:
    """{allocation, consumed, balance, free_trial, enforcing} for a firm. Seeds
    the free-trial allocation lazily so a never-allocated firm reports its trial
    pool rather than zero. Best-effort shape; raises only to the caller's wrapper."""
    ensure_trial_allocation(conn, int(firm_id))
    row = conn.execute(
        "SELECT "
        " COALESCE(SUM(CASE WHEN credits > 0 THEN credits ELSE 0 END), 0), "
        " COALESCE(SUM(CASE WHEN credits < 0 THEN -credits ELSE 0 END), 0), "
        " COALESCE(SUM(credits), 0) "
        "FROM ai_credit_ledger WHERE firm_id = ?",
        (int(firm_id),),
    ).fetchone()
    allocation = round(float(row[0] or 0.0), 4) if row else 0.0
    consumed = round(float(row[1] or 0.0), 4) if row else 0.0
    bal = round(float(row[2] or 0.0), 4) if row else 0.0
    return {
        "firm_id": int(firm_id),
        "allocation": allocation,
        "consumed": consumed,
        "balance": bal,
        "free_trial": not _is_paid(conn, int(firm_id)),
        "enforcing": enforcing(),
    }


def _is_paid(conn, firm_id: int) -> bool:
    """A firm is 'paid' once it has an allocation row that is not the free-trial
    seed (a top-up or adjustment). Used only to label the balance payload."""
    row = conn.execute(
        "SELECT 1 FROM ai_credit_ledger WHERE firm_id = ? AND kind IN ('allocation','adjustment') "
        "AND COALESCE(reason,'') <> 'free_trial' LIMIT 1",
        (int(firm_id),),
    ).fetchone()
    return row is not None


# ── decrement hook (called from ai_events.record_ai_event) ─────────────────────
def record_consumption(
    *,
    user_id,
    model: str | None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    ai_event_id=None,
    firm_id=None,
) -> None:
    """Append one signed `consume` row mirroring a metered AI call. Best-effort;
    swallows all errors (an AI request must never fail because the ledger did).

    No-op when CREDITS_ENABLED is off, when no firm resolves for the user, or
    when the call consumed zero credits.
    """
    if not enabled():
        return
    try:
        from utils import model_config
        credits = model_config.credits_for(model, prompt_tokens, completion_tokens, total_tokens)
        if not credits or credits <= 0:
            return
        conn = _access._conn()
        try:
            fid = firm_id if firm_id is not None else firm_for_user(conn, user_id)
            if fid is None:
                return  # no firm to charge
            ensure_trial_allocation(conn, int(fid))
            tt = int(total_tokens or 0) or (int(prompt_tokens or 0) + int(completion_tokens or 0))
            conn.execute(
                "INSERT INTO ai_credit_ledger (firm_id, created_at, kind, credits, reason, ai_event_id, model, tokens) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    int(fid), _now(), "consume", -float(credits), "ai_call",
                    int(ai_event_id) if ai_event_id else None,
                    str(model)[:80] if model else None,
                    tt,
                ),
            )
            try:
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[ai_credits] record_consumption failed: {exc}")


# ── enforcement (observe-first) ─────────────────────────────────────────────────
def _log_would_block(firm_id, bal, enforced: bool):
    try:
        tag = "ENFORCED" if enforced else "OBSERVE"
        msg = f"credits_would_block[{tag}] firm={firm_id} balance={bal}"
        try:
            from flask import current_app
            current_app.logger.warning(msg)
        except Exception:
            print(f"[ai_credits] {msg}")
    except Exception:
        pass


def block_reason(user_id) -> str | None:
    """None when this user's firm may proceed, else a short reason string.

    FAILS OPEN: any error => None. When CREDITS_ENABLED is off, always None.
    When the balance is exhausted:
      * CREDITS_ENFORCE on  => return the reason (the caller blocks).
      * CREDITS_ENFORCE off => log `credits_would_block[OBSERVE]`, return None.
    """
    if not enabled():
        return None
    try:
        conn = _access._conn()
        try:
            fid = firm_for_user(conn, user_id)
            if fid is None:
                return None  # no firm => nothing to meter against
            b = balance(conn, int(fid))
            try:
                conn.commit()  # persist a lazily-seeded free-trial allocation
            except Exception:
                pass
        finally:
            conn.close()
        if b["balance"] > 0:
            return None
        enforced = enforcing()
        _log_would_block(fid, b["balance"], enforced)
        if enforced:
            return "AI credit allocation exhausted for your firm. Contact your administrator to add credits."
        return None
    except Exception as exc:  # noqa: BLE001 -- fail open: a guard error must not block.
        print(f"[ai_credits] block_reason failed open: {exc}")
        return None


__all__ = [
    "enabled",
    "enforcing",
    "ensure_table",
    "firm_for_user",
    "ensure_trial_allocation",
    "balance",
    "record_consumption",
    "block_reason",
]
