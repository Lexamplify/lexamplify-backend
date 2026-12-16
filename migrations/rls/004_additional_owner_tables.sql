-- LexAmplify RLS Phase 2 step 4: the remaining owner-keyed tables.
-- Pattern + rationale: see 001_rls_role_and_clauses.sql and README.md.
-- GUC: app.user_id (set by utils/pg_compat.py on checkout, OR by utils/rls.py's
-- SET LOCAL begin-listener on the transaction pooler — same GUC either way).
--
-- Covers the owner-keyed tables NOT already in 001 (clauses) / 002 (saved_drafts,
-- draft_sessions, matters, clients, calendar_events, case_vault, time_entries,
-- team_memberships) / 003 (dms_docs):
--   draft_versions, letterheads, teams, tracked_cases, invoices,
--   contract_analyses, vault_folders, chat_history, document_chunks
--
-- Owner-column type drift across these tables (verified against schema bootstrap):
--   INT  owner: draft_versions.user_id, letterheads.owner_user_id,
--               teams.owner_user_id, vault_folders.user_id, chat_history.user_id,
--               document_chunks.user_id   -> predicate casts the GUC `::int`
--   TEXT owner: tracked_cases.owner_user_id, invoices.owner_user_id,
--               contract_analyses.owner_user_id -> compared as text, NO ::int cast
-- (Same split 002 uses: ::int for INT keys, no cast for calendar_events' TEXT key.)
--
-- ╔══════════════════════════════════════════════════════════════════════════╗
-- ║  DIVERGES FROM 002 ON ONE POINT, ON PURPOSE: this file DEFINES policies    ║
-- ║  but does NOT `ENABLE ROW LEVEL SECURITY` (the ENABLE/FORCE lines are in    ║
-- ║  Section B, COMMENTED). Two reasons: (1) 003_cutover_prep.sql deliberately  ║
-- ║  DISABLEd RLS on chat_history and contract_analyses (the "return 75 tables  ║
-- ║  to app-level-only" sweep) — re-enabling them inline here would silently    ║
-- ║  reverse that decision; (2) these include the most sensitive tables         ║
-- ║  (contract_analyses, chat_history = confidential legal text), so enabling   ║
-- ║  is a deliberate, verified, per-table wave-2 step, not a side effect of     ║
-- ║  applying this file. Applying this file in prod therefore changes NOTHING   ║
-- ║  (policies on RLS-disabled tables are inert; and under the bypassing        ║
-- ║  `postgres` superuser RLS is invisible regardless). Run AFTER 003.          ║
-- ╚══════════════════════════════════════════════════════════════════════════╝
--
-- Owner-only predicates (strictly fail-closed). No workspace/team widening here —
-- these tables are reached owner-scoped in the app today; widen a specific table
-- to team/workspace (EXISTS against team_memberships, like 002's `matters`) as a
-- deliberate follow-up BEFORE enabling it, if its routes need shared access.
-- Idempotent: every CREATE POLICY is preceded by DROP POLICY IF EXISTS.

-- ============================================================================
-- SECTION A — POLICY DEFINITIONS (safe to run now; dormant until Section B)
-- ============================================================================

-- ── draft_versions (user_id INT) — versions of a guided draft ────────────────
DROP POLICY IF EXISTS draft_versions_rls_select ON draft_versions;
DROP POLICY IF EXISTS draft_versions_rls_insert ON draft_versions;
DROP POLICY IF EXISTS draft_versions_rls_update ON draft_versions;
DROP POLICY IF EXISTS draft_versions_rls_delete ON draft_versions;
CREATE POLICY draft_versions_rls_select ON draft_versions FOR SELECT USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY draft_versions_rls_insert ON draft_versions FOR INSERT WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY draft_versions_rls_update ON draft_versions FOR UPDATE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int) WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY draft_versions_rls_delete ON draft_versions FOR DELETE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int);

-- ── letterheads (owner_user_id INT) ──────────────────────────────────────────
DROP POLICY IF EXISTS letterheads_rls_select ON letterheads;
DROP POLICY IF EXISTS letterheads_rls_insert ON letterheads;
DROP POLICY IF EXISTS letterheads_rls_update ON letterheads;
DROP POLICY IF EXISTS letterheads_rls_delete ON letterheads;
CREATE POLICY letterheads_rls_select ON letterheads FOR SELECT USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY letterheads_rls_insert ON letterheads FOR INSERT WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY letterheads_rls_update ON letterheads FOR UPDATE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int) WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY letterheads_rls_delete ON letterheads FOR DELETE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);

