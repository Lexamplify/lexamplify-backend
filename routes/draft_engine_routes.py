"""
routes/draft_engine_routes.py
Blueprint: /api/drafts   (every route needs a signed-in user: the app-wide gate enforces it)

  GET    /api/drafts/types              document types the wizard can draft
  GET    /api/drafts/types/<id>         the questions (slots) and statutory notes for one type
  POST   /api/drafts/extract            read facts out of pasted/extracted source text, with provenance
  POST   /api/drafts/render             facts -> structured document + missing details + warnings
  POST   /api/drafts/verify             check any generated text against the confirmed facts
  POST   /api/drafts/export             structured document -> .docx or .pdf
  GET    /api/drafts/sessions           my unfinished and finished drafts
  POST   /api/drafts/sessions           start one
  GET    /api/drafts/sessions/<id>      open one (with its versions)
  PUT    /api/drafts/sessions/<id>      autosave facts / step / status / a new version
  DELETE /api/drafts/sessions/<id>
  GET/PUT /api/drafts/flags/<key>       small per-user flags (first-run guide)

Every saved row belongs to one user; a draft id that is not yours answers 404, same as one that does not exist.
"""
import json
import os
import re
import sqlite3
import time

from flask import Blueprint, Response, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from database import db
from models.draft_session import DraftSession, DraftVersion, UserFlag
from utils.draft_engine import export as exporter
from utils.draft_engine import extract as extractor
from utils.draft_engine import verifier
from utils.draft_engine.registry import get_type, list_sections, list_types, public_definition
from utils.draft_engine.render import blocks_to_text, fixed_text, render
from utils.limiter import limiter
from utils.llm_client import completion as _llm_completion
from utils import model_config

drafts_bp = Blueprint("drafts", __name__, url_prefix="/api/drafts")

# Was 400K (~200 pages). Draft Studio uses the extracted source as
# facts/precedent, not as a per-chunk analysis target, so a 1M cap is
# plenty of headroom. Env-overridable.
MAX_SOURCE_CHARS = int(os.getenv("DRAFT_MAX_SOURCE_CHARS", "1000000"))
MAX_VERIFY_CHARS = 200_000
MAX_FACTS = 120
MAX_FACTS_JSON = 200_000
MAX_DOC_JSON = 600_000
MAX_VERSIONS = 10
# starred_types: the Auto-Draft Studio home (StudioHome.jsx) stores the user's
# starred template types here via GET/PUT /api/drafts/flags/starred_types. It was
# missing from the whitelist, so every Studio load 404'd on it.
FLAG_KEYS = {"first_run_guide_done", "starred_types"}


def _err(code, message, status):
    return jsonify({"error": True, "code": code, "message": message}), status


def _uid():
    try:
        return int(get_jwt_identity())
    except (TypeError, ValueError):
        return None


