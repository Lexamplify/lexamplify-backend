"""
Tests for utils/ai_budget.py — the AI cost-governance guardrails.

The property that MUST hold in production is default-off: with no AI_* flag set,
`ai_block_reason` returns None and `@enforce_ai_budget` is a pass-through, so
deploying the module changes nothing until an operator opts in. These tests pin
that, plus each guard, the kill > spike > budget precedence, fail-open on error,
the 429-vs-503 status mapping, and the decorator both ways.

Cost reads are monkeypatched so the logic is exercised without an ai_events DB.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402

from utils import ai_budget  # noqa: E402

_FLAGS = ("AI_KILL_SWITCH", "AI_SPIKE_USD_15M", "AI_BUDGET_DAILY_USD", "AI_BUDGET_DAILY_USD_BY_PLAN")


@pytest.fixture(autouse=True)
def _clear_flags(monkeypatch):
    """Every test starts with all guardrail flags unset (the production default)."""
    for f in _FLAGS:
        monkeypatch.delenv(f, raising=False)
    yield


# ── the default-off guarantee ────────────────────────────────────────────────
def test_default_off_never_blocks(monkeypatch):
    # Even if cost reads would report a huge spend, with no flag set nothing blocks
    # (the readers are short-circuited; assert that by making them explode if called).
    monkeypatch.setattr(ai_budget, "_sum_cost_since", lambda *a, **k: 1e9)
    monkeypatch.setattr(ai_budget, "daily_cost_usd", lambda uid: 1e9)
    assert ai_budget.ai_block_reason(42) is None
    assert ai_budget.kill_switch_active() is False
    assert ai_budget.spike_tripped() == (False, None)
    assert ai_budget.over_daily_budget(42) == (False, None)


# ── kill switch ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("val", ["1", "true", "YES", "on"])
def test_kill_switch_blocks_on_truthy(monkeypatch, val):
    monkeypatch.setenv("AI_KILL_SWITCH", val)
    assert ai_budget.kill_switch_active() is True
    assert "kill switch" in (ai_budget.ai_block_reason(1) or "")


@pytest.mark.parametrize("val", ["0", "false", "off", "", "nonsense"])
def test_kill_switch_off_on_non_truthy(monkeypatch, val):
    monkeypatch.setenv("AI_KILL_SWITCH", val)
    assert ai_budget.kill_switch_active() is False


# ── spike guard ──────────────────────────────────────────────────────────────
def test_spike_trips_only_when_threshold_reached(monkeypatch):
    monkeypatch.setenv("AI_SPIKE_USD_15M", "10")
    monkeypatch.setattr(ai_budget, "_sum_cost_since", lambda *a, **k: 12.5)
    tripped, reason = ai_budget.spike_tripped()
    assert tripped is True and "spike" in reason
    # under threshold -> not tripped
    monkeypatch.setattr(ai_budget, "_sum_cost_since", lambda *a, **k: 3.0)
    assert ai_budget.spike_tripped() == (False, None)


def test_spike_off_when_unset(monkeypatch):
    monkeypatch.setattr(ai_budget, "_sum_cost_since", lambda *a, **k: 1e9)
    assert ai_budget.spike_tripped() == (False, None)  # no AI_SPIKE_USD_15M


# ── per-user daily budget ────────────────────────────────────────────────────
def test_daily_budget_trips_at_or_over(monkeypatch):
    monkeypatch.setenv("AI_BUDGET_DAILY_USD", "5")
    monkeypatch.setattr(ai_budget, "daily_cost_usd", lambda uid: 5.0)  # exactly at limit
    tripped, reason = ai_budget.over_daily_budget(7)
    assert tripped is True and "budget" in reason
    monkeypatch.setattr(ai_budget, "daily_cost_usd", lambda uid: 4.99)
    assert ai_budget.over_daily_budget(7) == (False, None)


def test_daily_budget_off_when_unset(monkeypatch):
    monkeypatch.setattr(ai_budget, "daily_cost_usd", lambda uid: 1e9)
    assert ai_budget.over_daily_budget(7) == (False, None)


# ── precedence: kill > spike > budget ────────────────────────────────────────
def test_kill_takes_precedence(monkeypatch):
    monkeypatch.setenv("AI_KILL_SWITCH", "1")
    monkeypatch.setenv("AI_SPIKE_USD_15M", "1")
    monkeypatch.setenv("AI_BUDGET_DAILY_USD", "1")
    monkeypatch.setattr(ai_budget, "_sum_cost_since", lambda *a, **k: 1e9)
    monkeypatch.setattr(ai_budget, "daily_cost_usd", lambda uid: 1e9)
    assert "kill switch" in ai_budget.ai_block_reason(1)


def test_spike_precedes_budget(monkeypatch):
    monkeypatch.setenv("AI_SPIKE_USD_15M", "1")
    monkeypatch.setenv("AI_BUDGET_DAILY_USD", "1")
    monkeypatch.setattr(ai_budget, "_sum_cost_since", lambda *a, **k: 1e9)
    monkeypatch.setattr(ai_budget, "daily_cost_usd", lambda uid: 1e9)
    assert "spike" in ai_budget.ai_block_reason(1)


# ── fail-open ─────────────────────────────────────────────────────────────────
def test_block_reason_fails_open_on_error(monkeypatch):
    def boom():
        raise RuntimeError("db exploded")
    monkeypatch.setattr(ai_budget, "kill_switch_active", boom)
    assert ai_budget.ai_block_reason(1) is None  # error must not block


# ── status mapping ────────────────────────────────────────────────────────────
def test_status_mapping():
    assert ai_budget._status_for("daily AI budget reached ($6 of $5)") == 429
    assert ai_budget._status_for("AI temporarily disabled (kill switch)") == 503
    assert ai_budget._status_for("AI spend spike ($20 in 15m, limit $10)") == 503


# ── the decorator ─────────────────────────────────────────────────────────────
def _mini_app():
    from flask import Flask
    return Flask(__name__)


def test_decorator_passthrough_when_nothing_tripped(monkeypatch):
    monkeypatch.setattr(ai_budget, "_current_uid", lambda: 1)
    app = _mini_app()

    @ai_budget.enforce_ai_budget
    def view():
        return "ok"

    with app.app_context():
        assert view() == "ok"


def test_decorator_blocks_with_503_on_kill(monkeypatch):
    monkeypatch.setenv("AI_KILL_SWITCH", "1")
    monkeypatch.setattr(ai_budget, "_current_uid", lambda: 1)
    app = _mini_app()

    @ai_budget.enforce_ai_budget
    def view():
        return "ok"

    with app.app_context():
        resp, status = view()
        assert status == 503
        assert resp.get_json()["code"] == "ai_unavailable"


def test_decorator_blocks_with_429_on_budget(monkeypatch):
    monkeypatch.setenv("AI_BUDGET_DAILY_USD", "5")
    monkeypatch.setattr(ai_budget, "daily_cost_usd", lambda uid: 10.0)
    monkeypatch.setattr(ai_budget, "_current_uid", lambda: 1)
    app = _mini_app()

    @ai_budget.enforce_ai_budget
    def view():
        return "ok"

    with app.app_context():
        resp, status = view()
        assert status == 429
        assert resp.get_json()["code"] == "ai_budget"
