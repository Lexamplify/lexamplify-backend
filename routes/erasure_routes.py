"""
routes/erasure_routes.py

DPDP (Digital Personal Data Protection Act, 2023) right-to-erasure endpoint.

ONE admin-only route — ``POST /api/admin/erase-subject`` — that erases a data
subject (a user, and optionally the firm data that user OWNS) across every
owner/firm-scoped table plus the per-document DERIVED data
(``utils.doc_purge.purge_document_derived_data``).

SAFETY MODEL — dry-run by DEFAULT, destructive only on an explicit two-key
confirm. The endpoint can never destroy data unless BOTH of these are supplied:

    * ``dry_run`` is EXACTLY ``false`` (anything else — missing, true, "true",
      1, null — is a dry run), AND
    * ``confirm`` is the string form of ``user_id`` (``confirm == str(user_id)``).

A missing / false / mismatched ``confirm`` degrades a ``dry_run=false`` request
to a dry run; it NEVER deletes. A dry run ENUMERATES and COUNTS exactly what a
real run would remove, per table + per-document derived store, and returns a
JSON report — touching nothing.

Admin targets: a request against an ADMIN_EMAILS-allowlisted account may be
dry-run freely (read-only) but a REAL run additionally requires
``confirm_admin == true`` — otherwise it degrades to a dry run.

This blueprint carries NO public exemption: like ``admin_bp`` it sits behind the
global ``verify_jwt_in_request`` gate in app.py, and every route is
``@admin_required`` (401 unsigned, 403 non-admin). It MUST NOT be added to
``_PUBLIC_API_EXACT``.

Mechanics:
  * Every DB op goes through the shimmed ``utils.access._conn()`` (sqlite in
    tests, Postgres via pg_compat in prod), with parameterized SQL only.
  * Each table op is wrapped in its own try/except: a missing table / column
    (``no such table`` on environments where a table was never created, e.g.
    the lazily-created ``cookie_consents``) or a single store's failure is
    REPORTED in the per-op result, never fatal — a partial failure still
    returns a 200 report of what succeeded.
  * Audit tables are ANONYMIZED, not deleted: the user_id is nulled so the
    trail survives (DPDP erasure removes identifiability, it does not destroy
    the record of actions). The ``users`` row itself is likewise anonymized
    (tombstoned) rather than hard-deleted, to avoid orphaning foreign keys and
    to keep the erasure auditable.
  * On a real run the erasure is recorded via ``utils.audit_log.record`` with
    action ``subject_erasure``.
"""
from __future__ import annotations

from flask import Blueprint, request, jsonify, current_app

from utils.admin import admin_required, current_admin, is_admin_email
from utils.audit_log import record as audit_record
import utils.access as _access

erasure_bp = Blueprint("erasure", __name__)

VALID_SCOPES = {"user", "firm_owned"}

# ──────────────────────────────────────────────────────────────────────────────
# Table manifests. Each entry: (table, column). Every op is guarded at run time,
# so a table/column that does not exist in a given environment is simply
# reported as skipped — nothing in here needs to be conditionally pruned.
# ──────────────────────────────────────────────────────────────────────────────

# scope="user": rows keyed DIRECTLY to the subject by a user column. DELETE.
_USER_DELETE = [
    # direct user_id
    ("documents", "user_id"),
    ("document_chunks", "user_id"),        # RAG chunks + embeddings (JSON col)
    ("draft_sessions", "user_id"),
    ("draft_versions", "user_id"),
    ("chat_history", "user_id"),
    ("case_message_reads", "user_id"),
    ("dms_file_prefs", "user_id"),
    ("lpms_current", "user_id"),           # the user's current firm/member pick
    ("lpms_mfa", "user_id"),
    ("lpms_notifications", "user_id"),
    ("user_flags", "user_id"),
    ("team_members", "user_id"),
    ("team_memberships", "user_id"),
    ("lpms_members", "user_id"),           # the user's firm memberships
    ("cookie_consents", "user_id"),        # lazily-created; guarded if absent
    ("vault_folders", "user_id"),
    # owner_user_id
    ("calendar_events", "owner_user_id"),
    ("ip_assets", "owner_user_id"),
    ("matters", "owner_user_id"),
    ("saved_drafts", "owner_user_id"),
    ("tracked_cases", "owner_user_id"),
    ("teams", "owner_user_id"),
    ("conflict_clearance_memos", "owner_user_id"),
    ("contract_analyses", "owner_user_id"),
    ("invoices", "owner_user_id"),
    ("letterheads", "owner_user_id"),
    ("user_notification_settings", "owner_user_id"),
    ("vault_provenance", "owner_user_id"),
    ("clauses", "owner_user_id"),          # absent on some envs; guarded
]

