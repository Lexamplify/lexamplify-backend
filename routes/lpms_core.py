"""
routes/lpms_core.py - Practice: the firm, the team, settings & security, notifications, the audit log,
search and the dashboard.
"""
import csv
import io
import threading
import time
from datetime import timedelta

from flask import Response, jsonify, request

from routes.lpms_common import ApiError, as_int, choice, date_of, email_of, like, phone_of, text, truthy
from utils import lpms_reports as R
from utils import lpms_store as L

AUDIT_GROUPS = {
    "sign-in": ["login", "login_failed", "logout", "mfa_ok", "mfa_failed", "mfa_locked", "mfa_enabled", "mfa_disabled", "mfa_reset", "mfa_recovery"],
    "cases": ["case_%"], "hearings": ["hearing_%", "proceeding_%"], "documents": ["document_%"], "clients": ["client_%", "followup_%", "comm_%"],
    "rti": ["rti_%"], "calendar": ["event_%"], "team": ["member_%", "settings_%", "firm_%"], "notifications": ["notification_%"],
    "reports": ["report_%", "backup_%"],
}
ALLOWED_REMINDER_DAYS = [0, 1, 2, 3, 5, 7, 10, 14, 30]


MAX_PRACTICES = 10

import os as _os


def _custom_roles_enabled():
    return _os.getenv("LPMS_CUSTOM_ROLES", "1").strip().lower() in ("1", "true", "yes", "on")


def _perms_json_from_body(b, base_role, cur_json=None):
    """permissions JSON string (or None) from a roles body. Kept only for keys in
    CONFIGURABLE_PERM_KEYS, coerced to bool, and STORED only where it differs from
    the base tier default — so a role tracks its tier for everything the firm didn't
    explicitly change. `permissions` absent from the body → keep `cur_json`."""
    import json as _json
    if "permissions" not in b:
        return cur_json
    raw = b.get("permissions") or {}
    defaults = L.base_perms(base_role)
    diff = {}
    if isinstance(raw, dict):
        for k in L.CONFIGURABLE_PERM_KEYS:
            if k in raw and bool(raw[k]) != defaults.get(k):
                diff[k] = bool(raw[k])
    return _json.dumps(diff) if diff else None


def _case_scope_from_body(b, cur=None):
    """case_scope ('all'|'own'|None) from a roles body; absent → keep `cur`."""
    if "case_scope" not in b:
        return cur
    cs = (b.get("case_scope") or "").strip().lower()
    return cs if cs in ("all", "own") else None


def meta_payload(conn=None, firm_id=None):
    # Firm-defined role names are appended when we know the firm; otherwise just
    # the three built-in tiers (behaviour unchanged for callers with no firm).
    if conn is not None and firm_id is not None and _custom_roles_enabled():
        roles = L.role_options(conn, firm_id)
    else:
        roles = [{"key": k, "label": L.ROLE_LABEL[k], "base_role": k, "custom": False} for k in L.ROLES]
    return {"roles": roles, "case_types": L.CASE_TYPES, "statuses": L.STATUSES,
            "closed_statuses": list(L.CLOSED_STATUSES), "priorities": L.PRIORITIES, "hearing_statuses": L.HEARING_STATUSES, "outcomes": L.OUTCOMES,
            "party_roles": L.PARTY_ROLES, "comm_channels": L.COMM_CHANNELS, "comm_prefs": L.COMM_PREFS, "rti_statuses": L.RTI_STATUSES,
            "event_kinds": L.EVENT_KINDS, "id_types": L.ID_TYPES, "audit_groups": list(AUDIT_GROUPS), "reminder_days": ALLOWED_REMINDER_DAYS,
            # Role editor: the toggleable capabilities, the case-scope choices, and
            # each base tier's default state (so a new/edited role starts from its
            # tier and the firm only flips what it wants to change).
            "perm_catalog": L.CONFIGURABLE_PERMS, "case_scopes": L.CASE_SCOPES,
            "base_perms": {k: L.base_perms(k) for k in L.ROLES},
            "base_role_labels": {k: L.ROLE_LABEL[k] for k in L.ROLES}}


