# LexAmplify — Independent Technical, AI, Security, Data-Governance & Investor-Readiness Audit

**Date:** 2026-12-03  **Repo:** `C:\Users\ASUS\lexamplify-src` (single repo — Flask backend at root + React/Vite SPA under `frontend/`)  **Live:** app.lexamplify.com (single shared AWS EC2 box; Postgres on AWS RDS)  **Prod branch:** `release/founder-testing`

**Method:** Four independent read-only investigators swept the codebase in parallel (architecture/API/DB, AI inference/prompts/RAG, security/data-governance, scalability/cost/observability). Nothing was modified, run, or deployed. Findings are evidence-cited (`file:line`) and classified:

> **VERIFIED** (established from code) · **PARTIALLY VERIFIED** (some evidence, full behaviour unconfirmed) · **UNVERIFIED** (insufficient evidence) · **NOT IMPLEMENTED** (confirmed absent) · **RECOMMENDED** (proposed, not existing)

**Audit limitations (apply throughout):** static code only. The live box env, RDS encryption/backup config, Caddy/TLS, IAM, AI-provider contracts (Groq/OpenAI/Tavily/ZenRows retention & no-train terms), Grafana/Loki contents, and provider bills were **not** inspectable from source. All cost figures are code-derived estimates, not quotes. Two mega route files (`contract_routes.py` ~3k lines, `court_routes.py` ~2.4k) were sampled, not read line-by-line.

---

## 1. Executive Summary

LexAmplify is a **functionally broad, India-specific legal-practice platform** — matters/clients/hearings management (LPMS), a document vault + DMS, AI drafting, contract analysis, grounded legal research, a tool-calling assistant, conflict checking, and court-data integration — delivered as a Flask modular monolith + React SPA. The engineering of the **hard security primitives is genuinely mature** (password hashing, JWT/CSRF, admin isolation, CORS, upload hardening). The product's **real defensibility is not a model** — it trains nothing — but a hand-authored **Indian-law prompt/anchor library, a partisan "your client's own counsel" framing engine, and a deterministic anti-hallucination stack** layered over hosted foundation models (Groq + OpenAI) and RAG.

Three themes dominate the findings:

1. **It is a single-box, single-process monolith.** One gunicorn worker × 6 threads serves every tenant; SSE AI streams each pin a thread for their life, so **~6 concurrent AI users can saturate the server**. All horizontal-scale layers (Redis, gevent, pooling, Sentry) are pre-wired but ship **off**. This is a founder-testing posture, not an enterprise one. *(VERIFIED)*
2. **Tenant isolation is strong-by-convention but has real holes.** A centralized authorization layer (`utils/access.py`) that would close a known IDOR class **ships in log-only (`observe`) mode and is wired to ~3 of 50 route files**. Two live, authenticated **cross-firm IDORs** were found that return another firm's privileged case/conflict data. *(VERIFIED)*
3. **Data governance has concrete DPDP-2023 gaps.** Confidential legal text is sent to **default consumer AI endpoints with no code-level no-train/ZDR controls**, and **document deletion does not propagate to RAG embeddings/plaintext or disk blobs** (right-to-erasure gap). *(VERIFIED for the code paths; provider contracts UNVERIFIED.)*

**Overall readiness:** solid **founder-testing / design-partner** product; **not yet enterprise-grade**. The gap to enterprise is closable and mostly concrete: fix the two IDORs and wire the enforcement gate, propagate deletion, put an AI gateway with retention controls in front of the LLMs, and move from one box to a horizontally-scalable topology. None of these require a rewrite.

**Top 6 priorities (detail in §19, §21):**
| # | Item | Severity | Effort |
|---|---|---|---|
| 1 | Fix 2 live cross-firm IDORs (`calendar_routes.py:160`, `conflict_routes.py:1019`) | Critical | Low |
| 2 | Wire `@requires` + flip `WORKSPACE_HEADER_AUTHZ=enforce` after observe-logs clean | High | Medium |
| 3 | Deletion propagation to RAG chunks/embeddings/blobs + account-deletion endpoint (DPDP §12) | High | Medium |
| 4 | AI gateway with ZDR/no-train + DPA; stop sending raw client text to consumer endpoints | High | Medium (+contract) |
| 5 | Move RAG `document_chunks` off local SQLite to pgvector/Pinecone (correctness + scale) | High | Medium |
| 6 | Break the single-box/single-process SPOF; add AI request/token/cost tracing | High | High |

---

## 2. Product Overview

**What LexAmplify is:** an AI-native practice platform for Indian advocates and small/mid firms. It combines (a) a **practice-management system** (firms, members, clients, cases/matters, hearings, billing, RTI, reports — "LPMS"), (b) a **document layer** (Case Vault + Document Hub/DMS with sharing, provenance, collaboration/Yjs co-editing, letterheads), and (c) an **AI layer** (drafting, contract analysis, grounded case-law research, a tool-calling assistant, war-room/courtroom simulation, conflict checking, voice/STT, an autonomous agent).

**Who it's for:** independent advocates → mid-size firms. Multi-tenant by firm; plans (free/pro/firm) are admin-assigned (no payment gateway yet).

**The differentiation thesis (validated by code, §12/§16):** not "a legal LLM," but **Indian-law-grounded workflows + partisan advocacy framing + practice-management integration + citation discipline** that a general assistant (ChatGPT/Claude/Gemini) does not provide out of the box.

---

## 3. Verified Application Inventory

