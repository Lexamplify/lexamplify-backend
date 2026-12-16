"""
utils/subscription_plans.py — LexAmplify's own subscription plan catalog + pricing.

The authoritative per-user plan lives on `User.plan` (free|pro|firm); this module
only describes the purchasable plans, their INR prices, and the mapping from a
checkout selection to the plan key that gets granted on success.

All prices are env-overridable (so the founder can tune without a deploy):
    PLAN_PRO_MONTHLY_INR, PLAN_PRO_ANNUAL_INR,
    PLAN_FIRM_MONTHLY_INR, PLAN_FIRM_ANNUAL_INR
The live ₹1 test uses PAYMENTS_TEST_AMOUNT_INR (default 1) and grants `pro`.
"""

import os


def _int_env(name, default):
    try:
        return int(float(os.getenv(name, "") or default))
    except Exception:
        return default


# Base catalog. Prices are PLACEHOLDERS — confirm/replace with real pricing.
def catalog() -> dict:
    return {
        "free": {
            "key": "free",
            "display": "Free",
            "tagline": "Get started",
            "monthly_inr": 0,
            "annual_inr": 0,
            "purchasable": False,
            "features": [
                "Limited AI drafting & research",
                "1 user",
                "Community support",
            ],
        },
        "pro": {
            "key": "pro",
            "display": "Pro",
            "tagline": "For solo advocates",
            "monthly_inr": _int_env("PLAN_PRO_MONTHLY_INR", 999),
            "annual_inr": _int_env("PLAN_PRO_ANNUAL_INR", 9990),
            "purchasable": True,
            "features": [
                "Unlimited AI drafting & research",
                "Contract analysis",
                "Matter & client management",
                "Email support",
            ],
        },
        "firm": {
            "key": "firm",
            "display": "Firm",
            "tagline": "For law firms & teams",
            "monthly_inr": _int_env("PLAN_FIRM_MONTHLY_INR", 2999),
            "annual_inr": _int_env("PLAN_FIRM_ANNUAL_INR", 29990),
            "purchasable": True,
            "features": [
                "Everything in Pro",
                "Team collaboration & roles",
                "Document vault & sharing",
                "Priority support",
            ],
        },
    }


# Valid billing periods -> number of months in the cycle.
PERIODS = {"monthly": 1, "annual": 12}


def get_plan(key: str) -> dict | None:
    return catalog().get((key or "").strip().lower())


def is_valid_period(period: str) -> bool:
    return (period or "").strip().lower() in PERIODS


def months_for(period: str) -> int:
    return PERIODS.get((period or "").strip().lower(), 1)


def price_for(plan_key: str, period: str) -> int | None:
    """INR price for a plan+period, or None if not purchasable/invalid."""
    plan = get_plan(plan_key)
    if not plan or not plan.get("purchasable") or not is_valid_period(period):
        return None
    return plan["annual_inr"] if period == "annual" else plan["monthly_inr"]


def public_plans() -> list[dict]:
    """Plans for the pricing / billing UI (ordered)."""
    cat = catalog()
    return [cat[k] for k in ("free", "pro", "firm") if k in cat]


# ── live ₹1 test ─────────────────────────────────────────────────────────────
def test_mode_amount() -> int:
    """The ₹ amount for the live smoke test (default 1)."""
    return _int_env("PAYMENTS_TEST_AMOUNT_INR", 1)


def test_grant_plan() -> str:
    """Plan granted when the ₹1 test succeeds."""
    return (os.getenv("PAYMENTS_TEST_PLAN", "pro") or "pro").strip().lower()


def resolve_checkout_amount(plan_key: str, period: str, *, test: bool = False) -> int | None:
    """
    The amount to charge for a checkout. In test mode, overrides to the ₹1 test
    amount (so the full SI flow can be exercised live for ₹1). Otherwise the real
    plan price.
    """
    if test:
        return test_mode_amount()
    return price_for(plan_key, period)
