"""Editor agent — the brain for AI-driven PDF editing.

INTERACTIVE path (Phase 3a, this file): a thin, metered LLM tool-calling proxy.
The browser holds the editor (window.pdfcraft) and EXECUTES the tools; this
endpoint only decides the next step. The FE sends the conversation + current
document state + the editor tool schema; we return the next assistant message
(free-text and/or tool calls). The FE runs each returned tool through
PdfCraftBridge.runTool, appends the observations as tool messages, and calls
again — a client-side plan->act->observe loop the lawyer watches live.

Destructive tools (redact-apply, delete-page, add-field, ocr, ...) are flagged
in the schema; the FE gates them behind user approval before executing.

AUTONOMOUS path (Phase 3b) — POST /api/editor-agent/run — runs the loop
server-side over utils.editor_tools.run_tool_server, behind EDITOR_AGENT_AUTONOMOUS
with full guardrails (step budget, cost cap, kill switch, approval). Not enabled
here yet.

All egress goes through utils.llm_client.completion, so every call is metered to
ai_events (metadata only; no prompt/response text) exactly like the rest of §20.
"""
import json
import os

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from utils.editor_tools import tool_defs

editor_agent_bp = Blueprint("editor_agent", __name__)

_SYSTEM = (
    "You are the LexAmplify PDF editor assistant. You help an Indian advocate review and edit "
    "the PDF that is open in their editor by calling tools. Rules:\n"
    "1. Call `inspect` first to learn the document's state (pages, current page, fields) before acting.\n"
    "2. Use `find_text` to locate content; act on the page/rects it returns.\n"
    "3. Prefer non-destructive tools (highlight, add_note, underline, mark_redaction). Destructive "
    "tools (apply_redactions, delete_page, add_*_field, ocr, rotate/insert) are gated: the user must "
    "approve them in the UI, so explain what you will do and why before proposing one.\n"
    "4. Take ONE tool step at a time; wait for its observation before the next.\n"
    "5. When the task is done, stop calling tools and give a short plain-English summary.\n"
    "Never invent page numbers or coordinates — read them from inspect/find_text results."
)


def _enabled():
    # Interactive assistant is on by default; the flag is a kill switch.
    return os.environ.get("EDITOR_AGENT_ENABLED", "1") == "1"


def _uid():
    try:
        ident = get_jwt_identity()
        return int(ident) if ident else None
    except Exception:
        return None


@editor_agent_bp.route("/api/editor-agent/chat", methods=["POST", "OPTIONS"])
@jwt_required(optional=True)
def editor_chat():
    if request.method == "OPTIONS":
        return jsonify({}), 200
    if not _enabled():
        return jsonify({"error": True, "message": "The editor assistant is currently disabled."}), 403

    uid = _uid()
    if uid is None:
        return jsonify({"error": True, "message": "Sign in to use the editor assistant."}), 401

    data = request.get_json(force=True, silent=True) or {}
    messages = data.get("messages") or []
    if not isinstance(messages, list) or not messages:
        return jsonify({"error": True, "message": "No messages provided."}), 400
    # Bound the conversation we forward (DoS / cost guard).
    if len(messages) > 60:
        messages = messages[-60:]
    editor_state = data.get("editor_state")

    # Optional plan gate, consistent with /api/chat (no-op while enforcement off).
    try:
        from utils.plan_gate import gate_ai
        blk = gate_ai(uid)
        if blk:
            return blk
    except Exception:
        pass

    convo = [{"role": "system", "content": _SYSTEM}]
    if editor_state:
        try:
            state_txt = json.dumps(editor_state)[:4000]
            convo.append({"role": "system", "content": "Current document state:\n" + state_txt})
        except Exception:
            pass
    convo.extend(messages)

    try:
        from utils.llm_client import completion
        resp = completion(
            messages=convo,
            tools=tool_defs(),
            tool_choice="auto",
            _feature="editor_agent",
            _user_id=uid,
            timeout=60,
        )
        msg = resp.choices[0].message
    except Exception as e:
        return jsonify({"error": True, "message": "The assistant could not respond right now.", "detail": str(e)[:200]}), 502

    out = {"role": "assistant", "content": getattr(msg, "content", "") or ""}
    tcs = getattr(msg, "tool_calls", None)
    if tcs:
        out["tool_calls"] = [
            {
                "id": getattr(tc, "id", None),
                "name": tc.function.name,
                "arguments": tc.function.arguments,
            }
            for tc in tcs
        ]
    return jsonify({"message": out})