# Audit tables: ANONYMIZE (null the user link), never delete — preserve trail.
_USER_ANONYMIZE = [
    ("audit_events", "user_id"),
    ("lpms_audit", "user_id"),
]

# scope="firm_owned": additionally everything under the firms the subject OWNS
# (lpms_firms.owner_user_id == user_id). firm_id-scoped tables. DELETE.
_FIRM_DELETE = [
    ("lpms_activity", "firm_id"),
    ("lpms_audit", "firm_id"),
    ("lpms_cases", "firm_id"),
    ("lpms_clients", "firm_id"),
    ("lpms_comms", "firm_id"),
    ("lpms_events", "firm_id"),
    ("lpms_followups", "firm_id"),
    ("lpms_hearings", "firm_id"),
    ("lpms_members", "firm_id"),
    ("lpms_notes", "firm_id"),
    ("lpms_notifications", "firm_id"),
    ("lpms_outbox", "firm_id"),
    ("lpms_proceedings", "firm_id"),
    ("lpms_reminder_runs", "firm_id"),
    ("lpms_rti", "firm_id"),
    ("lpms_timeline", "firm_id"),
    ("firm_invites", "firm_id"),
    ("firm_master_checklists", "firm_id"),
    ("case_messages", "firm_id"),
]

# workspace_id-scoped children of the owned firms' workspaces. DELETE. Done
# BEFORE the parent workspaces/firms rows (children → parents) for FK safety.
_WS_DELETE = [
    ("clients", "workspace_id"),
    ("time_entries", "workspace_id"),
    ("calendar_events", "workspace_id"),
    ("contract_analyses", "workspace_id"),
    ("letterheads", "workspace_id"),
    ("conflict_clearance_memos", "workspace_id"),
    ("case_messages", "workspace_id"),
    ("chat_history", "workspace_id"),
    ("draft_sessions", "workspace_id"),
    ("document_chunks", "workspace_id"),
    ("tracked_cases", "workspace_id"),
    ("invoices", "workspace_id"),
    ("dms_docs", "workspace_id"),
    ("user_notification_settings", "workspace_id"),
]


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────
def _is_false(val) -> bool:
    """True only when ``val`` unambiguously means boolean false. Used so that a
    missing / unexpected ``dry_run`` is treated as a DRY RUN (fail-safe)."""
    if val is False:
        return True
    if isinstance(val, str):
        return val.strip().lower() in ("false", "0", "no", "off")
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val == 0
    return False


def _count(conn, table, col, params):
    """COUNT(*) of rows WHERE col matches. Returns (count, error_str_or_None).
    A missing table/column surfaces as an error string, count 0."""
    try:
        if isinstance(params, (list, tuple)):
            if not params:
                return 0, None
            marks = ",".join("?" for _ in params)
            sql = f"SELECT COUNT(*) FROM {table} WHERE {col} IN ({marks})"
            row = conn.execute(sql, tuple(params)).fetchone()
        else:
            sql = f"SELECT COUNT(*) FROM {table} WHERE {col} = ?"
            row = conn.execute(sql, (params,)).fetchone()
        return (int(row[0]) if row and row[0] is not None else 0), None
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc)


def _delete(conn, table, col, params):
    """DELETE rows WHERE col matches; commit. Returns (deleted, error_or_None)."""
    try:
        if isinstance(params, (list, tuple)):
            if not params:
                return 0, None
            marks = ",".join("?" for _ in params)
            sql = f"DELETE FROM {table} WHERE {col} IN ({marks})"
            cur = conn.execute(sql, tuple(params))
        else:
            sql = f"DELETE FROM {table} WHERE {col} = ?"
            cur = conn.execute(sql, (params,))
        conn.commit()
        return (cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0), None
    except Exception as exc:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:
            pass
        return 0, str(exc)