| Capability | Status | Evidence |
|---|---|---|
| AuthN/Z, JWT-cookie sessions, SSO (Google/MS), Clerk bridge (inert) | VERIFIED | `routes/auth_routes.py`, `sso_routes.py`, `clerk_auth.py` |
| Admin operator console (users/status/plan/impersonate/analytics/audit) | VERIFIED | `routes/admin_routes.py` (10 handlers, all `@admin_required`) |
| LPMS: firms/members/clients/cases/hearings/billing/RTI/reports | VERIFIED | `routes/lpms_*`, `utils/lpms_store.py` |
| Case Vault + Document Hub (DMS) + collaboration (Yjs) | VERIFIED | `vault_*`, `dms_routes.py`, `collab_*` |
| AI drafting (guided engine + inline) | VERIFIED | `draft_engine_routes.py`, `document_routes.py`, `rag_pipeline.py` |
| Contract analysis | VERIFIED | `contract_routes.py`, `tasks/contract_tasks.py` |
| Grounded legal research (Pinecone RAG) | VERIFIED | `utils/research_service.py` |
| Conversational assistant + tool-calling LexAI + autonomous agent | VERIFIED | `rag_pipeline.py`, `assistant_routes.py`, `agent/` |
| Conflict checking, letterheads, calendar/eCourts, court data | VERIFIED | `conflict_routes.py`, `letterhead_*`, `calendar_routes.py`, `court_routes.py` |
| Voice/STT (Whisper) | VERIFIED | `routes/stt_routes.py` |
| Demo-booking form (bot-hardened + Turnstile) | VERIFIED | `routes/demo_routes.py`, `utils/form_guard.py` |
| Plan enforcement | PARTIAL (ships inert; `PLAN_ENFORCEMENT` flag) | `utils/plan_limits.py`, `plan_gate.py` |
| RLS / row-level DB security | NOT IMPLEMENTED (GUCs set, no policies read them; app connects as superuser) | `app.py:1874` |
| Model training / fine-tuning | NOT IMPLEMENTED (confirmed absent) | whole-tree grep |

**API surface (VERIFIED):** **331 route handlers across 50 blueprint files.** Full domain map in §4.2.

---

## 4. Current Architecture

### 4.1 Backend — `create_app()` factory (`app.py:1043`)

A **2,191-line god-factory**: the app factory, two DB bootstrappers, PDF/DOCX generators, DMS/LPMS/Vault factory-closure wiring, 6 `@before_request` + 8 `@after_request` hooks, CORS, the global JWT gate, JWT loaders, error handlers, and 4 CLI commands all live in `app.py`. *(VERIFIED)*

| Concern | Evidence | Note |
|---|---|---|
| ProxyFix (1 hop) | `app.py:1055` | Correct for single Caddy edge |
| **Custom CORS** (not flask-cors) | `app.py:1070` | Allowlist `PROD_ORIGINS` + localhost/Firebase regexes; echoes validated Origin, `Allow-Credentials:true`, never `*` — **correct** |
| **Global JWT gate** `_require_sign_in_for_api` | `app.py:1812` | Every `/api/*` needs a valid JWT unless OPTIONS / `/api/auth/` / a 4-entry exact allowlist. This is the **primary** authn control because many legacy routes carry no local `@jwt_required` |
| `_PUBLIC_API_EXACT` | `app.py:1809` | `{/api/ping, /api/admin/sync-court-data, /api/admin/daily-refresh, /api/demo-requests}` (sync routes self-auth via `?token=`) |
| **Workspace IDOR gate** `_authorize_workspace_header` | `app.py:1832` | **Defaults to `observe` (log-only)** (`app.py:1219`) — only enforces when `WORKSPACE_HEADER_AUTHZ=enforce` |
| DB-identity hook (RLS GUCs) | `app.py:1874` | **Inert** — no RLS policies read them; app connects as `postgres` superuser |
| JWT transport | `app.py:1240-1291` | HttpOnly cookies + header fallback; access 1h / refresh 30d; CSRF double-submit ON; `.lexamplify.com`/SameSite=Lax/Secure in prod; **no static-secret fallback → hard-fails boot if `JWT_SECRET_KEY`/`DATABASE_URL` weak/unset** |
| Rate limiting | `utils/limiter.py` | In-memory per-process unless `REDIS_URL`/`RATELIMIT_STORAGE_URI` set |
| Schema management | `utils/schema_bootstrap.py` + `app.py:163-316` | **Boot-time idempotent `CREATE TABLE IF NOT EXISTS` + `ALTER … ADD COLUMN` in try/except**, not versioned migrations (for the raw-SQLite family) |

### 4.2 API inventory (331 handlers / 50 blueprints — VERIFIED)

| Domain | Blueprint(s) | Mount | Auth |
|---|---|---|---|
| Auth/session (15) | `auth_bp` | `/api/auth` | PUBLIC prefix |
| SSO (~5) | `sso_bp` (Authlib) | baked | PUBLIC OAuth |
| Admin (10 +2 sync) | `admin_bp` | `/api/admin` | admin-gated; 2 token-gated public |
| LPMS (large) | `lpms_core/cases/more/common/activity` | `/api/practice` | JWT + firm/role |
| Matters/clients | `matter_bp`, `client_bp` | — | JWT + owner/team |
| Drafting (21) | `drafts_bp` | `/api/drafts` | JWT, owner-scoped |
| Documents/DMS (7/28) | `doc_bp`, `_DMS_BP` | `/api/documents`, `/api/dms` | JWT (DMS has own SQLite store) |
| Contracts (28) | `contract_bp` | `/api/contract` | JWT |
| Court/causelist (18/14) | `court_bp`, `causelist_bp` | — | JWT (sync token-gated) |
| Legal research (~4) | `legal_research_bp` | `/api/legal-research` | JWT |
| Assistant/chat, AI tools (10), agent, STT | `assistant_bp`, `ai_bp`, `agent_bp`, `stt_bp` | `/api/chat`, `/api/ai`, `/api/agent`, `/api/stt` | JWT, usage-metered |
| Case Vault (32) | `vault_files_bp`, `vault_workspace_bp` | `/api/vault/*` | JWT + ACL |
| Collaboration (8+Yjs) | `collab_bp`, `collab_ydoc_bp` | `/api/collab` | JWT |
| Conflict (6) | `conflict_bp` | — | JWT |
| Letterhead (20), workspaces (9), team (8), disputes, billing (7), firm library | — | — | JWT |
| Health (2), demo, pages | `health_bp`, `demo_bp`, `page_bp` | `/api/ping`, `/api/status`, `/api/demo-requests` | ping+demo PUBLIC |

### 4.3 Data model

**SQLAlchemy ORM (14 models, in RDS/Postgres prod · SQLite local):** `users`, `workspaces`/`workspace_members`, `draft_sessions`/`draft_versions`/`user_flags`, `audit_events`, `revoked_tokens`, `phone_otps`, `cases`/`documents`, `judicial_officers`/`supreme_court_roster`, `collab_ydoc_updates`, + `legacy_a.py`/`legacy_b.py` (~1,100 lines legacy). *(VERIFIED)*

