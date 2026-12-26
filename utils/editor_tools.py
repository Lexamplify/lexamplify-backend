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


EDITOR_TOOL_DEFS.append(_fn(
    "replace_text",
    "Change wording that is ALREADY in the PDF: rename a party, correct a date, fix a typo. "
    "Drives the editor's own Find/Replace, so it needs no screenshot and works when you cannot see "
    "the page. Use this for any 'change X to Y' request instead of adding a label.",
    {"find": {"type": "string", "description": "The exact existing text."},
     "replace": {"type": "string", "description": "What it becomes."}},
    ["find", "replace"],
))


def tool_defs():
    """The editor tool definitions (OpenAI/Groq function-calling format)."""
    return EDITOR_TOOL_DEFS


# ── Word (WordCraft) surface ──────────────────────────────────────────────────
# A draft is text, not a picture of a page, so this surface is text-first: the
# model reads the draft and edits by matching exact wording. No screenshots, no
# coordinates. Executed in the browser by collab/wordAgentRunner.js.
WORD_DESTRUCTIVE = {"replace_document"}

WORD_TOOL_DEFS = [
    _fn("read_document",
        "Read the draft as plain text. ALWAYS call this first - never edit text you have not read. "
        "Returns the text (long drafts in windows) and its total length.",
        {"offset": {"type": "integer", "description": "Character offset to read from. Default 0."},
         "limit": {"type": "integer", "description": "Characters to return. Default 6000, max 12000."}}),
    _fn("read_selection",
        "Read what the user currently has selected. Empty when nothing is selected. Use this when "
        "the user says 'this paragraph' or 'the selected text'."),
    _fn("replace_text",
        "Replace every occurrence of an exact string with another. The main editing tool: to rewrite "
        "a sentence or clause, pass the existing wording as find and the new wording as replace. "
        "find must match the draft EXACTLY as read_document returned it.",
        {"find": {"type": "string", "description": "The exact existing text."},
         "replace": {"type": "string", "description": "What it becomes. Empty string deletes it."}},
        ["find", "replace"]),
    _fn("select_text",
        "Select an exact string in the draft. Use before a formatting command.",
        {"text": {"type": "string"},
         "occurrence": {"type": "integer", "description": "1-based occurrence when the text repeats."}},
        ["text"]),
    _fn("insert_text",
        "Type text at the cursor. Call select_text first to control where it lands.",
        {"text": {"type": "string"},
         "new_paragraph": {"type": "boolean", "description": "Start a new paragraph before typing."}},
        ["text"]),
    _fn("format_selection",
        "Apply character formatting to the current selection. Select the text first.",
        {"style": {"type": "string",
                   "enum": ["bold", "italic", "underline", "strikethrough", "superscript",
                            "subscript", "uppercase", "highlight", "clear"]}},
        ["style"]),
    _fn("find_command",
        "Search the editor's full command vocabulary (641 commands: styles, headings, lists, tables, "
        "references, citations, review, layout, mail merge, ...). Use this for anything the tools "
        "above do not cover, THEN call run_command with the id it returns.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("run_command",
        "Run an editor command by id with its parameters. Only use ids returned by find_command.",
        {"id": {"type": "string"}, "params": {"type": "object"}}, ["id"]),
    _fn("replace_document",
        "Replace the ENTIRE draft with new text. Only for a full rewrite the user explicitly asked "
        "for; prefer replace_text for anything smaller.",
        {"text": {"type": "string"}}, ["text"], destructive=True),
    _fn("undo", "Undo the last change."),
]


def word_tool_defs():
    """Tool definitions for the Word drafting surface."""
    return WORD_TOOL_DEFS


# ── Autonomous server-side executors (Phase 3b) ───────────────────────────────
# Each maps a canonical tool to an operation over PDF bytes, using PyMuPDF (fitz)
# for render/search/annotate/redact and pdfplumber for tables. Pure in the sense
# that it takes bytes in and returns new bytes + a compact observation; it never
# touches the vault (the loop runner owns persistence). Tools that only make
# sense in the interactive UI (add_note at an arbitrary rect, add_*_field, ocr,
# open) are not implemented here and return a clear observation.

# Tools the server can actually perform (the autonomous loop restricts the model
# to these when running headless).
SERVER_TOOLS = {
    "inspect", "find_text", "extract_text", "extract_tables", "word_count",
    "highlight", "redact_words", "mark_redaction", "apply_redactions",
    "rotate_page", "delete_page", "insert_blank_page", "export",
}


def server_tool_defs():
    """Tool defs limited to what the server can execute (for the autonomous loop)."""
    extra = [
        _fn("extract_text", "Return the document's text, optionally for given pages.", {"pages": {"type": "array", "items": {"type": "integer"}}}),
        _fn("extract_tables", "Extract tables from the document (optionally given pages).", {"pages": {"type": "array", "items": {"type": "integer"}}}),
    ]
    defs = [d for d in EDITOR_TOOL_DEFS if d["function"]["name"] in SERVER_TOOLS]
    return defs + extra


def _fitz():
    # Prefer the non-deprecated module name: `import fitz` prints a deprecation
    # line to stdout, which would corrupt the MCP stdio JSON-RPC stream.
    try:
        import pymupdf as fitz
    except Exception:
        import fitz
    return fitz


