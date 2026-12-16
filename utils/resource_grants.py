"""Per-resource access grants — the "granular access" layer.

Firm roles (senior / junior / staff, plus the firm owner) answer the coarse
question "what may this person do across the firm?". This module answers the
fine one: "may this specific person reach this one matter / case / vault doc /
client / workspace, regardless of their role?".

A grant only ever **widens** access — it is consulted by `utils.access.can_access`
as an allow-override *after* the role/ownership check has already denied. It
never narrows anything, so with zero grant rows behaviour is identical to today
(this whole layer is additive and reversible).

Safety invariants (all enforced here or by the caller that reads grants):
* **Firm-scoped.** Every grant records the firm it was issued in. A grant can
  never let a member reach another firm's data — the reader re-checks live
  active membership of that firm, so a grant is inert the instant the member is
  deactivated or moved.
* **Two levels only.** ``view`` satisfies VIEW; ``edit`` satisfies VIEW + EDIT.
  Grants never confer DELETE / SHARE / MANAGE / CREATE — those stay role-gated.
* **Fail-safe.** Every function swallows its own errors: a read returns ``None`` /
  ``[]`` (so a broken grant table can never *grant* access), a write returns
  ``False``. Nothing here raises into a request.
* **Kill switch.** ``RESOURCE_GRANTS_ENABLED=0`` makes every grant inert at read
  time without touching any row.

Soft-revoke (``revoked_at``) keeps an audit trail; the unique index only covers
live (non-revoked) rows, so a resource can be re-granted after revocation.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from typing import Optional

LEVELS = ("view", "edit")


def _enabled() -> bool:
    return os.environ.get("RESOURCE_GRANTS_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off", "")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db_path() -> str:
    try:
        from flask import current_app
        p = current_app.extensions.get("lpms_db_path")
    except Exception:
        p = None
    return p or os.path.join("instance", "database.db")


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


# ──────────────────────────────────────────────────────────────────
# Read path — used by utils.access.can_access (pass its own connection).
# ──────────────────────────────────────────────────────────────────
def grant_level(conn, user_id, resource_type: str, resource_id, firm_id=None) -> Optional[str]:
    """Live grant level for (user, resource) — ``'view'`` | ``'edit'`` | ``None``.

    ``edit`` outranks ``view`` if (somehow) both exist. Pass ``firm_id`` to also
    require the grant was issued in that firm (defence in depth). Fail-safe: any
    error or the kill switch → ``None`` (never grants).
    """
    if not _enabled():
        return None
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    rid = str(resource_id)
    try:
        if firm_id is not None:
            rows = conn.execute(
                "SELECT level FROM resource_grants WHERE user_id = ? AND resource_type = ? "
                "AND resource_id = ? AND firm_id = ? AND revoked_at IS NULL",
                (uid, resource_type, rid, int(firm_id)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT level FROM resource_grants WHERE user_id = ? AND resource_type = ? "
                "AND resource_id = ? AND revoked_at IS NULL",
                (uid, resource_type, rid),
            ).fetchall()
    except Exception:
        return None
    levels = {(r["level"] or "").strip().lower() for r in rows}
    if "edit" in levels:
        return "edit"
    if "view" in levels:
        return "view"
    return None


def resolve(conn, user_id, resource_type: str, resource_id):
    """Live grant for (user, resource) as ``{"firm_id", "level"}`` or ``None``.

    Carries the issuing ``firm_id`` so the caller (``utils.access.can_access``)
    can re-verify the member is still active in that firm before honouring the
    grant — the live cross-firm gate. ``edit`` outranks ``view``. Fail-safe /
    kill-switch-aware: any error or the switch off → ``None``."""
    if not _enabled():
        return None
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    rid = str(resource_id)
    try:
        rows = conn.execute(
            "SELECT firm_id, level FROM resource_grants WHERE user_id = ? AND resource_type = ? "
            "AND resource_id = ? AND revoked_at IS NULL",
            (uid, resource_type, rid),
        ).fetchall()
    except Exception:
        return None
    best = None
    for r in rows:
        lvl = (r["level"] or "").strip().lower()
        if lvl not in LEVELS:
            continue
        if best is None or (lvl == "edit" and best["level"] == "view"):
            best = {"firm_id": r["firm_id"], "level": lvl}
            if lvl == "edit":
                break
    return best


# ──────────────────────────────────────────────────────────────────
# Write path — used by the org-admin portal routes.
# ──────────────────────────────────────────────────────────────────
def grant(firm_id, user_id, resource_type: str, resource_id, level: str, granted_by=None) -> bool:
    """Create or upgrade a live grant. Idempotent on the live-row unique index.

    Returns True on success, False on any error / bad level. Does NOT check the
    granter's authority — the calling route must do that (owner/admin only)."""
    lvl = (level or "").strip().lower()
    if lvl not in LEVELS:
        return False
    try:
        fid, uid = int(firm_id), int(user_id)
    except (TypeError, ValueError):
        return False
    rid = str(resource_id)
    conn = _conn()
    try:
        existing = conn.execute(
            "SELECT id, level FROM resource_grants WHERE firm_id = ? AND user_id = ? "
            "AND resource_type = ? AND resource_id = ? AND revoked_at IS NULL",
            (fid, uid, resource_type, rid),
        ).fetchone()
        if existing:
            if (existing["level"] or "").strip().lower() != lvl:
                conn.execute("UPDATE resource_grants SET level = ? WHERE id = ?", (lvl, existing["id"]))
                conn.commit()
            return True
        conn.execute(
            "INSERT INTO resource_grants (firm_id, user_id, resource_type, resource_id, level, granted_by, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (fid, uid, resource_type, rid, lvl, (int(granted_by) if granted_by is not None else None), _now_iso()),
        )
        conn.commit()
        return True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False
    finally:
        conn.close()