**Raw-SQLite / pg_compat-shimmed tables (created by `lpms_store.DDL`, `schema_bootstrap`, `usage.py`):** `lpms_firms/members/current/clients/cases/parties/hearings/proceedings/timeline/notes/comms/followups/rti/events`, `firm_invites`, `usage_events`, `case_vault`, `teams/team_memberships/matters`, `tracked_cases/clients/invoices/ip_assets/tasks/time_entries/calendar_events/clauses/vault_folders`, `chat_history`, `document_chunks`, `agent_checkpoints`. *(VERIFIED)*

**The dual-DB reality (the headline architectural risk — VERIFIED):**
- **Two data-access stacks over one DB:** SQLAlchemy ORM **and** ~95 raw `sqlite3.connect()` sites monkey-patched at boot to speak Postgres via a hand-rolled **`pg_compat`** shim (`?`→`%s`, `AUTOINCREMENT`→`BIGSERIAL`, `INSERT OR IGNORE`→`ON CONFLICT`, `PRAGMA`→`information_schema`, `strftime`→`to_char`, sqlite3.Row emulation, **error-message-driven param coercion/retry**). Self-labeled "not a long-term solution."
- **SQLite(local) vs Postgres/RDS(prod) duality:** `legacy_sqlite_shim.install()` (`app.py:1227`) globally patches `sqlite3.connect`.
- **Split-brain store:** the Document Hub runs a **separate on-disk SQLite** (`instance/dms_hub.db`) on Postgres deploys (needs FTS5/CTEs) — **not in RDS, not in RDS backups** (`app.py:1359-1377`).
- **RAG landmine:** per-user `document_chunks` embeddings live in a **literal local SQLite file** scored with **O(n) Python cosine** — per-box, wiped on redeploy (`utils/rag_pipeline.py`).
- Engine pool deliberately tiny (`pool_size=3, max_overflow=2`) for a session pooler. Prod DB = **AWS RDS** per project memory; in-repo docs say "Supabase/Neon/Render" — **stale** (PARTIALLY VERIFIED, no live DB inspected).

### 4.4 Frontend (`frontend/src`)

React 19 + react-router-dom 7 + Vite 8, Zustand, TipTap 3 + Yjs (collab), Clerk + Google OAuth, WordCraft WASM editor (gitignored, fetched from Firebase at build). **HashRouter** (`#/` URLs). `AppRouter.jsx` (65 KB) is **dead code**. Guards: `Protected`/`AdminProtected`/`Root` via `useAuth()`. **Global `window.fetch` monkey-patch** (`utils/authFetch.js`) injects `credentials:'include'` + `X-CSRF-TOKEN` + `X-Workspace-Id` on all `/api/*` calls, does one-shot silent refresh+replay on 401, surfaces `402 plan_limit` as a window event; **JWT never in localStorage**. *(VERIFIED)*

---

## 5. Architecture Diagrams

### 5.1 Component / request flow
```mermaid
flowchart TD
  U["Advocate browser SPA React19 HashRouter"] -->|HTTPS| C["Caddy TLS auto-HTTPS"]
  C -->|static dist| U
  C -->|"/api/* reverse_proxy 127.0.0.1"| G["gunicorn gthread 1 worker x 6 threads"]
  G --> F["Flask create_app"]
  subgraph BeforeRequest
    F --> RID["assign_request_id"]
    RID --> GATE["Global JWT gate + public allowlist"]
    GATE --> WZ["Workspace IDOR gate OBSERVE mode"]
    WZ --> ID["set_db_identity GUCs inert RLS"]
  end
  ID --> BP["Blueprint handler 331 across 50 bp"]
  BP --> ORM[("SQLAlchemy ORM")]
  BP --> RAW["raw sqlite3 via pg_compat shim"]
  ORM --> DB[("AWS RDS Postgres VPC-only")]
  RAW --> DB
  BP --> DMS[("dms_hub.db local SQLite split-brain")]
  BP --> AI["AI layer"]
  BP --> VEC[("Pinecone legal-cases")]
  BP --> SQV[("document_chunks local SQLite RAG")]
  AI --> GROQ["Groq gpt-oss-120b/20b + llama-3.1-8b"]
  AI -->|fallback| OAI["OpenAI gpt-4o-mini"]
  AI --> TAV["Tavily citation verify"]
  BP --> AR["after_request: CORS, metrics, audit, security headers, mask 5xx"]
  AR --> U
  CEL["Celery+Redis OPTIONAL"] -."fallback in-process thread".-> G
```

### 5.2 AI inference pipeline (assistant chat path)
```mermaid
flowchart LR
  Q["User query + optional active-draft + file"] --> PF["Deterministic prefilters regex: new-draft? edit? Q&A?"]
  PF -->|"edit/Q&A"| DIRECT["gpt-oss-120b on injected draft text"]
  PF --> R["Intent router llama-3.1-8b JSON"]
  R --> S["search_chunks: embed query, cosine over user SQLite chunks top_k 4-6"]
  S --> GEN["gpt-oss-120b STREAM + FACT_FIDELITY + LAW_ANCHORS + FORMAT prompts"]
  GEN --> V["extract citations, Tavily verify indiacode/indiankanoon"]
  V --> A["suggested_actions llama-3.1-8b"]
  A --> OUT["SSE stream to UI"]
```

### 5.3 Proposed target architecture — see §20.

---

## 6. AI Inference Engine Deep Dive

**Verdict: LexAmplify trains nothing. It is an orchestration layer over hosted foundation models + RAG. (VERIFIED — whole-tree grep found no training loop, optimizer, trainer, fine-tune/LoRA/PEFT/DPO/RLHF, or local weights in product code.)**

