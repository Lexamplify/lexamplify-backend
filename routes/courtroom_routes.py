"""Virtual Courtroom API - a hearing with a record.

Replaces the one-shot `/api/ai/simulate` + stateless `/api/ai/chat` pair with a
persisted hearing. The order of business lives in `utils.courtroom`; this module
is storage, authorisation and transport.

    POST   /api/courtroom/hearings                 create from text or a matter
    GET    /api/courtroom/hearings                 list yours
    GET    /api/courtroom/hearings/<id>            record, transcript, ledger, authorities
    POST   /api/courtroom/hearings/<id>/turns      you speak; the court replies
    GET    /api/courtroom/hearings/<id>/stream     SSE: real phase/turn events
    POST   /api/courtroom/hearings/<id>/replay     fork from a turn and re-argue
    GET    /api/courtroom/hearings/<id>/assessment per-issue outcome

Every hearing is owned by the user who created it and every read and write is
checked against that owner - a hearing transcript is privileged material.
"""

from __future__ import annotations

import json
import secrets
import uuid
from typing import Any, Optional

from flask import Blueprint, Response, current_app, jsonify, request, stream_with_context
from flask_jwt_extended import get_jwt_identity, jwt_required

from utils import courtroom as C

courtroom_bp = Blueprint("courtroom", __name__)

_MAX_TEXT = 60_000
_MAX_TURN = 8_000


# ──────────────────────────────────────────────────────────────────
# Storage - raw SQL through the app's engine, same dialect handling as
# usage_events / ai_events in app.py.
# ──────────────────────────────────────────────────────────────────
def _db():
    from app import sqlalchemy_db
    return sqlalchemy_db


def _q(sql: str, params: Optional[dict] = None, commit: bool = False):
    db = _db()
    with db.engine.connect() as conn:
        res = conn.execute(db.text(sql), params or {})
        rows = res.mappings().all() if res.returns_rows else []
        if commit:
            conn.commit()
        return rows


def _uid() -> Optional[int]:
    try:
        ident = get_jwt_identity()
        return int(ident) if ident is not None else None
    except Exception:
        return None


def _own(hearing_id: str, uid: Optional[int]) -> Optional[dict]:
    """The hearing, only if this user owns it. A transcript is privileged."""
    if not hearing_id or uid is None:
        return None
    rows = _q("SELECT * FROM courtroom_hearings WHERE id = :i", {"i": hearing_id})
    if not rows:
        return None
    h = dict(rows[0])
    if int(h.get("user_id") or -1) != int(uid):
        return None
    for k in ("case_record",):
        if isinstance(h.get(k), str):
            try:
                h[k] = json.loads(h[k])
            except Exception:
                h[k] = {}
    return h


def _turns(hearing_id: str) -> list[dict]:
    rows = _q("SELECT * FROM courtroom_turns WHERE hearing_id = :i ORDER BY seq ASC", {"i": hearing_id})
    out = []
    for r in rows:
        t = dict(r)
        if isinstance(t.get("cites"), str):
            try:
                t["cites"] = json.loads(t["cites"])
            except Exception:
                t["cites"] = []
        t["expects_answer"] = bool(t.get("expects_answer"))
        t["simulated"] = bool(t.get("simulated"))
        out.append(t)
    return out


def _issues(hearing_id: str) -> list[dict]:
    return [dict(r) for r in _q(
        "SELECT * FROM courtroom_issues WHERE hearing_id = :i ORDER BY idx ASC", {"i": hearing_id})]


def _authorities(hearing_id: str) -> list[dict]:
    return [dict(r) for r in _q(
        "SELECT * FROM courtroom_authorities WHERE hearing_id = :i ORDER BY id ASC", {"i": hearing_id})]


def _next_seq(hearing_id: str) -> int:
    rows = _q("SELECT COALESCE(MAX(seq), 0) AS m FROM courtroom_turns WHERE hearing_id = :i", {"i": hearing_id})
    return int(rows[0]["m"] or 0) + 1


