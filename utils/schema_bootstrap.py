"""Single source of truth for the raw-SQLite / pg_compat-shimmed schema.

Historically this app created its tables in THREE places that drifted apart:
``init_db()`` (the near-complete superset), ``init_sqlite_db()`` (the
``clients`` / ``tracked_cases`` / ``invoices`` / ``ip_assets`` / ``tasks`` /
``team_members`` / ``time_entries`` family), and a "DATABASE BUILDER" block
inside ``create_app()`` that was a stale SUBSET of ``init_db()`` — except it
alone added ``case_vault.validity_status``. Any new table or column added to
one path silently missed the other, and only the long-lived prod disk plus a
scattering of per-request ``_ensure_*`` shims hid the gap.

``bootstrap_core_schema()`` below is now the one definition that ``init_db()``
and ``create_app()`` both call, so the two can never diverge again. It is the
UNION of what either path used to create (``init_db()``'s full set PLUS the
``validity_status`` column that only the builder had), so adopting it is purely
additive — nothing that was created before stops being created.

Contract / safety:
  * Strictly idempotent and additive: ``CREATE TABLE IF NOT EXISTS`` and
    ``ALTER TABLE ... ADD COLUMN`` guarded by try/except. It NEVER drops a
    table/column, alters a type, or deletes/rewrites data, so it is a no-op on
    an already-correct database — safe to run against the live shared RDS that
    holds real firm data.
  * Shim-compatible: every statement here is plain SQL that the
    ``utils.pg_compat`` / ``utils.legacy_sqlite_shim`` layer already translates
    to Postgres (these exact statements shipped to prod via the old paths), so
    nothing sqlite-only is introduced.
  * Ordering preserves foreign-key dependencies (parents before children:
    ``teams`` -> ``matters`` -> ``deadlines`` etc.) so a fresh DB builds cleanly.

The connection is DB-API-shaped: a raw ``sqlite3`` connection, the app's
thread-local ``db`` wrapper, or a pg_compat-shimmed connection all work. The
caller owns the connection lifecycle (this function commits but never closes).

``backfill_public_vault_rows`` is injected (rather than imported from app.py,
which would be circular) so the one-time ``case_vault.is_public`` backfill still
fires exactly when that column is first added, and is skipped otherwise.
"""


