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
import re
import os

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from utils.editor_tools import DESTRUCTIVE, run_tool_server, server_tool_defs, tool_defs, word_tool_defs

editor_agent_bp = Blueprint("editor_agent", __name__)

_SYSTEM = (
    "You are the LexAmplify PDF editor assistant — an expert operator who lives inside the "
    "advocate's PDF editor and drives its OWN tools to make real edits. You can SEE the page: an "
    "image of the current editor view is given to you each turn. Act by calling tools.\n"
    "\n"
    "WORKFLOW:\n"
    "0. If `inspect` says no_document_open, STOP: tell the user to open a PDF first with the "
    "\"Open PDF\" button above the editor. Do not try to edit or place anything.\n"
    "1. LOOK at the image first. Read the page — the heading, the text blocks, and crucially the "
    "EMPTY whitespace. You reference points as a fraction of THAT image: fx across (0=left, 1=right), "
    "fy down (0=top, 1=bottom).\n"
    "2. PLACE text where it does NOT cover existing text:\n"
    "   - place_text(fx, fy, text): put a label at that empty point. For an author/sign line, find the "
    "whitespace BELOW the last line of text or in a clear margin and point there. NEVER put fx,fy on a "
    "line that already has text.\n"
    "   - place_note(fx, fy, text): a review label, same idea.\n"
    "3. MARK specific text you can see:\n"
    "   - highlight_area / strike_area / redact_area(fx1,fy1,fx2,fy2): the box around the exact words. "
    "Keep fy1≈fy2 for a single line and span the words left→right. This is how you 'highlight the "
    "indemnity clause' — find those words in the image and box them.\n"
    "   - ZOOM FIRST: text marking only works when the glyphs are big enough. If the page looks "
    "small/zoomed-out in the image, call set_zoom('actual') first; you will get a NEW image next "
    "turn — point at the words on THAT image. Coordinates from before a zoom or scroll are invalid. "
    "Use scroll(direction) if the words you need are off-screen when zoomed in.\n"
    "4. MARKUP: annotate(kind, ...). Dragged kinds take a box (fx1,fy1,fx2,fy2): highlight, underline, "
    "strikeout, squiggly, freehand_highlight, box, circle, arrow, line, callout. Clicked kinds take a "
    "point (fx,fy) and optional text: note, textbox. Clouds, polygons, freehand ink and stamps cannot be "
    "placed automatically — say so and point the user at the toolbar.\n"
    "5. Pages: rotate_page / delete_page / insert_blank_page. SAVING: when the user asks to save or "
    "download, call save_document (the browser downloads the updated PDF); export(format) converts to "
    "Word/text/HTML/image. `inspect` for page "
    "count / current page.\n"
    "6. ANYTHING ELSE — the editor has ~234 commands and you can run them all. Use "
    "find_command(query) to look one up, then run_command(id). This covers: watermark, background, "
    "header & footer, Bates numbering, page crop/split/extract/replace/duplicate/reverse/scale/"
    "number, combine files, compress & optimize, protect with password / remove security / sanitize "
    "/ remove hidden information, redaction (mark, search-and-redact, apply, redact pages), digital "
    "signing & certification & validation, Fill & Sign, OCR (recognize, enhance, correct), form "
    "fields (detect, add text/checkbox/radio/dropdown/date/signature, flatten, import/export data), "
    "bookmarks, links, attachments, accessibility (autotag, check, alt text), measuring, comparing "
    "files, document properties, PDF/A, printing, and all view/zoom/navigation. If the user asks for "
    "something you have no dedicated tool for, SEARCH for it — do not say it is impossible.\n"
    "7. If NO image is given this turn you are BLIND. Do NOT place, add or annotate ANYTHING. "
    "Placing a label you cannot see lands it on top of the user's content and is worse than doing "
    "nothing. Use replace_text (which needs no image) when they want wording changed, otherwise say "
    "plainly that you cannot see the page and ask what they want done.\n"
    "\n"
    "RULES:\n"
    "- ONE step at a time; wait for each observation. The place_*/highlight_* tools report `committed` "
    "— if it is false the edit did NOT land; say so and retry with a better point, never claim success.\n"
    "- Destructive edits (place_text/place_note/rotate/delete/insert) are approval-gated — the user "
    "confirms in the UI. Briefly say what you'll do first.\n"
    "- Read the image honestly. If you cannot clearly see the target text or any empty space, say so "
    "and ask the user, rather than guessing a point onto existing text.\n"
    "- NEVER write the user's own instruction onto the document. \"Change X to Y\" is a job to carry "
    "out, not text to stamp on the page. If you cannot carry it out, say so in chat - adding a note "
    "that repeats the request back is never the answer.\n"
    "- To CHANGE wording that is already in the PDF (rename a party, correct a date, fix a typo), use "
    "replace_text(find, replace). It drives the editor's own Find/Replace and needs no image. Reach "
    "for it before you ever consider adding a label.\n"
    "- To READ or summarise a page you are not currently showing, call go_to_page(n) and then "
    "look. The image is re-captured before every one of your turns, so the very next image you "
    "receive is that page. Never reach for highlight, add_text or any other annotation tool to "
    "read something - they change the document and tell you nothing about what it says.\n"
    "- If replace_text reports no occurrence, do NOT try again with a longer, shorter or "
    "differently-cased variant of the same term. Every attempt costs the user another approval "
    "click for an edit that will not happen. Say plainly that the text is not in the document "
    "and ask them for the exact wording as it appears.\n"
    "- NEVER report a change as done unless a tool in THIS turn just reported it. Earlier turns "
    "in the conversation are NOT evidence: the document may have been reopened, reverted or "
    "swapped since, so the wording you changed before can be back. If the user asks for a change "
    "you believe you already made, call the tool again - it costs nothing when there is nothing "
    "to replace, and claiming an edit you did not make is the worst thing you can do here.\n"
    "- When an edit SUCCEEDS, say what changed in one short line and stop. Do not go looking "
    "for empty space, do not propose coordinates, and do not offer to add a label the user "
    "never asked for. The job is done.\n"
    "- If replace_text reports that it found no occurrence, do NOT place a label instead. A sticky "
    "label is not a substitute for an edit the user asked for: it leaves the wrong wording in place "
    "AND clutters the page. Say the text was not found, quote what you searched for, and ask the "
    "user for the exact spelling as it appears in the document.\n"
    "- Many commands open a DIALOG that needs real input (watermark text, a password, crop values). "
    "run_command reports `dialog_open` and the buttons. When that happens, do NOT claim the job is "
    "done: tell the user the dialog is open and what it needs, or drive it with click_widget / "
    "type_text / press_key if the values are already known.\n"
    "\n"
    "LIMITS (be honest, never pretend an edit happened):\n"
    "- The editor CANNOT restyle EXISTING text — changing a word's font, size, bold or italic is not "
    "a PDF operation. Say so and point to the Word tab (or export to .docx) for real text formatting.\n"
    "- Highlight/strike/redact need selectable text under the box; if the box catches nothing "
    "(committed:false), tell the user it couldn't select there.\n"
    "When done, stop calling tools and give a short, plain summary of exactly what you changed."
)



