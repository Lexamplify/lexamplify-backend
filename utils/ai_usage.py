"""
utils/ai_usage.py -- three-level AI usage aggregation over the `ai_events`
metering table, scoped to one firm's org model (lpms_firms / lpms_members /
teams / team_memberships).

Read-only and METADATA ONLY: aggregates token COUNTS, estimated cost, call
counts and latency. Never reads prompt/response text or document content.

Every function takes an already-open connection (`conn`) and a `firm_id`, so the
SQL is unit-testable without HTTP. `ai_events`, `lpms_members`, `teams` and
`team_memberships` share the one physical store (instance/database.db; Postgres
via pg_compat in prod), so the joins are direct.

Scoping rule (consistent across all three levels, so totals reconcile): an event
counts toward firm F only when its `ai_events.user_id` is an **active member of
F** (`lpms_members.firm_id = F AND active = 1`). Consequences:
  * ORG total == sum of member totals.
  * TEAM totals may exceed the ORG total, because a member on several teams is
    counted under each (payload flags this with `overlaps: true`); members on no
    team fall in a synthetic "(No team)" bucket.

`created_at` is ISO-8601 TEXT, so the rolling-window cutoff is a text-vs-text
compare (ISO sorts chronologically) -- portable across sqlite and Postgres, and
never trips the Postgres "timestamp >= text" class. `substr(created_at,1,10)`
for day grouping works on both engines (same convention as
ai_events.usage_summary).
"""
from __future__ import annotations

from datetime import datetime, timedelta


def _cutoff(days: int) -> str:
    return (datetime.utcnow() - timedelta(days=int(days))).isoformat()


def _rows(conn, sql, params):
    return conn.execute(sql, params).fetchall()


def org_usage(conn, firm_id: int, days: int = 30) -> dict:
    """Whole-firm totals + by_model + by_day over the rolling window."""
    fid = int(firm_id)
    cutoff = _cutoff(days)
    # Scope: events by active members of this firm.
    base = (
        "FROM ai_events e JOIN lpms_members m "
        "ON m.user_id = e.user_id AND m.firm_id = ? AND m.active = 1 "
        "WHERE e.created_at >= ?"
    )
    out: dict = {"firm_id": fid, "days": int(days), "totals": {}, "by_model": [], "by_day": []}

    row = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(e.total_tokens),0), COALESCE(SUM(e.est_cost_usd),0), "
        "COALESCE(AVG(e.latency_ms),0) " + base,
        (fid, cutoff),
    ).fetchone()
    if row:
        out["totals"] = {
            "calls": int(row[0] or 0),
            "total_tokens": int(row[1] or 0),
            "est_cost_usd": round(float(row[2] or 0), 4),
            "avg_latency_ms": int(row[3] or 0),
        }

    out["by_model"] = [
        {"model": r[0], "calls": int(r[1] or 0), "total_tokens": int(r[2] or 0),
         "est_cost_usd": round(float(r[3] or 0), 4)}
        for r in _rows(
            conn,
            "SELECT e.model, COUNT(*), COALESCE(SUM(e.total_tokens),0), COALESCE(SUM(e.est_cost_usd),0) "
            + base + " GROUP BY e.model ORDER BY 3 DESC",
            (fid, cutoff),
        )
    ]
    out["by_day"] = [
        {"day": r[0], "calls": int(r[1] or 0), "total_tokens": int(r[2] or 0),
         "est_cost_usd": round(float(r[3] or 0), 4)}
        for r in _rows(
            conn,
            "SELECT substr(e.created_at,1,10) AS d, COUNT(*), COALESCE(SUM(e.total_tokens),0), "
            "COALESCE(SUM(e.est_cost_usd),0) " + base + " GROUP BY d ORDER BY d DESC",
            (fid, cutoff),
        )
    ]
    return out


def member_usage(conn, firm_id: int, days: int = 30) -> dict:
    """Per active-member totals for the firm. One row per member, zero-filled for
    members with no activity in the window."""
    fid = int(firm_id)
    cutoff = _cutoff(days)
    # LEFT JOIN so members with no events still appear (zeroed). The date filter
    # is in the JOIN condition, not WHERE, so it doesn't drop zero-activity rows.
    sql = (
        "SELECT m.id, m.user_id, m.name, m.role, "
        " COUNT(e.id), COALESCE(SUM(e.total_tokens),0), COALESCE(SUM(e.est_cost_usd),0) "
        "FROM lpms_members m "
        "LEFT JOIN ai_events e ON e.user_id = m.user_id AND e.created_at >= ? "
        "WHERE m.firm_id = ? AND m.active = 1 "
        "GROUP BY m.id, m.user_id, m.name, m.role "
        "ORDER BY 6 DESC, m.name"
    )
    members = [
        {
            "member_id": r[0], "user_id": r[1], "name": r[2], "role": r[3],
            "calls": int(r[4] or 0), "total_tokens": int(r[5] or 0),
            "est_cost_usd": round(float(r[6] or 0), 4),
        }
        for r in _rows(conn, sql, (cutoff, fid))
    ]
    return {"firm_id": fid, "days": int(days), "members": members}


def team_usage(conn, firm_id: int, days: int = 30) -> dict:
    """Per-team totals for the firm. A member on several teams is counted under
    each (overlaps=true); members on no team fall in a "(No team)" bucket."""
    fid = int(firm_id)
    cutoff = _cutoff(days)
    # Scope to the firm's active members, then fan out over their team
    # memberships. LEFT JOIN team_memberships so unteamed members still land in
    # the NULL bucket.
    sql = (
        "SELECT t.id, t.name, "
        " COUNT(e.id), COALESCE(SUM(e.total_tokens),0), COALESCE(SUM(e.est_cost_usd),0), "
        " COUNT(DISTINCT m.user_id) "
        "FROM ai_events e "
        "JOIN lpms_members m ON m.user_id = e.user_id AND m.firm_id = ? AND m.active = 1 "
        "LEFT JOIN team_memberships tm ON tm.user_id = e.user_id "
        "LEFT JOIN teams t ON t.id = tm.team_id "
        "WHERE e.created_at >= ? "
        "GROUP BY t.id, t.name "
        "ORDER BY 4 DESC"
    )
    teams = [
        {
            "team_id": r[0], "team_name": r[1] if r[1] is not None else "(No team)",
            "calls": int(r[2] or 0), "total_tokens": int(r[3] or 0),
            "est_cost_usd": round(float(r[4] or 0), 4), "members": int(r[5] or 0),
        }
        for r in _rows(conn, sql, (fid, cutoff))
    ]
    return {"firm_id": fid, "days": int(days), "teams": teams, "overlaps": True}


__all__ = ["org_usage", "member_usage", "team_usage"]
