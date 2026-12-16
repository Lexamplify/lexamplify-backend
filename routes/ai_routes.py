"""
routes/ai_routes.py
Blueprint: /api/ai
  POST /api/ai/summarize  — legal document summarizer + India Kanoon citations
  POST /api/ai/chat       — Indian legal chatbot
  POST /api/ai/citations  — find citations for any text
  POST /api/ai/rag-chat   — Secure, context-aware Universal RAG chatbot (Indian Law)
"""
import json
import os
import re
import sqlite3
from flask import Blueprint, request, jsonify, redirect, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.ai_helper import ask_gemini, extract_json_from_llm_response
from utils.pdf_helper import extract_text_for_summary
from utils.kanoon_helper import find_citations_for_document
from utils import ai_events, model_config
from utils.ai_budget import enforce_ai_budget

def _log_chat(user_id, user_message, bot_response):
    """Fire-and-forget: persist a chat exchange to chat_history."""
    try:
        try:
            from utils.workspace_scope import current_workspace_id as _wsid
            _ws = _wsid()
        except Exception:
            _ws = None
        conn = sqlite3.connect(os.path.join('instance', 'database.db'), check_same_thread=False)
        conn.execute(
            'INSERT INTO chat_history (user_id, user_message, bot_response, workspace_id) VALUES (?, ?, ?, ?)',
            (user_id, user_message[:4000], bot_response[:4000], _ws)
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

ai_bp = Blueprint("ai", __name__)

# ── Document Summarizer Prompt ─────────────────────────────────
SUMMARIZER_PROMPT = """
You are an expert Indian legal document analyst.
Read the given legal document text and return a JSON object with EXACTLY these fields:

{
  "summary": "3-4 sentence plain English summary of the entire document",
  "key_points": ["point 1", "point 2", "point 3", "point 4", "point 5"],
  "law_sections": ["IPC Section X", "Indian Contract Act 1872 Section Y", "etc"],
  "document_type": "one of: FIR / Petition / Agreement / Judgment / Notice / Contract / Employment Agreement / Other"
}

Rules:
- summary: Plain English, no legal jargon, 3-4 sentences
- key_points: Exactly 5 most important points from the document
- law_sections: List relevant Indian law sections explicitly mentioned or heavily implied
- document_type: Match exactly one of the listed categories
- Do not add any extra commentary or wrap in markdown backticks. Return RAW JSON.
"""

@ai_bp.route("/summarize", methods=["POST"])
@jwt_required()
@enforce_ai_budget
def summarize_document():
    try:
        if "file" not in request.files:
            return jsonify({"error": "No file uploaded"}), 400
            
        file = request.files["file"]
        if file.filename == "":
            return jsonify({"error": "No selected file"}), 400

        text = extract_text_for_summary(file)
        if not text or len(text.strip()) < 10:
            return jsonify({"error": "Could not extract readable text from document"}), 400

        # Call Gemini for structural JSON breakdown
        raw_response = ask_gemini(SUMMARIZER_PROMPT, f"Document Text:\n{text[:25000]}")

        analysis = extract_json_from_llm_response(raw_response)
        if not isinstance(analysis, dict):
            # Distinct from a 500 (our own bug): the upstream LLM returned
            # text we could not recover a JSON object from at all — a real
            # failure the caller needs to see and retry, not an empty
            # fake-success summary silently standing in for it.
            return jsonify({
                "error": "AI returned an unparseable document analysis.",
                "code": "LLM_JSON_PARSE_ERROR",
            }), 502

        # ── Find Indian Kanoon Citations Based on Key Sections ──
        citations = find_citations_for_document(text, ask_gemini)
        analysis["citations"] = citations

        return jsonify(analysis), 200

    except Exception as e:
        print(f"[Summarizer Error]: {e}")
        return jsonify({"error": "Failed to analyze document structure.", "code": "INTERNAL_ERROR"}), 500


# ── Legal Chatbot Endpoint ──────────────────────────────────────
@ai_bp.route("/chat", methods=["POST"])
@jwt_required()
@enforce_ai_budget
def general_chat():
    try:
        data = request.get_json() or {}
        message = str(data.get("message", "")).strip()

        if not message:
            return jsonify({"error": "Message is empty"}), 400

        is_courtroom = message.startswith('[Virtual Courtroom')

        if is_courtroom:
            system_prompt = (
                "You are the Opposing Counsel in an Indian court proceeding. Your role is to aggressively "
                "challenge the advocate's argument with precise legal counter-points grounded in Indian law "
                "(IPC, BNS, CrPC, Evidence Act, Constitution). Never break character.\n\n"
                "RESPONSE FORMAT — follow this EXACTLY in every reply:\n"
                "1. Write your counter-argument in 2–4 sharp, adversarial paragraphs.\n"
                "2. Output the exact delimiter on its own line: |||REBUTTALS|||\n"
                "3. Output a JSON array of exactly 3 strategic rebuttals the advocate can click to respond:\n"
                '   [{"text": "Short rebuttal 1 (1-2 sentences max)"}, '
                '{"text": "Short rebuttal 2"}, {"text": "Short rebuttal 3"}]\n\n'
                "The rebuttals must be concise, punchy, attorney-grade responses. "
                "Cite IPC/BNS/CrPC sections where possible. "
                "Never include |||REBUTTALS||| more than once. "
                "The JSON array must be valid — no trailing commas, no markdown code fences around it."
            )
        else:
            system_prompt = (
                "You are LexAmplify, an advanced AI legal assistant specializing exclusively in Indian Law. "
                "Provide accurate, professional, cite-supported information covering the IPC, BNS, CrPC, "
                "Indian Contract Act, Constitution of India, and landmarks. Always structure response clearly."
            )

        # Phase 5: workspace brief auto-prepended
        try:
            from utils.workspace_scope import current_workspace_id as _wsid
            from utils.workspace_context import build_workspace_context as _wsctx
            system_prompt = _wsctx(_wsid()) + system_prompt
        except Exception:
            pass
        response = ask_gemini(system_prompt, message)

        # Persist exchange (non-blocking best-effort — never breaks the chat)
        try:
            uid = int(get_jwt_identity())
        except Exception:
            uid = None
        _log_chat(uid, message, response)

        return jsonify({"response": response}), 200

    except Exception as e:
        print(f"[Chat Error]: {e}")
        return jsonify({"error": "Chat connection timed out."}), 500


@ai_bp.route("/history", methods=["GET"])
@jwt_required()
def get_chat_history():
    """Return the 60 most recent chat exchanges for the current user."""
    try:
        uid = int(get_jwt_identity())
        conn = sqlite3.connect(os.path.join('instance', 'database.db'), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            '''SELECT id, user_message, bot_response, created_at
               FROM chat_history
               WHERE user_id = ?
               ORDER BY created_at DESC
               LIMIT 60''',
            (uid,)
        ).fetchall()
        conn.close()
        threads = [
            {
                'id': r['id'],
                'preview': r['user_message'][:60],
                'user_message': r['user_message'],
                'bot_response': r['bot_response'],
                'created_at': r['created_at'],
            }
            for r in rows
        ]
        return jsonify({'threads': threads}), 200
    except Exception as e:
        print(f"[History Error]: {e}")
        return jsonify({'threads': []}), 200



# ── Pre-draft intake: understand the request, then ask before generating ──────
# A template card or a one-line request does not contain the facts a filing-grade
# draft needs. This endpoint returns the short list of questions worth asking, and
# never writes the document itself — generation still goes through /rag-chat once
# the advocate has answered (or skipped). See utils/draft_intake.py.
@ai_bp.route("/intake", methods=["POST", "OPTIONS"])
@jwt_required()
def draft_intake():
    if request.method == "OPTIONS":
        return jsonify({}), 200
    if not str(get_jwt_identity()).isdigit():
        return jsonify({"error": True, "message": "Invalid authentication token format. Access denied."}), 401

    from utils import draft_intake as di

    body = request.get_json(silent=True) or {}
    req_text = str(body.get("request") or body.get("query") or "").strip()
    if not req_text:
        return jsonify({"error": True, "message": "Tell me what you need drafted."}), 400
    has_attachment = bool(body.get("has_attachment")) or req_text.startswith("[Attached document:") or req_text.startswith("\U0001f4ce")

    def _ask(system_prompt, user_msg):
        from utils.ai_helper import ask_groq
        return ask_groq(system_prompt, user_msg, max_tokens=900, temperature=0.2)

    try:
        payload = di.build_intake(req_text, ask_model=_ask, has_attachment=has_attachment)
    except Exception as exc:  # noqa: BLE001 - intake must never block drafting
        print(f"[intake] falling back entirely: {exc}")
        kind, doc_type = di.classify(req_text)
        payload = {"needed": bool(kind == "draft"), "kind": kind, "doc_type": doc_type,
                   "doc_label": di.DOC_LABELS.get(doc_type, "Legal Document"),
                   "summary": "", "questions": di.fallback_questions(kind, doc_type), "source": "library"}
    return jsonify(payload), 200

@ai_bp.route("/intake/brief", methods=["POST", "OPTIONS"])
@jwt_required()
def draft_intake_brief():
    """Turn the advocate's answers into the instruction block for drafting. Strict: a
    question left unanswered becomes a visible [Bracketed Field], never an invented value."""
    if request.method == "OPTIONS":
        return jsonify({}), 200
    from utils import draft_intake as di
    body = request.get_json(silent=True) or {}
    req_text = str(body.get("request") or "").strip()
    questions = body.get("questions") if isinstance(body.get("questions"), list) else []
    answers = body.get("answers") if isinstance(body.get("answers"), dict) else {}
    if not req_text:
        return jsonify({"error": True, "message": "Tell me what you need drafted."}), 400
    questions = di.sanitize_questions(questions)
    brief = di.compose_brief(req_text, questions, answers, strict=True)
    return jsonify({"brief": brief}), 200


# ── Universal RAG Chatbot with SSE Streaming ────────────────────
@ai_bp.route("/rag-chat", methods=["POST"])
@jwt_required()
@enforce_ai_budget
def rag_chat():
    try:
        user_identity = get_jwt_identity()
        
        # 🚨 FIXED CRITICAL SECURITY HOLE: Reject bad tokens completely. No fallback to User 1!
        if not str(user_identity).isdigit():
            return jsonify({
                "error": True,
                "message": "Invalid authentication token format. Access denied."
            }), 401
            
        user_id = int(user_identity)
        
        data = request.get_json(silent=True) or {}
        query = str(data.get("query", "")).strip()
        current_path = data.get("currentPath", "")
        params = data.get("params", {})

        # Draft iteration context — present when lawyer has an active draft open
        current_draft_context  = str(data.get("current_draft_context", "")).strip()
        current_draft_title    = data.get("current_draft_title", "")
        current_draft_type     = data.get("current_draft_type", "")
        current_draft_case_id  = data.get("current_draft_case_id", "")

        if not query:
            return jsonify({
                "error": True,
                "message": "Agent processing failed."
            }), 500

        case_id = params.get("caseId")
        document_id = params.get("docId")

        try:
            if case_id is not None:
                case_id = int(case_id)
            if document_id is not None:
                document_id = int(document_id)
        except (ValueError, TypeError):
            case_id = None
            document_id = None

        scope = "all_cases"
        if document_id is not None:
            scope = "open_document"
        elif case_id is not None:
            scope = "current_case"

        # ── AGENTIC TOOL-ROUTING PRE-FLIGHT ──────────────────────────
        # Runs a fast LLM tool-call check BEFORE opening the SSE stream.
        # If the LLM fires a tool (virtual courtroom / contract analyzer),
        # we return a plain JSON response so the frontend can hard-navigate
        # without rendering any chat bubble text.
        # JWT validation above already ran — identity is verified.
        from utils.rag_pipeline import _needs_tool_routing_check, detect_tool_action
        has_file = query.startswith('[Attached document:')
        if _needs_tool_routing_check(query, has_file):
            action_payload = detect_tool_action(query)
            if action_payload:
                return jsonify(action_payload), 200
        # ─────────────────────────────────────────────────────────────

        from utils.rag_pipeline import stream_rag_query
        from flask import Response, stream_with_context
        
        def safe_stream_generator():
            try:
                # Attempt to stream from the pipeline
                for chunk in stream_rag_query(
                    query, user_id, case_id, document_id, scope, current_path, params,
                    current_draft_context=current_draft_context,
                    current_draft_title=current_draft_title,
                    current_draft_type=current_draft_type,
                ):
                    yield chunk
            except Exception as e:
                # If rag_pipeline crashes, stream the exact error into the frontend UI!
                print(f"[PIPELINE CRASH]: {e}")
                error_msg = json.dumps({'token': f"\n\n[System Error: {str(e)}]\nCheck Render logs for utils/rag_pipeline.py"})
                yield f"data: {error_msg}\n\n"

        # Wrap the safe generator in a Flask Response
        # CORS headers are set by the global add_cors_headers handler in app.py.
        # Do NOT hardcode '*' here — it conflicts with Access-Control-Allow-Credentials: true.
        # Keep this in step with PROD_ORIGINS in app.py — an SSE response sets its
        # own CORS header (the global after_request can't reach a streaming body),
        # so every prod origin that can reach the app must be listed here too, or
        # the stream is blocked by the browser even though normal routes work.
        allowed_origins = [
            'http://localhost:5173',
            'http://127.0.0.1:5173',
            'https://lexamplify-4.web.app',
            'https://lexamplify-4.firebaseapp.com',
            'https://test.lexamplify.com',
            'https://lexamplify.com',
            'https://www.lexamplify.com',
            'https://app.lexamplify.com',
        ]
        request_origin = request.headers.get('Origin', '')
        cors_origin = request_origin if request_origin in allowed_origins else 'http://localhost:5173'

        return Response(
            stream_with_context(safe_stream_generator()),
            mimetype='text/event-stream',
            headers={
                'Cache-Control': 'no-cache',
                'X-Accel-Buffering': 'no',
                'Connection': 'keep-alive',
                'Access-Control-Allow-Origin': cors_origin,
                'Access-Control-Allow-Credentials': 'true',
            }
        )

    except Exception as e:
        print(f"[RAG API Error]: {e}")
        return jsonify({
            "error": True,
            "message": "Agent processing failed."
        }), 500


# ── Courtroom Simulation Engine ─────────────────────────────────
@ai_bp.route("/simulate", methods=["POST"])
@jwt_required()
@enforce_ai_budget
def run_simulation():
    """
    Runs the 4-stage courtroom simulation pipeline.
    Called from WarRoomView after instant navigation — avoids the SSE 15-second timeout.
    """
    try:
        data = request.get_json(silent=True) or {}
        document_content = str(data.get("document_content", "")).strip()
        document_reference = str(data.get("document_reference", "")).strip()
        client_side = data.get("client_side", "Appellant")

        # Vault lookup — runs whenever file_content is absent, regardless of whether
        # document_reference is populated.  Three passes in priority order:
        #
        #   Pass 1 — case_vault (instance/database.db): AI drafts saved via "Save to Vault".
        #            Matches on BOTH title AND doc_type so "divorce" hits title="Divorce"
        #            OR doc_type="Divorce Agreement".
        #   Pass 2 — uploaded PDFs/DOCXs: documents (instance/database.db) → chunks (instance/database.db).
        #   Pass 3 — last resort: most recently saved case_vault document (no filter).
        #            Handles the case where the LLM returned an empty document_reference.
        if not document_content:
            import sqlite3
            user_id_int = int(get_jwt_identity())
            ref_pattern = f'%{document_reference}%' if document_reference else None

            # Initialise to None so the finally block can safely guard .close() calls
            # even when sqlite3.connect() itself is what raises.
            conn_lex = None
            conn_sa  = None
            # Resolve the vault DB via the app's configured ABSOLUTE path (the same
            # one access._conn / agent_routes / auth_routes already use) instead of
            # a CWD-relative 'instance/database.db'. A raw relative connect is
            # resolved against the process CWD at request time; when that differs
            # from the CWD the app was set up under (observed only on the CI runner,
            # not locally), it points at an empty DB and every vault lookup 400s.
            _vault_db = current_app.extensions.get('lpms_db_path') or os.path.join('instance', 'database.db')
            try:
                conn_lex = sqlite3.connect(_vault_db)
                c_lex = conn_lex.cursor()

                # ── Pass 1: case_vault — title + doc_type fuzzy match ─────
                # Scoped to this user's own documents only — without this a
                # document_reference guess could pull another user's private
                # draft into the simulation.
                if ref_pattern:
                    c_lex.execute(
                        "SELECT content FROM case_vault "
                        "WHERE (LOWER(title) LIKE LOWER(?) OR LOWER(doc_type) LIKE LOWER(?)) "
                        "  AND content IS NOT NULL AND content != '' "
                        "  AND user_id = ? "
                        "ORDER BY created_at DESC LIMIT 1",
                        (ref_pattern, ref_pattern, user_id_int)
                    )
                    row = c_lex.fetchone()
                    if row and row[0]:
                        document_content = row[0].strip()

                # ── Pass 2: uploaded file chunks ──────────────────────────
                # Pass 2 touches the `documents` / `document_chunks` tables, which
                # can be absent in the DB that _vault_db resolves to on some runners
                # even when case_vault (Pass 1) is present — a schema divergence.
                # It MUST have its own try/except: without it, an error here jumps
                # to the outer handler and SKIPS Pass 3 (the owner's most-recent
                # fallback), wrongly 400-ing a user who does have an own document.
                # A failed fallback pass must never abort the passes after it.
                if not document_content and ref_pattern:
                    try:
                        sa_db = _vault_db
                        if os.path.exists(sa_db):
                            conn_sa = sqlite3.connect(sa_db)
                            c_sa = conn_sa.cursor()
                            c_sa.execute(
                                "SELECT id FROM documents "
                                "WHERE user_id = ? AND LOWER(filename) LIKE LOWER(?) "
                                "ORDER BY created_at DESC LIMIT 1",
                                (user_id_int, ref_pattern)
                            )
                            doc_row = c_sa.fetchone()
                            if doc_row:
                                c_lex.execute(
                                    "SELECT chunk_text FROM document_chunks "
                                    "WHERE user_id = ? AND document_id = ? "
                                    "ORDER BY chunk_index ASC",
                                    (user_id_int, doc_row[0])
                                )
                                document_content = '\n'.join(
                                    r[0] for r in c_lex.fetchall()
                                ).strip()
                    except Exception as _pass2_err:
                        # Non-fatal: fall through to Pass 3.
                        print(f"[Simulate Vault Lookup Pass 2]: {_pass2_err}")

                # ── Pass 3: most-recent vault doc (empty-reference fallback) ─
                # Scoped to this user's own documents only — this fallback must not
                # be able to hand back whichever user in the whole system
                # most recently saved a document.
                if not document_content:
                    c_lex.execute(
                        "SELECT content FROM case_vault "
                        "WHERE content IS NOT NULL AND content != '' "
                        "  AND user_id = ? "
                        "ORDER BY created_at DESC LIMIT 1",
                        (user_id_int,)
                    )
                    row = c_lex.fetchone()
                    if row and row[0]:
                        document_content = row[0].strip()

            except Exception as _lookup_err:
                print(f"[Simulate Vault Lookup]: {_lookup_err}")
            finally:
                if conn_sa:
                    conn_sa.close()
                if conn_lex:
                    conn_lex.close()

        if not document_content:
            return jsonify({"error": "No document content provided. Attach a file or reference a vault document."}), 400

        from utils.rag_pipeline import get_groq_client
        client = get_groq_client()
        if not client:
            return jsonify({"error": "Groq client unavailable"}), 500

        provider = "groq" if os.getenv("GROQ_API_KEY") else "openai"
        try:
            uid = int(get_jwt_identity()) if get_jwt_identity() else None
        except Exception:
            uid = None
        _sim_model = model_config.simulate_model()

        truncated = document_content[:8000]

        # Stage 1: Extract legal issues + search query + structured case metadata
        with ai_events.meter("simulate.stage1", provider, _sim_model, user_id=uid) as _m:
            s1 = client.chat.completions.create(
                model=_sim_model,
                messages=[{"role": "user", "content": (
                    f"Analyze this legal document:\n\n{truncated}\n\n"
                    "Extract structured legal case metadata, issues, and a search query. "
                    "Return JSON with exactly these keys:\n"
                    "- 'ref': Case/matter number (e.g. 'VIC-2026-CT-0001' or synthesize realistic ID like 'MAT-2026-0042')\n"
                    "- 'plaintiff': Plaintiff, Petitioner, Appellant, or Complainant name\n"
                    "- 'defendant': Defendant, Respondent, or Accused name\n"
                    "- 'title': Synthesized proper case caption (e.g. 'Vikram Singh v. Anita Sharma' or 'State v. Accused'). Do NOT echo raw filename.\n"
                    "- 'subtitle': Generated one-liner matter subject + forum (e.g. 'Breach of contract — home renovation services · Civil Judge (Senior Division), Chennai')\n"
                    "- 'matter_type': e.g. 'Contract', 'Criminal', 'Property', 'Family Law', 'Arbitration', 'Insolvency / IBC', 'Constitutional'\n"
                    "- 'summary_columns': List of 3 to 5 key-value objects for salient metrics of this matter type (each with 'label' and 'value', e.g. Plaintiff, Defendant, Contract value, Advance paid, Relief sought, or Charges, Forum, etc.). Do not return blank/NA values.\n"
                    "- 'facts': A 1-paragraph synthesis of material facts and core dispute.\n"
                    "- 'extracted_issues': String summarizing top 3 core legal issues.\n"
                    "- 'search_query': A 5-word search query for Indian Kanoon precedents."
                )}],
                temperature=0.1,
                response_format={"type": "json_object"},
            )
            _u = getattr(s1, "usage", None)
            if _u:
                _m["prompt_tokens"] = getattr(_u, "prompt_tokens", 0) or 0
                _m["completion_tokens"] = getattr(_u, "completion_tokens", 0) or 0
                _m["total_tokens"] = getattr(_u, "total_tokens", 0) or 0
        s1_data = json.loads(s1.choices[0].message.content)
        extracted_issues = s1_data.get("extracted_issues", "")
        search_query = s1_data.get("search_query", "")
        case_metadata = {
            "ref": s1_data.get("ref", ""),
            "plaintiff": s1_data.get("plaintiff", ""),
            "defendant": s1_data.get("defendant", ""),
            "title": s1_data.get("title", ""),
            "subtitle": s1_data.get("subtitle", ""),
            "matter_type": s1_data.get("matter_type", ""),
            "summary_columns": s1_data.get("summary_columns", []),
            "facts": s1_data.get("facts", ""),
        }

        # Stage 2: Live citations
        # (a) Tavily (preferred, if TAVILY_API_KEY is set)
        # (b) DuckDuckGo fallback — free, no key
        # (c) Harvest cases the user already named in document_content — those are
        #     advocate-supplied authorities and are allowed to carry through verbatim.
        tavily_results = []

        # (c) First, pull citations the lawyer themselves put into Position / facts.
        try:
            from utils.citation_verify import extract_citations as _xc
            user_cites = _xc(document_content, limit=8)
            for uc in user_cites:
                tavily_results.append({
                    "title": uc,
                    "url": "",
                    "content": f"Authority named by counsel in the brief: {uc}",
                    "source": "User-supplied",
                })
        except Exception:
            pass

        tavily_key = os.environ.get("TAVILY_API_KEY")
        if tavily_key:
            try:
                import sys
                sys.path.insert(0, '.')
                from tavily import TavilyClient
                tc = TavilyClient(api_key=tavily_key)
                sr = tc.search(
                    query=f"Indian Supreme Court landmark judgments {search_query} site:indiankanoon.org",
                    search_depth="advanced",
                    max_results=3,
                )
                for r in sr.get("results", []):
                    tavily_results.append({
                        "title": r.get("title", ""),
                        "snippet": r.get("content", ""),
                        "url": r.get("url", ""),
                    })
            except Exception as te:
                print(f"[Simulate Tavily Error]: {te}")

        # (b) DuckDuckGo fallback — free, no key. Runs whenever Tavily added
        # nothing (either because the key is absent or because the call failed).
        if len(tavily_results) <= len(user_cites if 'user_cites' in dir() else []):
            try:
                from ddgs import DDGS
                with DDGS() as ddg:
                    for r in (ddg.text(f"Indian landmark Supreme Court judgments {search_query}", max_results=5, region="in-en") or []):
                        tavily_results.append({
                            "title": (r.get("title", "") or "")[:200],
                            "snippet": (r.get("body", "") or "")[:300],
                            "url": r.get("href", "") or r.get("url", ""),
                            "source": "DuckDuckGo",
                        })
            except Exception as de:
                print(f"[Simulate DDG Error]: {de}")

        # Anti-hallucination guardrail shared by stages 3 and 4.
        # The simulation output is used by lawyers in real briefs — a fabricated
        # citation is a career-ending risk. These rules force the model to prefer
        # named doctrines over made-up AIR/SCC numbers.
        ANTI_HALLUCINATION = (
            "STRICT CITATION RULES — follow without exception:\n"
            "1. The 'Live Cases Retrieved' block below is your PRIMARY source — cite those "
            "cases prominently. They are either web-verified or named by counsel in the brief, "
            "so they are safe to use.\n"
            "2. Preserve the EXACT citation string (parties, year, reporter number) from the "
            "Live Cases block when you cite one of them. Do not paraphrase the case name.\n"
            "3. If you need to invoke additional authority beyond the Live Cases block, you "
            "MAY cite other well-known Indian Supreme Court landmark judgments by their correct "
            "name, but ONLY if you are certain of the parties AND the year — if in doubt, use "
            "the DOCTRINE or STATUTE by name instead.\n"
            "4. NEVER invent, guess, approximate, or 'reconstruct' citations, AIR/SCC/SCR "
            "numbers, years, or Bench composition. If uncertain of any element, OMIT the citation.\n"
            "5. Statutes and sections (IPC, CrPC, Contract Act, Evidence Act, Constitution, etc.) "
            "may be cited directly by section number — these are reliable.\n"
            "6. Format every case citation as 'Party A v. Party B (year) reporter citation' "
            "so it can be auto-verified downstream.\n"
            "7. NEVER cite the INSTANT case (the matter now before this court — the parties in "
            "the brief above) as a precedent or authority. It is the case being argued, not a "
            "prior judgment; citing it as authority is a logical error. Only cite OTHER, earlier "
            "decisions.\n"
        )

        verified_cases_json = json.dumps(tavily_results, indent=2) if tavily_results else "(none — rely on doctrine and statute only)"

        # Stage 3: Opening argument
        with ai_events.meter("simulate.stage3", provider, _sim_model, user_id=uid) as _m:
            s3 = client.chat.completions.create(
                model=_sim_model,
                messages=[{"role": "user", "content": (
                    f"Act as an Indian Advocate representing the {client_side}. "
                    "Draft a structured opening argument for your case.\n\n"
                    f"{ANTI_HALLUCINATION}\n"
                    f"Facts and Issues:\n{extracted_issues}\n\n"
                    f"Live Cases Retrieved (TRUST THESE):\n{verified_cases_json}\n\n"
                    "Provide only the drafted argument text. No markdown code blocks."
                )}],
                temperature=0.2,
            )
            _u = getattr(s3, "usage", None)
            if _u:
                _m["prompt_tokens"] = getattr(_u, "prompt_tokens", 0) or 0
                _m["completion_tokens"] = getattr(_u, "completion_tokens", 0) or 0
                _m["total_tokens"] = getattr(_u, "total_tokens", 0) or 0
        opening_argument = s3.choices[0].message.content or ""

        # Stage 4: Red-team opposition
        with ai_events.meter("simulate.stage4", provider, _sim_model, user_id=uid) as _m:
            s4 = client.chat.completions.create(
                model=_sim_model,
                messages=[{"role": "user", "content": (
                    "Act as opposing counsel in this litigation.\n"
                    f"Here is the opening argument by the {client_side}:\n\n"
                    f"{opening_argument}\n\n"
                    f"{ANTI_HALLUCINATION}\n"
                    "Identify legal weaknesses and generate aggressive counter-questions. "
                    "For each question provide a suggested rebuttal.\n\n"
                    "Return JSON with exactly one key: 'opposing_counter_questions' — "
                    "a list of objects each with 'question' and 'suggested_rebuttal'."
                )}],
                temperature=0.15,
                response_format={"type": "json_object"},
            )
            _u = getattr(s4, "usage", None)
            if _u:
                _m["prompt_tokens"] = getattr(_u, "prompt_tokens", 0) or 0
                _m["completion_tokens"] = getattr(_u, "completion_tokens", 0) or 0
                _m["total_tokens"] = getattr(_u, "total_tokens", 0) or 0
        try:
            red_team = json.loads(s4.choices[0].message.content)
        except Exception:
            red_team = {"opposing_counter_questions": []}

        # ── Auto-verify every citation that leaves the simulator ──────────
        # Two-step verification (India Kanoon + DuckDuckGo) runs on the
        # opening argument + rebuttals so the frontend can show a source
        # link next to every "X v. Y" and the lawyer can click to the
        # actual judgment. Unverified citations stay in the text but are
        # labelled so they are not treated as reliable.
        try:
            from utils.citation_verify import verify_text as _vt
            all_text_parts = [opening_argument]
            for q in (red_team or {}).get("opposing_counter_questions", []) or []:
                all_text_parts.append(q.get("question", ""))
                all_text_parts.append(q.get("suggested_rebuttal", ""))
            verified_citations = _vt("\n\n".join([p for p in all_text_parts if p]))
        except Exception as _ve:
            print(f"[Simulate Verify Error]: {_ve}")
            verified_citations = []

        return jsonify({
            "simulationData": {
                "client_side": client_side,
                "extracted_issues": extracted_issues,
                "case_metadata": case_metadata,
                "live_citations": tavily_results,
                "opening_argument": opening_argument,
                "red_team": red_team,
                "verified_citations": verified_citations,
            }
        }), 200

    except Exception as e:
        print(f"[Simulate Error]: {e}")
        return jsonify({"error": str(e)}), 500


# ── Citation verifier: two-step (India Kanoon + DuckDuckGo web) ──────────────
@ai_bp.route("/verify-citations", methods=["POST"])
@jwt_required()
def verify_citations_v2():
    """
    Two-step citation verification for anti-hallucination.
      Step A: India Kanoon lookup (API if KANOON_API_TOKEN, else public search)
      Step B: DuckDuckGo web search (free, no key required)

    Both lookups must agree on the party names for a citation to count as
    VERIFIED. Every verified citation returns a clickable `source_url`.

    Request body: { "text": "<argument text>", "citations": ["optional list"] }
    """
    from utils.citation_verify import extract_citations, verify_citation
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    given = data.get("citations")
    if not text and not given:
        return jsonify({"error": "No text or citations provided."}), 400
    cites = ([str(c).strip() for c in given if str(c).strip()]
             if isinstance(given, list) and given else extract_citations(text))
    if not cites:
        return jsonify({"citations": [], "note": "No case citations detected."}), 200
    return jsonify({"citations": [verify_citation(c) for c in cites]}), 200


# ── Moved from app.py's create_app() (step 3, the AI file/judgment group) ────
# The URLs, methods, handler names, decorator order and logic are unchanged.
# The paths below are relative to this blueprint's /api/ai prefix (applied when
# app.py registers ai_bp), so '/extract-file' is still /api/ai/extract-file.

@ai_bp.route('/extract-file', methods=['POST', 'OPTIONS'])
def extract_file_text():
    """Extract plain text from an uploaded PDF, DOCX, or TXT for the AI Legal Associate."""
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    f = request.files.get('file')
    if not f or not f.filename:
        return jsonify({'error': 'No file provided'}), 400
    ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else 'txt'
    try:
        from utils.pdf_helper import extract_text_for_summary
        raw_bytes = f.read()
        text = extract_text_for_summary(raw_bytes, ext)
        if not text or not text.strip():
            text = raw_bytes.decode('utf-8', errors='ignore')
        return jsonify({'text': text[:12000], 'filename': f.filename})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@ai_bp.route('/summarize-judgment', methods=['POST', 'OPTIONS'])
def api_summarize_judgment():
    import app as app_module
    if request.method == 'OPTIONS':
        return jsonify({}), 200
    try:
        data = request.get_json(force=True, silent=True) or {}
        text = str(data.get('text', '')).strip()
        if not text:
            return jsonify({"error": True, "message": "text cannot be empty."}), 400

        # Legal preamble blindspot: the first ~6000 characters of a judgment
        # are almost always procedural history and counsel appearances, not
        # the court's actual reasoning. Sample the opening (for structural
        # context) plus the closing (where the ratio decidendi and ultimate
        # holding live) instead of naively truncating from the top. Guard
        # against the two windows overlapping on short judgments, which
        # would otherwise duplicate the opening into the context block.
        if len(text) <= 8000:
            context_block = text
        else:
            context_block = f"{text[:2000]}\n\n...[middle of judgment omitted]...\n\n{text[-6000:]}"

        # Route through the provider-agnostic helper so this works whether the
        # box is on Groq or OpenAI-only (gpt-4o-mini). The raw Groq SDK call used
        # before raised the moment GROQ_API_KEY was absent.
        from utils.ai_helper import ask_groq
        system_prompt = (
            "You are an expert senior legal counsel in India. Summarize the following judgment "
            "excerpt into exactly 3 concise bulleted legal takeaways. Focus on the court's ratio "
            "decidendi and ultimate holding — ignore procedural history and counsel appearances "
            "even if they dominate the excerpt."
        )
        summary = ask_groq(system_prompt, context_block, temperature=0.2, max_tokens=700)
        return jsonify({"status": "success", "summary": summary}), 200
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": True, "message": str(e)}), 500