def _append_turn(hearing: dict, role: str, phase: str, payload: dict) -> dict:
    hid = hearing["id"]
    seq = _next_seq(hid)
    text = (payload.get("text") or "")[:_MAX_TURN]
    cites = C.extract_authorities(text)
    turn = {
        "hearing_id": hid, "seq": seq, "role": role, "phase": phase,
        "issue_id": payload.get("issue_id"), "text": text,
        "expects_answer": 1 if payload.get("expects_answer") else 0,
        "simulated": 1 if payload.get("simulated") else 0,
        "cites": json.dumps(cites), "created_at": C._now(),
    }
    _q("INSERT INTO courtroom_turns (hearing_id, seq, role, phase, issue_id, text,"
       " expects_answer, simulated, cites, created_at) VALUES (:hearing_id, :seq, :role,"
       " :phase, :issue_id, :text, :expects_answer, :simulated, :cites, :created_at)",
       turn, commit=True)
    for cite in cites:
        _q("INSERT INTO courtroom_authorities (hearing_id, citation, offered_by, turn_seq,"
           " verify_state, created_at) VALUES (:h, :c, :o, :s, :v, :t)",
           {"h": hid, "c": cite[:300], "o": role, "s": seq, "v": "unchecked", "t": C._now()},
           commit=True)
    turn["cites"] = cites
    turn["expects_answer"] = bool(payload.get("expects_answer"))
    turn["simulated"] = bool(payload.get("simulated"))
    return turn


def _save_issue(issue: dict) -> None:
    _q("UPDATE courtroom_issues SET status = :s, last_turn_seq = :l WHERE id = :i",
       {"s": issue.get("status"), "l": issue.get("last_turn_seq"), "i": issue.get("id")}, commit=True)


def _set_phase(hearing_id: str, phase: str) -> None:
    _q("UPDATE courtroom_hearings SET phase = :p, updated_at = :u WHERE id = :i",
       {"p": phase, "u": C._now(), "i": hearing_id}, commit=True)


# ──────────────────────────────────────────────────────────────────
# Opening a hearing
# ──────────────────────────────────────────────────────────────────
def _frame_case(document_text: str, uid: Optional[int]) -> dict:
    """Read the brief once. The result is immutable for the rest of the hearing,
    so the facts cannot drift between turns - which is how the old one-shot
    pipeline ended up arguing about a different case than it started with."""
    if C.dry_run_enabled():
        return {
            "title": "Rehearsal matter (no AI)", "forum": "not stated",
            "plaintiff": "the appellant", "defendant": "the respondent",
            "facts": (document_text or "")[:800],
            "issues": ["Whether the agreement was validly terminated",
                       "Whether the claim is barred by limitation",
                       "Whether the relief sought is maintainable"],
            "matter_type": "unspecified",
        }
    from utils.llm_client import completion
    from utils import model_config
    resp = completion(
        model=model_config.simulate_model(),
        messages=[{"role": "user", "content": (
            "Read this brief and return JSON with exactly these keys: 'title' (the case "
            "caption), 'forum', 'plaintiff', 'defendant', 'matter_type', 'facts' (one "
            "paragraph of material facts), and 'issues' (a list of 3 to 5 issues that "
            "actually fall for decision, one line each). Do not invent parties that are "
            "not in the brief.\n\n" + (document_text or "")[:12000]
        )}],
        _feature="courtroom.framing", _user_id=uid, timeout=60, temperature=0.1,
        response_format={"type": "json_object"},
    )
    try:
        return json.loads(resp.choices[0].message.content or "{}")
    except Exception:
        return {}


@courtroom_bp.route("/api/courtroom/hearings", methods=["POST"])
@jwt_required()
def create_hearing():
    uid = _uid()
    data = request.get_json(force=True, silent=True) or {}
    text = str(data.get("document_text") or "")[:_MAX_TEXT]
    if not text.strip():
        return jsonify({"error": True, "message": "Attach the brief, or paste the facts, to open a hearing."}), 400

    difficulty = str(data.get("difficulty") or C.DEFAULT_DIFFICULTY)
    if difficulty not in C.DIFFICULTY:
        difficulty = C.DEFAULT_DIFFICULTY

    try:
        record = _frame_case(text, uid)
    except Exception as e:
        detail = str(e)[:400]
        quota = "insufficient_quota" in detail or "credit_balance_exhausted" in detail
        current_app.logger.error("courtroom: framing failed (%s)%s: %s",
                                 type(e).__name__, " [AI CREDITS EXHAUSTED]" if quota else "", detail)
        if quota:
            return jsonify({"error": True, "code": "AI_UNAVAILABLE",
                            "message": "The courtroom is unavailable right now - the AI service is not responding."}), 503
        return jsonify({"error": True, "message": "Could not read the brief."}), 502

    hid = uuid.uuid4().hex
    _q("INSERT INTO courtroom_hearings (id, user_id, title, forum, matter_type, phase,"
       " status, difficulty, case_record, parent_hearing_id, forked_from_seq, created_at, updated_at)"
       " VALUES (:id, :u, :t, :f, :m, :p, :s, :d, :c, NULL, NULL, :ca, :ua)",
       {"id": hid, "u": uid, "t": (record.get("title") or "Untitled matter")[:300],
        "f": (record.get("forum") or "")[:200], "m": (record.get("matter_type") or "")[:80],
        "p": "appearance", "s": "open", "d": difficulty,
        "c": json.dumps(record), "ca": C._now(), "ua": C._now()}, commit=True)

    for n, label in enumerate((record.get("issues") or [])[:6], start=1):
        _q("INSERT INTO courtroom_issues (hearing_id, idx, label, status, last_turn_seq)"
           " VALUES (:h, :i, :l, :s, NULL)",
           {"h": hid, "i": n, "l": str(label)[:400], "s": C.OPEN}, commit=True)

    hearing = _own(hid, uid)
    # defer=1 means the client will drive the court's turns over the SSE
    # stream, so they appear one at a time instead of arriving in a lump.
    if not data.get("defer"):
        _advance(hearing, uid, stop_at_advocate=True)
    return jsonify(_state(hid, uid)), 201