-- ── teams (owner_user_id INT) ────────────────────────────────────────────────
--   Owner-only scaffold. If a policy elsewhere joins to teams for members,
--   widen SELECT to team_memberships before enabling (see 002's matters).
DROP POLICY IF EXISTS teams_rls_select ON teams;
DROP POLICY IF EXISTS teams_rls_insert ON teams;
DROP POLICY IF EXISTS teams_rls_update ON teams;
DROP POLICY IF EXISTS teams_rls_delete ON teams;
CREATE POLICY teams_rls_select ON teams FOR SELECT USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY teams_rls_insert ON teams FOR INSERT WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY teams_rls_update ON teams FOR UPDATE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int) WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY teams_rls_delete ON teams FOR DELETE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')::int);

-- ── tracked_cases (owner_user_id TEXT) — cause-list / tracked matters ─────────
DROP POLICY IF EXISTS tracked_cases_rls_select ON tracked_cases;
DROP POLICY IF EXISTS tracked_cases_rls_insert ON tracked_cases;
DROP POLICY IF EXISTS tracked_cases_rls_update ON tracked_cases;
DROP POLICY IF EXISTS tracked_cases_rls_delete ON tracked_cases;
CREATE POLICY tracked_cases_rls_select ON tracked_cases FOR SELECT USING (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY tracked_cases_rls_insert ON tracked_cases FOR INSERT WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY tracked_cases_rls_update ON tracked_cases FOR UPDATE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')) WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY tracked_cases_rls_delete ON tracked_cases FOR DELETE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));

-- ── invoices (owner_user_id TEXT) — billing ──────────────────────────────────
DROP POLICY IF EXISTS invoices_rls_select ON invoices;
DROP POLICY IF EXISTS invoices_rls_insert ON invoices;
DROP POLICY IF EXISTS invoices_rls_update ON invoices;
DROP POLICY IF EXISTS invoices_rls_delete ON invoices;
CREATE POLICY invoices_rls_select ON invoices FOR SELECT USING (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY invoices_rls_insert ON invoices FOR INSERT WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY invoices_rls_update ON invoices FOR UPDATE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')) WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY invoices_rls_delete ON invoices FOR DELETE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));

-- ── contract_analyses (owner_user_id TEXT NOT NULL) ──────────────────────────
--   NOTE: 003 DISABLEd RLS on this table. Its policy stays dormant until a
--   deliberate ALTER TABLE ... ENABLE (Section B), run AFTER this file.
DROP POLICY IF EXISTS contract_analyses_rls_select ON contract_analyses;
DROP POLICY IF EXISTS contract_analyses_rls_insert ON contract_analyses;
DROP POLICY IF EXISTS contract_analyses_rls_update ON contract_analyses;
DROP POLICY IF EXISTS contract_analyses_rls_delete ON contract_analyses;
CREATE POLICY contract_analyses_rls_select ON contract_analyses FOR SELECT USING (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY contract_analyses_rls_insert ON contract_analyses FOR INSERT WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY contract_analyses_rls_update ON contract_analyses FOR UPDATE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), '')) WITH CHECK (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));
CREATE POLICY contract_analyses_rls_delete ON contract_analyses FOR DELETE USING (owner_user_id = NULLIF(current_setting('app.user_id', true), ''));

-- ── vault_folders (user_id INT, nullable) — Case Vault folders ───────────────
--   READ wider than write: legacy rows with user_id IS NULL are shared (mirrors
--   the app's own carve-out). WRITE stays owner-only.
DROP POLICY IF EXISTS vault_folders_rls_select ON vault_folders;
DROP POLICY IF EXISTS vault_folders_rls_insert ON vault_folders;
DROP POLICY IF EXISTS vault_folders_rls_update ON vault_folders;
DROP POLICY IF EXISTS vault_folders_rls_delete ON vault_folders;
CREATE POLICY vault_folders_rls_select ON vault_folders FOR SELECT USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int OR user_id IS NULL);
CREATE POLICY vault_folders_rls_insert ON vault_folders FOR INSERT WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY vault_folders_rls_update ON vault_folders FOR UPDATE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int) WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY vault_folders_rls_delete ON vault_folders FOR DELETE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int);