def register(env):
    deps = env.deps
    _sweep_at = {}

    # ── e-mail outbox ───────────────────────────────────────────────────────────────
    def kick():
        if not env.email_configured():
            L.mark_unconfigured_outbox(env.db_path)
        elif deps.get("sync_email"):
            L.flush_outbox(env.db_path, env.send_email)
        else:
            threading.Thread(target=L.flush_outbox, args=(env.db_path, env.send_email), daemon=True).start()
    env._kick = kick

    def sweep_if_due(max_age=900):
        """Run the reminder engine for this firm when nothing has run lately - so a host that was asleep catches up as soon
        as anyone opens the app. De-duplication keys make a repeat harmless."""
        m, c = env.m, env.conn()
        now = time.time()
        if now - _sweep_at.get(m["firm_id"], 0) < 60:
            return
        _sweep_at[m["firm_id"]] = now
        last = c.execute("SELECT ran_at FROM lpms_reminder_runs WHERE firm_id = ?", (m["firm_id"],)).fetchone()
        if last and now - last[0] < max_age:
            return
        try:
            with env.tx() as tc:
                L.run_reminders(tc, m["firm_id"])
            kick()
        except Exception as exc:
            env.log(f"reminder catch-up failed: {exc}")

    env.sweep_if_due = sweep_if_due

    # ── me / firm ───────────────────────────────────────────────────────────────────
    def me_payload(uid):
        c = env.conn()
        user = env.get_user(uid) or {}
        m = L.member_for_user(c, uid)
        out = {"user": {"id": uid, "name": user.get("name"), "email": user.get("email")}, "member": None, "practices": [], "can_create_practice": False, "meta": meta_payload(),
               "email_configured": bool(env.email_configured()), "ip": env.ip()}
        mfa = L.mfa_row(c, uid)
        out["mfa"] = {"enabled": bool(mfa and mfa["enabled"]), "recovery_left": len(L.jloads(mfa["recovery"], [])) if mfa and mfa["enabled"] else 0}
        if not m:
            return out
        st = L.firm_settings(c, m["firm_id"])
        _ov, _scope = L.role_overrides(c, m["firm_id"], m.get("custom_role_id")) if _custom_roles_enabled() else ({}, None)
        if _scope:
            m["_case_scope"] = _scope
        perms = L.permissions(m, st, _ov)
        blocked = bool(st.get("ip_enabled") and not L.ip_allowed(env.ip(), st.get("ip_allow")))
        out["mfa"]["required"] = bool(st.get("mfa_required"))
        out["mfa"]["pending"] = bool(st.get("mfa_required") and not out["mfa"]["enabled"])
        out["blocked"] = "ip" if blocked else None
        out["meta"] = meta_payload(c, m["firm_id"])  # firm-aware: includes custom role names
        _clabels = {cr["id"]: cr["label"] for cr in L.custom_roles(c, m["firm_id"])} if _custom_roles_enabled() else {}
        out["member"] = {"id": m["id"], "name": m["name"], "role": m["role"], "role_label": L.role_label_of(m, _clabels),
                         "role_key": L.role_key_of(m), "email": m["email"], "phone": m["phone"],
                         "email_notify": bool(m["email_notify"])}
        out["firm"] = {"id": m["firm_id"], "name": m["firm_name"], "whatsapp": bool(st["channels"].get("whatsapp", True))}
        out["perms"] = perms
        out["practices"] = L.practices_of(c, uid)
        out["can_create_practice"] = any(p["role"] == "senior" for p in out["practices"]) and len(out["practices"]) < MAX_PRACTICES
        if not blocked:
            out["unread"] = c.execute("SELECT COUNT(*) FROM lpms_notifications WHERE user_id = ? AND firm_id = ? AND read_at IS NULL", (uid, m["firm_id"])).fetchone()[0]
        return out

    @env.api("/me", firm=False)
    def me():
        uid = env.uid()
        c = env.conn()
        m = L.member_for_user(c, uid)
        if m and (not m["last_seen"] or time.time() - time.mktime(time.strptime(m["last_seen"], "%Y-%m-%d %H:%M:%S")) + time.timezone > 600):
            with env.tx() as tc:
                tc.execute("UPDATE lpms_members SET last_seen = ? WHERE id = ?", (L.now_iso(), m["id"]))
        return jsonify(me_payload(uid))

    @env.api("/me", methods=("PATCH",))
    def update_me():
        b = request.get_json(silent=True) or {}
        with env.tx() as c:
            name = text(b["name"], 120, "Name", required=True) if "name" in b else env.m["name"]
            phone = phone_of(b["phone"]) if "phone" in b else env.m["phone"]
            notify_me = 1 if truthy(b.get("email_notify", env.m["email_notify"])) else 0
            c.execute("UPDATE lpms_members SET name = ?, phone = ?, email_notify = ? WHERE id = ?", (name, phone, notify_me, env.m["id"]))
        return jsonify(me_payload(env.uid()))

    @env.api("/firm", methods=("POST",), firm=False)
    def create_firm():
        uid, c = env.uid(), env.conn()
        mine = L.practices_of(c, uid)
        if mine and not any(p["role"] == "senior" for p in mine):
            raise ApiError("Only a Senior Advocate can start another practice. You are part of a practice as a junior advocate or office staff; "
                           "your Senior Advocate adds you to theirs.", 403, code="SENIOR_ONLY")
        if len(mine) >= MAX_PRACTICES:
            raise ApiError(f"You can run up to {MAX_PRACTICES} practices.", 409)
        b = request.get_json(silent=True) or {}
        name = text(b.get("name"), 120, "Practice name", required=True)
        if len(name) < 2:
            raise ApiError("Give the practice a name of at least two letters.", 400)
        user = env.get_user(uid) or {}
        with env.tx() as tc:
            fid = tc.execute("INSERT INTO lpms_firms (name, owner_user_id, settings, created_at) VALUES (?,?,?,?)",
                             (name, uid, "{}", L.now_iso())).lastrowid
            mid = tc.execute("INSERT INTO lpms_members (firm_id, user_id, role, name, email, phone, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                             (fid, uid, "senior", text(b.get("your_name"), 120) or user.get("name") or "Senior Advocate", user.get("email"),
                              phone_of(b.get("phone")) or user.get("phone"), uid, L.now_iso())).lastrowid
            L.set_current_practice(tc, uid, mid)
            L.audit(tc, fid, uid, user.get("name"), "firm_create", "firm", fid, f"Practice “{name}” created", ip=env.ip())
        return jsonify(me_payload(uid)), 201

    @env.api("/practices", firm=False)
    def my_practices():
        c, uid = env.conn(), env.uid()
        mine = L.practices_of(c, uid)
        return jsonify({"practices": mine, "can_create": any(p["role"] == "senior" for p in mine) and len(mine) < MAX_PRACTICES or not mine})

    @env.api("/practices/switch", methods=("POST",), firm=False)
    def switch_practice():
        uid, c = env.uid(), env.conn()
        mid = as_int((request.get_json(silent=True) or {}).get("member_id"))
        t = L.one(c, "SELECT id FROM lpms_members WHERE id = ? AND user_id = ? AND active = 1", (mid, uid)) if mid else None
        if not t:
            raise ApiError("That practice is not one of yours.", 404)
        with env.tx() as tc:
            L.set_current_practice(tc, uid, t["id"])
        return jsonify(me_payload(uid))

    # ── team ────────────────────────────────────────────────────────────────────────
    def member_dict(r, full, clabels=None):
        clabels = clabels or {}
        d = {"id": r["id"], "user_id": r["user_id"], "name": r["name"], "role": r["role"],
             "role_label": L.role_label_of(r, clabels), "role_key": L.role_key_of(r), "email": r["email"],
             "phone": r["phone"], "active": bool(r["active"])}
        if full:
            d.update({"last_seen": r["last_seen"], "managed": bool(r["managed"]), "created_at": r["created_at"]})
        return d

    def _clabels(c, firm_id):
        return {cr["id"]: cr["label"] for cr in L.custom_roles(c, firm_id)} if _custom_roles_enabled() else {}

    @env.api("/members")
    def members():
        c, m = env.conn(), env.m
        rows_ = L.members_of(c, m["firm_id"], active_only=not truthy(request.args.get("all")) or m["role"] != "senior")
        full = m["role"] == "senior"
        clabels = _clabels(c, m["firm_id"])
        out = [member_dict(r, full, clabels) for r in rows_]
        counts = {r["advocate_id"]: r["n"] for r in c.execute(
            "SELECT advocate_id, COUNT(*) AS n FROM lpms_cases WHERE firm_id = ? AND closed_at IS NULL AND archived_at IS NULL GROUP BY advocate_id", (m["firm_id"],))}
        for d in out:
            d["active_cases"] = counts.get(d["id"], 0)
            if full:
                d["mfa"] = L.mfa_enabled(c, d["user_id"])
        return jsonify({"members": out})

    @env.api("/team-analytics", perm="manage_team")
    def team_analytics():
        """Per-member usage for the Team dashboard: case load, recent activity and
        AI usage over the last N days. manage_team-gated — it exposes each member's
        individual AI spend. Everything reads the same instance DB; ai_events is
        best-effort (absent on deployments that never enabled metering)."""
        import datetime as _dt
        c, m = env.conn(), env.m
        fid = m["firm_id"]
        days = min(max(as_int(request.args.get("days"), 30), 1), 365)
        cutoff = (_dt.date.today() - _dt.timedelta(days=days)).isoformat()
        clabels = _clabels(c, fid)
        mem = L.members_of(c, fid, active_only=False)
        uids = [r["user_id"] for r in mem if r["user_id"]]

        def _by(sql, params):
            try:
                return {row[0]: row[1] for row in c.execute(sql, params)}
            except Exception:
                return {}

        open_c = _by("SELECT advocate_id, COUNT(*) FROM lpms_cases WHERE firm_id=? AND closed_at IS NULL AND archived_at IS NULL GROUP BY advocate_id", (fid,))
        total_c = _by("SELECT advocate_id, COUNT(*) FROM lpms_cases WHERE firm_id=? GROUP BY advocate_id", (fid,))
        closed_c = _by("SELECT advocate_id, COUNT(*) FROM lpms_cases WHERE firm_id=? AND closed_at IS NOT NULL GROUP BY advocate_id", (fid,))
        acts = _by("SELECT user_id, COUNT(*) FROM lpms_audit WHERE firm_id=? AND date(at) >= ? GROUP BY user_id", (fid, cutoff))

        ai, ai_ok = {}, False
        if uids:
            qm = ",".join("?" * len(uids))
            try:
                for row in c.execute(
                    f"SELECT user_id, COUNT(*), COALESCE(SUM(total_tokens),0), COALESCE(SUM(est_cost_usd),0) "
                    f"FROM ai_events WHERE user_id IN ({qm}) AND date(created_at) >= ? GROUP BY user_id",
                    (*uids, cutoff),
                ):
                    ai[row[0]] = {"calls": row[1], "tokens": row[2] or 0, "cost": row[3] or 0.0}
                ai_ok = True
            except Exception:
                ai_ok = False

        out = []
        for r in mem:
            a = ai.get(r["user_id"], {})
            out.append({
                "id": r["id"], "user_id": r["user_id"], "name": r["name"],
                "role_label": L.role_label_of(r, clabels), "role_key": L.role_key_of(r),
                "active": bool(r["active"]), "last_seen": r["last_seen"],
                "open_cases": open_c.get(r["id"], 0), "total_cases": total_c.get(r["id"], 0),
                "closed_cases": closed_c.get(r["id"], 0), "actions": acts.get(r["user_id"], 0),
                "ai_calls": a.get("calls", 0), "ai_tokens": a.get("tokens", 0),
                "ai_cost_usd": round(a.get("cost", 0.0) or 0.0, 4),
            })
        return jsonify({"members": out, "window_days": days, "cutoff": cutoff, "ai_available": ai_ok})

    def _last_senior_guard(c, target, new_role=None, new_active=None):
        if target["role"] == "senior" and ((new_role and new_role != "senior") or new_active == 0):
            n = c.execute("SELECT COUNT(*) FROM lpms_members WHERE firm_id = ? AND role = 'senior' AND active = 1 AND id != ?", (target["firm_id"], target["id"])).fetchone()[0]
            if n == 0:
                raise ApiError("A practice needs at least one Senior Advocate. Make someone else a Senior Advocate first.", 409)

    @env.api("/members", methods=("POST",), perm="manage_team")
    def add_member():
        b = request.get_json(silent=True) or {}
        c, m = env.conn(), env.m
        # Plan limit: team seats (active members) — no-op while PLAN_ENFORCEMENT off.
        from utils.plan_gate import firm_count_result
        _pl = firm_count_result(m["firm_id"], "members_total", "lpms_members", "AND active = 1")
        if not _pl["allowed"]:
            raise ApiError(_pl["message"], 402, code="PLAN_LIMIT")
        email = email_of(b.get("email"), "Email")
        if not email:
            raise ApiError("Email is required.", 400)
        if _custom_roles_enabled():
            role, custom_role_id = L.resolve_role(c, m["firm_id"], b.get("role"), default_base="junior")
        else:
            role, custom_role_id = choice(b.get("role"), L.ROLES, "Role", default="junior"), None
        name = text(b.get("name"), 120, "Name")
        phone = phone_of(b.get("phone"))
        existing = env.find_user(email)
        managed, password = 0, b.get("password") or ""
        if existing:
            if not truthy(b.get("link_existing")):
                raise ApiError("That email already has a LexAmplify account. You can add that person to your practice; they will keep their own password.",
                               409, code="EXISTS", existing_name=existing.get("name"))
            uid = int(existing["id"])
            if L.one(c, "SELECT id FROM lpms_members WHERE user_id = ? AND firm_id = ? AND active = 1", (uid, m["firm_id"])):
                raise ApiError("That person is already part of your practice.", 409)
            name = name or existing.get("name") or email.split("@")[0]
        else:
            if not name:
                raise ApiError("Name is required.", 400)
            if len(password) < 8:
                raise ApiError("Give them a temporary password of at least 8 characters.", 400)
            if not env.create_user:
                raise ApiError("Creating accounts is not available here.", 501)
            uid, managed = int(env.create_user(name, email, password, phone)), 1
        with env.tx() as tc:
            old = L.one(tc, "SELECT id FROM lpms_members WHERE user_id = ? AND firm_id = ?", (uid, m["firm_id"]))
            if old:
                tc.execute("UPDATE lpms_members SET active = 1, role = ?, custom_role_id = ?, name = ?, email = ?, phone = ? WHERE id = ?", (role, custom_role_id, name, email, phone, old["id"]))
                mid = old["id"]
            else:
                # Both `active` and `email_notify` are NOT NULL on
                # lpms_members and the SQLAlchemy-generated instance/
                # database.db shape has NO column default on either, so
                # omitting them crashes the INSERT with 'NOT NULL
                # constraint failed'. New members land active=1 and
                # opted-in to e-mail notifications by default.
                mid = tc.execute("INSERT INTO lpms_members (firm_id, user_id, role, custom_role_id, name, email, phone, managed, active, email_notify, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (m["firm_id"], uid, role, custom_role_id, name, email, phone, managed, 1, 1, env.uid(), L.now_iso())).lastrowid
            env.audit("member_add", "member", mid, f"{name} added as {L.ROLE_LABEL[role]}", {"email": email, "linked_existing": not managed})
            L.notify(tc, m["firm_id"], uid, "assignment", f"Welcome to {m['firm_name']}", f"{m['name']} added you as {L.ROLE_LABEL[role]}.", "/practice", None, f"welcome:{mid}", email=True)
        return jsonify({"ok": True, "member": member_dict(L.one(env.conn(), "SELECT * FROM lpms_members WHERE id = ?", (mid,)), True, _clabels(env.conn(), m["firm_id"])), "managed": bool(managed)}), 201

    @env.api("/members/invite", methods=("POST",), perm="manage_team")
    def invite_member():
        """Invite a teammate by email + role, even if they have no account yet.
        Stored as a pending firm_invite and claimed when they sign in (native or
        Clerk) with that email. If they already have an account, they join now."""
        b = request.get_json(silent=True) or {}
        m = env.m
        # Plan limit: team seats (active members) — no-op while PLAN_ENFORCEMENT off.
        from utils.plan_gate import firm_count_result
        _pl = firm_count_result(m["firm_id"], "members_total", "lpms_members", "AND active = 1")
        if not _pl["allowed"]:
            raise ApiError(_pl["message"], 402, code="PLAN_LIMIT")
        email = email_of(b.get("email"), "Email")
        if not email:
            raise ApiError("Email is required.", 400)
        role = choice(b.get("role"), L.ROLES, "Role", default="junior")
        name = text(b.get("name"), 120, "Name")
        existing = env.find_user(email)
        if existing and L.one(env.conn(), "SELECT id FROM lpms_members WHERE user_id = ? AND firm_id = ? AND active = 1",
                              (int(existing["id"]), m["firm_id"])):
            raise ApiError("That person is already part of your practice.", 409)
        with env.tx() as tc:
            inv = L.one(tc, "SELECT id FROM firm_invites WHERE firm_id = ? AND lower(email) = lower(?) AND accepted_at IS NULL",
                        (m["firm_id"], email))
            if inv:
                tc.execute("UPDATE firm_invites SET role = ?, name = ?, invited_by = ? WHERE id = ?",
                           (role, name, env.uid(), inv["id"]))
                iid = inv["id"]
            else:
                iid = tc.execute("INSERT INTO firm_invites (firm_id, email, role, name, invited_by, created_at) VALUES (?,?,?,?,?,?)",
                                 (m["firm_id"], email, role, name, env.uid(), L.now_iso())).lastrowid
            env.audit("member_invite", "invite", iid, f"Invited {email} as {L.ROLE_LABEL[role]}", {"email": email, "role": role})
        joined = False
        if existing:  # existing account → add them to the firm immediately
            try:
                from models.user import User
                from routes.auth_routes import _claim_pending_invites
                u = User.query.get(int(existing["id"]))
                if u:
                    _claim_pending_invites(u)
                    joined = True
            except Exception:  # noqa: BLE001
                pass
        # Best-effort invite email. send_email is a no-op (just logs) until SMTP
        # is configured on the box, and a mail failure must never fail the invite.
        try:
            import os as _os
            from utils.mailer import send_email as _send_email
            _firm = L.one(env.conn(), "SELECT name FROM lpms_firms WHERE id = ?", (m["firm_id"],))
            _firm_name = (_firm["name"] if _firm else "") or "your practice"
            _url = _os.getenv("APP_PUBLIC_URL", "https://app.lexamplify.com")
            _role_label = L.ROLE_LABEL.get(role, role)
            if joined:
                _subject = f"You've been added to {_firm_name} on LexAmplify"
                _body = (f"Hello,\n\n{m['name']} has added you to {_firm_name} on LexAmplify as {_role_label}.\n\n"
                         f"Sign in to get started:\n{_url}\n\n— LexAmplify")
            else:
                _subject = f"{m['name']} invited you to {_firm_name} on LexAmplify"
                _body = (f"Hello,\n\n{m['name']} has invited you to join {_firm_name} on LexAmplify as {_role_label}.\n\n"
                         f"Sign in with THIS email address ({email}) — by password or with Google — and you will be "
                         f"added to the practice automatically. No invite code needed.\n\n{_url}\n\n— LexAmplify")
            _send_email(email, _subject, _body)
        except Exception:  # noqa: BLE001 - email is best-effort, never block the invite
            pass
        return jsonify({"ok": True, "email": email, "role": role, "joined_now": joined, "pending": not joined}), 201

    @env.api("/members/invites", perm="manage_team")
    def list_invites():
        rows = L.rows(env.conn(),
                      "SELECT id, email, role, name, created_at FROM firm_invites "
                      "WHERE firm_id = ? AND accepted_at IS NULL ORDER BY id DESC", (env.m["firm_id"],))
        return jsonify({"invites": rows})

    @env.api("/members/invites/<int:invite_id>", methods=("DELETE",), perm="manage_team")
    def cancel_invite(invite_id):
        with env.tx() as tc:
            tc.execute("DELETE FROM firm_invites WHERE id = ? AND firm_id = ? AND accepted_at IS NULL",
                       (invite_id, env.m["firm_id"]))
        return jsonify({"ok": True})

    # ── custom role names ─────────────────────────────────────────────────────────────
    # A firm names its own roles (e.g. "Associate", "Paralegal"); each maps to one
    # of the three permission tiers. Only the displayed label changes — permissions
    # always follow the base tier, so authz is unaffected.
    def _role_count(c, cid):
        return c.execute("SELECT COUNT(*) FROM lpms_members WHERE firm_id = ? AND custom_role_id = ? AND active = 1",
                         (env.m["firm_id"], cid)).fetchone()[0]

    @env.api("/roles", perm="manage_team")
    def list_roles():
        if not _custom_roles_enabled():
            return jsonify({"roles": [], "base_roles": [{"key": k, "label": L.ROLE_LABEL[k]} for k in L.ROLES], "enabled": False})
        c = env.conn()
        out = []
        for cr in L.custom_roles(c, env.m["firm_id"]):
            # Effective toggle state = base-tier defaults with the firm's overrides applied.
            eff = L.base_perms(cr["base_role"])
            eff.update(cr.get("permissions") or {})
            out.append({"id": cr["id"], "label": cr["label"], "base_role": cr["base_role"],
                        "base_role_label": L.ROLE_LABEL.get(cr["base_role"], cr["base_role"]),
                        "member_count": _role_count(c, cr["id"]),
                        "permissions": eff, "overrides": cr.get("permissions") or {},
                        "case_scope": cr.get("case_scope")})
        return jsonify({"roles": out, "base_roles": [{"key": k, "label": L.ROLE_LABEL[k]} for k in L.ROLES],
                        "perm_catalog": L.CONFIGURABLE_PERMS, "case_scopes": L.CASE_SCOPES,
                        "base_perms": {k: L.base_perms(k) for k in L.ROLES}, "enabled": True})

    @env.api("/roles", methods=("POST",), perm="manage_team")
    def add_role():
        if not _custom_roles_enabled():
            raise ApiError("Custom roles are not available.", 400)
        b = request.get_json(silent=True) or {}
        label = text(b.get("label"), 60, "Role name", required=True)
        base = choice(b.get("base_role"), L.ROLES, "Permission level", default="junior")
        perms_json = _perms_json_from_body(b, base, None)
        case_scope = _case_scope_from_body(b, None)
        try:
            with env.tx() as tc:
                rid = tc.execute("INSERT INTO lpms_custom_roles (firm_id, label, base_role, created_at, permissions, case_scope) VALUES (?,?,?,?,?,?)",
                                 (env.m["firm_id"], label, base, L.now_iso(), perms_json, case_scope)).lastrowid
                env.audit("role_add", "role", rid, f"Created role “{label}” ({L.ROLE_LABEL[base]} level)",
                          {"base_role": base, "permissions": perms_json, "case_scope": case_scope})
        except Exception as e:
            if "UNIQUE" in str(e).upper():
                raise ApiError("You already have a role with that name.", 409, code="EXISTS")
            raise
        eff = L.base_perms(base); eff.update(L.jloads(perms_json, {}) or {})
        return jsonify({"ok": True, "role": {"id": rid, "label": label, "base_role": base,
                        "base_role_label": L.ROLE_LABEL[base], "member_count": 0,
                        "permissions": eff, "overrides": L.jloads(perms_json, {}) or {}, "case_scope": case_scope}}), 201

    @env.api("/roles/<int:role_id>", methods=("PATCH",), perm="manage_team")
    def edit_role(role_id):
        if not _custom_roles_enabled():
            raise ApiError("Custom roles are not available.", 400)
        b = request.get_json(silent=True) or {}
        c = env.conn()
        cur = L.one(c, "SELECT * FROM lpms_custom_roles WHERE id = ? AND firm_id = ?", (role_id, env.m["firm_id"]))
        if not cur:
            raise ApiError("Role not found.", 404)
        label = text(b["label"], 60, "Role name", required=True) if "label" in b else cur["label"]
        base = choice(b.get("base_role"), L.ROLES, "Permission level", default=cur["base_role"]) if "base_role" in b else cur["base_role"]
        cur_json = cur["permissions"] if "permissions" in cur.keys() else None
        # When the tier changes and the body didn't resend the toggles, re-diff the
        # role's current EFFECTIVE perms against the new tier so stored overrides
        # don't silently flip meaning (an override is "differs from base").
        if "permissions" not in b and base != cur["base_role"]:
            import json as _json
            eff_now = L.base_perms(cur["base_role"]); eff_now.update(L.jloads(cur_json, {}) or {})
            new_def = L.base_perms(base)
            re_diff = {k: eff_now[k] for k in L.CONFIGURABLE_PERM_KEYS if eff_now.get(k) != new_def.get(k)}
            perms_json = _json.dumps(re_diff) if re_diff else None
        else:
            perms_json = _perms_json_from_body(b, base, cur_json)
        case_scope = _case_scope_from_body(b, cur["case_scope"] if "case_scope" in cur.keys() else None)
        try:
            with env.tx() as tc:
                tc.execute("UPDATE lpms_custom_roles SET label = ?, base_role = ?, permissions = ?, case_scope = ? WHERE id = ? AND firm_id = ?",
                           (label, base, perms_json, case_scope, role_id, env.m["firm_id"]))
                # Members shown as this role must track its permission tier.
                if base != cur["base_role"]:
                    tc.execute("UPDATE lpms_members SET role = ? WHERE firm_id = ? AND custom_role_id = ?",
                               (base, env.m["firm_id"], role_id))
                env.audit("role_update", "role", role_id, f"Role “{cur['label']}” → “{label}” ({L.ROLE_LABEL[base]} level)",
                          {"base_role": base, "permissions": perms_json, "case_scope": case_scope})
        except Exception as e:
            if "UNIQUE" in str(e).upper():
                raise ApiError("You already have a role with that name.", 409, code="EXISTS")
            raise
        eff = L.base_perms(base); eff.update(L.jloads(perms_json, {}) or {})
        return jsonify({"ok": True, "role": {"id": role_id, "label": label, "base_role": base,
                        "base_role_label": L.ROLE_LABEL[base], "member_count": _role_count(env.conn(), role_id),
                        "permissions": eff, "overrides": L.jloads(perms_json, {}) or {}, "case_scope": case_scope}})

    @env.api("/roles/<int:role_id>", methods=("DELETE",), perm="manage_team")
    def delete_role(role_id):
        if not _custom_roles_enabled():
            raise ApiError("Custom roles are not available.", 400)
        c = env.conn()
        cur = L.one(c, "SELECT * FROM lpms_custom_roles WHERE id = ? AND firm_id = ?", (role_id, env.m["firm_id"]))
        if not cur:
            raise ApiError("Role not found.", 404)
        with env.tx() as tc:
            # Members keep their permission tier; they just revert to its base label.
            tc.execute("UPDATE lpms_members SET custom_role_id = NULL WHERE firm_id = ? AND custom_role_id = ?",
                       (env.m["firm_id"], role_id))
            tc.execute("DELETE FROM lpms_custom_roles WHERE id = ? AND firm_id = ?", (role_id, env.m["firm_id"]))
            env.audit("role_delete", "role", role_id, f"Deleted role “{cur['label']}”", {"base_role": cur["base_role"]})
        return jsonify({"ok": True})

    def _target_member(member_id):
        t = L.one(env.conn(), "SELECT * FROM lpms_members WHERE id = ? AND firm_id = ?", (member_id, env.m["firm_id"]))
        if not t:
            raise ApiError("Team member not found.", 404)
        return t

    @env.api("/members/<int:member_id>", methods=("PATCH",), perm="manage_team")
    def edit_member(member_id):
        b = request.get_json(silent=True) or {}
        t = _target_member(member_id)
        c = env.conn()
        _t_custom = (t["custom_role_id"] if hasattr(t, "keys") and "custom_role_id" in t.keys() else None)
        if "role" in b:
            if _custom_roles_enabled():
                role, custom_role_id = L.resolve_role(c, env.m["firm_id"], b.get("role"), default_base=t["role"])
            else:
                role, custom_role_id = choice(b.get("role"), L.ROLES, "Role", default=t["role"]), None
        else:
            role, custom_role_id = t["role"], _t_custom
        active = 1 if truthy(b.get("active", t["active"])) else 0
        name = text(b["name"], 120, "Name", required=True) if "name" in b else t["name"]
        phone = phone_of(b["phone"]) if "phone" in b else t["phone"]
        _last_senior_guard(c, t, role, active)
        if t["id"] == env.m["id"] and active == 0:
            raise ApiError("You cannot deactivate your own account here. Use “Leave practice” instead.", 409)
        if active and not t["active"] and L.member_for_user(c, t["user_id"]):
            raise ApiError("That person now belongs to another practice.", 409)
        orphaned = 0
        with env.tx() as tc:
            tc.execute("UPDATE lpms_members SET role = ?, custom_role_id = ?, active = ?, name = ?, phone = ? WHERE id = ?", (role, custom_role_id, active, name, phone, member_id))
            if active == 0:
                orphaned = tc.execute("SELECT COUNT(*) FROM lpms_cases WHERE advocate_id = ? AND closed_at IS NULL AND archived_at IS NULL", (member_id,)).fetchone()[0]
            bits = [x for x in (f"role {L.ROLE_LABEL[t['role']]} → {L.ROLE_LABEL[role]}" if role != t["role"] else "",
                                ("deactivated" if not active else "reactivated") if active != t["active"] else "") if x]
            env.audit("member_update", "member", member_id, f"{t['name']}: " + (", ".join(bits) or "details changed"), {"role": role, "active": active})
        return jsonify({"ok": True, "member": member_dict(L.one(env.conn(), "SELECT * FROM lpms_members WHERE id = ?", (member_id,)), True, _clabels(env.conn(), env.m["firm_id"])), "orphaned_cases": orphaned})

    def _still_ours(t):
        """An old membership row proves nothing: the person must be an active member of THIS firm right now (not removed, not moved to another practice)."""
        cur = L.member_for_user(env.conn(), t["user_id"])
        if not t["active"] or not cur or cur["id"] != t["id"] or cur["firm_id"] != env.m["firm_id"]:
            raise ApiError("This person is no longer an active member of your practice.", 403, code="FORBIDDEN")

    @env.api("/members/<int:member_id>/password", methods=("POST",), perm="manage_team")
    def reset_member_password(member_id):
        t = _target_member(member_id)
        _still_ours(t)
        if not t["managed"]:
            raise ApiError("This person had their own LexAmplify account before joining, so only they can change its password (use “Forgot password” on the sign-in page).", 403)
        pw = (request.get_json(silent=True) or {}).get("password") or ""
        if len(pw) < 8:
            raise ApiError("The new password must be at least 8 characters.", 400)
        if not env.set_password:
            raise ApiError("Password changes are not available here.", 501)
        env.set_password(int(t["user_id"]), pw)
        with env.tx():
            env.audit("member_password", "member", member_id, f"Password reset for {t['name']}")
        return jsonify({"ok": True})

    @env.api("/members/<int:member_id>/mfa-reset", methods=("POST",), perm="manage_team")
    def reset_member_mfa(member_id):
        t = _target_member(member_id)
        _still_ours(t)
        with env.tx() as tc:
            tc.execute("DELETE FROM lpms_mfa WHERE user_id = ?", (t["user_id"],))
            env.audit("mfa_reset", "member", member_id, f"Two-step sign-in reset for {t['name']}")
        return jsonify({"ok": True})

    # ── granular access: per-resource grants ─────────────────────────────────────────
    # A Senior Advocate (the firm's admin/owner role, perm="manage_team") can hand one
    # teammate a view- or edit-grant on a single case or client-workspace WITHOUT
    # changing their firm role. The grant only WIDENS access and is enforced by
    # utils.access.can_access (consulted as an allow-override). Firm ownership of the
    # resource is verified HERE on write, so a grant can never be issued across firms.
    # Kill switch: RESOURCE_GRANTS_ENABLED=0 makes every grant inert at read time.
    _GRANTABLE = {           # portal resource_type -> (table, title column)
        "lpms_case": ("lpms_cases", "title"),
        "workspace": ("workspaces", "name"),
    }

    def _resolve_grant_resource(rtype, rid):
        """Verify the resource exists AND belongs to the caller's firm; return its
        display title. Raises ApiError (404) otherwise — so a grant is never issued
        on another firm's resource or a non-existent id."""
        spec = _GRANTABLE.get(rtype)
        if not spec:
            raise ApiError("That resource type cannot be shared this way.", 400, code="BAD_RESOURCE_TYPE")
        table, title_col = spec
        rid_i = as_int(rid)
        if not rid_i:
            raise ApiError("A valid resource id is required.", 400)
        try:
            row = L.one(env.conn(), f"SELECT firm_id, {title_col} AS title FROM {table} WHERE id = ?", (rid_i,))
        except Exception:
            row = None
        if not row or row["firm_id"] != env.m["firm_id"]:
            raise ApiError("That resource is not part of your practice.", 404)
        return rid_i, (row["title"] or f"{rtype} #{rid_i}")

    def _grant_view(g_row, titles=None):
        d = dict(g_row)
        if titles is not None:
            d["resource_title"] = titles.get((d["resource_type"], str(d["resource_id"])))
        return d

    @env.api("/members/<int:member_id>/grants", perm="manage_team")
    def list_member_grants(member_id):
        from utils import resource_grants as RG
        t = _target_member(member_id)
        rows = RG.list_for_user(env.m["firm_id"], t["user_id"])
        # Best-effort resource titles for the ones we can name.
        titles = {}
        for r in rows:
            spec = _GRANTABLE.get(r["resource_type"])
            if not spec:
                continue
            table, title_col = spec
            tr = L.one(env.conn(), f"SELECT {title_col} AS title FROM {table} WHERE id = ?", (as_int(r["resource_id"]),))
            if tr:
                titles[(r["resource_type"], str(r["resource_id"]))] = tr["title"]
        return jsonify({"grants": [_grant_view(r, titles) for r in rows],
                        "grantable": [{"type": k} for k in _GRANTABLE]})

    @env.api("/members/<int:member_id>/grants", methods=("POST",), perm="manage_team")
    def create_member_grant(member_id):
        from utils import resource_grants as RG
        b = request.get_json(silent=True) or {}
        t = _target_member(member_id)
        if not t["active"]:
            raise ApiError("That person is not an active member of your practice.", 409)
        rtype = (b.get("resource_type") or "").strip()
        level = (b.get("level") or "").strip().lower()
        if level not in RG.LEVELS:
            raise ApiError("Access level must be ‘view’ or ‘edit’.", 400, code="BAD_LEVEL")
        rid, title = _resolve_grant_resource(rtype, b.get("resource_id"))
        if not RG.grant(env.m["firm_id"], t["user_id"], rtype, rid, level, granted_by=env.m["user_id"]):
            raise ApiError("Could not save that access grant.", 500)
        with env.tx():
            env.audit("grant_add", "member", member_id,
                      f"{t['name']} granted {level} on {title}",
                      {"resource_type": rtype, "resource_id": rid, "level": level})
        return jsonify({"ok": True, "grant": {"resource_type": rtype, "resource_id": rid,
                                              "level": level, "resource_title": title}}), 201

    @env.api("/members/<int:member_id>/grants", methods=("DELETE",), perm="manage_team")
    def revoke_member_grant(member_id):
        from utils import resource_grants as RG
        b = request.get_json(silent=True) or {}
        t = _target_member(member_id)
        rtype = (b.get("resource_type") or "").strip()
        rid = as_int(b.get("resource_id"))
        if rtype not in _GRANTABLE or not rid:
            raise ApiError("Specify which grant to remove.", 400)
        removed = RG.revoke(env.m["firm_id"], t["user_id"], rtype, rid, revoked_by=env.m["user_id"])
        if removed:
            with env.tx():
                env.audit("grant_revoke", "member", member_id,
                          f"{t['name']}: access to {rtype} #{rid} removed",
                          {"resource_type": rtype, "resource_id": rid})
        return jsonify({"ok": True, "removed": bool(removed)})

    @env.api("/members/leave", methods=("POST",))
    def leave_practice():
        t, c = env.m, env.conn()
        _last_senior_guard(c, t, new_active=0)
        with env.tx() as tc:
            tc.execute("UPDATE lpms_members SET active = 0 WHERE id = ?", (t["id"],))
            env.audit("member_leave", "member", t["id"], f"{t['name']} left the practice", member=t)
        return jsonify({"ok": True})

    # ── settings ────────────────────────────────────────────────────────────────────
    def settings_payload():
        c, m, st = env.conn(), env.m, env.settings
        out = {"firm_name": m["firm_name"], "channels": st["channels"], "triggers": st["triggers"], "reminder_days": st["reminder_days"],
               "recipients": st["recipients"], "client_email_reminders": st["client_email_reminders"], "junior_create_cases": st["junior_create_cases"],
               "junior_scope": st["junior_scope"], "default_court": st["default_court"], "mfa_required": st["mfa_required"],
               "ip_enabled": st["ip_enabled"], "ip_allow": st["ip_allow"], "your_ip": env.ip(), "email_configured": bool(env.email_configured()),
               "onboarding": st.get("onboarding", {})}
        if m["role"] != "senior":
            out["ip_allow"] = []                                  # the firm's network addresses are for Senior Advocates only
        if m["role"] == "senior":
            out["outbox"] = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) AS n FROM lpms_outbox WHERE firm_id = ? GROUP BY status", (m["firm_id"],))}
            run = L.one(c, "SELECT ran_at, summary FROM lpms_reminder_runs WHERE firm_id = ?", (m["firm_id"],))
            out["last_run"] = {"at": run["ran_at"], "summary": L.jloads(run["summary"], {})} if run else None
        return out

    @env.api("/settings", settings_route=True)
    def get_settings():
        return jsonify(settings_payload())

    @env.api("/settings", methods=("PUT",), perm="manage_settings", settings_route=True, exempt_mfa=False)
    def put_settings():
        b = request.get_json(silent=True) or {}
        c, m = env.conn(), env.m
        cur = dict(env.settings)
        new = {k: (dict(v) if isinstance(v, dict) else v) for k, v in cur.items()}
        if "reminder_days" in b:
            raw_days = b["reminder_days"] if b["reminder_days"] is not None else []
            if not isinstance(raw_days, list) or any(isinstance(x, (bool, dict, list)) or as_int(x) is None for x in raw_days):
                raise ApiError("Reminder days must be a list of numbers, like [7, 3, 1].", 400)
            days = sorted({as_int(x) for x in raw_days})
            if any(d not in ALLOWED_REMINDER_DAYS for d in days):
                raise ApiError(f"Reminder days can be any of: {', '.join(map(str, ALLOWED_REMINDER_DAYS))}.", 400)
            new["reminder_days"] = sorted(days, reverse=True)
        for key in ("channels", "triggers"):
            if isinstance(b.get(key), dict):
                new[key].update({k: bool(v) for k, v in b[key].items() if k in new[key]})
        if "recipients" in b:
            new["recipients"] = choice(b["recipients"], ["advocate", "advocate_and_seniors"], "Recipients")
        if "junior_scope" in b:
            new["junior_scope"] = choice(b["junior_scope"], ["assigned", "all"], "Junior access")
        for k in ("client_email_reminders", "junior_create_cases"):
            if k in b:
                new[k] = bool(b[k])
        if "default_court" in b:
            new["default_court"] = text(b["default_court"], 120) or ""
        if "mfa_required" in b:
            want = bool(b["mfa_required"])
            if want and not L.mfa_enabled(c, env.uid()):
                raise ApiError("Turn on two-step sign-in for your own account first, then require it for everyone.", 400, code="MFA_SELF")
            new["mfa_required"] = want
        if "ip_allow" in b or "ip_enabled" in b:
            allow = b.get("ip_allow", new["ip_allow"])
            if isinstance(allow, str):
                allow = [x for x in allow.replace(",", "\n").split() if x]
            if allow is not None and (not isinstance(allow, list) or not all(isinstance(x, str) for x in allow)):
                raise ApiError("The allowed addresses must be a list of IP addresses or ranges.", 400)
            clean = []
            for a in allow or []:
                try:
                    L.parse_ip_entry(a)
                except ValueError:
                    raise ApiError(f"“{a}” is not a valid IP address or range (like 203.0.113.7 or 203.0.113.0/24).", 400)
                if a.strip() not in clean:
                    clean.append(a.strip())
            enabled = bool(b.get("ip_enabled", new["ip_enabled"]))
            if enabled and not clean:
                raise ApiError("Add at least one allowed address before turning the list on.", 400)
            if enabled and not L.ip_allowed(env.ip(), clean):
                raise ApiError(f"Your own address ({env.ip()}) is not on this list, and saving it would lock you out. Add it first.", 400, code="IP_SELF_LOCKOUT")
            new["ip_allow"], new["ip_enabled"] = clean, enabled
        if "onboarding" in b and isinstance(b["onboarding"], dict):
            allowed = {
                "wizard_completed", "wizard_step", "tour_completed", "tours_seen",
                # Richer onboarding profile (lexlegis-style multi-step wizard). All of
                # these live in the firm settings JSON blob — no schema change needed.
                "first_name", "last_name", "country", "phone",      # about you
                "persona",                                           # what best describes you
                "practice_type",                                     # firm size / where you work
                "practice_areas",                                    # up to 5 areas of law
                "use_cases",                                         # what they'll use it for
                "reading_type", "reading_text",                      # reading font + size
                "first_matter",                                      # intended first matter name
                "plan_interest",                                     # plan they leaned toward
            }
            new["onboarding"].update({k: v for k, v in b["onboarding"].items() if k in allowed})
        name = text(b["firm_name"], 120, "Practice name", required=True) if "firm_name" in b else m["firm_name"]
        changed = [k for k in new if new[k] != cur.get(k)] + (["firm_name"] if name != m["firm_name"] else [])
        with env.tx() as tc:
            tc.execute("UPDATE lpms_firms SET name = ?, settings = ? WHERE id = ?", (name, L.jdump({k: v for k, v in new.items()}), m["firm_id"]))
            if changed:
                env.audit("settings_update", "firm", m["firm_id"], "Settings changed: " + ", ".join(changed), {"changed": changed})
        g_m = L.member_for_user(env.conn(), env.uid())
        from flask import g
        g.lpms_member, g.lpms_settings = g_m, L.firm_settings(env.conn(), m["firm_id"])
        return jsonify(settings_payload())

    @env.api("/reminders/run", methods=("POST",), perm="manage_settings")
    def run_reminders_now():
        with env.tx() as c:
            counts = L.run_reminders(c, env.m["firm_id"])
            env.audit("notification_run", "firm", env.m["firm_id"], "Reminder check run", counts)
        kick()
        return jsonify({"ok": True, "counts": counts})

    # ── two-step sign-in ────────────────────────────────────────────────────────────
    def _audit_user(c, action, summary):
        m = L.member_for_user(c, env.uid())
        if m:
            L.audit(c, m["firm_id"], m["user_id"], m["name"], action, "user", m["user_id"], summary, ip=env.ip())

    @env.api("/mfa", firm=False)
    def mfa_state():
        return jsonify(me_payload(env.uid())["mfa"])

    @env.api("/mfa/setup", methods=("POST",), firm=False)
    def mfa_setup():
        uid, c = env.uid(), env.conn()
        if L.mfa_enabled(c, uid):
            raise ApiError("Two-step sign-in is already on. Turn it off first to set it up again.", 409)
        user = env.get_user(uid) or {}
        secret = L.new_totp_secret()
        with env.tx() as tc:
            tc.execute("INSERT INTO lpms_mfa (user_id, secret, enabled, created_at) VALUES (?,?,0,?) ON CONFLICT(user_id) DO UPDATE SET secret = excluded.secret, enabled = 0, "
                       "last_step = 0, failures = 0, locked_until = 0, recovery = '[]'", (uid, L.seal(secret), L.now_iso()))
        uri = L.otpauth_uri(secret, user.get("email") or f"user{uid}")
        return jsonify({"secret": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)), "uri": uri, "qr": L.qr_svg(uri)})

    @env.api("/mfa/enable", methods=("POST",), firm=False)
    def mfa_enable():
        uid, c = env.uid(), env.conn()
        r = L.mfa_row(c, uid)
        if not r or r["enabled"]:
            raise ApiError("Start the setup first.", 409)
        step = L.totp_check(L.unseal(r["secret"]), (request.get_json(silent=True) or {}).get("code"), 0)
        if not step:
            raise ApiError("That code is not right. Check the app and try again — the code changes every 30 seconds.", 400, code="MFA_INVALID")
        codes, hashes = L.make_recovery_codes()
        with env.tx() as tc:
            tc.execute("UPDATE lpms_mfa SET enabled = 1, last_step = ?, recovery = ?, enabled_at = ?, failures = 0 WHERE user_id = ?", (step, L.jdump(hashes), L.now_iso(), uid))
            _audit_user(tc, "mfa_enabled", "Two-step sign-in turned on")
        return jsonify({"ok": True, "recovery_codes": codes})

    @env.api("/mfa/disable", methods=("POST",), firm=False, exempt_mfa=True)
    def mfa_disable():
        uid, c = env.uid(), env.conn()
        m = L.member_for_user(c, uid)
        if m and L.firm_settings(c, m["firm_id"]).get("mfa_required"):
            raise ApiError("Your practice requires two-step sign-in, so it cannot be turned off.", 409)
        with env.tx() as tc:
            res, detail = L.mfa_verify(tc, uid, (request.get_json(silent=True) or {}).get("code"))
            if res == "ok":
                tc.execute("DELETE FROM lpms_mfa WHERE user_id = ?", (uid,))
                _audit_user(tc, "mfa_disabled", "Two-step sign-in turned off")
        if res == "locked":
            raise ApiError(f"Too many wrong codes. Try again in {max(1, detail // 60)} minute(s).", 429, code="MFA_LOCKED")
        if res == "bad":
            raise ApiError("That code is not right.", 400, code="MFA_INVALID")
        return jsonify({"ok": True})

    @env.api("/mfa/recovery", methods=("POST",), firm=False)
    def mfa_new_recovery():
        uid = env.uid()
        codes, hashes = L.make_recovery_codes()
        with env.tx() as tc:
            res, detail = L.mfa_verify(tc, uid, (request.get_json(silent=True) or {}).get("code"))
            if res == "ok" and L.mfa_enabled(tc, uid):
                tc.execute("UPDATE lpms_mfa SET recovery = ? WHERE user_id = ?", (L.jdump(hashes), uid))
                _audit_user(tc, "mfa_recovery", "New recovery codes created")
        if res != "ok" or not L.mfa_enabled(env.conn(), uid):
            raise ApiError("That code is not right." if res == "bad" else "Two-step sign-in is not on.", 400, code="MFA_INVALID")
        return jsonify({"ok": True, "recovery_codes": codes})

    # ── notifications ───────────────────────────────────────────────────────────────
    @env.api("/notifications")
    def notifications():
        sweep_if_due()
        c, uid = env.conn(), env.uid()
        lim = min(max(as_int(request.args.get("limit"), 30), 1), 100)
        where, params = "user_id = ? AND firm_id = ?", [uid, env.m["firm_id"]]
        if truthy(request.args.get("unread")):
            where += " AND read_at IS NULL"
        if as_int(request.args.get("before")):
            where += " AND id < ?"
            params.append(as_int(request.args.get("before")))
        items = L.rows(c, f"SELECT id, kind, title, body, link, case_id, created_at, read_at FROM lpms_notifications WHERE {where} ORDER BY id DESC LIMIT ?", params + [lim + 1])
        more = len(items) > lim
        unread = c.execute("SELECT COUNT(*) FROM lpms_notifications WHERE user_id = ? AND firm_id = ? AND read_at IS NULL", (uid, env.m["firm_id"])).fetchone()[0]
        return jsonify({"items": items[:lim], "more": more, "unread": unread})

    @env.api("/notifications/<int:nid>/read", methods=("POST",))
    def read_notification(nid):
        with env.tx() as c:
            c.execute("UPDATE lpms_notifications SET read_at = COALESCE(read_at, ?) WHERE id = ? AND user_id = ?", (L.now_iso(), nid, env.uid()))
        return jsonify({"ok": True})

    @env.api("/notifications/read-all", methods=("POST",))
    def read_all_notifications():
        with env.tx() as c:
            c.execute("UPDATE lpms_notifications SET read_at = ? WHERE user_id = ? AND firm_id = ? AND read_at IS NULL", (L.now_iso(), env.uid(), env.m["firm_id"]))
        return jsonify({"ok": True})

    # ── audit ───────────────────────────────────────────────────────────────────────
    def audit_where():
        a = request.args
        where, params = ["firm_id = :fid"], {"fid": env.m["firm_id"]}
        if a.get("group") in AUDIT_GROUPS:
            ors = []
            for i, pat in enumerate(AUDIT_GROUPS[a["group"]]):
                params[f"g{i}"] = pat
                ors.append(f"action LIKE :g{i}" if "%" in pat else f"action = :g{i}")
            where.append("(" + " OR ".join(ors) + ")")
        if a.get("action"):
            params["act"] = a["action"]
            where.append("action = :act")
        if as_int(a.get("user_id")):
            params["uid"] = as_int(a.get("user_id"))
            where.append("user_id = :uid")
        if a.get("q"):
            params["q"] = like(a["q"])
            where.append("(LOWER(summary) LIKE :q OR LOWER(COALESCE(actor,'')) LIKE :q OR COALESCE(ip,'') LIKE :q)")
        if a.get("from"):
            params["f"] = date_of(a["from"])
            where.append("date(at) >= :f")
        if a.get("to"):
            params["t"] = date_of(a["to"])
            where.append("date(at) <= :t")
        return " AND ".join(where), params

    @env.api("/audit", perm="view_audit")
    def audit_list():
        c = env.conn()
        where, params = audit_where()
        per = min(max(as_int(request.args.get("per_page"), 40), 1), 200)
        page = min(max(as_int(request.args.get("page"), 1), 1), 100000)
        total = c.execute(f"SELECT COUNT(*) FROM lpms_audit WHERE {where}", params).fetchone()[0]
        items = L.rows(c, f"SELECT id, user_id, actor, action, entity, entity_id, summary, detail, ip, at FROM lpms_audit WHERE {where} ORDER BY id DESC LIMIT :lim OFFSET :off",
                       {**params, "lim": per, "off": (page - 1) * per})
        for it in items:
            it["detail"] = L.jloads(it["detail"], None)
        return jsonify({"items": items, "total": total, "page": page, "per_page": per})

    @env.api("/audit/verify", perm="view_audit")
    def audit_verify():
        return jsonify(L.verify_audit(env.conn(), env.m["firm_id"]))

    @env.api("/audit/export.csv", perm="view_audit")
    def audit_csv():
        c = env.conn()
        where, params = audit_where()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["When (UTC)", "Who", "Action", "What", "Address"])
        safe = lambda v: ("'" + str(v)) if str(v or "")[:1] in ("=", "+", "-", "@", "\t", "\r") else ("" if v is None else str(v))
        for r in c.execute(f"SELECT at, actor, action, summary, ip FROM lpms_audit WHERE {where} ORDER BY id DESC LIMIT 20000", params):
            w.writerow([safe(r["at"]), safe(r["actor"]), safe(r["action"]), safe(r["summary"]), safe(r["ip"])])
        with env.tx():
            env.audit("report_export", "audit", None, "Audit log exported as CSV")
        return Response(buf.getvalue().encode("utf-8-sig"), mimetype="text/csv", headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'})

    @env.api("/me/logins")
    def my_logins():
        items = L.rows(env.conn(), "SELECT action, summary, ip, at FROM lpms_audit WHERE firm_id = ? AND user_id = ? AND action IN ('login','login_failed','mfa_failed','mfa_locked') "
                                   "ORDER BY id DESC LIMIT 15", (env.m["firm_id"], env.uid()))
        return jsonify({"items": items})

    # ── search ──────────────────────────────────────────────────────────────────────
    @env.api("/search")
    def search():
        q = (request.args.get("q") or "").strip()
        if len(q) < 2:
            return jsonify({"cases": [], "clients": [], "parties": [], "rti": [], "members": []})
        c, m = env.conn(), env.m
        vis, vp = L.case_visible_sql(m, "c")
        params = {"q": q}
        extra = R.case_filters_sql({"q": q, "archived": "all"}, params)
        params.update(vp)
        today = L.today_ist().isoformat()
        cases = L.rows(c, "SELECT c.id, c.case_no, c.title, c.court, c.status, c.case_type, c.archived_at, cl.name AS client_name, ad.name AS advocate_name, "
                          "(SELECT MIN(h.hearing_date) FROM lpms_hearings h WHERE h.case_id = c.id AND h.status = 'scheduled' AND h.hearing_date >= :today) AS next_hearing "
                          f"FROM lpms_cases c LEFT JOIN lpms_clients cl ON cl.id = c.client_id LEFT JOIN lpms_members ad ON ad.id = c.advocate_id WHERE {vis} {extra} "
                          "ORDER BY (c.case_key = :exact) DESC, c.updated_at DESC LIMIT 8", {**params, "today": today, "exact": L.norm_key(q)})
        lk = like(q)
        clients = L.rows(c, "SELECT id, name, phone, email FROM lpms_clients WHERE firm_id = ? AND archived = 0 AND (LOWER(name) LIKE ? OR COALESCE(phone,'') LIKE ? OR LOWER(COALESCE(email,'')) LIKE ?) "
                            "ORDER BY name COLLATE NOCASE LIMIT 6", (m["firm_id"], lk, lk, lk))
        parties = L.rows(c, "SELECT pt.id, pt.name, pt.role, c.id AS case_id, c.case_no, c.title FROM lpms_parties pt JOIN lpms_cases c ON c.id = pt.case_id "
                            f"WHERE {vis} AND LOWER(pt.name) LIKE :lk ORDER BY pt.name COLLATE NOCASE LIMIT 6", {**vp, "lk": lk})
        gate_r, gp = env.case_gate("r.case_id")
        rti = L.rows(c, "SELECT r.id, r.subject, r.department, r.status FROM lpms_rti r WHERE r.firm_id = :fid AND (LOWER(r.subject) LIKE :lk OR LOWER(r.department) LIKE :lk OR LOWER(COALESCE(r.reference_no,'')) LIKE :lk) "
                     f"AND {gate_r} LIMIT 4", {**gp, "lk": lk})
        members_ = L.rows(c, "SELECT id, name, role FROM lpms_members WHERE firm_id = ? AND active = 1 AND LOWER(name) LIKE ? LIMIT 4", (m["firm_id"], lk))
        return jsonify({"cases": cases, "clients": clients, "parties": parties, "rti": rti, "members": members_})

    # ── dashboard ───────────────────────────────────────────────────────────────────
    @env.api("/dashboard")
    def dashboard():
        sweep_if_due()
        c, m, st = env.conn(), env.m, env.settings
        scope = request.args.get("scope") if request.args.get("scope") in ("mine", "firm") else ("firm" if m["role"] == "senior" else "mine")
        today = L.today_ist()
        t_s = today.isoformat()
        vis, vp = L.case_visible_sql(m, "c")
        mine_c = " AND c.advocate_id = :mid" if scope == "mine" else ""
        mine_h = " AND COALESCE(h.advocate_id, c.advocate_id) = :mid" if scope == "mine" else ""
        base = {**vp, "today": t_s}
        gate_r, gp = env.case_gate("r.case_id")
        gate_f, gpf = env.case_gate("f.case_id")

        today_h = R.hearing_rows(c, m, f"AND h.hearing_date = :d AND h.status != 'cancelled'{mine_h}", {"d": t_s, "mid": m["id"]},
                                 order="COALESCE(h.court, c.court), h.hall_no, CAST(h.serial_no AS INTEGER), h.hearing_time")
        upcoming = R.hearing_rows(c, m, f"AND h.status = 'scheduled' AND h.hearing_date > :d AND h.hearing_date <= :e{mine_h}",
                                  {"d": t_s, "e": (today + timedelta(days=14)).isoformat(), "mid": m["id"]})[:30]

        def hrow(h):
            return {"id": h["id"], "case_id": h["case_id"], "case_no": h["case_no"], "title": h["title"], "date": h["hearing_date"], "time": h["hearing_time"],
                    "court": h["court"] or h["case_court"], "hall_no": h["hall_no"], "serial_no": h["serial_no"], "purpose": h["purpose"], "status": h["status"],
                    "advocate": h["advocate_name"], "client": h["client_name"], "has_phone": bool(h["client_phone"])}

        counts = {
            "active": c.execute(f"SELECT COUNT(*) FROM lpms_cases c WHERE {vis} AND c.closed_at IS NULL AND c.archived_at IS NULL{mine_c}", {**base, "mid": m["id"]}).fetchone()[0],
            "closed_month": c.execute(f"SELECT COUNT(*) FROM lpms_cases c WHERE {vis} AND c.closed_at >= :ms{mine_c}", {**base, "ms": today.replace(day=1).isoformat(), "mid": m["id"]}).fetchone()[0],
            "today": len(today_h),
            "week": c.execute(f"SELECT COUNT(*) FROM lpms_hearings h JOIN lpms_cases c ON c.id = h.case_id WHERE {vis} AND c.archived_at IS NULL AND h.status = 'scheduled' "
                              f"AND h.hearing_date BETWEEN :today AND :e{mine_h}", {**base, "e": (today + timedelta(days=6)).isoformat(), "mid": m["id"]}).fetchone()[0],
            "rti_open": c.execute(f"SELECT COUNT(*) FROM lpms_rti r WHERE r.firm_id = :fid AND r.status NOT IN ('closed','draft') AND {gate_r}", gp).fetchone()[0],
        }

        # pending actions: things somebody has to do
        pending = []
        for h in c.execute("SELECT h.id, h.hearing_date, c.id AS cid, c.case_no, c.title FROM lpms_hearings h JOIN lpms_cases c ON c.id = h.case_id "
                           f"WHERE {vis} AND c.archived_at IS NULL AND h.status = 'scheduled' AND h.hearing_date < :today{mine_h} ORDER BY h.hearing_date LIMIT 8",
                           {**base, "mid": m["id"]}):
            pending.append({"kind": "hearing_update", "severity": "overdue", "title": f"Record what happened — {h['title']}", "sub": f"{h['case_no']} · hearing was on {L.nice_date(h['hearing_date'])}",
                            "link": f"/practice/cases/{h['cid']}?tab=proceedings&hearing={h['id']}", "date": h["hearing_date"]})
        for cs in c.execute(f"SELECT c.id, c.case_no, c.title, c.next_action, c.next_action_due FROM lpms_cases c WHERE {vis} AND c.archived_at IS NULL AND c.closed_at IS NULL "
                            f"AND c.next_action IS NOT NULL AND c.next_action != '' AND c.next_action_due IS NOT NULL AND c.next_action_due <= :soon{mine_c} "
                            "ORDER BY c.next_action_due LIMIT 8", {**base, "soon": (today + timedelta(days=3)).isoformat(), "mid": m["id"]}):
            late = cs["next_action_due"] < t_s
            pending.append({"kind": "action", "severity": "overdue" if late else "soon", "title": cs["next_action"], "sub": f"{cs['title']} · due {L.nice_date(cs['next_action_due'])}",
                            "link": f"/practice/cases/{cs['id']}", "date": cs["next_action_due"]})
        for r in c.execute(f"SELECT r.id, r.subject, r.department, r.status, r.response_due, r.appeal_due FROM lpms_rti r WHERE r.firm_id = :fid AND r.status IN ('filed','replied','partial','rejected') AND {gate_r}", gp):
            due = r["response_due"] if r["status"] == "filed" else r["appeal_due"]
            if due and due <= (today + timedelta(days=7)).isoformat():
                pending.append({"kind": "rti", "severity": "overdue" if due < t_s else "soon", "title": ("RTI reply due: " if r["status"] == "filed" else "RTI appeal due: ") + r["subject"],
                                "sub": f"{r['department']} · {L.nice_date(due)}", "link": "/practice/rti", "date": due})
        for f in c.execute("SELECT f.id, f.note, f.due_date, f.case_id, cl.name FROM lpms_followups f LEFT JOIN lpms_clients cl ON cl.id = f.client_id "
                           f"WHERE f.firm_id = :fid AND f.status = 'open' AND f.due_date <= :t AND {gate_f} ORDER BY f.due_date LIMIT 6", {**gpf, "t": t_s}):
            pending.append({"kind": "followup", "severity": "overdue" if f["due_date"] < t_s else "soon", "title": f"Follow up{(' with ' + f['name']) if f['name'] else ''}",
                            "sub": f"{f['note']} · {L.nice_date(f['due_date'])}", "link": f"/practice/cases/{f['case_id']}" if f["case_id"] else "/practice/clients", "date": f["due_date"]})
        nodate = L.rows(c, f"SELECT c.id, c.case_no, c.title FROM lpms_cases c WHERE {vis} AND c.closed_at IS NULL AND c.archived_at IS NULL AND c.status = 'Active'{mine_c} "
                           "AND NOT EXISTS (SELECT 1 FROM lpms_hearings h WHERE h.case_id = c.id AND h.status = 'scheduled' AND h.hearing_date >= :today) "
                           "ORDER BY c.updated_at DESC LIMIT 4", {**base, "mid": m["id"]})
        for x in nodate:
            pending.append({"kind": "no_date", "severity": "info", "title": f"No next hearing date — {x['title']}", "sub": x["case_no"], "link": f"/practice/cases/{x['id']}", "date": None})
        rank = {"overdue": 0, "soon": 1, "info": 2}
        pending.sort(key=lambda p: (rank[p["severity"]], p["date"] or "9999"))

        recent = L.rows(c, "SELECT c.id, c.case_no, c.title, c.court, c.status, c.priority, c.updated_at, cl.name AS client_name, ad.name AS advocate_name, "
                           "(SELECT t.title FROM lpms_timeline t WHERE t.case_id = c.id ORDER BY t.id DESC LIMIT 1) AS last_event "
                           f"FROM lpms_cases c LEFT JOIN lpms_clients cl ON cl.id = c.client_id LEFT JOIN lpms_members ad ON ad.id = c.advocate_id WHERE {vis} AND c.archived_at IS NULL{mine_c} "
                           "ORDER BY c.updated_at DESC, c.id DESC LIMIT 8", {**vp, "mid": m["id"]})

        notes = L.rows(c, "SELECT id, kind, title, body, link, created_at, read_at FROM lpms_notifications WHERE user_id = ? AND firm_id = ? ORDER BY id DESC LIMIT 6", (env.uid(), m["firm_id"]))
        unread = c.execute("SELECT COUNT(*) FROM lpms_notifications WHERE user_id = ? AND firm_id = ? AND read_at IS NULL", (env.uid(), m["firm_id"])).fetchone()[0]

        docs = []
        try:
            raw = L.rows(c, "SELECT d.doc_id, COALESCE(cv.smart_title, cv.title) AS title, d.doc_class, d.created_at, d.uploaded_by, cv.case_id FROM dms_docs d JOIN case_vault cv ON cv.id = d.doc_id "
                            "WHERE cv.case_id LIKE 'lpms:%' AND d.deleted_at IS NULL AND d.is_current = 1 ORDER BY d.created_at DESC, d.doc_id DESC LIMIT 60")
            ids = [int(r["case_id"].split(":")[1]) for r in raw if r["case_id"].split(":")[1].isdigit()]
            if ids:
                ok = {r["id"]: r for r in L.rows(c, f"SELECT c.id, c.title, c.case_no FROM lpms_cases c WHERE {vis} AND c.id IN ({','.join(str(int(i)) for i in ids)})", vp)}
                by_user = {r["user_id"]: r["name"] for r in L.members_of(c, m["firm_id"], active_only=False)}
                for r in raw:
                    cid = int(r["case_id"].split(":")[1])
                    if cid in ok and len(docs) < 8:
                        docs.append({"id": r["doc_id"], "title": r["title"], "doc_class": r["doc_class"] or "Unclassified", "created_at": r["created_at"], "case_id": cid,
                                     "case_title": ok[cid]["title"], "case_no": ok[cid]["case_no"], "by": by_user.get(r["uploaded_by"])})
        except Exception:                                    # the Document Hub tables may not exist on a brand-new database
            docs = []

        act = {"c.case_type": "types", "COALESCE(c.category, 'Uncategorised')": "categories", "c.status": "statuses"}
        cats = {}
        for col, key in act.items():
            cats[key] = L.rows(c, f"SELECT {col} AS label, COUNT(*) AS n FROM lpms_cases c WHERE {vis} AND c.archived_at IS NULL{mine_c} AND "
                                  f"{'c.closed_at IS NULL' if key != 'statuses' else '1=1'} GROUP BY label ORDER BY n DESC LIMIT 10", {**vp, "mid": m["id"]})

        workload = []
        vis_all, vp_all = L.case_visible_sql(m, "c")
        for a in L.members_of(c, m["firm_id"]):
            if a["role"] == "staff":
                continue
            p_ = {**vp_all, "a": a["id"], "today": t_s, "w": (today + timedelta(days=6)).isoformat()}
            workload.append({
                "id": a["id"], "name": a["name"], "role": a["role"],
                "active": c.execute(f"SELECT COUNT(*) FROM lpms_cases c WHERE {vis_all} AND c.advocate_id = :a AND c.closed_at IS NULL AND c.archived_at IS NULL", p_).fetchone()[0],
                "today": c.execute(f"SELECT COUNT(*) FROM lpms_hearings h JOIN lpms_cases c ON c.id = h.case_id WHERE {vis_all} AND COALESCE(h.advocate_id, c.advocate_id) = :a "
                                   "AND h.hearing_date = :today AND h.status != 'cancelled' AND c.archived_at IS NULL", p_).fetchone()[0],
                "week": c.execute(f"SELECT COUNT(*) FROM lpms_hearings h JOIN lpms_cases c ON c.id = h.case_id WHERE {vis_all} AND COALESCE(h.advocate_id, c.advocate_id) = :a "
                                  "AND h.hearing_date BETWEEN :today AND :w AND h.status = 'scheduled' AND c.archived_at IS NULL", p_).fetchone()[0],
                "overdue": L.pending_counts(c, a, st, today)["hearings"],
            })
        return jsonify({"scope": scope, "date": t_s, "counts": counts, "today": [hrow(h) for h in today_h], "upcoming": [hrow(h) for h in upcoming], "pending": pending[:14],
                        "pending_total": len(pending), "recent": recent, "notifications": notes, "unread": unread, "documents": docs, "summary": cats, "workload": workload})
