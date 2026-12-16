"""
Tests for the AI credit ledger (utils/ai_credits.py) and its decrement hook in
utils/ai_events.record_ai_event.

Key properties pinned here:
  * one metered AI call writes an ai_events row AND a matching consume ledger row
    (the end-to-end "decrement" the brief asks for), decrementing a lazily-seeded
    free-trial allocation;
  * token->credit rule (model_config.credits_for) = total_tokens / 1000 by default;
  * CREDITS_ENABLED off  => no ledger rows (credit system inert);
  * AI_EVENTS_ENABLED off => no ai_events row AND no ledger row;
  * enforcement is OBSERVE-FIRST: block_reason is None until CREDITS_ENFORCE=1,
    and fails open on error.

The ai_events / ai_credit connections are monkeypatched to a throwaway sqlite DB
so the logic runs without the full app or a real ai_events store.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402

import utils.access as _access  # noqa: E402
from utils import ai_credits, ai_events, model_config  # noqa: E402

_FLAGS = ("CREDITS_ENABLED", "CREDITS_ENFORCE", "CREDITS_FREE_TRIAL",
          "CREDITS_TOKENS_PER_CREDIT", "AI_EVENTS_ENABLED")


def _make_db(tmp_path, with_member=True):
    path = str(tmp_path / "credits.db")
    conn = sqlite3.connect(path)
    conn.executescript(ai_events._DDL + ";" + ai_credits._DDL + ";")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS lpms_members ("
        " id INTEGER PRIMARY KEY, firm_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
        " role TEXT NOT NULL, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1)"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS lpms_current (user_id INTEGER PRIMARY KEY, member_id INTEGER NOT NULL)")
    if with_member:
        # user 42 is an active member of firm 7
        conn.execute("INSERT INTO lpms_members (id, firm_id, user_id, role, name, active) VALUES (1,7,42,'senior','Asha',1)")
    conn.commit()
    conn.close()
    return path


@pytest.fixture(autouse=True)
def _clean_flags(monkeypatch):
    for f in _FLAGS:
        monkeypatch.delenv(f, raising=False)
    yield


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = _make_db(tmp_path)

    def _conn():
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(_access, "_conn", _conn)
    return path


def _count(path, table):
    c = sqlite3.connect(path)
    try:
        return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        c.close()


# ── decrement rule ──────────────────────────────────────────────────────────
def test_credits_for_default_rule():
    assert model_config.credits_for("m", total_tokens=1000) == 1.0
    assert model_config.credits_for("m", total_tokens=2500) == 2.5
    assert model_config.credits_for("m", prompt_tokens=700, completion_tokens=300) == 1.0
    assert model_config.credits_for("m", total_tokens=0) == 0.0


def test_credits_for_configurable(monkeypatch):
    monkeypatch.setenv("CREDITS_TOKENS_PER_CREDIT", "500")
    assert model_config.credits_for("m", total_tokens=1000) == 2.0


# ── end-to-end: one AI call writes ai_events + decrements credits ─────────────
def test_record_ai_event_writes_event_and_decrements(db):
    ai_events.record_ai_event(
        feature="chat", provider="groq", model="openai/gpt-oss-120b",
        prompt_tokens=1500, completion_tokens=500, total_tokens=2000,
        user_id=42, outcome="ok",
    )
    assert _count(db, "ai_events") == 1
    # one free-trial allocation (seeded) + one consume row
    conn = sqlite3.connect(db)
    try:
        alloc = conn.execute("SELECT credits, reason FROM ai_credit_ledger WHERE kind='allocation'").fetchone()
        consume = conn.execute("SELECT credits, tokens, firm_id, reason FROM ai_credit_ledger WHERE kind='consume'").fetchone()
        bal = conn.execute("SELECT COALESCE(SUM(credits),0) FROM ai_credit_ledger WHERE firm_id=7").fetchone()[0]
    finally:
        conn.close()
    assert alloc[0] == ai_credits.DEFAULT_FREE_TRIAL and alloc[1] == "free_trial"
    assert consume[0] == -2.0 and consume[1] == 2000 and consume[2] == 7 and consume[3] == "ai_call"
    assert bal == ai_credits.DEFAULT_FREE_TRIAL - 2.0


def test_error_outcome_is_not_charged(db):
    ai_events.record_ai_event(feature="chat", provider=None, model="openai/gpt-oss-120b",
                              total_tokens=0, user_id=42, outcome="error")
    assert _count(db, "ai_events") == 1
    assert _count(db, "ai_credit_ledger") == 0  # no consume, no seed


def test_user_with_no_firm_is_not_charged(db):
    ai_events.record_ai_event(feature="chat", provider="groq", model="openai/gpt-oss-120b",
                              total_tokens=2000, user_id=999, outcome="ok")  # 999 is not a member
    assert _count(db, "ai_events") == 1
    assert _count(db, "ai_credit_ledger") == 0


# ── flags ────────────────────────────────────────────────────────────────────
def test_credits_enabled_off_writes_no_ledger(db, monkeypatch):
    monkeypatch.setenv("CREDITS_ENABLED", "0")
    ai_events.record_ai_event(feature="chat", provider="groq", model="openai/gpt-oss-120b",
                              total_tokens=2000, user_id=42, outcome="ok")
    assert _count(db, "ai_events") == 1          # metering still on
    assert _count(db, "ai_credit_ledger") == 0   # credits inert


def test_ai_events_off_writes_nothing(db, monkeypatch):
    monkeypatch.setenv("AI_EVENTS_ENABLED", "0")
    ai_events.record_ai_event(feature="chat", provider="groq", model="openai/gpt-oss-120b",
                              total_tokens=2000, user_id=42, outcome="ok")
    assert _count(db, "ai_events") == 0
    assert _count(db, "ai_credit_ledger") == 0


# ── balance + free-trial seed ──────────────────────────────────────────────────
def test_balance_seeds_free_trial(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        b = ai_credits.balance(conn, 7)
        conn.commit()
    finally:
        conn.close()
    assert b["allocation"] == ai_credits.DEFAULT_FREE_TRIAL
    assert b["balance"] == ai_credits.DEFAULT_FREE_TRIAL
    assert b["consumed"] == 0
    assert b["free_trial"] is True
    assert _count(db, "ai_credit_ledger") == 1  # seeded exactly once


def test_free_trial_amount_configurable(db, monkeypatch):
    monkeypatch.setenv("CREDITS_FREE_TRIAL", "50")
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        b = ai_credits.balance(conn, 7)
        conn.commit()
    finally:
        conn.close()
    assert b["allocation"] == 50.0


# ── enforcement: observe-first ─────────────────────────────────────────────────
def test_block_reason_none_when_balance_positive(db):
    assert ai_credits.block_reason(42) is None  # fresh firm has full trial


def _exhaust(db):
    # consume more than the trial allocation so balance <= 0
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO ai_credit_ledger (firm_id, created_at, kind, credits, reason) VALUES (7,'2026-01-01T00:00:00','allocation',10,'free_trial')")
    conn.execute(
        "INSERT INTO ai_credit_ledger (firm_id, created_at, kind, credits, reason) VALUES (7,'2026-01-02T00:00:00','consume',-10,'ai_call')")
    conn.commit()
    conn.close()


def test_exhausted_observe_mode_does_not_block(db):
    _exhaust(db)
    # CREDITS_ENFORCE unset => observe-only => None even though balance is 0
    assert ai_credits.block_reason(42) is None


def test_exhausted_enforce_mode_blocks(db, monkeypatch):
    _exhaust(db)
    monkeypatch.setenv("CREDITS_ENFORCE", "1")
    reason = ai_credits.block_reason(42)
    assert reason and "credit" in reason.lower()


def test_block_reason_disabled_is_none(db, monkeypatch):
    _exhaust(db)
    monkeypatch.setenv("CREDITS_ENFORCE", "1")
    monkeypatch.setenv("CREDITS_ENABLED", "0")
    assert ai_credits.block_reason(42) is None


def test_block_reason_fails_open_on_error(monkeypatch):
    monkeypatch.setenv("CREDITS_ENFORCE", "1")

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(_access, "_conn", boom)
    assert ai_credits.block_reason(42) is None  # error must not block