### 6.1 Providers & models (VERIFIED)
| Provider | Role | Models | Config |
|---|---|---|---|
| **Groq** (primary) | chat/draft/route/STT | `openai/gpt-oss-120b` (smart), `gpt-oss-20b`+`qwen3.6-27b` (fallback), `llama-3.1-8b-instant` (router), `whisper-large-v3`/`-turbo` | `GROQ_API_KEY`; `ai_helper.py:245`, `model_config.py:31` |
| **OpenAI** (fallback) | chat/draft/STT/embed | `gpt-4o-mini` (all Groq models map here), `whisper-1`, `text-embedding-3-small` | `OPENAI_API_KEY`; `llm_client.py:24` |
| **Pinecone** | case-law vectors + embeddings | `llama-text-embed-v2` (server-side) | index `legal-cases` |
| **litellm** | doc-RAG embeddings only | `nomic-embed-text-v1.5` → `text-embedding-3-small` → MD5-hash fallback | `rag_pipeline.py:157` |
| **sentence-transformers/Chroma** | local firm-library (OFF by default) | `all-MiniLM-L6-v2` | `LOCAL_VECTOR_SEARCH=0` |
| **Tavily / ZenRows / RapidOCR+Tesseract** | citation verify / scraping / OCR | — | — |

**No Anthropic, no Gemini** — `ask_gemini = ask_groq` is a pure alias (`ai_helper.py:275`). Models are **hardcoded** across route files; only research + STT-parse models are env-overridable. *(VERIFIED)*

### 6.2 Orchestration (VERIFIED)
Two **parallel, inconsistent** gateway paths coexist: **Path A** `utils/llm_client.py` (dependency-light `requests` client that replaced litellm to save ~150 MB; provider fallback Groq→OpenAI, model-fallback chain, a `_TokenPacer` rolling-60s TPM limiter at 8000 TPM Groq budget, continuation-stitching to beat the TPM ceiling, `<think>` stripping); **Path B** direct `groq`/`openai` SDK clients that bypass Path A's pacer/fallback (`rag_pipeline.py`, `assistant_routes.py`, `contract_routes.py`, `rag_server/`). **Context management is char-budget truncation only — no real tokenizer** (draft `[:10000]`, research `MAX_CONTEXT_CHARS=12000`). Structured output via JSON-mode with 3-tier repair fallback. Streaming (SSE) for chat/draft/war-room; blocking for research/contract/agent.

**Proprietary value (VERIFIED):** (a) the **Indian-law prompt/anchor library** (BNS/BNSS/BSA 2024, DPDP-is-an-Act, Contract Act s.74), (b) the **partisan "your client's own counsel" framing engine** (`utils/workspace_context.py`, 3 modes), (c) the **deterministic anti-hallucination stack** — regex claim-checker (`utils/claim_check.py`), injection neutralizer (`utils/injection_guard.py`), Tavily citation verification. Everything generative is an external model.

---

## 7. Master Prompt Inventory (significant prompts; scattered & hardcoded, NOT versioned — VERIFIED)

| Prompt | File:line | Model | Purpose | Weakness |
|---|---|---|---|---|
| `FACT_FIDELITY_RULES` | `rag_pipeline.py:452` | gpt-oss-120b | no re-abstraction / no invented citations | disclaimer-light |
| `LEGAL_ACCURACY_ANCHORS` | `rag_pipeline.py:477` | gpt-oss-120b | pin current Indian law | **static snapshot, undated — rots as law changes** |
| Intent router | `rag_pipeline.py:896` | llama-3.1-8b | classify action | small-model misfires (mitigated by prefilters) |
| Draft generator | `rag_pipeline.py:1047` | gpt-oss-120b | draft + rationale | query/chunks = injection surface |
| War-room strategist | `rag_pipeline.py:956` | gpt-oss-120b | litigation JSON | **model free-generates indiankanoon URLs — UNVERIFIED citations** |
| Contract `MASTER_SYSTEM_PROMPT` | `contract_routes.py:382` | gpt-4o-mini/120b | risk JSON | relies on model honesty for `source` |
| LexAI persona | `assistant_routes.py:475` | 8b/120b | tool-calling associate | very long, many mandates |
| Research answer | `research_service.py:190` | research model | cite only `[S#]` | **best-grounded path** |
| Draft-engine drafter | `draft_engine_routes.py:701` | gpt-oss-120b | formal draft | **duplicates rag_pipeline drafting prompt** |
| Agent planner | `agent/planner.py:11` | gpt-oss-120b | JSON plan | validated server-side |

**Cross-cutting prompt weaknesses (VERIFIED):** drafting logic exists in **3 places with divergent prompts** (`rag_pipeline.py:1047`, `draft_engine_routes.py:701`, `document_routes.py:589`); **legal-accuracy anchors live only in `rag_pipeline.py`** — research/contract/agent paths don't share them, so jurisdiction-currency guarantees are inconsistent; **no central prompt registry or version field** (only model names are centralized); **no systematic "not legal advice" disclaimer**; jurisdiction is hardcoded in prose, not a structured parameter. Full prompt texts preserved in the Evidence Appendix (§23).

---

## 8. Data Lifecycle & Retention Audit

| Category | Stored where | Enc. at rest? | To AI provider? | Deletion | Verified |
|---|---|---|---|---|---|
| User reg/profile/auth | `users` (RDS); pbkdf2 hash | RDS-level UNVERIFIED | No | **No account-deletion endpoint** (only admin block; manual `scripts/delete_user.py`) | PARTIAL |
| Uploaded docs (contract/client/opposing/evidence) | Vault `case_vault.file_blob` BLOB / disk; DMS `dms_files/` | DMS bytes optional Fernet; Vault NO app-enc | files not shipped; **text does** | **Vault delete leaves blob+chunks orphaned**; DMS 30-day soft-trash | VERIFIED (gap) |
| Extracted text + embeddings | `document_chunks` local SQLite (plaintext + JSON vector) | **NO** | **chunk text → Groq nomic-embed → OpenAI fallback** | removed on doc/workspace delete; **NOT on Vault delete → orphaned, still searchable** | VERIFIED |
| AI prompts + responses | `chat_history` (4000 ch); contract `raw_text` | NO | **prompts → Groq→OpenAI** | purged only on workspace delete; no per-conversation purge | VERIFIED |
| Draft memory + audit | `draft_sessions`/versions, `audit_events` (user/action/IP) | NO (RDS UNVERIFIED) | No (Sentry PII-scrubbed) | draft delete cascades; **audit retained indefinitely** | VERIFIED |
| Public case-law corpus | Pinecone `legal-cases` (single shared ns) | Pinecone-managed | Pinecone embed | no prune path | VERIFIED |

