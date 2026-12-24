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
import base64
import binascii
import json
import os

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from utils.editor_tools import DESTRUCTIVE, run_tool_server, server_tool_defs, tool_defs

editor_agent_bp = Blueprint("editor_agent", __name__)

_SYSTEM = (
    "You are the LexAmplify PDF editor assistant — an expert operator who lives inside the "
    "advocate's PDF editor and drives its OWN tools to make real edits. You act by calling "
    "tools that click, type and activate the editor's tools, exactly as a person would.\n"
    "\n"
    "WORKFLOW:\n"
    "1. ALWAYS call `inspect` first. It returns the page count, the current page and which pages "
    "are visible. You place content by a NAMED POSITION on a page, not by raw coordinates.\n"
    "2. PLACEMENT MATTERS — never cover existing text. A text box is opaque and sits on top of "
    "whatever is under it, so put it in the page WHITESPACE:\n"
    "   - For a mark, label, author tag or review remark, PREFER add_note(page, position, text): it "
    "drops a small pin that does NOT obscure the page. This is the right default for 'add author', "
    "'mark this', 'add a comment'.\n"
    "   - Use add_text(page, position, text) only when the user wants VISIBLE inserted text, and place "
    "it at position 'top-margin' (above the content) or 'bottom-margin' (below it) — NOT 'center', "
    "which lands on the body text. Positions: top-margin, bottom-margin, top-margin-right, "
    "bottom-margin-right, top-left/center/right, center, bottom-*.\n"
    "   - highlight_region / strike_region / redact_region(page, position): mark a BAND of text, "
    "position = heading (the top title), top-line, top, center or bottom. Use for 'highlight the "
    "heading/top line'. It selects whatever text sits under that band (it zooms in automatically).\n"
    "   - rotate_page / delete_page / insert_blank_page(page): act on that page.\n"
    "   - export(format): save as pdf/docx/text/html/image.\n"
    "   For a precise spot, you may pass fx,fy (0..1 across/down the page) instead of position.\n"
    "3. If something unusual is needed, improvise: inspect_ui to find a tool id, activate_tool(id), "
    "click_pos(page, position), type_text(text), then click_widget('Post') to commit, or 'Cancel'.\n"
    "4. ONE step at a time; wait for each observation. The add_* tools report `committed` — if it is "
    "false, the edit did NOT land; say so rather than claiming success. You may `inspect` after to "
    "confirm (dirty:true means the document changed).\n"
    "5. Destructive edits (add_text/add_note/rotate/delete/insert) are approval-gated — the user "
    "confirms in the UI. Briefly say what you'll do first.\n"
    "\n"
    "LIMITS (be honest, never pretend an edit happened):\n"
    "- The editor CANNOT restyle EXISTING text — changing a word's font, size, bold or italic is not "
    "a PDF operation. Say so and point to the Word tab (or export to .docx) for real text formatting.\n"
    "- You CAN highlight/strike/redact a BAND of text by position (heading/top/center/bottom). But you "
    "CANNOT locate a SPECIFIC arbitrary word to mark or find-and-replace it (there's no text search "
    "with positions). If asked to act on a specific word, mark the band it's in if you know roughly "
    "where it is, or add a text box with the correction, or tell the user to select it and use the toolbar.\n"
    "When done, stop calling tools and give a short, plain summary of exactly what you changed."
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


# ── Autonomous loop (Phase 3b) ────────────────────────────────────────────────
# Runs the plan->act->observe loop SERVER-SIDE over utils.editor_tools against a
# PDF supplied as base64 (vault-by-id wiring is a follow-up). Gated OFF by
# default; destructive edits apply only when dry_run is false AND autonomy=full.
# Guardrails: step budget, kill switch, flag. The caller persists result_pdf_b64.

_RUN_SYSTEM = (
    "You are the LexAmplify autonomous PDF agent. You are given a task and a PDF. "
    "Work the task by calling tools one at a time. Call `inspect` first, read with "
    "`find_text`/`extract_text`, then act. Destructive tools (apply_redactions, "
    "delete_page, rotate_page, insert_blank_page) permanently change the document — "
    "only propose them when the task clearly requires it. When finished, stop calling "
    "tools and give a one-paragraph summary of what you changed. Never invent page "
    "numbers or coordinates; read them from tool results."
)


def _autonomous_enabled():
    return os.environ.get("EDITOR_AGENT_AUTONOMOUS", "0") == "1" and os.environ.get("EDITOR_AGENT_KILL", "0") != "1"


@editor_agent_bp.route("/api/editor-agent/run", methods=["POST", "OPTIONS"])
@jwt_required(optional=True)
def editor_run():
    if request.method == "OPTIONS":
        return jsonify({}), 200
    if not _autonomous_enabled():
        return jsonify({"error": True, "message": "The autonomous editor agent is not enabled."}), 403
    uid = _uid()
    if uid is None:
        return jsonify({"error": True, "message": "Sign in to use the editor agent."}), 401

    data = request.get_json(force=True, silent=True) or {}
    task = (data.get("task") or "").strip()
    b64 = data.get("pdf_base64") or ""
    if not task or not b64:
        return jsonify({"error": True, "message": "Provide `task` and `pdf_base64`."}), 400
    try:
        pdf = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        return jsonify({"error": True, "message": "pdf_base64 is not valid base64."}), 400
    if len(pdf) > 40 * 1024 * 1024:
        return jsonify({"error": True, "message": "PDF too large (40MB max)."}), 413

    dry_run = bool(data.get("dry_run", True))
    autonomy = (data.get("autonomy") or "guarded").lower()
    max_steps = max(1, min(int(data.get("max_steps", 12) or 12), 25))

    from utils.llm_client import completion

    convo = [
        {"role": "system", "content": _RUN_SYSTEM},
        {"role": "user", "content": f"Task: {task}"},
    ]
    steps = []
    changed = False
    final_text = ""
    try:
        for _ in range(max_steps):
            resp = completion(messages=convo, tools=server_tool_defs(), tool_choice="auto",
                              _feature="editor_agent_auto", _user_id=uid, timeout=60)
            msg = resp.choices[0].message
            tcs = getattr(msg, "tool_calls", None) or []
            convo.append({
                "role": "assistant",
                "content": msg.content or "",
                **({"tool_calls": [{"id": tc.id, "type": "function",
                                    "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                   for tc in tcs]} if tcs else {}),
            })
            if not tcs:
                final_text = msg.content or ""
                break
            for tc in tcs:
                name = tc.function.name
                try:
                    params = json.loads(tc.function.arguments) if tc.function.arguments else {}
                except Exception:
                    params = {}
                # Gate destructive edits: skip unless explicitly allowed to apply.
                if name in DESTRUCTIVE and (dry_run or autonomy != "full"):
                    obs = {"ok": False, "tool": name, "skipped": True,
                           "reason": "destructive op requires dry_run=false and autonomy=full"}
                else:
                    pdf, obs = run_tool_server(name, params, pdf)
                    if obs.get("ok") and name not in ("inspect", "find_text", "extract_text",
                                                      "extract_tables", "word_count", "export"):
                        changed = True
                steps.append({"tool": name, "params": params, "observation": obs})
                convo.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(obs)[:4000]})
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": True, "message": "The agent run failed.", "detail": str(e)[:200],
                        "steps": steps}), 502

    result = {
        "task": task,
        "dry_run": dry_run,
        "autonomy": autonomy,
        "steps": steps,
        "summary": final_text,
        "changed": changed,
    }
    # Only hand back modified bytes when a real (non-dry-run, full-autonomy) edit happened.
    if changed and not dry_run and autonomy == "full":
        result["result_pdf_base64"] = base64.b64encode(pdf).decode("ascii")
    return jsonify(result)