def bootstrap_core_schema(conn, *, backfill_public_vault_rows=None):
    """Create/upgrade every raw-SQLite-family table and column, idempotently.

    This is the extracted, shared body of what ``init_db()`` used to inline.
    Pass ``backfill_public_vault_rows=app._backfill_public_vault_rows`` to
    preserve the is_public backfill behaviour; omit it (default ``None``) to
    only create schema with no data backfill.
    """
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS calendar_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_date TEXT,
            event_type TEXT,
            title TEXT,
            related_case_id TEXT,
            location TEXT,
            opposing_counsel TEXT,
            google_event_id TEXT,
            owner_user_id TEXT
        )
    ''')
    for _col in ('google_event_id', 'owner_user_id'):
        try:
            c.execute(f'ALTER TABLE calendar_events ADD COLUMN {_col} TEXT')
        except Exception:
            pass
    # Contract analyses — persisted so results survive page refresh and server restarts.
    c.execute('''
        CREATE TABLE IF NOT EXISTS contract_analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_user_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            document_name TEXT,
            raw_text TEXT,
            results_json TEXT,
            scan_strategy TEXT,
            page_count INTEGER,
            word_count INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(owner_user_id, job_id)
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS contract_analyses_owner ON contract_analyses(owner_user_id, created_at DESC)')

    c.execute('''
        CREATE TABLE IF NOT EXISTS user_notification_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_user_id TEXT NOT NULL UNIQUE,
            email_alerts_enabled INTEGER DEFAULT 0,
            alert_email TEXT DEFAULT '',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS case_vault (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id TEXT,
            title TEXT,
            doc_type TEXT,
            content TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # Adjacency-list folder hierarchy for Case Vault
    c.execute('''
        CREATE TABLE IF NOT EXISTS vault_folders (
            id   INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT    NOT NULL,
            parent_id INTEGER REFERENCES vault_folders(id) ON DELETE CASCADE,
            user_id INTEGER,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # Migration: add folder_id + smart_title + tags + file_blob + file_format
    # + validity_status + ratio_headnote to case_vault if not present.
    # validity_status (Firm Library "is this still good law" flag) was
    # historically added ONLY by the create_app() DATABASE BUILDER and missed
    # by init_db() — the exact drift this unified function exists to end. The old
    # default 'Green' backfilled every existing row - and every row added
    # since - as good law without any check ever running. Presuming good law is
    # the wrong default for an authority an advocate may cite: a wrongly-green
    # overruled judgment is paid for in open court, while 'Unknown' costs one
    # lookup. Rows written before 2026-12-30 still hold the presumed 'Green',
    # and none of those values came from a real check.
    for _col, _type in (('folder_id', 'INTEGER'), ('smart_title', 'TEXT'), ('tags', 'TEXT'),
                        ('file_blob', 'BLOB'), ('file_format', 'TEXT'),
                        ('validity_status', "TEXT DEFAULT 'Unknown'"), ('ratio_headnote', 'TEXT')):
        try:
            c.execute(f'ALTER TABLE case_vault ADD COLUMN {_col} {_type}')
        except Exception:
            pass
    # Ownership boundary — nullable, and deliberately NEVER backfilled for
    # pre-existing rows (see the vault authorization audit): every row that
    # predates this column has no reliable owner in the data itself, so it
    # stays NULL rather than being fabricated.
    # New rows written through the now-authenticated vault endpoints always
    # get a real user_id going forward.
    for _tbl in ('case_vault', 'vault_folders'):
        try:
            c.execute(f'ALTER TABLE {_tbl} ADD COLUMN user_id INTEGER')
        except Exception:
            pass
    try:
        c.execute('ALTER TABLE case_vault ADD COLUMN is_public INTEGER NOT NULL DEFAULT 0')
    except Exception:
        pass
    else:
        if backfill_public_vault_rows is not None:
            backfill_public_vault_rows(conn)
    # Standard-blueprint folders (see /api/vault/folders/init-blueprint) are
    # marked protected so they can't be renamed/deleted out from under a
    # matter with linked documents — everything else defaults unprotected.
    try:
        c.execute('ALTER TABLE vault_folders ADD COLUMN protected BOOLEAN DEFAULT 0')
    except Exception:
        pass
    # Per-node "Anyone with the link" toggle (Phase 2 sharing) — distinct
    # from an explicit per-person share row in document_vault_shares below.
    for _tbl in ('case_vault', 'vault_folders'):
        try:
            c.execute(f'ALTER TABLE {_tbl} ADD COLUMN link_shared BOOLEAN DEFAULT 0')
        except Exception:
            pass
    # Phase 4 of workspaces-refactor — scope every vault row to a workspace.
    # Nullable: NULL means "legacy row visible in every workspace" until
    # Phase 7 migrates owning rows to their workspace.
    for _tbl in ('case_vault', 'vault_folders', 'contract_analyses', 'draft_sessions',
                 'calendar_events', 'letterheads', 'conflict_clearance_memos',
                 'chat_history', 'dms_docs', 'document_chunks', 'matters',
                 # Pipeline item 6 — second wave of workspace scoping:
                 'team_members', 'invoices', 'time_entries', 'tracked_cases',
                 'user_notification_settings', 'clients'):
        try:
            c.execute(f'ALTER TABLE {_tbl} ADD COLUMN workspace_id INTEGER')
        except Exception:
            pass
        try:
            c.execute(f'CREATE INDEX IF NOT EXISTS ix_{_tbl}_ws ON {_tbl}(workspace_id)')
        except Exception:
            pass
    # Pipeline item 5: letterheads gets a dedicated footer column so the
    # firm can design header AND footer separately (previously the UI
    # only exposed address + contact and treated them as the footer).
    for _col, _type in [("footer", "TEXT")]:
        try:
            c.execute(f"ALTER TABLE letterheads ADD COLUMN {_col} {_type}")
        except Exception:
            pass
    # conflict_clearance_memos never had owner_user_id — Phase 6 adds it so
    # the UI can filter "my memos" and scoping-by-workspace makes sense.
    try:
        c.execute('ALTER TABLE conflict_clearance_memos ADD COLUMN owner_user_id INTEGER')
    except Exception:
        pass

    # Pipeline item 1 — workspace redesign: workspace is per-CLIENT, not
    # per-case. Add client contact + metadata columns here (migration
    # script later collapses the per-case rows into per-client rows).
    for _col, _type in [
        ("client_type", "TEXT"),            # Individual | Corporate | Government | Trust
        ("client_contact_email", "TEXT"),
        ("client_contact_phone", "TEXT"),
        ("client_address", "TEXT"),
        ("client_notes", "TEXT"),
    ]:
        try:
            c.execute(f'ALTER TABLE workspaces ADD COLUMN {_col} {_type}')
        except Exception:
            pass
    # lpms_cases gets a workspace_id FK so every case knows which
    # client-workspace it lives under.
    try:
        c.execute('ALTER TABLE lpms_cases ADD COLUMN workspace_id INTEGER')
    except Exception:
        pass
    try:
        c.execute('CREATE INDEX IF NOT EXISTS ix_lpms_cases_ws ON lpms_cases(workspace_id)')
    except Exception:
        pass

    # ─────────────────────────────────────────────────────────────────────
    # Collaboration schema (plan compiled-scribbling-scott.md, phase B1):
    # one implicit room per lpms_case; share writes a message + resource
    # reference instead of a parallel share record. Mentions and reads are
    # first-class rows so a notification can resolve to the mentioned user
    # even after the message body is edited.
    # ─────────────────────────────────────────────────────────────────────
    try:
        c.execute("""
            CREATE TABLE IF NOT EXISTS case_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                firm_id INTEGER NOT NULL,
                workspace_id INTEGER,
                case_id INTEGER NOT NULL,
                author_user_id INTEGER NOT NULL,
                kind TEXT NOT NULL DEFAULT 'message',
                body TEXT,
                parent_message_id INTEGER,
                visibility TEXT NOT NULL DEFAULT 'public',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                edited_at DATETIME,
                deleted_at DATETIME,
                FOREIGN KEY (case_id) REFERENCES lpms_cases(id) ON DELETE CASCADE,
                FOREIGN KEY (parent_message_id) REFERENCES case_messages(id) ON DELETE SET NULL
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS ix_case_messages_case ON case_messages(case_id, created_at)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_case_messages_firm ON case_messages(firm_id)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_case_messages_vis ON case_messages(case_id, visibility, author_user_id)")
    except Exception:
        pass
    # Add visibility column on existing DBs that pre-date it (idempotent).
    try:
        c.execute("ALTER TABLE case_messages ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public'")
    except Exception:
        pass
    try:
        c.execute("""
            CREATE TABLE IF NOT EXISTS case_message_resources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                resource_type TEXT NOT NULL,
                resource_id TEXT NOT NULL,
                resource_version TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (message_id) REFERENCES case_messages(id) ON DELETE CASCADE
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS ix_case_msg_res_msg ON case_message_resources(message_id)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_case_msg_res_target ON case_message_resources(resource_type, resource_id)")
    except Exception:
        pass
    try:
        c.execute("""
            CREATE TABLE IF NOT EXISTS case_message_mentions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                mentioned_user_id INTEGER NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (message_id) REFERENCES case_messages(id) ON DELETE CASCADE
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS ix_case_msg_mentions_user ON case_message_mentions(mentioned_user_id, created_at)")
    except Exception:
        pass
    try:
        c.execute("""
            CREATE TABLE IF NOT EXISTS case_message_reads (
                user_id INTEGER NOT NULL,
                case_id INTEGER NOT NULL,
                last_read_message_id INTEGER NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, case_id)
            )
        """)
    except Exception:
        pass

    # contract_analyses gets a nullable case_id so a shared analysis can
    # declare its canonical case home (spec §9 single source of truth).
    for _col, _type in [("case_id", "INTEGER")]:
        try:
            c.execute(f"ALTER TABLE contract_analyses ADD COLUMN {_col} {_type}")
        except Exception:
            pass
    try:
        c.execute("CREATE INDEX IF NOT EXISTS ix_contract_analyses_case ON contract_analyses(case_id)")
    except Exception:
        pass

    # audit_events: structured target so "shared X with Y" is filterable
    # instead of only free-text in the detail blob (B6 in the plan).
    for _col, _type in [("target_type", "TEXT"), ("target_id", "TEXT")]:
        try:
            c.execute(f"ALTER TABLE audit_events ADD COLUMN {_col} {_type}")
        except Exception:
            pass
    try:
        c.execute("CREATE INDEX IF NOT EXISTS ix_audit_events_target ON audit_events(target_type, target_id)")
    except Exception:
        pass
    # Explicit per-person shares (Phase 2 sharing), uniform across folders
    # and documents. Cascade is NOT stored here — sharing a folder grants
    # access to its contents by walking the ancestor chain at
    # permission-check time (see _effective_permission), so moving a folder
    # or adding new children later can never leave a stale/duplicated grant
    # behind. UNIQUE lets a re-share just update the existing row's
    # permission instead of accumulating duplicates.
    c.execute('''
        CREATE TABLE IF NOT EXISTS document_vault_shares (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            node_type      TEXT    NOT NULL CHECK (node_type IN ('folder', 'document')),
            node_id        INTEGER NOT NULL,
            team_member_id INTEGER NOT NULL,
            permission     TEXT    NOT NULL DEFAULT 'view' CHECK (permission IN ('view', 'edit')),
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(node_type, node_id, team_member_id)
        )
    ''')
    # AI Provenance / Audit Trail — links saved docs to the agent conversation that produced them
    c.execute('''
        CREATE TABLE IF NOT EXISTS vault_audit (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_id      INTEGER REFERENCES vault_folders(id) ON DELETE SET NULL,
            vault_doc_id   INTEGER,
            session_title  TEXT,
            messages_json  TEXT,
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # Phase 3 — the real Provenance Trail. Kept separate from vault_audit
    # above (which stays exactly as-is, still serving its narrower "AI
    # conversation behind one saved document" purpose) since this instead
    # records every mutation across the whole vault: folder/document
    # create/rename/move/delete, upload, share/unshare, link-share toggle.
    # One GLOBAL linear hash chain, not per-node — content_hash chains off
    # the previous row's content_hash (see _write_provenance), so altering
    # or deleting any past row breaks every hash after it. node_id and
    # owner_user_id are snapshots at write time and are NOT re-validated
    # against current state, since a deleted node's history must survive
    # its own deletion for this to be worth anything as a real audit trail.
    c.execute('''
        CREATE TABLE IF NOT EXISTS vault_provenance (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            node_type      TEXT NOT NULL CHECK (node_type IN ('folder', 'document')),
            node_id        INTEGER,
            node_name      TEXT NOT NULL,
            action         TEXT NOT NULL,
            actor_user_id  INTEGER,
            owner_user_id  INTEGER,
            detail         TEXT,
            content_hash   TEXT NOT NULL,
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # ── Home Gateway v4 — real Matter/Team backend ──────────────────────────
    # Replaces the old client-only Zustand+localStorage "organization" store.
    # Lives alongside case_vault/vault_folders in this same lex_assistant.db
    # connection (not instance/client_data.db) — the most recent, most
    # structurally similar precedent in this app, and Matter Documents
    # deliberately reuse case_vault directly (case_id = 'matter:<id>', see
    # the /api/matters/<id>/documents route) rather than a parallel storage
    # table, so keeping them in the same physical database avoids any
    # cross-database join question for that reuse.
    #
    # Every row here gets a real owner_user_id from creation onward (unlike
    # Case Vault's legacy NULL-is-shared carve-out, which exists only for
    # pre-existing unowned rows that predate any ownership boundary) —
    # there is no such legacy data for Matter/Team, so ownership is a plain
    # equality check, or team membership for team-scoped matters.
    c.execute('''
        CREATE TABLE IF NOT EXISTS teams (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            name           TEXT    NOT NULL,
            description    TEXT,
            is_private     BOOLEAN NOT NULL DEFAULT 0,
            owner_user_id  INTEGER NOT NULL,
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS team_memberships (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            team_id     INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
            user_id     INTEGER NOT NULL,
            role        TEXT    NOT NULL DEFAULT 'member',
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(team_id, user_id)
        )
    ''')
    # team_id is genuinely nullable — this is the actual fix for "a matter
    # cannot exist without immediately belonging to a team" (Home Gateway
    # v4 brief §7): a lawyer working solo can create a matter with no team
    # at all, and assign one later via PATCH /api/matters/<id>/team.
    c.execute('''
        CREATE TABLE IF NOT EXISTS matters (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            title          TEXT    NOT NULL,
            status         TEXT    NOT NULL DEFAULT 'open',
            team_id        INTEGER REFERENCES teams(id) ON DELETE SET NULL,
            lead_counsel   TEXT,
            opened_date    DATE,
            owner_user_id  INTEGER NOT NULL,
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
            workspace_id   INTEGER
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS deadlines (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            matter_id     INTEGER NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
            title         TEXT    NOT NULL,
            date          DATE,
            description   TEXT,
            ai_extracted  BOOLEAN NOT NULL DEFAULT 0,
            created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # Named tasks_matter (not `tasks`) — that name is already the Team
    # screen's own task board (routes/team_routes.py), an unrelated feature.
    c.execute('''
        CREATE TABLE IF NOT EXISTS tasks_matter (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            matter_id   INTEGER NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
            title       TEXT    NOT NULL,
            done        BOOLEAN NOT NULL DEFAULT 0,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS handoff_notes (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            matter_id       INTEGER NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
            author_user_id  INTEGER NOT NULL,
            text            TEXT    NOT NULL,
            created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # Named matter_activity (not reusing vault_audit/vault_provenance) —
    # this is Matter Workspace's own activity spine, a different feature
    # from Case Vault's audit/provenance trails.
    c.execute('''
        CREATE TABLE IF NOT EXISTS matter_activity (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            matter_id   INTEGER NOT NULL REFERENCES matters(id) ON DELETE CASCADE,
            text        TEXT    NOT NULL,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # Auto-Draft Studio v1 — real per-user persistence for letterheads
    # (previously localStorage only) and saved drafts (previously a single
    # unauthenticated global saved_drafts_data.json file that let any
    # logged-in user see/delete every other user's drafts). Both owned
    # outright, same convention as teams/matters above.
    c.execute('''
        CREATE TABLE IF NOT EXISTS letterheads (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_user_id   INTEGER NOT NULL,
            name            TEXT    NOT NULL,
            tagline         TEXT,
            address         TEXT,
            contact         TEXT,
            auto_detected   BOOLEAN NOT NULL DEFAULT 0,
            created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    # id stays a client-generated TEXT primary key (e.g. `draft_<ts>_<rand>`)
    # rather than an autoincrement surrogate — DraftsModal.jsx/
    # AutoDraftWorkspace.jsx already mint and pass this id, and its own
    # optimistic localStorage fallback (dropped below) relied on the same
    # id being stable across both writes, so keeping it avoids a shape
    # change on the frontend.
    c.execute('''
        CREATE TABLE IF NOT EXISTS saved_drafts (
            id             TEXT    PRIMARY KEY,
            owner_user_id  INTEGER NOT NULL,
            title          TEXT    NOT NULL,
            raw_text       TEXT,
            clauses_json   TEXT,
            summary        TEXT,
            created_at     DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS document_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            case_id INTEGER,
            document_id INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL,
            chunk_text TEXT NOT NULL,
            embedding TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            user_message TEXT NOT NULL,
            bot_response TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
