"""Canonical LexAmplify Editor Tool Schema (server mirror of
frontend/src/agent/editorTools.js) and — later — the server-side executors for
the autonomous agent loop.

The schema is the single contract the LLM sees. In the INTERACTIVE path the
browser executes each tool against window.pdfcraft (see pdfcraftBridge.runTool);
in the AUTONOMOUS path the server executes the same tool names over
pypdf/pdfplumber/reportlab/pdfcraft-cli (the executors below, added in Phase 3b).

Tools flagged destructive change the document irreversibly on the working copy
and are approval-gated in the UI; the autonomous loop additionally requires
human approval (or autonomy=full on a working copy) before running them.
See docs/EDITOR_AI_INTEGRATION.md.
"""

# Tool name -> destructive? (mirrors editorTools.js). The source of truth for
# which operations need approval.
DESTRUCTIVE = {
    "rotate_page", "delete_page", "insert_blank_page", "apply_redactions",
    "add_text_field", "add_signature_field", "detect_fields", "ocr",
}


def _fn(name, description, properties=None, required=None, destructive=False):
    desc = description + (" (Destructive: requires user approval.)" if destructive else "")
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


# OpenAI / Groq function-calling tool definitions for the editor agent.
EDITOR_TOOL_DEFS = [
    _fn("inspect", "Read the current document state: page count, current page, selection, form fields, outline. Call this first to orient."),
    _fn("list_commands", "List every command the editor currently exposes (ids and labels). Use to discover capabilities beyond this schema."),
    _fn("open", "Open a PDF by URL or vault id.", {"source": {"type": "string", "description": "URL or vault document id"}}, ["source"]),
    _fn("find_text", "Search the document for text; returns matches with page and rectangle.", {"query": {"type": "string"}}, ["query"]),
    _fn("highlight", "Highlight text or a region (annotation).", {"page": {"type": "integer"}, "text": {"type": "string"}, "rect": {"type": "array", "items": {"type": "number"}}}, ["page"]),
    _fn("add_note", "Add a sticky note / free-text comment at a location.", {"page": {"type": "integer"}, "rect": {"type": "array", "items": {"type": "number"}}, "text": {"type": "string"}}, ["page", "text"]),
    _fn("underline", "Underline text (annotation).", {"page": {"type": "integer"}, "text": {"type": "string"}, "rect": {"type": "array", "items": {"type": "number"}}}, ["page"]),
    _fn("strikeout", "Strike out text (annotation).", {"page": {"type": "integer"}, "text": {"type": "string"}, "rect": {"type": "array", "items": {"type": "number"}}}, ["page"]),
    _fn("rotate_page", "Rotate a page 90 degrees clockwise.", {"page": {"type": "integer"}}, ["page"], destructive=True),
    _fn("delete_page", "Delete a page.", {"page": {"type": "integer"}}, ["page"], destructive=True),
    _fn("insert_blank_page", "Insert a blank page at a position.", {"at": {"type": "integer"}}, ["at"], destructive=True),
    _fn("mark_redaction", "Mark text/region for redaction (does NOT apply yet). Review before apply_redactions.", {"page": {"type": "integer"}, "text": {"type": "string"}, "rect": {"type": "array", "items": {"type": "number"}}}, ["page"]),
    _fn("redact_words", "Mark every occurrence of given words/patterns for redaction across the document.", {"words": {"type": "array", "items": {"type": "string"}}}, ["words"]),
    _fn("apply_redactions", "Burn in all marked redactions. DESTRUCTIVE and irreversible on this copy.", {}, [], destructive=True),
    _fn("add_text_field", "Add a fillable text form field.", {"page": {"type": "integer"}, "rect": {"type": "array", "items": {"type": "number"}}, "name": {"type": "string"}}, ["page", "rect", "name"], destructive=True),
    _fn("add_signature_field", "Add a signature form field.", {"page": {"type": "integer"}, "rect": {"type": "array", "items": {"type": "number"}}, "name": {"type": "string"}}, ["page", "rect", "name"], destructive=True),
    _fn("detect_fields", "Auto-detect form fields in the document.", {}, [], destructive=True),
    _fn("ocr", "Run text recognition so a scanned PDF becomes searchable/selectable.", {"pages": {"type": "array", "items": {"type": "integer"}}}, [], destructive=True),
    _fn("export", "Export the document. format one of: pdf, docx, text, html, image.", {"format": {"type": "string", "enum": ["pdf", "docx", "text", "html", "image"]}}, ["format"]),
    _fn("word_count", "Report the document word count."),
]


def tool_defs():
    """The editor tool definitions (OpenAI/Groq function-calling format)."""
    return EDITOR_TOOL_DEFS


# ── Autonomous server-side executors (Phase 3b) ───────────────────────────────
# Each maps a canonical tool to a pure function over PDF bytes (pypdf/pdfplumber/
# reportlab). Added in Phase 3b; kept here so both paths share this module.
def run_tool_server(tool_name, params, pdf_bytes):  # pragma: no cover - 3b stub
    """Execute a canonical editor tool server-side. Returns (new_bytes, observation).

    Implemented in Phase 3b (autonomous loop). Raises until then so the flag-gated
    autonomous endpoint fails closed rather than silently no-op.
    """
    raise NotImplementedError("server-side editor tool execution lands in Phase 3b")
