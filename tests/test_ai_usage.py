"""
Tests for utils/ai_usage.py — the three-level (org / team / member) aggregation
over ai_events, scoped to one firm's org model.

Pins: firm scoping (only active members of the firm count, so ORG == sum of
members), by-model / by-day breakdowns, the team overlap (a member on two teams
counted under each) + the "(No team)" bucket, and zero-fill for idle members.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402

from utils import ai_events, ai_usage  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(str(tmp_path / "usage.db"))
    c.row_factory = sqlite3.Row
    c.executescript(ai_events._DDL + ";")
    c.executescript(
        "CREATE TABLE lpms_members (id INTEGER PRIMARY KEY, firm_id INTEGER, user_id INTEGER, role TEXT, name TEXT, active INTEGER DEFAULT 1);"
        "CREATE TABLE teams (id INTEGER PRIMARY KEY, name TEXT, owner_user_id INTEGER);"
        "CREATE TABLE team_memberships (id INTEGER PRIMARY KEY, team_id INTEGER, user_id INTEGER);"
    )
    # Firm 7: senior Asha (uid 42), junior Ravi (uid 43), idle staff Mo (uid 44).
    # Firm 9: outsider Zed (uid 90) — must never leak into firm 7's numbers.
    c.executescript(
        "INSERT INTO lpms_members (id,firm_id,user_id,role,name,active) VALUES "
        "(1,7,42,'senior','Asha',1),(2,7,43,'junior','Ravi',1),(3,7,44,'staff','Mo',1),(4,9,90,'senior','Zed',1);"
        "INSERT INTO teams (id,name,owner_user_id) VALUES (1,'Litigation',42),(2,'Corporate',42);"
        # Asha is on BOTH teams (overlap); Ravi on Litigation; Mo on none.
        "INSERT INTO team_memberships (id,team_id,user_id) VALUES (1,1,42),(2,2,42),(3,1,43);"
    )

    def ev(uid, model, tokens, cost, day="2026-12-05"):
        c.execute(
            "INSERT INTO ai_events (created_at,user_id,feature,provider,model,prompt_tokens,completion_tokens,total_tokens,est_cost_usd,latency_ms,outcome) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"{day}T10:00:00", uid, "chat", "groq", model, 0, 0, tokens, cost, 100, "ok"),
        )

    ev(42, "gpt-oss-120b", 1000, 0.10, "2026-12-05")
    ev(42, "gpt-oss-20b", 500, 0.02, "2026-12-04")
    ev(43, "gpt-oss-120b", 2000, 0.20, "2026-12-05")
    ev(90, "gpt-oss-120b", 9999, 9.99, "2026-12-05")  # firm 9 — must be excluded
    c.commit()
    return c


def test_org_totals_scoped_to_firm(conn):
    out = ai_usage.org_usage(conn, 7, days=3650)
    t = out["totals"]
    # Asha 1000+500, Ravi 2000 = 3500 tokens, 3 calls, cost 0.32. Zed excluded.
    assert t["calls"] == 3
    assert t["total_tokens"] == 3500
    assert t["est_cost_usd"] == pytest.approx(0.32)


def test_org_by_model_and_by_day(conn):
    out = ai_usage.org_usage(conn, 7, days=3650)
    models = {m["model"]: m for m in out["by_model"]}
    assert models["gpt-oss-120b"]["total_tokens"] == 3000  # Asha 1000 + Ravi 2000
    assert models["gpt-oss-20b"]["total_tokens"] == 500
    days = {d["day"]: d for d in out["by_day"]}
    assert days["2026-12-05"]["calls"] == 2
    assert days["2026-12-04"]["calls"] == 1


def test_member_usage_zero_fills_and_sums_to_org(conn):
    out = ai_usage.member_usage(conn, 7, days=3650)
    by = {m["name"]: m for m in out["members"]}
    assert set(by) == {"Asha", "Ravi", "Mo"}       # firm 7 only, Zed absent
    assert by["Asha"]["total_tokens"] == 1500
    assert by["Ravi"]["total_tokens"] == 2000
    assert by["Mo"]["total_tokens"] == 0 and by["Mo"]["calls"] == 0  # idle, zero-filled
    # ORG == sum of members (the scoping-consistency guarantee)
    assert sum(m["total_tokens"] for m in out["members"]) == 3500


def test_team_usage_overlap_and_no_team_bucket(conn):
    out = ai_usage.team_usage(conn, 7, days=3650)
    assert out["overlaps"] is True
    by = {t["team_name"]: t for t in out["teams"]}
    # Litigation = Asha(1500) + Ravi(2000) = 3500; Corporate = Asha(1500).
    assert by["Litigation"]["total_tokens"] == 3500
    assert by["Corporate"]["total_tokens"] == 1500
    assert by["Litigation"]["members"] == 2
    # Mo has events? No — Mo is idle, so there is no "(No team)" row for Mo.
    # Nobody with events is teamless here, so "(No team)" should be absent.
    assert "(No team)" not in by


def test_no_team_bucket_appears_for_teamless_activity(conn):
    # give idle Mo (uid 44, no team) some usage -> it lands in "(No team)"
    conn.execute(
        "INSERT INTO ai_events (created_at,user_id,feature,provider,model,prompt_tokens,completion_tokens,total_tokens,est_cost_usd,latency_ms,outcome) "
        "VALUES ('2026-12-05T10:00:00',44,'chat','groq','gpt-oss-20b',0,0,300,0.01,100,'ok')")
    conn.commit()
    out = ai_usage.team_usage(conn, 7, days=3650)
    by = {t["team_name"]: t for t in out["teams"]}
    assert by["(No team)"]["total_tokens"] == 300
