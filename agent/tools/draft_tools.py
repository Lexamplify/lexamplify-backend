"""Auto-Draft Studio tools: saved drafts (list/save) and letterheads
(list / choose active template). saved_drafts columns mirror
routes/draft_engine_routes.py:905; letterheads are per-user
(routes/letterhead_routes.py), not workspace-scoped."""
import sqlite3
import uuid

from agent.tools.registry import Tool, register, VERIFIED_SUCCESS, VERIFIED_FAILURE


def _conn(db_path):
    c = sqlite3.connect(db_path, timeout=15)
    c.row_factory = sqlite3.Row
    return c


def _list_drafts(ctx, inputs):
    with _conn(ctx["db_path"]) as c:
        try:
            rows = c.execute("SELECT id, title, summary FROM saved_drafts WHERE owner_user_id=? "
                             "ORDER BY rowid DESC LIMIT 20", (ctx["user_id"],)).fetchall()
        except sqlite3.OperationalError:
            rows = []
    return {"drafts": [dict(r) for r in rows], "count": len(rows)}


register(Tool(
    name="list_drafts",
    description="List the user's saved drafts from Auto-Draft Studio.",
    required_inputs=[], risk="A",
    run=_list_drafts,
    verify=lambda c, i, o: (VERIFIED_SUCCESS, f"query returned {o['count']} drafts"),
))


def _draft_html(text):
    """Turn the assistant's drafted text into simple HTML for the editor."""
    import html as _html, re as _re
    blocks = []
    for p in str(text or "").split("\n\n"):
        esc = _re.sub(r"^\s*#{1,6}\s*", "", p)
        esc = _html.escape(esc).replace("\n", "<br/>")
        esc = _re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", esc)
        if esc.strip():
            blocks.append(f"<p>{esc}</p>")
    return "<div>" + "".join(blocks) + "</div>"


def _save_draft(ctx, inputs):
    """Create a real draft in the Auto-Draft Studio (draft_sessions) so it shows
    in Recent Drafts and opens in the editor — not the legacy saved_drafts store."""
    import json as _json
    from database import db
    from models.draft_session import DraftSession, DraftVersion
    _ws = ctx.get("workspace_id")
    if _ws in (None, ""):
        try:
            from utils.workspace_scope import current_workspace_id
            _ws = current_workspace_id()
        except Exception:
            _ws = None
    try:
        _ws = int(_ws) if _ws not in (None, "") else None
    except (TypeError, ValueError):
        _ws = None
    s = DraftSession(user_id=ctx["user_id"], doc_type="general_notice",
                     title=str(inputs["title"])[:200], facts_json="{}", status="done",
                     workspace_id=_ws)
    db.session.add(s)
    db.session.flush()
    db.session.add(DraftVersion(session_id=s.id, user_id=ctx["user_id"], facts_hash="",
                                document_json=_json.dumps({"html": _draft_html(inputs["text"])}),
                                note="Drafted by the assistant"))
    db.session.commit()
    return {"draft_id": s.id, "title": inputs["title"], "draft_text": inputs["text"],
            "navigate_to": f"/draft/{s.id}"}


def _verify_save(ctx, i, out):
    from models.draft_session import DraftSession
    did = (out or {}).get("draft_id")
    row = DraftSession.query.filter_by(id=did, user_id=ctx["user_id"]).first() if did else None
    return ((VERIFIED_SUCCESS, f"draft_session {did} created in Auto-Draft Studio") if row
            else (VERIFIED_FAILURE, "draft not found after save"))


register(Tool(
    name="save_draft",
    description="Draft a document, note, letter or email and save it as a named draft the user can open, "
                "edit, print and share in Auto-Draft Studio. Use this whenever the user asks to DRAFT or WRITE "
                "something — e.g. 'draft a note to the client', 'write a letter', 'draft an email'. Compose the "
                "full text yourself and pass it. Requires title and text.",
    required_inputs=["title", "text"], optional_inputs=["summary"], risk="B",
    run=_save_draft, verify=_verify_save,
))


def _list_letterheads(ctx, inputs):
    with _conn(ctx["db_path"]) as c:
        try:
            rows = c.execute("SELECT id, name, is_default, active_template, "
                             "template_docx IS NOT NULL AS has_firm_template, "
                             "counterparty_template_docx IS NOT NULL AS has_counterparty_template "
                             "FROM letterheads WHERE user_id=?", (ctx["user_id"],)).fetchall()
        except sqlite3.OperationalError:
            rows = []
    return {"letterheads": [dict(r) for r in rows], "count": len(rows)}


register(Tool(
    name="list_letterheads",
    description="List the user's letterheads and which template (firm/counterparty) each uses at export.",
    required_inputs=[], risk="A",
    run=_list_letterheads,
    verify=lambda c, i, o: (VERIFIED_SUCCESS, f"query returned {o['count']} letterheads"),
))


def _set_template(ctx, inputs):
    which = (inputs.get("template") or "").strip().lower()
    if which not in ("firm", "counterparty"):
        raise ValueError("template must be 'firm' or 'counterparty'")
    lid = int(inputs["letterhead_id"])
    with _conn(ctx["db_path"]) as c:
        row = c.execute("SELECT id FROM letterheads WHERE id=? AND user_id=?", (lid, ctx["user_id"])).fetchone()
        if not row:
            raise LookupError(f"letterhead {lid} not found")
        c.execute("UPDATE letterheads SET active_template=? WHERE id=?", (which, lid))
    return {"letterhead_id": lid, "active_template": which}


def _verify_template(ctx, i, out):
    with _conn(ctx["db_path"]) as c:
        row = c.execute("SELECT active_template FROM letterheads WHERE id=?",
                        ((out or {}).get("letterhead_id"),)).fetchone()
    want = (out or {}).get("active_template")
    return ((VERIFIED_SUCCESS, f"letterhead {out['letterhead_id']} active_template={want}")
            if row and row["active_template"] == want
            else (VERIFIED_FAILURE, "active_template not persisted"))


register(Tool(
    name="set_letterhead_template",
    description="Choose which template a letterhead uses at export: 'firm' or 'counterparty'. "
                "Requires letterhead_id and template.",
    required_inputs=["letterhead_id", "template"], risk="B",
    run=_set_template, verify=_verify_template,
))