def revoke(firm_id, user_id, resource_type: str, resource_id, revoked_by=None) -> bool:
    """Soft-revoke the live grant for (user, resource) in a firm. Returns True if
    a live grant was found and revoked, False otherwise (incl. errors)."""
    try:
        fid, uid = int(firm_id), int(user_id)
    except (TypeError, ValueError):
        return False
    rid = str(resource_id)
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE resource_grants SET revoked_at = ?, revoked_by = ? WHERE firm_id = ? AND user_id = ? "
            "AND resource_type = ? AND resource_id = ? AND revoked_at IS NULL",
            (_now_iso(), (int(revoked_by) if revoked_by is not None else None), fid, uid, resource_type, rid),
        )
        conn.commit()
        return (cur.rowcount or 0) > 0
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False
    finally:
        conn.close()


def list_for_user(firm_id, user_id) -> list:
    """Live grants held by one member in a firm (for the member's detail view)."""
    try:
        fid, uid = int(firm_id), int(user_id)
    except (TypeError, ValueError):
        return []
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, resource_type, resource_id, level, granted_by, created_at FROM resource_grants "
            "WHERE firm_id = ? AND user_id = ? AND revoked_at IS NULL ORDER BY created_at DESC",
            (fid, uid),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        conn.close()


def list_for_resource(firm_id, resource_type: str, resource_id) -> list:
    """Live grants on one resource (for the resource's "who can see this" view)."""
    try:
        fid = int(firm_id)
    except (TypeError, ValueError):
        return []
    rid = str(resource_id)
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, user_id, level, granted_by, created_at FROM resource_grants "
            "WHERE firm_id = ? AND resource_type = ? AND resource_id = ? AND revoked_at IS NULL "
            "ORDER BY created_at DESC",
            (fid, resource_type, rid),
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        conn.close()


__all__ = ["grant_level", "grant", "revoke", "list_for_user", "list_for_resource", "LEVELS"]