def _open(pdf_bytes):
    return _fitz().open(stream=pdf_bytes, filetype="pdf")


def run_tool_server(tool_name, params, pdf_bytes):
    """Execute a canonical editor tool over PDF bytes.

    Returns (new_bytes, observation). For read-only tools new_bytes is the input
    unchanged. Never raises for an unknown/unsupported tool — returns an
    observation with ok=False so the autonomous loop can carry on.
    """
    params = params or {}
    try:
        _fitz()  # ensure PyMuPDF present
    except Exception:
        return pdf_bytes, {"ok": False, "tool": tool_name, "error": "PyMuPDF not available"}

    def ro(obs):   # read-only result
        return pdf_bytes, {"ok": True, "tool": tool_name, **obs}

    try:
        if tool_name == "inspect":
            doc = _open(pdf_bytes)
            meta = {k: v for k, v in (doc.metadata or {}).items() if v}
            return ro({"pages": doc.page_count, "metadata": meta})

        if tool_name == "word_count":
            doc = _open(pdf_bytes)
            n = sum(len((doc[i].get_text() or "").split()) for i in range(doc.page_count))
            return ro({"word_count": n})

        if tool_name in ("extract_text",):
            doc = _open(pdf_bytes)
            pages = params.get("pages") or list(range(1, doc.page_count + 1))
            out = {p: (doc[p - 1].get_text() or "") for p in pages if 1 <= p <= doc.page_count}
            txt = "\n\n".join(f"[p{p}] {t}" for p, t in out.items())
            return ro({"text": txt[:12000]})

        if tool_name == "extract_tables":
            import pdfplumber
            import io
            rows = []
            with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
                pages = params.get("pages") or list(range(1, len(pdf.pages) + 1))
                for p in pages:
                    if 1 <= p <= len(pdf.pages):
                        for t in (pdf.pages[p - 1].extract_tables() or []):
                            rows.append({"page": p, "table": t})
            return ro({"tables": rows[:40]})

        if tool_name == "find_text":
            query = (params.get("query") or "").strip()
            doc = _open(pdf_bytes)
            hits = []
            for i in range(doc.page_count):
                for r in doc[i].search_for(query):
                    hits.append({"page": i + 1, "rect": [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)]})
            return ro({"query": query, "matches": hits[:200], "count": len(hits)})

        # ── mutating tools ──────────────────────────────────────────────────
        if tool_name == "highlight":
            doc = _open(pdf_bytes)
            page = int(params.get("page", 1)) - 1
            text = params.get("text")
            n = 0
            if 0 <= page < doc.page_count and text:
                for r in doc[page].search_for(text):
                    doc[page].add_highlight_annot(r); n += 1
            return doc.tobytes(), {"ok": True, "tool": tool_name, "highlighted": n}

        if tool_name in ("redact_words", "mark_redaction"):
            doc = _open(pdf_bytes)
            words = params.get("words") or ([params["text"]] if params.get("text") else [])
            marked = 0
            for i in range(doc.page_count):
                for w in words:
                    for r in doc[i].search_for(w):
                        doc[i].add_redact_annot(r, fill=(0, 0, 0)); marked += 1
            # mark only — do not burn in (apply_redactions does that)
            return doc.tobytes(), {"ok": True, "tool": tool_name, "marked": marked, "note": "marked, not yet applied"}

        if tool_name == "apply_redactions":
            doc = _open(pdf_bytes)
            applied = 0
            for i in range(doc.page_count):
                applied += len(doc[i].annots() and [a for a in doc[i].annots() if a.type[0] == 12] or [])
                doc[i].apply_redactions()
            return doc.tobytes(), {"ok": True, "tool": tool_name, "applied_pages": doc.page_count}

        if tool_name == "rotate_page":
            doc = _open(pdf_bytes)
            p = int(params.get("page", 1)) - 1
            if 0 <= p < doc.page_count:
                doc[p].set_rotation((doc[p].rotation + 90) % 360)
            return doc.tobytes(), {"ok": True, "tool": tool_name, "page": p + 1}

        if tool_name == "delete_page":
            doc = _open(pdf_bytes)
            p = int(params.get("page", 1)) - 1
            if 0 <= p < doc.page_count and doc.page_count > 1:
                doc.delete_page(p)
            return doc.tobytes(), {"ok": True, "tool": tool_name, "pages_left": doc.page_count}

        if tool_name == "insert_blank_page":
            doc = _open(pdf_bytes)
            at = int(params.get("at", doc.page_count))
            doc.new_page(pno=max(0, min(at, doc.page_count)))
            return doc.tobytes(), {"ok": True, "tool": tool_name, "pages": doc.page_count}

        if tool_name == "export":
            fmt = (params.get("format") or "pdf").lower()
            if fmt == "text":
                doc = _open(pdf_bytes)
                txt = "\n\n".join(doc[i].get_text() or "" for i in range(doc.page_count))
                return pdf_bytes, {"ok": True, "tool": tool_name, "format": "text", "text": txt[:20000]}
            return pdf_bytes, {"ok": True, "tool": tool_name, "format": "pdf", "bytes": len(pdf_bytes)}

        return pdf_bytes, {"ok": False, "tool": tool_name, "error": "tool not supported server-side"}
    except Exception as e:  # noqa: BLE001
        return pdf_bytes, {"ok": False, "tool": tool_name, "error": str(e)[:200]}