# ──────────────────────────────────────────────────────────────────
# Running the hearing
# ──────────────────────────────────────────────────────────────────
def _advance_events(hearing: dict, uid: Optional[int], stop_at_advocate: bool = True,
                    max_turns: int = 6):
    """The advance loop as a generator, so a turn reaches the browser the
    moment it is spoken rather than when the whole exchange is over.

    The first cut of the SSE route collected every event into a list and
    yielded the list at the end, which is not streaming - it is a slow
    response wearing streaming's clothes, and it is exactly the kind of
    fake progress this rebuild set out to remove.
    """
    hid = hearing["id"]
    for _ in range(max_turns):
        hearing = _own(hid, uid) or hearing
        turns, issues = _turns(hid), _issues(hid)
        decision = C.next_actor(hearing, turns, issues)
        role, phase = decision.get("role"), decision.get("phase")
        if decision.get("advance_phase") and phase != hearing.get("phase"):
            _set_phase(hid, phase)
            hearing["phase"] = phase
            yield {"type": "phase", "phase": phase, "label": C.phase_spec(phase)["label"]}
        if role is None:
            break
        if role == C.ADVOCATE and stop_at_advocate:
            yield {"type": "your_turn", "reason": decision.get("reason"),
                   "issue_id": decision.get("issue_id")}
            break
        yield {"type": "speaking", "role": role, "reason": decision.get("reason")}
        try:
            said = C.speak(role, phase, hearing, turns, issues,
                           hearing.get("case_record") or {}, user_id=uid)
        except Exception as e:
            detail = str(e)[:400]
            quota = "insufficient_quota" in detail or "credit_balance_exhausted" in detail
            current_app.logger.error("courtroom: %s turn failed (%s)%s: %s", role,
                                     type(e).__name__, " [AI CREDITS EXHAUSTED]" if quota else "", detail)
            yield {"type": "error", "code": "AI_UNAVAILABLE" if quota else "TURN_FAILED"}
            break
        if decision.get("issue_id") and not said.get("issue_id"):
            said["issue_id"] = decision["issue_id"]
        turn = _append_turn(hearing, role, phase, said)
        for ch in C.apply_turn_to_ledger(turn, _issues(hid)):
            _save_issue(ch)
        yield {"type": "turn", "turn": turn}


def _advance(hearing: dict, uid: Optional[int], stop_at_advocate: bool = True,
             max_turns: int = 6) -> list[dict]:
    """Let the court speak until it is your turn again, returning the turns.

    `max_turns` is a stop, not a target: the court master decides, and the
    loop exists only so a non-streaming client gets a complete exchange in
    one response.
    """
    return [e["turn"] for e in _advance_events(hearing, uid, stop_at_advocate, max_turns)
            if e.get("type") == "turn"]


