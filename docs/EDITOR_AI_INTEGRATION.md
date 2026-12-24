# LexAmplify Editor — AI integration & autonomous agent (design)

Status: design + phased build. Owner: editor program. All additive, flag-gated, reversible.

## 0. Goal
Let the LexAmplify AI (copilot / Executive Assistant / autonomous agent) **drive the
PDF and Word editors directly** — open, read, navigate, annotate, redact, fill, sign,
extract and export documents — both:
- **interactively** (the lawyer asks, watches the AI act on the open document), and
- **autonomously, in a loop** (the agent processes many documents / a whole matter
  unattended: review, redact PII, flag clauses, summarise, assemble).

## 1. The core architectural fact
The editor (LexAmplify PDF / PdfCraft, and WordCraft) is a **client-side WASM app**.
`window.pdfcraft` (the `?control` command API) is only reachable from the parent page's
JavaScript, in the user's browser. So there is **no single place** the AI "touches the
editor" — there are two integration surfaces, and the plan must serve both:

| Surface | Runs where | Tool executor | Use |
|---|---|---|---|
| **Interactive** | user's browser | `window.pdfcraft.execute()` via `pdfcraftBridge` | lawyer + copilot co-editing the open doc |
| **Autonomous** | backend (server) | `utils/editor_tools.py` over pypdf / pdfplumber / reportlab / `pdfcraft-cli` | agent looping over documents unattended |

## 2. The unifying idea: one vocabulary, two executors
Define **one canonical Editor Tool Schema** (JSON). The LLM sees the same tools whether
it is acting in the browser or on the server; only the executor differs.

Canonical tools (v1):
- `inspect` — current doc state (page count, current page, selection, fields, outline).
- `open(source)` — open a PDF by URL / vault id.
- `goto_page(page)`, `find_text(query)` → returns hits with page+rect.
- `highlight(page, rect|text)`, `add_comment(page, rect, text)`.
- `redact(page, rect|text)` — **destructive, approval-gated**.
- `insert_text(page, at, text)`, `add_field(page, rect, kind, name)`, `fill_field(name, value)`.
- `sign(field|rect, signer)` — **destructive, approval-gated**.
- `extract_text(pages?)`, `extract_tables(pages?)` — read-out for RAG / summarise.
- `summarise(scope)`, `classify(scope)` — LLM-side, grounded on extract.
- `export(format)` — docx/pdf/png bytes → vault.

Schema lives at `docs/editor_tools.json`, imported by FE (`src/agent/editorTools.js`) and
backend (`utils/editor_tools.py`) so the two executors never drift.

## 3. Where each piece lives (integration map)

### 3.1 Interactive (browser) — Phase 3a
- `frontend/src/collab/pdfcraftBridge.js` — **done** (control-API bridge). Extend with
  one `runTool(name, params)` that maps each canonical tool → `pdfcraft.execute(...)`,
  returning a compact JSON observation (+ optional `screenshot()` for the model).
- `frontend/src/components/editor/EditorAgentPanel.jsx` — a chat/act panel in
  `UnifiedEditor`. Sends {user turn, `inspect()` state, tool schema} to the brain,
  receives tool calls, runs them through `runTool`, feeds observations back, loops until
  the model stops or the step budget is hit. The user sees each action live.
- **Brain**: reuse the existing assistant egress. `routes/assistant_routes.py` gains an
  `editor` context that injects the Editor Tool Schema and returns tool calls; execution
  stays in the browser. Metered through the gateway (`utils/llm_client.completion`,
  `ai_events`). No new model path.

### 3.2 Autonomous (server) — Phase 3b
- `utils/editor_tools.py` — the server-side executor for the same vocabulary, over
  **pypdf** (merge/split/rotate/fields/encrypt), **pdfplumber** (text/tables),
  **reportlab** (overlays/redaction boxes/stamps), and optionally shelling to
  `pdfcraft-cli` for high-fidelity render/edit. Pure functions over vault bytes.
- `routes/editor_agent_routes.py` — `POST /api/editor-agent/run` (flag
  `EDITOR_AGENT_ENABLED`, default off). Runs the **plan→act→observe loop**: the gateway
  proposes a tool call, the server executes it with `editor_tools`, appends the
  observation, repeats. Guardrails below.
- `mcp/editor_mcp.py` — an MCP server wrapping `editor_tools` so Claude / the Executive
  Assistant can call editor tools over MCP directly (the "MCP tools" ask). Same functions,
  MCP transport.

### 3.3 Autonomous loop guardrails (mirror AMO full-agent)
- **Step budget** (max tool calls/task) + **wall-clock timeout**.
- **Cost cap** via `ai_events` metering; stop when a per-run USD cap is hit.
- **Approval gate** for destructive tools (`redact`, `sign`, `export`-overwrite): the loop
  pauses and surfaces a diff/preview for human approval (email-approval pattern already in
  AMO) unless `autonomy=full` AND the op is on a working copy.
- **Dry-run** mode (produce the plan + previews, apply nothing).
- **Kill switch** (`EDITOR_AGENT_KILL=1`) and per-workspace enable.
- Never overwrite the source; always write a new vault revision.

## 4. Go-live (make it live)
1. **Static editor**: the branded `dist/web` → `frontend/public/lexamplify-pdf/`. A normal
   FE build+deploy serves it at `app.lexamplify.com/lexamplify-pdf/`. Caddy already serves
   `/opt/lexamplify/frontend/dist` with correct types; confirm `.wasm`→`application/wasm`
   and `Cross-Origin-Opener-Policy: same-origin` for that path.
2. **FE**: ship the `/editor` route (hash router → `/#/editor`) + the unified shell.
3. **Interactive AI**: ship the `editor` assistant context + `EditorAgentPanel` (read-only
   tools live; destructive tools approval-gated in UI).
4. **Autonomous backend**: deploy `editor_agent_routes` + `editor_tools` **flag OFF**
   (`EDITOR_AGENT_ENABLED` unset). Turn on per-workspace after a live dry-run review.

Deploy path: branch → PR → review → merge → `cd frontend && npm run build` → ship FE
(aws-pushed-frontend / Caddy dist) + restart `lexamplify-backend.service`. Nothing
autonomous runs or charges until the flag is set.

## 5. Phasing
- **3a (interactive)**: bridge `runTool` + `EditorAgentPanel` + assistant `editor` context.
  User-visible, low risk (read tools + approval-gated writes). Ship first.
- **3b (autonomous)**: `editor_tools` + `editor_agent_routes` (flag off) + guardrails.
- **3c (MCP)**: `editor_mcp.py` exposing the tools to external agents.
- **4 (stabilise)**: green #34b233 theme (fork `craft-theme`), logo, dedup tool vocab,
  observability (ai_events dashboards for editor-agent runs).

## 6. Non-negotiables
- Confidential legal content: the autonomous loop stores **metadata only** in `ai_events`
  (tokens/model/latency), never prompt/response text (DPDP/ZDR), consistent with §20.
- Every destructive edit is reversible (new revision) and, by default, human-approved.
- All new backend behaviour flag-gated and off until explicitly enabled.