-- ── chat_history (user_id INT, nullable) ─────────────────────────────────────
--   NOTE: 003 DISABLEd RLS on this table. Policy dormant until a deliberate
--   ENABLE (Section B). Owner-only; NULL user_id is fail-closed on read.
DROP POLICY IF EXISTS chat_history_rls_select ON chat_history;
DROP POLICY IF EXISTS chat_history_rls_insert ON chat_history;
DROP POLICY IF EXISTS chat_history_rls_update ON chat_history;
DROP POLICY IF EXISTS chat_history_rls_delete ON chat_history;
CREATE POLICY chat_history_rls_select ON chat_history FOR SELECT USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY chat_history_rls_insert ON chat_history FOR INSERT WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY chat_history_rls_update ON chat_history FOR UPDATE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int) WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY chat_history_rls_delete ON chat_history FOR DELETE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int);

-- ── document_chunks (user_id INT NOT NULL) — RAG chunk store ─────────────────
DROP POLICY IF EXISTS document_chunks_rls_select ON document_chunks;
DROP POLICY IF EXISTS document_chunks_rls_insert ON document_chunks;
DROP POLICY IF EXISTS document_chunks_rls_update ON document_chunks;
DROP POLICY IF EXISTS document_chunks_rls_delete ON document_chunks;
CREATE POLICY document_chunks_rls_select ON document_chunks FOR SELECT USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY document_chunks_rls_insert ON document_chunks FOR INSERT WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY document_chunks_rls_update ON document_chunks FOR UPDATE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int) WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::int);
CREATE POLICY document_chunks_rls_delete ON document_chunks FOR DELETE USING (user_id = NULLIF(current_setting('app.user_id', true), '')::int);


-- ============================================================================
-- SECTION B — ENABLE (DELIBERATE, PER-TABLE, DO NOT RUN BLINDLY — run AFTER 003)
-- ============================================================================
-- Commented on purpose. Enable ONE table, validate with
-- `python migrations/rls/validate_rls.py` as the app_rls role, then proceed.
-- For chat_history / contract_analyses this UNDOES 003's DISABLE for that table —
-- intended, but only once its policy above is verified.
--   ALTER TABLE draft_versions    ENABLE ROW LEVEL SECURITY;  ALTER TABLE draft_versions    FORCE ROW LEVEL SECURITY;
--   ALTER TABLE letterheads       ENABLE ROW LEVEL SECURITY;  ALTER TABLE letterheads       FORCE ROW LEVEL SECURITY;
--   ALTER TABLE teams             ENABLE ROW LEVEL SECURITY;  ALTER TABLE teams             FORCE ROW LEVEL SECURITY;
--   ALTER TABLE tracked_cases     ENABLE ROW LEVEL SECURITY;  ALTER TABLE tracked_cases     FORCE ROW LEVEL SECURITY;
--   ALTER TABLE invoices          ENABLE ROW LEVEL SECURITY;  ALTER TABLE invoices          FORCE ROW LEVEL SECURITY;
--   ALTER TABLE contract_analyses ENABLE ROW LEVEL SECURITY;  ALTER TABLE contract_analyses FORCE ROW LEVEL SECURITY;
--   ALTER TABLE vault_folders     ENABLE ROW LEVEL SECURITY;  ALTER TABLE vault_folders     FORCE ROW LEVEL SECURITY;
--   ALTER TABLE chat_history      ENABLE ROW LEVEL SECURITY;  ALTER TABLE chat_history      FORCE ROW LEVEL SECURITY;
--   ALTER TABLE document_chunks   ENABLE ROW LEVEL SECURITY;  ALTER TABLE document_chunks   FORCE ROW LEVEL SECURITY;


-- ============================================================================
-- SECTION C — ROLLBACK
-- ============================================================================
-- (C1) KILL-SWITCH — stop enforcement without dropping policies:
--   ALTER TABLE <t> DISABLE ROW LEVEL SECURITY;   -- per table
-- (C2) FULL REMOVAL — after C1, drop this file's policies:
--   DROP POLICY IF EXISTS <table>_rls_{select,insert,update,delete} ON <table>;
-- ============================================================================