@courtroom_bp.route("/api/courtroom/hearings/<hid>/turns", methods=["POST"])
@jwt_required()
def speak_turn(hid):
    uid = _uid()
    hearing = _own(hid, uid)
    if not hearing:
        return jsonify({"error": True, "message": "No such hearing."}), 404
    if hearing.get("phase") == "closed":
        return jsonify({"error": True, "message": "This hearing has concluded. Start a replay to argue it again."}), 409

    data = request.get_json(force=True, silent=True) or {}
    text = str(data.get("text") or "").strip()
    if not text:
        return jsonify({"error": True, "message": "Say something to the court."}), 400

    turns, issues = _turns(hid), _issues(hid)
    decision = C.next_actor(hearing, turns, issues)
    if decision.get("role") not in (C.ADVOCATE, None):
        # Speaking out of turn is itself worth telling the user about.
        return jsonify({"error": True, "code": "OUT_OF_TURN",
                        "message": f"It is not your turn: {decision.get('reason')}"}), 409

    mine = _append_turn(hearing, C.ADVOCATE, hearing.get("phase"), {
        "text": text, "expects_answer": False,
        "issue_id": data.get("issue_id") or decision.get("issue_id"), "simulated": True,
    })
    fresh = _issues(hid)
    for ch in C.apply_turn_to_ledger(mine, fresh):
        _save_issue(ch)
    conceded, conceded_issue = C.detect_concession(text, fresh)
    if conceded and conceded_issue is not None:
        for i in fresh:
            if i.get("id") == conceded_issue:
                i["status"] = C.CONCEDED
                i["last_turn_seq"] = mine["seq"]
                _save_issue(i)
    elif conceded:
        # A concession that cannot be attributed is recorded, not guessed at.
        _append_turn(hearing, C.CLERK, hearing.get("phase"), {
            "text": "The court notes a concession by counsel. Which issue it relates to is "
                    "not clear from the record - state the issue so it can be entered.",
            "expects_answer": False, "issue_id": None, "simulated": True,
        })

    if not data.get("defer_court"):
        _advance(_own(hid, uid), uid, stop_at_advocate=True)
    return jsonify(_state(hid, uid))