**Key facts:** user-doc RAG is isolated by a **`user_id` WHERE-clause**, not a separate index; **user docs are never upserted to Pinecone** (the shared namespace holds public data only — no cross-tenant vector leak today). Transit is TLS via Caddy. **At rest: no app-level encryption of the main DB or Vault blobs; RDS encryption UNVERIFIED.** No secrets/PII/full-document logging found (Sentry scrubs), except a dev-only reset-link-to-stdout path.

---

## 9. RAG & Knowledge Architecture

**RAG is IMPLEMENTED but fragmented into three disjoint subsystems + one sidecar (VERIFIED):**
- **(A) Pinecone case-law index** — the primary legal KB. Ingestion via `worker.py`/`mass_ingestion.py` (PyMuPDF parse, 1000/150 chunking, server-side `llama-text-embed-v2`, namespace `legal-cases`). Retrieval `research_service.retrieve()` (top_k 10, `[S1..Sn]` source cards). **Strong attribution** (`_strip_unknown_refs` + `check_claims`). Firm-wide, not per-user.
- **(B) Per-user uploaded-doc RAG** — local **SQLite `document_chunks`**, Indian-legal-aware semantic chunking, litellm embeddings (+MD5-hash fallback), **pure-Python cosine over top-500 rows (no ANN)**, scoped by `user_id`. *(The scale/correctness landmine — §13.)*
- **(C) Local firm-library** — ChromaDB + `all-MiniLM-L6-v2` + BM25 hybrid, **OFF by default** (`LOCAL_VECTOR_SEARCH=0`).
- **(D) `rag_server/` FastAPI "Dual-Brain" sidecar** — gpt-4o-mini router→Chroma→synthesis; **deployment status UNVERIFIED / likely dead & was unauthenticated** per in-repo docs.

**Sources:** ingested court judgments (Pinecone), user docs (SQLite), firm library (Chroma), **Tavily** live search scoped to `indiacode.nic.in`+`indiankanoon.org`, court scrapers via **ZenRows**. No paid legal-citator API. **Can legal answers be traced to source?** Research path yes (`[S#]` + claim-check); **war-room `live_citations` are model-generated and unverified** (hallucination risk).

---

## 10. Security Audit

**Posture: mature auth/session/admin/CORS/upload engineering; exposure concentrated in tenant-isolation holes + AI data governance.**

### 10.1 Findings register
| id | Finding | Sev | OWASP | Evidence |
|---|---|---|---|---|
| A1 | **Cross-firm IDOR** — `calendar_case_synopsis` reads ANY firm's `lpms_cases` by id (no identity/firm check) and feeds it to the LLM | **Critical** | API1 BOLA | `calendar_routes.py:160-193` |
| A2 | **Cross-firm IDOR** — `list_clearance_memos` header-less branch dumps ALL firms' conflict memos; `OR owner_user_id IS NULL` leaks unowned rows | **Critical** | API1 BOLA | `conflict_routes.py:1010-1023` |
| A3 | Central IDOR fix **built but inert** — `@requires` on 3/~50 files; `WORKSPACE_HEADER_AUTHZ=observe` default | **High** | API1/A01 | `utils/access.py:306`, `app.py:1219,1832` |
| A4 | **Confidential text → consumer AI APIs**, no ZDR/no-train/gateway in code | **High** | LLM/data-gov | `llm_client.py:18,102` |
| A5 | AI prompts+responses + full contract `raw_text` persisted plaintext | **Medium** | A09 | `ai_routes.py:19`, `contract_tasks.py:805` |
| A6 | `/api/proxy` + `/api/court-pdf` SSRF: domain-allowlisted but no DNS-rebind guard; forwards browser cookies | **Medium** | A10 | `court_routes.py:1905-2003` |
| A7 | Court scraper `verify=False` (TLS off) | **Medium** | A02 | `services/court_scraper.py:251` |
| A8 | Live-format secrets in on-disk dev `.env` (gitignored, NOT committed) | **Medium** | A05/A07 | `.env` |
| A9 | DMS at-rest enc partial — file bytes optional Fernet, **search/OCR text unencrypted** | **Medium** | A02 | `dms_store.py`, `dms_index.py` |
| A10 | Rate-limit + form-guard counters in-process (multiply by worker count) | **Low** | A04 | `limiter.py:17`, `form_guard.py:114` |
| A11 | Turnstile/timing fail-open; client-controlled `_ts`/`cf_turnstile` | **Low** | A04 | `demo_routes.py:79` |
| A12 | Password-reset link to stdout when SMTP unconfigured (dev path) | **Low** | A09 | `auth_routes.py:904` |
| A13 | Legacy blueprints lack local `@jwt_required` (rely only on global gate) | **Low** | A01 | `app.py:1812` |

### 10.2 Done well (VERIFIED)
pbkdf2:sha256 hashing with enumeration-resistant timing-equalized login + generic 401 + 128-char cap; **no static JWT-secret fallback (hard-fails boot)**; HttpOnly cookies + CSRF double-submit + `secrets.compare_digest`; DB blocklist + `password_changed_at` session eviction; **admin isolation via server-config `ADMIN_EMAILS` allowlist (not request-derivable) — robust**; global default-deny on `/api/*`; credential-safe CORS; full security-header set + `Cache-Control:no-store`; upload hardening (magic-byte, 100 MB cap, zip-bomb + macro-docx guards); parameterized SQL throughout sampled code (no user-data string-concat found); secrets correctly gitignored.

---

## 11. Legal AI Reliability Assessment

**Current state (VERIFIED):** the **research path is best-in-class** (Pinecone retrieval → `[S#]` citations → `_strip_unknown_refs` + `check_claims` flags cases/sections/amounts/dates not in retrieved text). Draft & chat paths get **Tavily citation verification** (capped 3–4 calls, degrades to `verified:False` with no key). **Weakest link: war-room `live_citations` URLs are model-generated and NOT verified.** No systematic UPL disclaimer. Jurisdiction is prompt-hardcoded, not parameterized. Context truncation is char-based (risk of dropping relevant context mid-document).