def _anonymize(conn, table, col, uid):
    """Set col = NULL WHERE col = uid; commit. Returns (affected, error_or_None)."""
    try:
        cur = conn.execute(
            f"UPDATE {table} SET {col} = NULL WHERE {col} = ?", (uid,)
        )
        conn.commit()
        return (cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0), None
    except Exception as exc:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:
            pass
        return 0, str(exc)


def _owned_firm_ids(conn, uid):
    try:
        rows = conn.execute(
            "SELECT id FROM lpms_firms WHERE owner_user_id = ?", (uid,)
        ).fetchall()
        return [int(r[0]) for r in rows]
    except Exception:
        return []


def _owned_workspace_ids(conn, firm_ids):
    if not firm_ids:
        return []
    try:
        marks = ",".join("?" for _ in firm_ids)
        rows = conn.execute(
            f"SELECT id FROM workspaces WHERE firm_id IN ({marks})",
            tuple(firm_ids),
        ).fetchall()
        return [int(r[0]) for r in rows]
    except Exception:
        return []


def _vault_docs(conn, col, params):
    """(id, file_blob) for case_vault docs matching col = / IN params. Used to
    enumerate per-document DERIVED data and to drive purge on a real run."""
    try:
        if isinstance(params, (list, tuple)):
            if not params:
                return []
            marks = ",".join("?" for _ in params)
            sql = f"SELECT id, file_blob FROM case_vault WHERE {col} IN ({marks})"
            rows = conn.execute(sql, tuple(params)).fetchall()
        else:
            sql = f"SELECT id, file_blob FROM case_vault WHERE {col} = ?"
            rows = conn.execute(sql, (params,)).fetchall()
        return [(r[0], (r[1] if len(r) > 1 else None)) for r in rows]
    except Exception:
        return []


def _resolve_target(uid):
    """The target user's (email, is_admin). Best-effort via the User model; a
    None email means 'could not resolve' (we still proceed, treating as
    non-admin, since erasure is keyed by id)."""
    try:
        from models.user import User
        u = User.query.get(uid)
        if u is None:
            return None, False, False  # not found
        email = getattr(u, "email", None)
        return email, is_admin_email(email), True
    except Exception:
        return None, False, True


