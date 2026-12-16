"""
utils/plan_limits.py — LexAmplify plan tiers and entitlement checks.

Plans (free | pro | firm) are assigned by admins (see routes/admin_routes.py).
This module turns a plan into concrete limits and offers one helper,
`check_limit(...)`, that routes call before a gate-able action.

IMPORTANT — SHIPS INERT:
    Enforcement is OFF unless the environment sets PLAN_ENFORCEMENT to a truthy
    value (1/on/true/yes). While off, check_limit() always allows, so deploying
    this code changes NO behaviour. That's deliberate: every existing user is on
    `free`, so turning tight limits on blindly would lock real accounts out.
    Review LIMITS below, set each tier's numbers, THEN flip the flag on the box
    (PLAN_ENFORCEMENT=on in /etc/lexamplify/backend.env + restart).

Editing the limits is the only business decision here — everything else is
mechanism. A value of None means "unlimited".
"""
from __future__ import annotations

import os

VALID_PLANS = ("free", "pro", "firm")

# ── The one place to tune the product's limits ───────────────────────────────
# Keys are "feature" names used by callers. None = unlimited.
# `*_total` limits count existing rows (e.g. active matters right now).
# `ai_actions_month` is a rolling 30-day count of AI calls (drafting, contract
# analysis, research, assistant) — metered centrally.
#
# These are SENSIBLE STARTING DEFAULTS, not prices the founder has set. Adjust.
LIMITS: dict[str, dict[str, int | None]] = {
    "free": {
        "matters_total":    5,
        "clients_total":    10,
        "members_total":    1,     # just you
        "documents_total":  50,
        "ai_actions_month": 20,
    },
    "pro": {
        "matters_total":    None,
        "clients_total":    None,
        "members_total":    3,
        "documents_total":  1000,
        "ai_actions_month": 300,
    },
    "firm": {
        "matters_total":    None,
        "clients_total":    None,
        "members_total":    None,
        "documents_total":  None,
        "ai_actions_month": None,
    },
}

# Human-facing copy for upgrade prompts, keyed by feature.
FEATURE_LABEL = {
    "matters_total":    "active matters",
    "clients_total":    "clients",
    "members_total":    "team members",
    "documents_total":  "documents",
    "ai_actions_month": "AI actions this month",
}

# Where the user is sent to upgrade (frontend route).
UPGRADE_URL = "/settings/billing"


def enforcement_on() -> bool:
    return os.getenv("PLAN_ENFORCEMENT", "").strip().lower() in ("1", "on", "true", "yes")


def normalize_plan(plan: str | None) -> str:
    p = (plan or "free").strip().lower()
    return p if p in VALID_PLANS else "free"


def limit_for(plan: str | None, feature: str) -> int | None:
    """The numeric cap for a feature on a plan (None = unlimited)."""
    return LIMITS.get(normalize_plan(plan), LIMITS["free"]).get(feature)


def check_limit(plan: str | None, feature: str, current_count: int) -> dict:
    """Decide whether one more of `feature` is allowed on `plan`.

    Returns {"allowed": bool, "limit": int|None, "current": int,
             "feature": str, "plan": str, "message": str|None, "upgrade_url": str}.
    When enforcement is off, always allowed (limit reported for display only).
    `current_count` is the number that already exists (so the (count+1)-th is
    being attempted).
    """
    plan = normalize_plan(plan)
    limit = limit_for(plan, feature)
    label = FEATURE_LABEL.get(feature, feature)

    base = {
        "feature": feature, "plan": plan, "limit": limit,
        "current": current_count, "upgrade_url": UPGRADE_URL,
    }

    if not enforcement_on():
        return {**base, "allowed": True, "message": None}
    if limit is None:  # unlimited
        return {**base, "allowed": True, "message": None}
    if current_count < limit:
        return {**base, "allowed": True, "message": None}

    nxt = "Pro" if plan == "free" else "Firm"
    return {
        **base, "allowed": False,
        "message": (f"You've reached your plan's limit of {limit} {label}. "
                    f"Upgrade to {nxt} to add more."),
    }


def plan_summary(plan: str | None) -> dict:
    """Full limit table for a plan — handy for a billing/settings page."""
    plan = normalize_plan(plan)
    return {
        "plan": plan,
        "enforcement": enforcement_on(),
        "limits": {k: LIMITS[plan].get(k) for k in FEATURE_LABEL},
        "labels": FEATURE_LABEL,
        "upgrade_url": UPGRADE_URL,
    }