**No evaluation harness is run in CI** (an `EVAL_REPORT.md` exists but is not a gating pipeline). **RECOMMENDED legal-AI eval framework** (no accuracy is claimed without it): Retrieval Precision@K / Recall@K / MRR on a labeled Indian-law set; **citation accuracy** (every citation resolves + supports the claim); **faithfulness / hallucination rate**; answer completeness; latency; cost/query; user-correction rate. Gate drafting/research releases on citation-accuracy + hallucination thresholds.

---

## 12. Competitive Analysis

**Honest framing:** on raw reasoning/writing quality, **ChatGPT/Claude/Gemini are stronger** than LexAmplify's chosen models (Groq `gpt-oss`/`gpt-4o-mini`). LexAmplify does not win on model IQ. It wins — where it does — on **workflow, grounding, and posture**.

| Dimension | LexAmplify | ChatGPT/Claude/Gemini |
|---|---|---|
| Indian case-law retrieval w/ citations | **Yes** (Pinecone + `[S#]` + claim-check) | Generic web/none; weak India depth |
| Partisan "your client's counsel" framing | **Yes** (built-in) | Neutral by default |
| Practice management (matters/clients/hearings/vault) | **Yes** (integrated) | None |
| Citation verification against indiacode/indiankanoon | **Yes** (Tavily) | No |
| Document drafting in-workflow + co-edit (Yjs) | **Yes** | Copy-paste only |
| Conflict checking across firm docs | **Yes** | No |
| Confidentiality controls / tenant isolation | Firm-scoped (with the §10 gaps) | Consumer; your data to the provider |
| Raw model quality / reasoning | Weaker (gpt-oss/4o-mini) | **Stronger** |
| Multi-jurisdiction | India-only (hardcoded) | Global |

**Why an advocate chooses LexAmplify over ChatGPT:** it already knows Indian law's current state, cites verifiable sources, argues *for the client*, and lives inside the matter/vault workflow — vs. a blank neutral chatbot the advocate must prompt, fact-check, and copy-paste from. **What's merely a wrapper:** the generative calls themselves. **What's defensible:** the Indian-law anchor library + partisan framing + citation-discipline + practice-data integration + (future) a proprietary ingested legal corpus and feedback loop.

---

## 13. Scalability Assessment

| Layer | Limit today (VERIFIED) | Breaks at ~ | Fix |
|---|---|---|---|
| SSE streams on sync gthread | each stream pins 1 of 6 threads | **~6 concurrent streamers** | SSE on gevent/ASGI or Redis pub/sub |
| gunicorn 1 proc × 6 threads (GIL) | ~6 concurrent; CPU work serializes | low-hundreds bursty | dedicated box(es) + LB; `WEB_CONCURRENCY≈2×vCPU` after offload |
| JWT revocation = 1–2 DB queries/req | small SA pool | ~1k throughput wall | `REVOCATION_CACHE=on` + Redis |
| Session pooler :5432 | 1 PG backend/checkout | multi-instance exhausts cap | `SET LOCAL` RLS → :6543 txn pooler; cap pools |
| In-proc rate/cache/metrics/form-guard | diverge per worker | **at 2nd worker** | Redis + `RATELIMIT_STORAGE_URI` |
| Heavy work (OCR/analysis/doc-gen) in web proc | RAM+GIL; 2 GB RSS guard; 2/user | handful concurrent | force to Celery; remove thread fallback |
| AI provider (Groq free tier) | RPM/TPM caps | AI features before CPU | paid tier + routing + diversification |
| Vault blobs in DB rows | DB size, no cross-box share | 10s of GB | S3 backend (seam exists) |
| **RAG `document_chunks` local SQLite + O(n) cosine** | per-box, wiped on redeploy | **2nd box / growing corpus** | pgvector/Pinecone |
| Single box + single RDS | SPOF | any AZ/instance failure | multi-AZ RDS + ≥2 app behind ALB |

**Bottom line:** the box is almost certainly running the single-process, in-memory, pure-DB config (all scale flags default off — PARTIAL, inferred). Reaching 1k+ concurrent is an **infra project**, not a flag flip.

---

## 14. Cost & Unit Economics (ALL ESTIMATES — validate against live rate cards)

| MAU | Est. monthly AI cost | Assumptions |
|---|---|---|
| 100 | ~$0–50 | mostly Groq free tier; ~20 AI actions/MAU; OpenAI only on fallback |
| 1,000 | ~$150–900 | Groq limits force partial `gpt-4o-mini`; +Pinecone/Tavily paid (~$100–300) |
| 10,000 | ~$2k–12k | majority paid OpenAI; ~30 actions/MAU incl. contract analyses |
| 100,000 | ~$25k–140k | paid LLM dominant; band driven by routing + caching discipline |

Plus infra (est.) ~$0.3k–3k/mo across the 1k–100k band; DB-blob storage inflates RDS cost until moved to S3. A single chat/draft fans out to **multiple model calls** (router 8b + generator 120b + suggested-actions 8b + 3–4 Tavily + embedding). **Savings levers (RECOMMENDED):** extend model routing (cheap model for simple Q&A), result/embedding caching via the already-present `scale_cache`, negative-cache repeated Tavily citation lookups, batch ingest embeddings, replace O(n) cosine with pgvector/Pinecone, formalize cost-aware Groq↔OpenAI routing.

---

## 15. Observability Assessment

| Capability | Present? | Gap |
|---|---|---|
| Request id | YES | `X-Request-ID` everywhere |
| Structured logging | PARTIAL | mix of `print()` + string logs, not JSON |
| Error tracking | INERT | Sentry wired + PII-scrubbed but **no `SENTRY_DSN` set** |
| Distributed tracing | NO | no OTel |
| **Per-model-request / token / cost / prompt-version tracing** | **NO** | provider returns `usage.total_tokens` — **callers discard it** |
| User-level audit | PARTIAL | `audit_events` covers auth/doc actions; **AI requests not audited** |
| Perf/DB monitoring | PARTIAL | in-proc counters (reset on restart); `/api/status` `SELECT 1` |
| Alerting | EXTERNAL (UNVERIFIED) | on-box Prom/Loki/Grafana + Grafana Cloud + Slack (infra, not app); **no `/metrics` OpenMetrics endpoint** |