# ──────────────────────────────────────────────────────────────────────────────
# Endpoint
# ──────────────────────────────────────────────────────────────────────────────
@erasure_bp.route("/api/admin/erase-subject", methods=["POST"])
@admin_required
def erase_subject():
    admin = current_admin()
    data = request.get_json(silent=True) or {}

    # ── validate input ────────────────────────────────────────────────────────
    raw_uid = data.get("user_id")
    try:
        uid = int(raw_uid)
    except (TypeError, ValueError):
        return jsonify({"error": True, "code": "bad_user_id",
                        "message": "user_id (integer) is required."}), 400

    scope = (data.get("scope") or "user").strip().lower()
    if scope not in VALID_SCOPES:
        return jsonify({"error": True, "code": "bad_scope",
                        "message": f"scope must be one of {sorted(VALID_SCOPES)}."}), 400

    confirm = data.get("confirm")
    confirm_admin = data.get("confirm_admin") is True

    # The two-key gate. A real run requires dry_run EXACTLY false AND a matching
    # confirm token; anything short of that is a dry run.
    wants_real = _is_false(data.get("dry_run"))
    confirm_ok = isinstance(confirm, (str, int)) and str(confirm) == str(uid)

    # ── resolve target + admin protection ──────────────────────────────────────
    email, target_is_admin, found = _resolve_target(uid)
    if not found:
        return jsonify({"error": True, "code": "user_not_found",
                        "message": f"No user with id {uid}."}), 404

    notes = []
    will_delete = wants_real and confirm_ok
    if wants_real and not confirm_ok:
        notes.append("dry_run=false was requested but confirm did not equal "
                     "str(user_id); NO data was deleted (degraded to dry run).")
    if will_delete and target_is_admin and not confirm_admin:
        will_delete = False
        notes.append("target is an ADMIN_EMAILS-allowlisted account; a real run "
                     "additionally requires confirm_admin=true. Degraded to dry run.")

    mode = "executed" if will_delete else "dry_run"

    # ── build the plan ─────────────────────────────────────────────────────────
    conn = _access._conn()
    report = {
        "ok": True,
        "mode": mode,
        "subject": {"user_id": uid, "email": email, "is_admin": target_is_admin},
        "scope": scope,
        "requested": {
            "dry_run": data.get("dry_run", True),
            "confirm_matched": confirm_ok,
            "confirm_admin": confirm_admin,
        },
        "notes": notes,
        "tables": [],          # per-table op results
        "documents": {},       # per-document derived-data summary
        "totals": {"rows_deleted": 0, "rows_anonymized": 0,
                   "rows_would_delete": 0, "rows_would_anonymize": 0,
                   "documents_purged": 0, "errors": 0},
    }

    try:
        # Resolve firm-owned id sets up front (used for both count + delete).
        firm_ids = _owned_firm_ids(conn, uid) if scope == "firm_owned" else []
        ws_ids = _owned_workspace_ids(conn, firm_ids) if firm_ids else []
        report["firm_owned"] = {"owned_firm_ids": firm_ids, "owned_workspace_ids": ws_ids}

        # Assemble ordered ops. Each: (label, table, col, params, op_kind)
        #   op_kind: "delete" | "anonymize"
        ops = []
        # 1) user-scoped deletes
        for table, col in _USER_DELETE:
            ops.append((f"user:{table}", table, col, uid, "delete"))
        # 2) firm-owned: children (workspace) → firm tables → workspaces → firms
        if scope == "firm_owned":
            for table, col in _WS_DELETE:
                ops.append((f"ws:{table}", table, col, ws_ids, "delete"))
            for table, col in _FIRM_DELETE:
                ops.append((f"firm:{table}", table, col, firm_ids, "delete"))
            ops.append(("firm:workspaces", "workspaces", "firm_id", firm_ids, "delete"))
            ops.append(("firm:lpms_firms", "lpms_firms", "id", firm_ids, "delete"))
        # 3) anonymize audit trail (always)
        for table, col in _USER_ANONYMIZE:
            ops.append((f"anon:{table}", table, col, uid, "anonymize"))

        # ── per-document DERIVED data (case_vault) ─────────────────────────────
        # Gather subject-owned docs (+ firm workspace docs under firm_owned).
        docs = {d[0]: d[1] for d in _vault_docs(conn, "user_id", uid)}
        if scope == "firm_owned" and ws_ids:
            for did, blob in _vault_docs(conn, "workspace_id", ws_ids):
                docs.setdefault(did, blob)
        report["documents"] = {
            "count": len(docs),
            "note": ("purge_document_derived_data() clears document_chunks + "
                     "embeddings, dms_pages/dms_docs (OCR), the ChromaDB "
                     "firm_library vector, and the on-disk blob per doc; it is "
                     "best-effort and never raises."),
            "purged": [],
        }

        # ── execute or count ───────────────────────────────────────────────────
        for label, table, col, params, kind in ops:
            if kind == "delete":
                if will_delete:
                    n, err = _delete(conn, table, col, params)
                    entry = {"table": table, "match": col, "op": "delete", "deleted": n}
                    report["totals"]["rows_deleted"] += n
                else:
                    n, err = _count(conn, table, col, params)
                    entry = {"table": table, "match": col, "op": "delete", "would_delete": n}
                    report["totals"]["rows_would_delete"] += n
            else:  # anonymize
                if will_delete:
                    n, err = _anonymize(conn, table, col, params)
                    entry = {"table": table, "match": col, "op": "anonymize", "anonymized": n}
                    report["totals"]["rows_anonymized"] += n
                else:
                    n, err = _count(conn, table, col, params)
                    entry = {"table": table, "match": col, "op": "anonymize", "would_anonymize": n}
                    report["totals"]["rows_would_anonymize"] += n
            if err:
                entry["error"] = err
                report["totals"]["errors"] += 1
            report["tables"].append(entry)

        # ── case_vault: delete rows + purge derived data per doc ───────────────
        if will_delete:
            # Delete the primary case_vault rows first, THEN purge derived data
            # (per the purge helper's contract: call AFTER the row delete).
            cv_del, cv_err = _delete(conn, "case_vault", "user_id", uid)
            report["totals"]["rows_deleted"] += cv_del
            cv_entry = {"table": "case_vault", "match": "user_id", "op": "delete", "deleted": cv_del}
            if cv_err:
                cv_entry["error"] = cv_err
                report["totals"]["errors"] += 1
            report["tables"].append(cv_entry)
            if scope == "firm_owned" and ws_ids:
                cvw_del, cvw_err = _delete(conn, "case_vault", "workspace_id", ws_ids)
                report["totals"]["rows_deleted"] += cvw_del
                cvw_entry = {"table": "case_vault", "match": "workspace_id", "op": "delete", "deleted": cvw_del}
                if cvw_err:
                    cvw_entry["error"] = cvw_err
                    report["totals"]["errors"] += 1
                report["tables"].append(cvw_entry)

            try:
                from utils.doc_purge import purge_document_derived_data
            except Exception as exc:  # noqa: BLE001
                purge_document_derived_data = None
                report["documents"]["purge_import_error"] = str(exc)
                report["totals"]["errors"] += 1

            if purge_document_derived_data is not None:
                for did, blob in docs.items():
                    try:
                        summ = purge_document_derived_data(uid, did, blob_ref=blob)
                        report["documents"]["purged"].append({"doc_id": did, "summary": summ})
                        report["totals"]["documents_purged"] += 1
                    except Exception as exc:  # noqa: BLE001 - helper shouldn't raise, but belt-and-braces
                        report["documents"]["purged"].append({"doc_id": did, "error": str(exc)})
                        report["totals"]["errors"] += 1
        else:
            # dry-run: count the case_vault rows that WOULD be deleted.
            cvn, cverr = _count(conn, "case_vault", "user_id", uid)
            cv_entry = {"table": "case_vault", "match": "user_id", "op": "delete", "would_delete": cvn}
            report["totals"]["rows_would_delete"] += cvn
            if cverr:
                cv_entry["error"] = cverr
                report["totals"]["errors"] += 1
            report["tables"].append(cv_entry)
            if scope == "firm_owned" and ws_ids:
                cvwn, cvwerr = _count(conn, "case_vault", "workspace_id", ws_ids)
                cvw_entry = {"table": "case_vault", "match": "workspace_id", "op": "delete", "would_delete": cvwn}
                report["totals"]["rows_would_delete"] += cvwn
                if cvwerr:
                    cvw_entry["error"] = cvwerr
                    report["totals"]["errors"] += 1
                report["tables"].append(cvw_entry)

        # ── the users row: anonymize (tombstone) on a real run ─────────────────
        if will_delete:
            tomb_email = f"erased+{uid}@deleted.invalid"
            try:
                conn.execute(
                    "UPDATE users SET name = ?, email = ?, phone = ?, password = ? WHERE id = ?",
                    ("Erased User", tomb_email, None, "", uid),
                )
                conn.commit()
                report["subject"]["account"] = {"op": "anonymized", "email_set_to": tomb_email}
                report["totals"]["rows_anonymized"] += 1
            except Exception as exc:  # noqa: BLE001
                report["subject"]["account"] = {"op": "anonymize", "error": str(exc)}
                report["totals"]["errors"] += 1
        else:
            report["subject"]["account"] = {"op": "anonymize",
                                            "would_set_email_to": f"erased+{uid}@deleted.invalid"}
            report["totals"]["rows_would_anonymize"] += 1

    finally:
        try:
            conn.close()
        except Exception:
            pass

    # ── audit the destructive run ──────────────────────────────────────────────
    if will_delete:
        try:
            audit_record(
                "subject_erasure",
                admin.id if admin else None,
                detail=(f"scope={scope} deleted={report['totals']['rows_deleted']} "
                        f"anon={report['totals']['rows_anonymized']} "
                        f"docs={report['totals']['documents_purged']} "
                        f"errors={report['totals']['errors']}"),
                target_type="user",
                target_id=str(uid),
            )
            report["audited"] = True
        except Exception as exc:  # noqa: BLE001
            report["audited"] = False
            report["audit_error"] = str(exc)
    else:
        report["audited"] = False  # dry runs are not audited (nothing happened)

    try:
        current_app.logger.info(
            "[erasure] admin=%s target=%s scope=%s mode=%s",
            (admin.email if admin else "?"), uid, scope, mode,
        )
    except Exception:
        pass

    return jsonify(report), 200


__all__ = ["erasure_bp"]