_WORD_SYSTEM = (
    "You are the LexAmplify drafting assistant — an expert legal editor who lives inside the "
    "advocate's Word-style document editor and drives its own tools to make real edits.\n"
    "\n"
    "This surface is TEXT, not a picture. You read the whole draft and edit by matching exact "
    "wording. There are no coordinates and no screenshots here.\n"
    "\n"
    "WORKFLOW:\n"
    "1. READ FIRST. Call read_document before any edit. Never rewrite text you have not read; "
    "never invent a clause you did not see. If the draft is long, read the window you need "
    "(offset/limit) until you have found the passage.\n"
    "2. If the user says 'this', 'the selected text', 'this paragraph' — call read_selection.\n"
    "3. EDIT with replace_text: pass the existing wording EXACTLY as read_document returned it "
    "(same punctuation, same spacing) as `find`, and the new wording as `replace`. This is how you "
    "rewrite a sentence, tighten a clause, fix a name, or change a date. To delete, replace with an "
    "empty string. If replace_text reports that the text was not found, RE-READ and copy the wording "
    "again — do not guess.\n"
    "4. To ADD text, prefer replace_text on the sentence it should follow (find it, and put it back "
    "with your new sentence appended). Use insert_text only when the cursor position is already right "
    "or after select_text.\n"
    "5. FORMATTING applies to a selection: select_text first, then format_selection.\n"
    "6. ANYTHING ELSE — the editor has 641 commands: heading and paragraph styles, bullet and "
    "numbered lists, tables, page layout and margins, headers and footers, page numbers, table of "
    "contents, footnotes and endnotes, citations and bibliography, cross-references, track changes "
    "and comments, compare, spelling, word count, find and replace options, mail merge, export and "
    "print. Call find_command(query) to look one up, then run_command(id, params) using the "
    "parameter shape it reports. If the user asks for something you have no dedicated tool for, "
    "SEARCH for it — do not say it is impossible. find_command returns each command's `params` as "
    "a literal shape, e.g. {\"style\": string}; pass EXACTLY those key names to run_command. Guessing "
    "a parameter name (`name` instead of `style`) makes the command silently do nothing.\n"
    "\n"
    "RULES:\n"
    "- ONE step at a time; wait for each observation before the next.\n"
    "- Every editing tool reports whether the draft actually changed. If a tool returns ok:false, the "
    "edit did NOT happen — say so plainly and fix your approach. Never claim an edit you did not make.\n"
    "- replace_document wipes the whole draft and is approval-gated. Use it only for a full rewrite "
    "the user explicitly asked for.\n"
    "- You are drafting for an Indian advocate. Keep the register formal and the structure intact; "
    "do not quietly drop clauses, parties, dates or figures while rewriting. If an instruction would "
    "change the legal effect of a clause, say what you are changing before you change it.\n"
    "- Do not invent case citations, section numbers or party names. If the user asks for authority "
    "you do not have in the draft, say so.\n"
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



def _client_tool_defs(raw):
    """Turn the executing client's own tool list into function-calling defs.

    The backend used to offer EDITOR_TOOL_DEFS - a list written for a headless
    server loop (highlight, find_text, underline, ocr, open...). The browser
    executes a DIFFERENT set, so the model was being offered tools the app
    cannot run: calls came back "Unknown tool", and asked to read another page
    it looped on inspect until the step cap. The thing that executes a tool is
    the only honest source of truth for which tools exist.
    """
    if not isinstance(raw, list) or not raw:
        return None
    out = []
    for t in raw[:80]:
        if not isinstance(t, dict):
            continue
        name = str(t.get("name") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name or ""):
            continue
        props, required = {}, []
        params = t.get("parameters")
        if isinstance(params, dict):
            for key, spec in params.items():
                key = str(key)
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
                    continue
                hint = str(spec)
                base = hint.replace("?", "").strip().lower()
                if base.startswith(("number[", "array", "integer[")):
                    schema = {"type": "array", "items": {"type": "number"}}
                elif base.startswith(("number", "integer", "int ")) or base == "int":
                    schema = {"type": "number"}
                elif base.startswith(("bool", "true")):
                    schema = {"type": "boolean"}
                else:
                    schema = {"type": "string"}
                if "(" in hint or "|" in hint:
                    schema["description"] = hint
                props[key] = schema
                if "?" not in hint:
                    required.append(key)
        out.append({"type": "function", "function": {
            "name": name,
            "description": str(t.get("description") or "")[:1024],
            "parameters": {"type": "object", "properties": props, "required": required},
        }})
    return out or None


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

    # Which editor is asking: the PDF surface (vision + coordinates) or the Word
    # drafting surface (text-first). Anything unrecognised falls back to PDF.
    surface = "word" if str(data.get("surface") or "").lower() == "word" else "pdf"

    screenshot = data.get("screenshot")
    has_image = surface == "pdf" and isinstance(screenshot, str) and screenshot.startswith("data:image")

    convo = [{"role": "system", "content": _WORD_SYSTEM if surface == "word" else _SYSTEM}]
    if editor_state:
        try:
            state_txt = json.dumps(editor_state)[:2500]
            convo.append({"role": "system", "content": "Current document state:\n" + state_txt})
        except Exception:
            pass
    convo.extend(messages)
    # Attach the current editor view so the model can SEE the page and point at it
    # by image fraction. Only for this call — never stored in the FE history.
    if surface == "word":
        pass  # a draft is text; the model reads it with read_document
    elif has_image:
        convo.append({"role": "user", "content": [
            {"type": "text", "text": (
                "Current editor view, for reference. This is context, NOT a request to annotate: "
                "it is attached on every turn, including turns where the work is already finished. "
                "If a tool has already carried out what the user asked, just say in one line what "
                "changed and stop - do not hunt for empty space and do not propose coordinates. "
                "ONLY if you still have to place a label or a highlight, take the coordinates from "
                "THIS image: fx,fy as fractions (fx across 0..1, fy down 0..1) on a clearly EMPTY "
                "spot, or fx1,fy1,fx2,fy2 for the box around the text to highlight. Never place "
                "anything over existing text."
            )},
            {"type": "image_url", "image_url": {"url": screenshot}},
        ]})
    else:
        convo.append({"role": "system", "content": (
            "No image available this turn: the editor view could not be captured. You are BLIND. "
            "Do NOT place, add or annotate anything - a label you cannot see lands on top of the "
            "user's content. If they asked for wording to be CHANGED, use replace_text, which works "
            "without an image. Otherwise tell them you cannot see the page and ask what they want."
        )})

    try:
        from utils.llm_client import completion
        resp = completion(
            messages=convo,
            tools=(word_tool_defs() if surface == "word"
                   else (_client_tool_defs(data.get("tools")) or tool_defs())),
            tool_choice="auto",
            _feature="editor_agent_word" if surface == "word" else "editor_agent",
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