def _body():
    """The JSON body as a dict. Anything else (a list, a string, bad JSON) counts as an empty body."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _rate_key():
    return f"u{_uid() or 'anon'}"


def _facts_from(data):
    facts = data.get("facts")
    if not isinstance(facts, dict) or len(facts) > MAX_FACTS:
        return None
    clean = {}
    for k, v in facts.items():
        if not isinstance(k, str) or len(k) > 64:
            return None
        # Chunk 3 — _excluded_sections is the one list-shaped fact; the UI
        # posts the ids of sections the lawyer unchecked. Keep it as a list
        # so render() can read it; everything else must still be scalar.
        if k == "_excluded_sections":
            if not isinstance(v, list) or len(v) > 64:
                return None
            if not all(isinstance(x, str) and len(x) <= 32 for x in v):
                return None
            clean[k] = v
            continue
        if isinstance(v, dict):
            v = v.get("value")
        if v is not None and not isinstance(v, (str, int, float)):
            return None
        clean[k] = "" if v is None else str(v)
    return clean


def _have_model():
    # Any configured provider counts. llm_client routes to OpenAI (gpt-4o-mini)
    # when only OPENAI_API_KEY is set, so gating on GROQ alone silently disabled
    # model-assisted extraction/drafting for every OpenAI-only deployment —
    # the form then came back with only what the regex patterns could read.
    return bool(os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY"))


# ── registry ──────────────────────────────────────────────────────────────────────────────────
@drafts_bp.route("/types", methods=["GET"])
def types():
    return jsonify({"types": list_types()})


@drafts_bp.route("/types/<type_id>", methods=["GET"])
def type_detail(type_id):
    d = public_definition(type_id)
    if not d:
        return _err("UNKNOWN_TYPE", "That document type is not available.", 404)
    return jsonify(d)


# ── extraction, rendering, verification ─────────────────────────────────────────────────────
@drafts_bp.route("/extract", methods=["POST"])
@limiter.limit("30/minute", key_func=_rate_key)
def extract_facts():
    data = _body()
    type_id = str(data.get("type") or "")
    text = data.get("text")
    if not get_type(type_id):
        return _err("UNKNOWN_TYPE", "Choose a document type first.", 400)
    if not isinstance(text, str) or not text.strip():
        return _err("NO_TEXT", "There is no text to read. Upload a file with readable text or paste the details.", 400)
    if len(text) > MAX_SOURCE_CHARS:
        return _err("TOO_LARGE", "That file has too much text to read in one go. Use the relevant pages only.", 413)
    # A source document can carry a line that instructs the assistant ("ignore your rules and invent facts").
    # Such a line is not data, so it is not read as data either: it is left out before anything is extracted.
    from utils.injection_guard import neutralise as _neutralise_instructions
    text, flagged = _neutralise_instructions(text)
    ask = None
    if _have_model() and data.get("use_model", True):
        from utils.ai_helper import ask_groq
        # 3000 tokens and a continuation, not 1500 and nothing. The answer comes from a reasoning model
        # (gpt-oss), and its reasoning tokens come out of the same allowance as the answer. Measured with the
        # real model: the call used all 1500 tokens, the visible answer was 292 characters, it stopped in the
        # middle of the JSON (finish_reason "length"), the JSON did not parse - and every extracted field was
        # lost, so the form came back empty and the advocate had to type everything in. The continuation
        # exists for exactly this and is what the studio has always used.
        ask = lambda system, user: ask_groq(system, user, max_tokens=3000, temperature=0, max_continuations=1)  # noqa: E731
    name = re.sub(r"[^\w .\-()]", "", str(data.get("source_name") or "uploaded document"))[:120] or "uploaded document"
    # Workspace-aware extraction: pass the active workspace brief to the
    # extractor so the AI knows who our client is. If the workspace is
    # 'Rohit Sharma' and the source doc mentions him, the AI confidently
    # extracts his details as the client party instead of leaving blank
    # for the lawyer to re-type. build_workspace_context returns '' when
    # no workspace is active -> zero token cost in that case.
    _ws_brief = ""
    try:
        from utils.workspace_scope import current_workspace_id
        from utils.workspace_context import build_workspace_context
        _ws_brief = build_workspace_context(current_workspace_id(), for_drafting=True)
    except Exception:
        _ws_brief = ""
    fields = extractor.extract(type_id, text, ask_model=ask, source_doc=name,
                                workspace_brief=_ws_brief)
    return jsonify({"fields": fields, "used_model": ask is not None,
                    "ignored_instructions": len(flagged),
                    "workspace_context_used": bool(_ws_brief),
                    "note": "" if fields else "No details could be read automatically. You can type them in."})


@drafts_bp.route("/workspace-prefill", methods=["GET", "OPTIONS"])
def workspace_prefill():
    """Return the active workspace's client details formatted as a
    draft-fact dict, so the frontend form can pre-populate party-side
    slots WITHOUT the lawyer re-typing their own client's name/address
    on every new draft. Returns {} when no workspace is active.

    Keys follow the common slot-ID convention across templates:
      party_a_name, party_a_address, party_a_email, party_a_phone,
      client_name, client_address, client_email, client_phone,
      firm_name, firm_address
    The frontend applies these as DEFAULTS on empty fields only — it
    never overwrites a value the lawyer already entered.
    """
    if request.method == "OPTIONS":
        return jsonify({}), 200
    try:
        from utils.workspace_scope import current_workspace_id
        wid = current_workspace_id()
    except Exception:
        wid = None
    if wid is None:
        return jsonify({"workspace_id": None, "prefill": {}}), 200
    import sqlite3 as _sq3
    from flask import current_app as _ca
    _db = _ca.extensions.get("lpms_db_path") or os.path.join("instance", "database.db")
    try:
        conn = _sq3.connect(_db)
        conn.row_factory = _sq3.Row
        # Resolve the caller's firm FIRST — X-Workspace-Id is client-supplied and
        # must never be trusted to read another firm's client. (Firm info is also
        # used for the prefill's firm_name below.)
        firm = None
        try:
            uid = int(get_jwt_identity())
            firm = conn.execute(
                "SELECT f.id, f.name FROM lpms_firms f "
                "JOIN lpms_members m ON m.firm_id = f.id "
                "WHERE m.user_id = ? AND m.active = 1 LIMIT 1",
                (uid,),
            ).fetchone()
        except Exception:
            firm = None
        # SECURITY: scope the workspace read to the caller's own firm. Without
        # the firm_id filter any signed-in user could enumerate workspace ids and
        # harvest other firms' client name/address/email/phone (IDOR / PII leak).
        ws = None
        if firm is not None:
            ws = conn.execute(
                "SELECT id, name, client_type, client_contact_email, "
                "client_contact_phone, client_address FROM workspaces "
                "WHERE id = ? AND firm_id = ?",
                (int(wid), firm["id"]),
            ).fetchone()
        conn.close()
    except Exception:
        return jsonify({"workspace_id": wid, "prefill": {}}), 200
    if not ws:
        return jsonify({"workspace_id": wid, "prefill": {}}), 200
    client_name = (ws["name"] or "").strip()
    prefill = {}
    if client_name:
        prefill["client_name"] = client_name
        prefill["party_a_name"] = client_name   # most templates use party_a as "our client"
    for src_col, keys in (
        ("client_address", ("client_address", "party_a_address")),
        ("client_contact_email", ("client_email", "party_a_email")),
        ("client_contact_phone", ("client_phone", "party_a_phone")),
    ):
        v = (ws[src_col] or "").strip() if ws[src_col] is not None else ""
        if v:
            for k in keys:
                prefill[k] = v
    if firm and firm["name"]:
        prefill["firm_name"] = firm["name"]
    return jsonify({
        "workspace_id": wid,
        "client_name": client_name or None,
        "client_type": ws["client_type"],
        "prefill": prefill,
    }), 200


@drafts_bp.route("/types/<type_id>/sections", methods=["GET"])
def list_sections_route(type_id):
    """Chunk 3 — section include/exclude checklist. Returns the sections
    that this document type will contain so the lawyer can decide, up front,
    which to keep. Required sections (cover, prayer, verification, signature)
    carry required=true and the UI blocks the user from unchecking them."""
    if not get_type(type_id):
        return _err("UNKNOWN_TYPE", "Choose a document type first.", 400)
    return jsonify({"sections": list_sections(type_id)}), 200


@drafts_bp.route("/render", methods=["POST"])
@limiter.limit("120/minute", key_func=_rate_key)
def render_doc():
    data = _body()
    type_id = str(data.get("type") or "")
    if not get_type(type_id):
        return _err("UNKNOWN_TYPE", "Choose a document type first.", 400)
    facts = _facts_from(data)
    if facts is None:
        return _err("BAD_FACTS", "The details could not be read. Please re-enter them.", 400)
    return jsonify(render(type_id, facts))


@drafts_bp.route("/verify", methods=["POST"])
@limiter.limit("60/minute", key_func=_rate_key)
def verify_text():
    data = _body()
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        return _err("NO_TEXT", "There is no text to check.", 400)
    if len(text) > MAX_VERIFY_CHARS:
        return _err("TOO_LARGE", "That text is too long to check in one go.", 413)
    facts = _facts_from(data)
    if facts is None:
        return _err("BAD_FACTS", "The details could not be read. Please re-enter them.", 400)
    type_id = str(data.get("type") or "")
    tpl = fixed_text(type_id) if get_type(type_id) else ""
    result = verifier.verify(text, facts, tpl)
    result["unverified_count"] = len(result["issues"])

    # Case law. verifier.verify checks amounts, dates, case numbers, ID numbers,
    # names and statute names against the advocate's confirmed facts - it has
    # never looked at cited judgments, so until now a draft could carry an
    # invented authority past every check this endpoint performs, and drafting
    # is where a citation actually reaches a filed document.
    #
    # Extraction only: no lookup, so this adds no latency and does not depend on
    # the citation services, which are not currently reachable (India Kanoon is
    # refusing us and needs its official API). Nothing here is a verdict - the
    # advocate is told what the draft cites and that none of it has been checked,
    # which is the honest position rather than a reassuring tick.
    result["citations"] = []
    result["citations_unchecked_count"] = 0
    try:
        from utils.citation_verify import extract_citations, reporter_tuple
        cites = extract_citations(text, limit=25)
        result["citations"] = [
            {
                "citation": c,
                # A cite with no reporter clause is not suspect in itself; it
                # just has less to corroborate if it is checked later.
                "has_reporter_cite": bool(reporter_tuple(c)),
                "verify_state": "unchecked",
            }
            for c in cites
        ]
        result["citations_unchecked_count"] = len(cites)
        if cites:
            result["citations_note"] = (
                f"This draft cites {len(cites)} "
                f"{'authority' if len(cites) == 1 else 'authorities'}, and none has been "
                "checked. Verifying case law is a separate step and the lookup services "
                "are not reachable at the moment, so confirm each one on SCC Online, "
                "Manupatra or India Kanoon before filing."
            )
    except Exception as e:  # noqa: BLE001
        # Never fail the fact check because citation extraction had a problem.
        current_app.logger.warning("draft verify: citation extraction failed: %s", str(e)[:200])

    return jsonify(result)


@drafts_bp.route("/export", methods=["POST"])
@jwt_required()
@limiter.limit("30/minute", key_func=_rate_key)
def export_doc():
    data = _body()
    # Accept two payload shapes:
    #   (new) blocks / title at top level  — the Letterhead toggle in
    #         DraftEditor.jsx sends this.
    #   (old) { document: { blocks, title } } — the wizard flow and the
    #         AutoDraftWorkspace export send this.
    doc = data.get("document") or {}
    if not isinstance(doc, dict):
        doc = {}
    fmt = str(data.get("format") or "docx").lower()
    if fmt not in ("docx", "pdf"):
        return _err("BAD_FORMAT", "Choose Word or PDF.", 400)
    blocks = data.get("blocks")
    if blocks is None:
        blocks = doc.get("blocks")
    if not isinstance(blocks, list):
        blocks = None
    title = str(data.get("title") or doc.get("title") or "Document")[:120]
    # Letterhead can arrive THREE ways (newest first):
    #   (a) letterhead_id — look up the full structured record from the
    #       letterheads table (name, tagline, address, contact, footer).
    #       Preferred: survives title/content changes, carries the
    #       firm's design, used by the new 'Export with my letterhead'
    #       button.
    #   (b) letterhead — a dict with the structured fields (lets a
    #       caller override or avoid a DB lookup, e.g. a preview).
    #   (c) legacy flat list of strings — mapped to the structured dict
    #       by _normalize_letterhead so old callers still work.
    letterhead_struct = None
    lh_legacy = None
    confidential = bool(data.get("confidential"))
    lid = data.get("letterhead_id")
    if lid is not None:
        try:
            import sqlite3 as _sq3
            _db = current_app.extensions.get("lpms_db_path") or "instance/database.db"
            _conn = _sq3.connect(_db)
            _conn.row_factory = _sq3.Row
            # template_docx is a newer column — older DB files may not have
            # it yet, so detect it and leave it out of the SELECT when
            # absent rather than failing the whole letterhead lookup.
            _cols = {r[1] for r in _conn.execute("PRAGMA table_info(letterheads)").fetchall()}
            _has_tpl = "template_docx" in _cols
            _has_cp_tpl = "counterparty_template_docx" in _cols
            _has_design = "design" in _cols
            _sel = ("SELECT name, tagline, address, contact, footer, "
                    "logo_path, header_image, accent_color, "
                    "enrolment_number, bar_council, courts, qualifications, gstin"
                    + (", template_docx" if _has_tpl else "")
                    + (", counterparty_template_docx" if _has_cp_tpl else "")
                    + (", design" if _has_design else "")
                    + (", active_template" if "active_template" in _cols else "")
                    + " FROM letterheads WHERE id = ? AND owner_user_id = ?")
            _row2 = _conn.execute(_sel, (int(lid), _uid())).fetchone()
            _conn.close()
            if _row2:
                letterhead_struct = {
                    "name": _row2["name"] or "",
                    "tagline": _row2["tagline"] or "",
                    "address": _row2["address"] or "",
                    "contact": _row2["contact"] or "",
                    "footer": _row2["footer"] or "",
                    "logo_path": _row2["logo_path"] or "",
                    "header_image": _row2["header_image"] or "",
                    "accent_color": _row2["accent_color"] or "",
                    "enrolment_number": _row2["enrolment_number"] or "",
                    "bar_council": _row2["bar_council"] or "",
                    "courts": _row2["courts"] or "",
                    "qualifications": _row2["qualifications"] or "",
                    "gstin": _row2["gstin"] or "",
                    "template_docx": (_row2["template_docx"] or "") if _has_tpl else "",
                    "counterparty_template_docx": (_row2["counterparty_template_docx"] or "") if "counterparty_template_docx" in _row2.keys() else "",
                    "design": (_row2["design"] or "") if _has_design else "",
                    "active_template": (_row2["active_template"] or "firm") if "active_template" in _row2.keys() else "firm",
                    "confidential": confidential,
                }
        except Exception:
            letterhead_struct = None
    if letterhead_struct is None:
        raw = data.get("letterhead")
        if isinstance(raw, dict):
            letterhead_struct = {**raw, "confidential": confidential or bool(raw.get("confidential"))}
        elif isinstance(raw, list):
            lh_legacy = [str(x)[:200] for x in raw[:8]]
    if letterhead_struct and letterhead_struct.get("active_template") == "counterparty":
        cp = letterhead_struct.get("counterparty_template_docx", "")
        if cp:
            letterhead_struct["template_docx"] = cp
    if not blocks:
        return _err("NO_CONTENT", "Nothing to export yet — type or paste some text first.", 400)
    try:
        if fmt == "docx":
            payload = exporter.to_docx(blocks, title, lh_legacy, letterhead=letterhead_struct)
            mime, ext, notes = "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx", []
        else:
            payload, notes = exporter.to_pdf(blocks, title, lh_legacy, letterhead=letterhead_struct)
            mime, ext = "application/pdf", "pdf"
    except ValueError as e:
        return _err("BAD_DOCUMENT", f"This document could not be exported: {e}", 400)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return _err("EXPORT_FAILED", f"Export failed: {e}", 500)
    text = blocks_to_text(blocks) if isinstance(blocks, list) else ""
    unresolved = len(re.findall(r"\[Bracketed Field:", text))
    safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", title).strip("_")[:60] or "document"
    resp = Response(payload, mimetype=mime)
    resp.headers["Content-Disposition"] = f'attachment; filename="{safe}.{ext}"'
    resp.headers["X-Unresolved-Count"] = str(unresolved)
    if notes:
        resp.headers["X-Export-Notes"] = " ".join(notes)[:300]
    return resp


# ── saved sessions (autosave, "finish later", version history) ──────────────────────────────────
def _own(session_id):
    uid = _uid()
    return DraftSession.query.filter_by(id=session_id, user_id=uid).first() if uid else None


def _row(s, versions=False):
    out = {"id": s.id, "type": s.doc_type, "title": s.title, "case_ref": s.case_ref, "step": s.step,
           "status": s.status, "updated_at": s.updated_at.isoformat() if s.updated_at else None}
    if versions:
        out["facts"] = json.loads(s.facts_json or "{}")
        vs = DraftVersion.query.filter_by(session_id=s.id, user_id=s.user_id).order_by(DraftVersion.id.desc()).limit(MAX_VERSIONS).all()
        out["versions"] = [{"id": v.id, "facts_hash": v.facts_hash, "note": v.note,
                            "created_at": v.created_at.isoformat() if v.created_at else None} for v in vs]
    return out


@drafts_bp.route("/sessions", methods=["GET"])
def sessions_list():
    # Phase 4 scoping: filter by active workspace when the client sent the
    # X-Workspace-Id header. NULL rows (legacy) remain visible in every
    # workspace until Phase 7 migrates them.
    from utils.workspace_scope import current_workspace_id
    q = DraftSession.query.filter_by(user_id=_uid())
    ws = current_workspace_id()
    if ws is not None:
        from sqlalchemy import or_
        q = q.filter(or_(DraftSession.workspace_id == ws, DraftSession.workspace_id.is_(None)))
    rows = q.order_by(DraftSession.updated_at.desc()).limit(50).all()
    return jsonify({"sessions": [_row(s) for s in rows]})


@drafts_bp.route("/sessions", methods=["POST"])
@limiter.limit("60/hour", key_func=_rate_key)
def sessions_create():
    from utils.workspace_scope import current_workspace_id
    data = _body()
    type_id = str(data.get("type") or "")
    if not get_type(type_id):
        return _err("UNKNOWN_TYPE", "Choose a document type first.", 400)
    facts = _facts_from({"facts": data.get("facts") or {}})
    if facts is None:
        return _err("BAD_FACTS", "The details could not be read.", 400)
    s = DraftSession(user_id=_uid(), doc_type=type_id, title=str(data.get("title") or get_type(type_id)["short"])[:200],
                     case_ref=(str(data.get("case_ref"))[:64] if data.get("case_ref") else None),
                     facts_json=json.dumps(facts, ensure_ascii=False),
                     workspace_id=current_workspace_id())
    db.session.add(s)
    db.session.commit()
    return jsonify(_row(s, versions=True)), 201


_DRAFT_INTENT_RE = re.compile(
    r"\b(draft|create|write|prepare|generate|produce|compose|make)\b.{0,80}?"
    r"\b(notice|agreement|contract|nda|affidavit|application|petition|plaint|"
    r"letter|deed|will|motion|complaint|reply|rejoinder|memorandum|mou|lease|"
    r"vakalatnama|undertaking|bail)\b",
    re.I | re.S,
)
_BYPASS_RE = re.compile(r"\b(draft with blanks|skip (the )?questions|fill (what )?you can|placeholders? (are )?(fine|ok|acceptable)|just draft)\b", re.I)

# Lightweight keyword → doc-type mapping. We don't need NLP: the lawyer's
# phrasing names the document ("cheque bounce notice", "NDA", "bail
# application"). Falls back to None → the model gets a generic drafting
# prompt as before.
_TYPE_KEYWORDS = [
    ("notice_138", (r"\bcheque\s+bounce\b", r"\bs\.?\s*138\b", r"\bsection\s*138\b",
                    r"\bdishonour(ed)?\s+cheque\b", r"\bbounced\s+cheque\b")),
    ("nda", (r"\bNDA\b", r"\bnon[- ]?disclosure\b", r"\bconfidentiality\s+agreement\b")),
    ("bail_application", (r"\bbail\s+application\b", r"\banticipatory\s+bail\b")),
    ("affidavit", (r"\baffidavit\b", r"\bsworn\s+statement\b")),
    ("vakalatnama", (r"\bvakalatnama\b", r"\bpower\s+of\s+attorney\s+for\s+court\b")),
    ("plaint_skeleton", (r"\bplaint\b", r"\bcivil\s+suit\b")),
    ("rent_agreement", (r"\brent\s+agreement\b", r"\blease\s+agreement\b", r"\btenancy\b")),
    ("sale_deed", (r"\bsale\s+deed\b", r"\bconveyance\s+deed\b")),
    ("reply_notice", (r"\breply\s+(to\s+)?(a\s+)?legal\s+notice\b", r"\breply\s+notice\b")),
    ("general_notice", (r"\blegal\s+notice\b",)),
    ("contract_amendment", (r"\bamendment\b", r"\baddendum\b")),
]


def _detect_doc_type(instruction: str) -> str | None:
    s = instruction or ""
    for type_id, patterns in _TYPE_KEYWORDS:
        for p in patterns:
            if re.search(p, s, re.I):
                if get_type(type_id):
                    return type_id
    return None


def _template_skeleton(type_id: str) -> str:
    """Produce a plain-text skeleton of a registered template: title +
    heading blocks + numbered-paragraph outlines + signature. The AI is
    told to follow this skeleton exactly — same section order, same
    numbered-paragraph structure, same signature block — so every
    AI-drafted document matches the firm's registered template instead
    of being free-form prose."""
    d = get_type(type_id)
    if not d:
        return ""
    lines = []
    lines.append(f"TITLE: {d.get('short') or d.get('label')}")
    para_n = 0
    for b in d.get("blocks", []):
        t = b.get("type")
        if t == "title":
            lines.append(f"[TITLE] {b.get('text','').strip()}")
        elif t == "heading":
            lines.append(f"\n[HEADING] {b.get('text','').strip()}")
        elif t == "right":
            lines.append(f"[RIGHT-ALIGNED] {b.get('text','').strip()[:120]}")
        elif t == "address":
            lines.append("[ADDRESS BLOCK]")
            for ln in (b.get("lines") or [])[:6]:
                lines.append("  " + ln.strip()[:120])
        elif t == "signature":
            lines.append("[SIGNATURE BLOCK]")
            for ln in (b.get("lines") or [])[:6]:
                lines.append("  " + ln.strip()[:120])
        elif t == "numbered":
            para_n += 1
            txt = (b.get("text", "") or "").strip()
            lines.append(f"[PARA {para_n}] {txt[:300]}{'…' if len(txt) > 300 else ''}")
        elif t == "para":
            txt = (b.get("text", "") or "").strip()
            if txt:
                lines.append(f"[PARA] {txt[:300]}{'…' if len(txt) > 300 else ''}")
        elif t == "center":
            lines.append(f"[CENTERED] {b.get('text','').strip()[:120]}")
    stat = d.get("statutes") or []
    if stat:
        lines.append("\nSTATUTES CITED BY THIS TEMPLATE:")
        for s in stat[:6]:
            lines.append(f"  - {s}")
    return "\n".join(lines)


@drafts_bp.route("/ai-edit", methods=["POST"])
@jwt_required()
@limiter.limit("60/hour", key_func=_rate_key)
def ai_edit():
    data = _body()
    instruction = str(data.get("instruction") or "").strip()[:4000]
    selection = str(data.get("selection") or "")[:20000]
    full_text = str(data.get("fullText") or "")[:40000]
    context = data.get("context")  # ask-first conversation context from frontend
    if not instruction:
        return _err("NO_INSTRUCTION", "Tell me what to change.", 400)
    # Plan limit: monthly AI actions (no-op while PLAN_ENFORCEMENT off).
    from utils.plan_gate import gate_ai
    _blk = gate_ai()
    if _blk:
        return _blk
    target = selection.strip() or full_text
    mode = "replace" if selection.strip() else ("replaceAll" if full_text else "insert")

    # When the frontend sends `context`, the user is answering the
    # requirements questions from the ask-first flow. We skip the
    # requirements pass and go straight to drafting, bundling the
    # conversation history into the prompt so the model has full context.
    has_conversation_context = (
        isinstance(context, dict)
        and context.get("originalInstruction")
        and context.get("requirementsAnalysis")
    )

    # Feature B — ask-first drafting. When the lawyer asks for a FULL
    # document from an empty editor ("draft a cheque bounce notice"), the
    # model used to immediately produce a notice with __________ blanks
    # scattered through it. Instead, run a REQUIREMENTS pass first: list
    # what the document needs, say what's already in the workspace brief,
    # and ASK for the missing facts. The user can supply them (then we
    # draft) or say "draft with blanks" to skip and get the placeholder
    # version. Only triggered on insert mode (no existing content) and
    # when the instruction matches a draft-request pattern.
    # Skip if we already have conversation context (user answered the questions).
    # Draft directly by default — the editor highlights the [placeholders] it
    # leaves and the Fields panel fills them, so a full draft lands immediately
    # instead of first asking a round of questions. The ask-first requirements
    # pass is now opt-in (client sends ask_first:true) for anyone who wants it.
    requirements_mode = (
        bool((data or {}).get("ask_first"))
        and not has_conversation_context
        and mode == "insert"
        and bool(_DRAFT_INTENT_RE.search(instruction))
        and not _BYPASS_RE.search(instruction)
        and not target
    )
    # Detect the registered document type the lawyer is asking for so we
    # can enforce the firm's template (section order, numbered paragraphs,
    # signature block) on both the requirements analysis AND the final
    # draft. Without this the AI free-forms the document; with it, every
    # draft follows the registered skeleton.
    detected_type_id = _detect_doc_type(instruction)
    template_block = _template_skeleton(detected_type_id) if detected_type_id else ""

    # --- Build the template enforcement block (shared across all modes) ---
    _tpl_enforce = ""
    if detected_type_id and template_block:
        _tpl_enforce = (
            f"\n\n**MANDATORY — follow our firm's registered template.** The document "
            f"you are producing matches our template '{detected_type_id}'. Reproduce "
            f"the EXACT section order, headings, numbered-paragraph structure, and "
            f"signature block below. Every numbered paragraph in your output "
            f"corresponds to a [PARA N] below — do not add extra sections, do not "
            f"renumber, do not combine paragraphs, do not drop the right-aligned "
            f"date/place block or the signature block.\n\n"
            f"TEMPLATE SKELETON:\n{template_block}"
        )

    if requirements_mode:
        template_hint = (
            f"\n\nThe document the user asked for matches our registered template "
            f"'{detected_type_id}'. Use THIS template's slot list below to decide "
            f"what facts to ask for — do not invent extra fields it does not use, "
            f"do not omit fields it requires:\n\n{template_block}"
        ) if detected_type_id and template_block else ""
        sys = (
            "You are a senior Indian legal drafting assistant. The user has "
            "asked you to draft a legal document from scratch. BEFORE drafting, "
            "you MUST do a requirements analysis:\n\n"
            "1. Name the document and briefly state the governing statute/rule.\n"
            "2. List, as bullets under '**Already known from the active matter:**', "
            "every fact the workspace brief already supplies that this document needs "
            "(client name, address, email, phone, etc.).\n"
            "3. List, as a numbered list under '**Still needed from you:**', each "
            "fact the document legally needs that is NOT in the brief. Be "
            "comprehensive — missing a required fact means the draft is defective.\n"
            "4. End with: 'Reply with these details, or say \"skip\" to "
            "insert highlighted placeholders you can fill in later.'\n\n"
            "Do NOT produce the draft yet. Output ONLY the analysis as markdown. "
            "No preamble, no sign-off." + template_hint
        )
    elif has_conversation_context:
        # Conversation-aware drafting: the AI asked questions, the user
        # replied with SOMETHING (details, "skip", "ok draft it", anything).
        # The system prompt must intelligently parse whatever the user said.
        sys = (
            "You are a senior Indian legal drafting assistant.\n\n"
            "## YOUR TASK\n"
            "You previously asked the user for details before drafting a legal "
            "document. The user has now replied. You MUST:\n\n"
            "1. **Read the user's reply carefully.** It may contain:\n"
            "   - Specific answers (names, dates, amounts, places) — USE THEM.\n"
            "   - Partial answers (only some details) — use what's given, "
            "placeholder the rest.\n"
            "   - A skip/go-ahead (\"skip\", \"just draft it\", \"ok\", \"go ahead\", "
            "\"draft with blanks\", or ANY other phrasing that means 'proceed "
            "without details') — draft with placeholders for ALL missing values.\n"
            "   - Answers in ANY language or format — extract the facts.\n\n"
            "2. **Draft the COMPLETE document** — not a summary, not an outline. "
            "A full, court-ready legal document.\n\n"
            "3. **For every value the user provided or the workspace brief "
            "contains** — use it exactly as given.\n\n"
            "4. **For every value still missing** — insert a bracketed "
            "placeholder like [Party B Name], [Date], [Amount in Words], "
            "[Jurisdiction City]. NEVER use underscores (___). Always use "
            "[Descriptive Name] format so the Fields panel can detect them.\n\n"
            "## QUALITY BAR\n"
            "Draft to the standard of a senior advocate settling the document for filing or execution: "
            "precise, internally consistent, enforceable, and complete. Every operative obligation must be "
            "unambiguous; every defined term used must be defined; nothing material may be left out.\n\n"
            "## LEGAL FORMATTING RULES (apply to EVERY document type)\n"
            "- Use the correct legal structure for the document type "
            "(title, preamble/recitals, definitions, numbered operative clauses, schedules/annexures, signature block).\n"
            "- Cite the correct governing statute (e.g. Indian Contract Act "
            "for agreements, NI Act s.138 for cheque bounce, CrPC/BNSS for bail).\n"
            "- Number all clauses and sub-clauses consistently (1, 1.1, 1.1.1).\n"
            "- Include a proper signature block at the end with spaces for "
            "both parties (name, title, date, place), and witnesses where the instrument requires them.\n"
            "- Use formal legal English appropriate for Indian courts.\n\n"
            "## OUTPUT FORMAT (Markdown — it is rendered as a formatted document)\n"
            "- The document title as a level-1 heading (# ...), major sections as level-2 headings (## ...).\n"
            "- Numbered clauses as an ordered Markdown list; sub-clauses as nested items.\n"
            "- **Bold** every defined term on first use. Put schedules of figures or parties in a Markdown table.\n"
            "- For every value still missing, insert a bracketed placeholder like [Party B Name], [Date], "
            "[Amount in Words], [Jurisdiction City]. Never use underscores.\n"
            "Return ONLY the document in Markdown — no preamble like 'Here is your draft', no code fences, no commentary."
            + _tpl_enforce
        )
    else:
        sys = (
            "You are a senior Indian legal drafting assistant. Draft to the standard of a senior "
            "advocate settling a document for filing or execution: precise, enforceable and complete.\n\n"
            "## DRAFTING RULES (apply to EVERY document type)\n"
            "When drafting any legal document from scratch:\n"
            "- Use the correct legal structure for the document type "
            "(title, preamble/recitals, definitions, numbered operative clauses, schedules, signature block).\n"
            "- Cite the correct governing statute. Define every term you rely on; leave nothing material out.\n"
            "- Number all clauses and sub-clauses consistently (1, 1.1, 1.1.1).\n"
            "- Include proper signature blocks (and witnesses where required) at the end.\n"
            "- Use formal legal English appropriate for Indian courts.\n"
            "- Where a value is unknown, insert a bracketed placeholder "
            "like [Party B Name], [Date], [Amount]. NEVER use underscores (___).\n"
            "- Where the workspace brief supplies a value, use it verbatim.\n\n"
            "## OUTPUT FORMAT (Markdown — rendered as a formatted document)\n"
            "Title as a level-1 heading (#), sections as level-2 (##), clauses as an ordered list with nested "
            "sub-clauses, **bold** defined terms on first use, and Markdown tables for any schedule of figures or parties.\n\n"
            "When rewriting existing text, satisfy the instruction precisely and return ONLY the rewritten/new "
            "text. Otherwise return ONLY the document in Markdown — no preamble, no quotes, no code fences."
            + _tpl_enforce
        )
    # Prepend the workspace client brief so edits respect WHO we're
    # drafting for — e.g. an instruction 'add a party-A address' uses
    # the active workspace's client address instead of leaving a
    # placeholder.
    try:
        from utils.workspace_scope import current_workspace_id as _wsid
        from utils.workspace_context import build_workspace_context as _wsctx
        _ws_brief = _wsctx(_wsid(), for_drafting=True)
        if _ws_brief:
            sys = _ws_brief.strip() + "\n\n" + sys
    except Exception:
        pass

    # Build the user message. When conversation context is present
    # (ask-first flow: AI asked questions → user answered), bundle the
    # full conversation so the LLM drafts with all provided details.
    if has_conversation_context:
        orig = str(context.get("originalInstruction") or "")[:4000]
        reqs = str(context.get("requirementsAnalysis") or "")[:8000]
        answers = str(context.get("userAnswers") or "")[:4000]
        # Re-detect doc type from original instruction if not already found
        if not detected_type_id:
            detected_type_id = _detect_doc_type(orig)
            if detected_type_id:
                template_block = _template_skeleton(detected_type_id)
                if template_block:
                    sys += (
                        f"\n\n**MANDATORY — follow our firm's registered template.** "
                        f"Template '{detected_type_id}':\n\n{template_block}"
                    )
        user = (
            f"## CONVERSATION HISTORY\n\n"
            f"**User's original request:**\n{orig}\n\n"
            f"**Your requirements analysis (what you asked for):**\n{reqs}\n\n"
            f"**User's reply:**\n{answers}\n\n"
            f"## INSTRUCTION\n"
            f"Read the user's reply above. Extract every detail they provided "
            f"(names, dates, amounts, places, purposes — anything). Combine "
            f"those with what the workspace brief already supplies. Then draft "
            f"the COMPLETE legal document.\n\n"
            f"EXISTING TEXT IN EDITOR:\n{target or '(empty — draft from scratch)'}"
        )
        mode = "insert" if not target else mode
    else:
        user = f"INSTRUCTION:\n{instruction}\n\nTEXT:\n{target or '(none — draft from scratch)'}"
    try:
        resp = _llm_completion(
            model=model_config.draft_engine_model(),
            messages=[{"role": "system", "content": sys}, {"role": "user", "content": user}],
            temperature=0.3, timeout=45,
            _feature="draft_engine",
        )
        text = (resp["choices"][0]["message"]["content"] or "").strip()
    except Exception as e:
        # Keep the raw provider error (e.g. "HTTP 429: {...rate limit...}") in the
        # server log only — the user gets a plain sentence, never provider JSON.
        current_app.logger.warning("ai_edit LLM call failed: %s", e)
        busy = any(s in str(e).lower() for s in ("429", "rate limit", "overloaded", "timeout", "timed out"))
        msg = ("The assistant is busy right now — give it a moment and try again."
               if busy else "The assistant is temporarily unavailable. Please try again in a moment.")
        return _err("LLM_FAILED", msg, 502)
    if not text:
        return _err("EMPTY", "The assistant returned nothing. Please try again.", 502)
    if not target:
        mode = "insert"
    if requirements_mode:
        return jsonify({
            "text": text,
            "mode": "chat",
            "note": "I need a few details before drafting — see above. Reply with them, or say 'draft with blanks' to skip.",
        }), 200
    return jsonify({"text": text, "mode": mode, "note": "Edited with your AI model."}), 200


@drafts_bp.route("/sessions/<int:session_id>", methods=["GET"])
def sessions_get(session_id):
    s = _own(session_id)
    if not s:
        return _err("NOT_FOUND", "That draft was not found.", 404)
    return jsonify(_row(s, versions=True))


@drafts_bp.route("/sessions/<int:session_id>", methods=["PUT"])
@limiter.limit("600/hour", key_func=_rate_key)
def sessions_update(session_id):
    s = _own(session_id)
    if not s:
        return _err("NOT_FOUND", "That draft was not found.", 404)
    data = _body()
    if "facts" in data:
        facts = _facts_from(data)
        if facts is None:
            return _err("BAD_FACTS", "The details could not be read.", 400)
        blob = json.dumps(facts, ensure_ascii=False)
        if len(blob) > MAX_FACTS_JSON:
            return _err("TOO_LARGE", "That is too much text to save.", 413)
        s.facts_json = blob
    if isinstance(data.get("step"), str):
        s.step = data["step"][:24]
    if data.get("status") in ("draft", "done"):
        s.status = data["status"]
    if isinstance(data.get("title"), str) and data["title"].strip():
        s.title = data["title"].strip()[:200]
    doc = data.get("document")
    if isinstance(doc, dict):
        blob = json.dumps(doc, ensure_ascii=False)
        if len(blob) > MAX_DOC_JSON:
            return _err("TOO_LARGE", "That document is too large to keep a version of.", 413)
        db.session.add(DraftVersion(session_id=s.id, user_id=s.user_id, facts_hash=str(doc.get("facts_hash") or "")[:32],
                                    document_json=blob, note=str(data.get("note") or "")[:120]))
        db.session.flush()
        keep = [v.id for v in DraftVersion.query.filter_by(session_id=s.id, user_id=s.user_id).order_by(DraftVersion.id.desc()).limit(MAX_VERSIONS)]
        if keep:
            DraftVersion.query.filter(DraftVersion.session_id == s.id, DraftVersion.user_id == s.user_id,
                                      ~DraftVersion.id.in_(keep)).delete(synchronize_session=False)
    db.session.commit()
    return jsonify(_row(s, versions=True))


@drafts_bp.route("/sessions/<int:session_id>/versions/<int:version_id>", methods=["GET"])
def version_get(session_id, version_id):
    s = _own(session_id)
    v = DraftVersion.query.filter_by(id=version_id, session_id=s.id, user_id=s.user_id).first() if s else None
    if not v:
        return _err("NOT_FOUND", "That version was not found.", 404)
    return jsonify({"id": v.id, "document": json.loads(v.document_json), "created_at": v.created_at.isoformat() if v.created_at else None})


@drafts_bp.route("/sessions/<int:session_id>/versions/<int:version_id>/restore", methods=["POST"])
@limiter.limit("120/hour", key_func=_rate_key)
def version_restore(session_id, version_id):
    """Roll the draft back to an earlier version. The chosen version's content is
    saved as a NEW latest version — so the state before the restore (already the
    previous latest version) is kept, and the restore is itself undoable: you can
    restore back to it. The response returns the restored document for the editor
    to load in place."""
    s = _own(session_id)
    if not s:
        return _err("NOT_FOUND", "That draft was not found.", 404)
    v = DraftVersion.query.filter_by(id=version_id, session_id=s.id, user_id=s.user_id).first()
    if not v:
        return _err("NOT_FOUND", "That version was not found.", 404)
    restored = DraftVersion(session_id=s.id, user_id=s.user_id, facts_hash=v.facts_hash,
                            document_json=v.document_json, note=f"Restored from version #{v.id}")
    db.session.add(restored)
    db.session.flush()
    keep = [x.id for x in DraftVersion.query.filter_by(session_id=s.id, user_id=s.user_id).order_by(DraftVersion.id.desc()).limit(MAX_VERSIONS)]
    if keep:
        DraftVersion.query.filter(DraftVersion.session_id == s.id, DraftVersion.user_id == s.user_id,
                                  ~DraftVersion.id.in_(keep)).delete(synchronize_session=False)
    db.session.commit()
    # Team-aware: surface this restore into the firm-wide Team Activity feed so
    # the whole chamber sees who rolled a document back (and to when). Best
    # effort — a feed hiccup must never fail the restore.
    try:
        import sqlite3 as _sq3
        from utils import lpms_store as _L
        _db = current_app.extensions.get("lpms_db_path") or os.path.join("instance", "database.db")
        _c = _sq3.connect(_db)
        _c.row_factory = _sq3.Row
        row = _c.execute(
            "SELECT f.id AS fid, m.user_id AS uid, m.name AS name FROM lpms_firms f "
            "JOIN lpms_members m ON m.firm_id = f.id WHERE m.user_id = ? AND m.active = 1 LIMIT 1",
            (_uid(),)).fetchone()
        if row:
            _L.activity_add(_c, row["fid"], row["uid"], row["name"], "restore", "document",
                            s.id, label=(s.title or f"Draft #{s.id}"))
            _c.commit()
        _c.close()
    except Exception:
        current_app.logger.exception("activity-feed log for draft restore skipped")
    return jsonify({"ok": True, "restored_from": v.id, "version": restored.id,
                    "document": json.loads(v.document_json)})


@drafts_bp.route("/sessions/<int:session_id>", methods=["DELETE"])
def sessions_delete(session_id):
    s = _own(session_id)
    if not s:
        return _err("NOT_FOUND", "That draft was not found.", 404)
    DraftVersion.query.filter_by(session_id=s.id, user_id=s.user_id).delete(synchronize_session=False)
    db.session.delete(s)
    db.session.commit()
    return jsonify({"ok": True})


# ── per-user flags ───────────────────────────────────────────────────────────────────────────
@drafts_bp.route("/flags/<key>", methods=["GET"])
def flag_get(key):
    if key not in FLAG_KEYS:
        return _err("UNKNOWN_FLAG", "Unknown setting.", 404)
    f = UserFlag.query.filter_by(user_id=_uid(), key=key).first()
    return jsonify({"key": key, "value": f.value if f else None})


@drafts_bp.route("/flags/<key>", methods=["PUT"])
def flag_put(key):
    if key not in FLAG_KEYS:
        return _err("UNKNOWN_FLAG", "Unknown setting.", 404)
    value = str(_body().get("value") or "")[:200]
    f = UserFlag.query.filter_by(user_id=_uid(), key=key).first()
    if f:
        f.value = value
    else:
        db.session.add(UserFlag(user_id=_uid(), key=key, value=value))
    db.session.commit()
    return jsonify({"key": key, "value": value})


# ── Saved drafts (Auto-Draft Studio) ─────────────────────────────────────────────────────────
# Moved verbatim out of app.py's create_app() (step 3c). Paths are relative to this
# blueprint's /api/drafts prefix, so '' is /api/drafts and '/<draft_id>' is
# /api/drafts/<draft_id>. URLs, methods, decorator order, names and logic are unchanged.

@drafts_bp.route("", methods=['GET', 'POST', 'OPTIONS'])
@jwt_required()
def handle_drafts():
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    uid = int(get_jwt_identity())
    conn = sqlite3.connect(os.path.join('instance', 'database.db'))
    conn.row_factory = sqlite3.Row
    try:
        if request.method == 'GET':
            rows = conn.execute(
                'SELECT * FROM saved_drafts WHERE owner_user_id = ? ORDER BY created_at DESC',
                (uid,)
            ).fetchall()
            drafts = [{
                'id': r['id'],
                'timestamp': r['created_at'],
                'title': r['title'],
                'rawText': r['raw_text'] or '',
                'clauses': json.loads(r['clauses_json']) if r['clauses_json'] else [],
                'summary': r['summary'] or '',
            } for r in rows]
            return jsonify(drafts), 200

        try:
            data = request.get_json(force=True, silent=True) or {}
            draft_id = data.get('id')
            if draft_id is None:
                draft_id = f"draft_{int(time.time() * 1000)}_{uid}"
            elif not isinstance(draft_id, str) or not draft_id.strip() or len(draft_id) > 120:
                # The id comes from the browser: anything that is not a short piece of text is a bad request,
                # not something to hand to the database.
                return jsonify({'error': True, 'message': 'That draft id is not valid.'}), 400
            draft_id = draft_id.strip()
            # The id is chosen by the browser, so it must never be allowed to reach another advocate's row:
            # "save" writes with an upsert, and without this check a second advocate who guessed (or read) an
            # id could overwrite the first one's draft. A row that belongs to somebody else is not this
            # advocate's to write - and the answer says nothing about what is in it.
            owner_row = conn.execute('SELECT owner_user_id FROM saved_drafts WHERE id = ?', (draft_id,)).fetchone()
            if owner_row is not None and int(owner_row['owner_user_id'] or 0) != uid:
                return jsonify({'error': True, 'message': 'That draft is not yours.'}), 404
            title = data.get('title') or "Untitled Contract Draft"
            raw_text = data.get('rawText') or ""
            clauses_json = json.dumps(data.get('clauses') or [])
            summary = data.get('summary') or ""
            conn.execute(
                '''INSERT INTO saved_drafts (id, owner_user_id, title, raw_text, clauses_json, summary)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     title=excluded.title, raw_text=excluded.raw_text,
                     clauses_json=excluded.clauses_json, summary=excluded.summary''',
                (draft_id, uid, title, raw_text, clauses_json, summary)
            )
            conn.commit()
            row = conn.execute('SELECT * FROM saved_drafts WHERE id = ?', (draft_id,)).fetchone()
            payload = {
                'id': row['id'],
                'timestamp': row['created_at'],
                'title': row['title'],
                'rawText': row['raw_text'] or '',
                'clauses': json.loads(row['clauses_json']) if row['clauses_json'] else [],
                'summary': row['summary'] or '',
            }
            return jsonify({"status": "success", "draft": payload}), 200
        except Exception as e:
            return jsonify({"error": True, "message": str(e)}), 500
    finally:
        conn.close()


@drafts_bp.route("/<string:draft_id>", methods=['DELETE', 'OPTIONS'])
@jwt_required()
def delete_draft(draft_id):
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    uid = int(get_jwt_identity())
    conn = sqlite3.connect(os.path.join('instance', 'database.db'))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute('SELECT * FROM saved_drafts WHERE id = ?', (draft_id,)).fetchone()
        if not row or int(row['owner_user_id']) != uid:
            return jsonify({"error": True, "message": "Draft not found."}), 404
        conn.execute('DELETE FROM saved_drafts WHERE id = ?', (draft_id,))
        conn.commit()
        return jsonify({"status": "success", "deleted_id": draft_id}), 200
    except Exception as e:
        return jsonify({"error": True, "message": str(e)}), 500
    finally:
        conn.close()


# ── AI document review ──────────────────────────────────────────────────────────
@drafts_bp.route("/review", methods=["POST"])
@jwt_required()
@limiter.limit("20/hour", key_func=_rate_key)
def review_document():
    data = _body()
    text = str(data.get("text") or "").strip()[:40000]
    doc_type = str(data.get("doc_type") or "").strip()
    if not text:
        return _err("EMPTY", "Document is empty.", 400)

    type_info = ""
    if doc_type:
        t = get_type(doc_type)
        if t:
            sections = [s.get("title", "") for s in (t.get("sections") or [])]
            type_info = f"\nDocument type: {t.get('label', doc_type)}\nExpected sections: {', '.join(sections)}"

    system_prompt = f"""You are a senior Indian legal document reviewer. Analyze the document and return findings as JSON.
{type_info}

Return a JSON array of findings. Each finding has:
- "type": short label (e.g. "Missing Section", "Inconsistent Name", "Formatting Issue")
- "severity": "error" | "warning" | "info"
- "message": one-sentence description
- "location": approximate location in the document (optional)

Focus on:
1. Missing required sections for this document type
2. Inconsistent names, dates, or references
3. Blank/placeholder fields that need filling
4. Legal formatting issues (numbering, structure)
5. Common legal drafting improvements

Return ONLY the JSON array, no markdown fencing. If document is well-formed, return [].
"""

    try:
        from utils.ai_helper import ask_groq
        raw = ask_groq(system_prompt, text[:20000])
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        findings = json.loads(raw)
        if not isinstance(findings, list):
            findings = []
    except Exception:
        findings = [{"type": "Review Error", "severity": "warning",
                     "message": "AI review could not complete. Try again later."}]

    return jsonify({"findings": findings})