**Can one AI response be traced end-to-end? NO.** user✅ → request-id✅ → prompt-version❌ → model+version❌ → retrieved-docs⚠️(to UI, not persisted) → tokens❌ → latency⚠️(aggregate only) → cost❌ → response⚠️(streamed, not captured). **RECOMMENDED (high-leverage, small):** one `ai_events` row per call `{request_id, user_id, workspace_id, feature, model, prompt_version, retrieved_doc_ids, prompt_tokens, completion_tokens, est_cost, latency_ms, finish_reason}` — the `llm_client` return object already carries the tokens.

---

## 16. Product Differentiation

**Switching-cost / retention levers (RECOMMENDED, built on what exists):** accumulated firm matter/vault data (already sticky); a **proprietary ingested Indian legal corpus** (Pinecone — deepen it, it's hard to replicate); a **feedback loop** (capture advocate edits/acceptances on drafts → the `ai_events` store → tune retrieval/prompts, a genuine data moat without training a model); firm-library + templates as institutional knowledge; collaboration/co-edit lock-in. **Genuinely unique today:** partisan framing + Indian-law anchors + citation discipline + practice integration. **Hard-to-replicate with more work:** the curated corpus + the acceptance-feedback flywheel.

---

## 17. Investor Readiness Assessment

**Positioning (one line):** *LexAmplify is the AI practice platform for Indian advocates — it drafts, researches, and argues on Indian law with verifiable citations, inside the matter and document workflow, as your client's own counsel.*

**Moat claims — labeled:** *Demonstrated:* Indian-law prompt/anchor library, partisan framing engine, citation-verification stack, integrated practice management, a working (if fragmented) RAG over a case-law corpus. *Proposed (not yet built):* curated proprietary corpus at depth, acceptance-feedback data flywheel, enterprise-grade multi-tenant isolation + compliance.

**Technical risks to disclose honestly:** single-box SPOF + ~6-concurrent AI ceiling; two live IDORs + inert enforcement gate; DPDP erasure gap + confidential text to consumer AI APIs without contracted no-train; dual-DB shim fragility; no AI cost/quality observability. **These are concrete and fixable — that is the honest, fundable story: a broad working product with a clear, bounded hardening roadmap, not vaporware.**

**Milestones that raise confidence:** close the IDORs + enforcement; AI gateway + signed DPAs/ZDR; deletion-propagation + account deletion; a published eval harness with citation-accuracy numbers; a horizontally-scaled deployment with a load test; SOC2-readiness checklist started.

**Do NOT claim** (unverified/absent): a proprietary trained model, specific accuracy rates, traction/revenue, encryption-at-rest, or enterprise multi-tenancy — none are substantiated by the code.

---

## 18. Technical Debt Register

**A. Must fix before production/scale sign-off:** IDOR A1/A2; wire enforcement gate (A3); deletion propagation (DPDP §12); AI gateway + no-train (A4). 
**B. Before enterprise adoption:** at-rest encryption + RDS config verification; account-deletion + retention policy; AI observability (`ai_events`); SOC2/ISO readiness; eliminate `dms_hub.db` split-brain. 
**C. Before scaling:** RAG off local SQLite → pgvector/Pinecone; move heavy work fully to Celery; Redis for limiter/cache/revocation; multi-AZ RDS + ≥2 app instances + LB; S3 for blobs. 
**D. Strategic:** consolidate the 3 drafting prompts + central prompt registry/versioning; collapse dual-DB onto one access layer; break up `app.py` god-factory + mega route modules. 
**E. Optional:** remove dead `AppRouter.jsx`; fix stale docs (port 8000/8200, Supabase/Neon/Render vs RDS/EC2); retire/secure the `rag_server` sidecar. 
**Do NOT change (appropriate as-is):** the auth/CSRF/admin/CORS/upload security core; the custom lightweight `llm_client` (deliberate RAM trade-off); the boot-time additive-ALTER pattern *for now* (replace with migrations later, not urgently).

---

## 19. Risk Register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Cross-firm data exposure (IDOR A1/A2) | Med | **Critical** (privilege breach) | fix now + enforce gate |
| DPDP erasure / cross-border exposure | Med | High (legal/regulatory) | deletion propagation + DPA/ZDR |
| AI provider training on client text | Unknown | High | contract/ZDR; gateway |
| Single-box outage | Med | High | multi-AZ + ≥2 instances |
| RAG chunk loss on redeploy | **High** | Med (silent quality drop) | move to durable vector store |
| Dual-DB shim latent prod failure | Low-Med | Med | consolidate; tests |
| Hallucinated war-room citations | Med | Med (trust) | verify like research path |
| Cost blow-up at scale (no visibility) | Med | Med | `ai_events` + routing/caching |

---

## 20. Recommended Future Architecture

```mermaid
flowchart TD
  U["SPA"] --> CF["Cloudflare WAF + CDN"]
  CF --> ALB["Load Balancer"]
  ALB --> A1["App instance 1"]
  ALB --> A2["App instance 2+"]
  A1 & A2 --> RDS[("Multi-AZ RDS Postgres + pgvector")]
  A1 & A2 --> REDIS[("Redis: ratelimit, cache, revocation, Celery broker")]
  A1 & A2 --> S3[("S3 object store: blobs")]
  A1 & A2 --> GW["AI Gateway: ZDR/no-train, routing, token+cost metering, ai_events"]
  GW --> GROQ["Groq"] & OAI["OpenAI"] & PINE["Pinecone"]
  CEL["Celery workers: OCR, analysis, doc-gen, ingest"] --> RDS & S3 & PINE
  A1 & A2 --> OTEL["OpenTelemetry to traces + Sentry + Grafana"]
```
**Principles:** keep the **modular monolith** (microservices are not justified yet — avoid that complexity); extract only **(1) async workers** (Celery, mandatory) and **(2) a thin AI gateway** (retention controls + routing + metering). Unify retrieval on **pgvector-in-RDS or Pinecone** (kill local SQLite RAG + the Chroma sidecar). Enable RLS using the identity GUCs already set. Model-independent inference is already ~80% there (`llm_client` fallback) — formalize it.

---

## 21. Prioritized Implementation Roadmap

**Phase 1 — Foundation & critical fixes (weeks):** fix IDOR A1/A2 (add `can_access`/firm checks, 404 on deny); wire `@requires` on by-id handlers + flip `WORKSPACE_HEADER_AUTHZ=enforce` after observe-logs are clean; deletion propagation (Vault delete → purge chunks/embeddings/blobs) + user account-deletion endpoint; SSRF DNS-rebind guard + strip forwarded cookies; scraper TLS verify on; rotate dev secrets. *Acceptance:* a pen-test cannot read another firm's data; deleting a doc provably removes its chunks; no cross-firm row in any handler.

**Phase 2 — AI reliability & governance:** AI gateway with ZDR/no-train + signed DPAs; `ai_events` token/cost/model/prompt-version tracing; verify war-room citations like the research path; central prompt registry + versioning + consolidate the 3 drafting prompts; published eval harness (citation-accuracy, hallucination, P@K) gating releases; retention policy + per-conversation purge. *Acceptance:* every AI response traceable to model+prompt+tokens+cost; eval thresholds enforced in CI.

**Phase 3 — Enterprise readiness:** at-rest encryption + verify RDS config; RLS on via identity GUCs; multi-AZ RDS + ≥2 app instances + ALB + Cloudflare; Redis for limiter/cache/revocation; move heavy work fully to Celery; S3 blob backend; eliminate `dms_hub.db` split-brain; enable Sentry; synthetic uptime + disk alerts; SOC2/ISO-readiness checklist. *Acceptance:* survive an AZ failure; 1k concurrent load test green; no in-process-only shared state.

**Phase 4 — Differentiation:** deepen the proprietary Pinecone legal corpus; build the acceptance-feedback flywheel (advocate edits → retrieval/prompt tuning); firm-library/templates as institutional memory; multi-jurisdiction parameterization; enterprise SSO/audit exports. *Acceptance:* measurable retrieval-quality lift from the feedback loop; a reference enterprise deployment.

---

## 22. Investor Pitch Positioning

- **One-liner:** *The AI practice platform for Indian advocates — drafts, researches, and argues Indian law with verifiable citations, inside the matter workflow, as your client's counsel.*
- **Problem:** advocates waste hours on drafting/research; general AI assistants are neutral, uncited, jurisdiction-blind, and outside their workflow, and sending client matter to a consumer chatbot risks privilege.
- **Why now:** Indian law's 2024 criminal-code overhaul (BNS/BNSS/BSA) + DPDP make *current, cited, India-specific* AI valuable and *confidentiality* non-negotiable.
- **Differentiation (demonstrated):** Indian-law grounding + partisan framing + citation verification + practice integration. **(proposed):** proprietary corpus + acceptance-feedback moat + enterprise compliance.
- **Technology moat:** not a model — an orchestration + grounding + workflow layer that is expensive to assemble for Indian law, plus accumulating firm data.
- **3-year technical vision:** durable unified retrieval + feedback flywheel → measurable accuracy edge; enterprise-grade multi-tenant, compliant, horizontally-scaled platform; the system-of-record for the Indian small/mid firm.
- **DD checklist to pre-empt:** security (post-IDOR-fix), DPDP/DPA posture, eval numbers, scale/load test, cost model, uptime SLOs.

---

## 23. Evidence Appendix

- **Architecture/API/DB:** `app.py` (factory 1043–2167; gate 1812; workspace gate 1832/1219; revocation 1910), `utils/pg_compat.py`, `utils/schema_bootstrap.py`, `utils/lpms_store.py`, `frontend/src/App.jsx`, `utils/authFetch.js`. API = 331 handlers / 50 blueprints.
- **AI/prompts/RAG:** `utils/llm_client.py`, `utils/ai_helper.py`, `utils/model_config.py`, `utils/rag_pipeline.py` (anchors 452/477/505; drafting 1047; war-room 956), `utils/research_service.py`, `routes/contract_routes.py:382`, `routes/assistant_routes.py:475`, `agent/`, `rag_server/main.py`, `worker.py`, `utils/workspace_context.py`, `utils/claim_check.py`, `utils/injection_guard.py`, `utils/pdf_ocr.py`.
- **Security/data:** IDORs `calendar_routes.py:160`, `conflict_routes.py:1019`; `utils/access.py`, `utils/admin.py`, `routes/auth_routes.py`, `utils/upload_guard.py`, `utils/doc_storage.py`, `utils/dms_store.py`/`dms_index.py`, `routes/court_routes.py` (SSRF 1905), `services/court_scraper.py:251`, `utils/observability.py`.
- **Scale/cost/obs:** `gunicorn.conf.py`, `deploy/aws/SCALE_READINESS.md` + `GEVENT_ROLLOUT.md` + `backend.env.example`, `utils/limiter.py`, `utils/form_guard.py`, `utils/metrics.py`, `utils/scale_cache.py`, `utils/usage.py`/`plan_gate.py`, `routes/health_routes.py`, `.github/workflows/deploy-ec2.yml`.
- **Env inventory (values redacted):** `JWT_SECRET_KEY`, `DATABASE_URL`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `PINECONE_API_KEY`/`_HOST`/`_INDEX_NAME`/`_NAMESPACE`, `TAVILY_API_KEY`, `ZENROWS_API_KEY`, `DMS_ENCRYPTION_KEY`, `REDIS_URL`/`RATELIMIT_STORAGE_URI`, `WEB_CONCURRENCY`/`GUNICORN_THREADS`, `PG_POOL_MIN`/`MAX`, `WORKSPACE_HEADER_AUTHZ`, `WORKSPACES_ENABLED`, `PLAN_ENFORCEMENT`, `SENTRY_DSN`, `TURNSTILE_SECRET`, `ADMIN_EMAILS`, `CLERK_SECRET_KEY`, `LOCAL_VECTOR_SEARCH`.
- **Unresolved (UNVERIFIED — needs live/infra/contract access):** RDS encryption-at-rest + region + backups; whether `WORKSPACE_HEADER_AUTHZ`/Redis/Sentry are set in prod; real gunicorn port (8000 vs 8200 drift); AI-provider retention/no-train contracts; `rag_server` sidecar deploy status; Caddy/TLS + IAM config.

---

*Prepared by an independent code audit (four parallel read-only investigators). Findings are repository-grounded and evidence-classified; cost figures are estimates; items marked UNVERIFIED require live-environment or contractual access the audit did not have. No code was modified during this audit.*
