"""
utils/usage.py — lightweight per-user action metering for plan limits.

Backs the rolling "AI actions this month" quota (and any future metered action).
One tiny table, `usage_events(user_id, kind, created_at)`, counted over a window.

Writes are best-effort and never raise into the caller (an AI request must not
500 because metering hiccuped). The table is created by the idempotent bootstrap
in app.py; ensure_table() is also safe to call lazily.

Lives in the main DB via the same shimmed connection the lpms_* tables use
(utils.access._conn), so counts sit alongside the rest of the practice data.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import utils.access as _access

_DDL_SQLITE = (
    "CREATE TABLE IF NOT EXISTS usage_events ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  user_id INTEGER NOT NULL,"
    "  kind TEXT NOT NULL,"
    "  created_at TEXT NOT NULL"
    ")"
)
_INDEX = "CREATE INDEX IF NOT EXISTS ix_usage_user_kind_at ON usage_events(user_id, kind, created_at)"


def ensure_table() -> None:
    try:
        conn = _access._conn()
        try:
            conn.execute(_DDL_SQLITE)
            try:
                conn.execute(_INDEX)
            except Exception:
                pass
            try:
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[usage] ensure_table failed: {exc}")


def record(user_id, kind: str) -> None:
    """Append one usage event. Best-effort — swallows all errors."""
    if not user_id:
        return
    try:
        conn = _access._conn()
        try:
            conn.execute(
                "INSERT INTO usage_events (user_id, kind, created_at) VALUES (?, ?, ?)",
                (int(user_id), str(kind)[:40], datetime.utcnow().isoformat()),
            )
            try:
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[usage] record failed: {exc}")


def count_since(user_id, kind: str, days: int = 30) -> int:
    """How many `kind` events this user logged in the last `days` days."""
    if not user_id:
        return 0
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    try:
        conn = _access._conn()
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM usage_events "
                "WHERE user_id = ? AND kind = ? AND created_at >= ?",
                (int(user_id), str(kind)[:40], cutoff),
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[usage] count_since failed: {exc}")
        return 0