@courtroom_bp.route("/api/courtroom/hearings/<hid>/stream", methods=["GET"])
@jwt_required()
def stream(hid):
    """Real progress. The old UI advanced a five-stage display on a 7-second
    timer regardless of what the server was doing; a phase shows here because
    the server said so."""
    uid = _uid()
    hearing = _own(hid, uid)
    if not hearing:
        return jsonify({"error": True, "message": "No such hearing."}), 404

    def gen():
        # text/event-stream, one event per frame, flushed as produced.
        yield ": open\n\n"
        try:
            for ev in _advance_events(hearing, uid, stop_at_advocate=True):
                yield "data: " + json.dumps(ev) + "\n\n"
        except Exception as e:  # noqa: BLE001
            current_app.logger.error("courtroom: stream failed: %s", str(e)[:200])
            yield "data: " + json.dumps({"type": "error", "code": "STREAM_FAILED"}) + "\n\n"
        yield "data: " + json.dumps({"type": "done"}) + "\n\n"

    return Response(stream_with_context(gen()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ──────────────────────────────────────────────────────────────────
# Reading, replay, assessment
# ──────────────────────────────────────────────────────────────────
def _state(hid: str, uid: Optional[int]) -> dict:
    hearing = _own(hid, uid) or {}
    turns, issues = _turns(hid), _issues(hid)
    decision = C.next_actor(hearing, turns, issues) if hearing else {}
    return {
        "hearing": {k: hearing.get(k) for k in
                    ("id", "title", "forum", "matter_type", "phase", "status", "difficulty",
                     "parent_hearing_id", "forked_from_seq", "created_at", "updated_at")},
        "case_record": hearing.get("case_record") or {},
        "phases": [{"id": p["id"], "label": p["label"]} for p in C.PHASES if p["id"] != "closed"],
        "issues": issues,
        "transcript": turns,
        "authorities": _authorities(hid),
        "up_next": {"role": decision.get("role"), "reason": decision.get("reason"),
                    "issue_id": decision.get("issue_id")},
        "ai_simulated": any(t.get("simulated") for t in turns) if turns else None,
    }


@courtroom_bp.route("/api/courtroom/hearings/<hid>", methods=["GET"])
@jwt_required()
def get_hearing(hid):
    uid = _uid()
    if not _own(hid, uid):
        return jsonify({"error": True, "message": "No such hearing."}), 404
    return jsonify(_state(hid, uid))


@courtroom_bp.route("/api/courtroom/hearings", methods=["GET"])
@jwt_required()
def list_hearings():
    uid = _uid()
    rows = _q("SELECT id, title, forum, phase, status, difficulty, created_at, parent_hearing_id"
              " FROM courtroom_hearings WHERE user_id = :u ORDER BY created_at DESC LIMIT 50", {"u": uid})
    return jsonify({"hearings": [dict(r) for r in rows]})


@courtroom_bp.route("/api/courtroom/hearings/<hid>/replay", methods=["POST"])
@jwt_required()
def replay(hid):
    """Fork the hearing at a turn and argue it again.

    Rehearsal without replay is a conversation you had once. The fork copies
    the record and the transcript up to `from_seq`, so the two runs differ only
    by what you said next - which is the comparison worth having.
    """
    uid = _uid()
    src = _own(hid, uid)
    if not src:
        return jsonify({"error": True, "message": "No such hearing."}), 404
    data = request.get_json(force=True, silent=True) or {}
    try:
        from_seq = int(data.get("from_seq"))
    except (TypeError, ValueError):
        return jsonify({"error": True, "message": "Say which turn to resume from."}), 400

    kept = [t for t in _turns(hid) if int(t["seq"]) < from_seq]
    phase = kept[-1]["phase"] if kept else "appearance"
    new_id = uuid.uuid4().hex
    _q("INSERT INTO courtroom_hearings (id, user_id, title, forum, matter_type, phase, status,"
       " difficulty, case_record, parent_hearing_id, forked_from_seq, created_at, updated_at)"
       " VALUES (:id, :u, :t, :f, :m, :p, :s, :d, :c, :par, :fs, :ca, :ua)",
       {"id": new_id, "u": uid, "t": src.get("title"), "f": src.get("forum"),
        "m": src.get("matter_type"), "p": phase, "s": "open", "d": src.get("difficulty"),
        "c": json.dumps(src.get("case_record") or {}), "par": hid, "fs": from_seq,
        "ca": C._now(), "ua": C._now()}, commit=True)
    for i in _issues(hid):
        _q("INSERT INTO courtroom_issues (hearing_id, idx, label, status, last_turn_seq)"
           " VALUES (:h, :i, :l, :s, NULL)",
           {"h": new_id, "i": i["idx"], "l": i["label"],
            "s": i["status"] if (i.get("last_turn_seq") or 0) < from_seq else C.OPEN}, commit=True)
    for t in kept:
        _q("INSERT INTO courtroom_turns (hearing_id, seq, role, phase, issue_id, text,"
           " expects_answer, simulated, cites, created_at) VALUES (:h, :s, :r, :p, :i, :x,"
           " :e, :sim, :c, :ca)",
           {"h": new_id, "s": t["seq"], "r": t["role"], "p": t["phase"], "i": t.get("issue_id"),
            "x": t["text"], "e": 1 if t.get("expects_answer") else 0,
            "sim": 1 if t.get("simulated") else 0,
            "c": json.dumps(t.get("cites") or []), "ca": C._now()}, commit=True)
    return jsonify(_state(new_id, uid)), 201


@courtroom_bp.route("/api/courtroom/hearings/<hid>/counsel", methods=["POST"])
@jwt_required()
def counsel(hid):
    """How to meet what has just been put to you.

    Deliberately not written to the transcript: it is a note from your junior,
    not a submission, so it can never be quoted back at you. A rehearsal that
    only attacks sends counsel away knowing the hard question but not the
    answer.
    """
    uid = _uid()
    hearing = _own(hid, uid)
    if not hearing:
        return jsonify({"error": True, "message": "No such hearing."}), 404
    try:
        note = C.advise(hearing, _turns(hid), _issues(hid),
                        hearing.get("case_record") or {}, user_id=uid)
    except Exception as e:
        detail = str(e)[:400]
        quota = "insufficient_quota" in detail or "credit_balance_exhausted" in detail
        current_app.logger.error("courtroom: junior failed (%s)%s: %s", type(e).__name__,
                                 " [AI CREDITS EXHAUSTED]" if quota else "", detail)
        if quota:
            return jsonify({"error": True, "code": "AI_UNAVAILABLE",
                            "message": "Your junior cannot answer right now - the AI service "
                                       "is not responding. The hearing is untouched."}), 503
        return jsonify({"error": True, "message": "Your junior could not advise on that."}), 502
    return jsonify(note)


@courtroom_bp.route("/api/courtroom/hearings/<hid>/assessment", methods=["GET"])
@jwt_required()
def assessment(hid):
    uid = _uid()
    hearing = _own(hid, uid)
    if not hearing:
        return jsonify({"error": True, "message": "No such hearing."}), 404
    return jsonify(C.assess(hearing, _turns(hid), _issues(hid), _authorities(hid)))
