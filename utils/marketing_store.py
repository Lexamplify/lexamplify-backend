"""
utils/marketing_store.py
Storage layer for the internal outreach CRM + email-tracking + drip
sequence. Metadata only — this module never stores an email body, subject
line aside, nor any recipient content beyond what the founder typed into
the lead list. (Resend holds the rendered emails; we hold who/when/which
sequence-step + engagement signals.)

DB: the app's central store, reached through `utils.access._conn()` — the
one connection resolver every LPMS/authz path uses. In production that is
`instance/database.db` routed to RDS/Postgres by the pg_compat shim; in
dev/test it's the local sqlite file. The marketing tables therefore live in
the SAME database as `usage_events` / `ai_events` / `ai_credit_ledger`
(bootstrapped together in app.py), not a separate file.

Three tables, all created idempotently (CREATE TABLE IF NOT EXISTS) by
bootstrap(), which app.py calls once at start-up in its DATABASE BUILDER
block alongside every other table:

  marketing_leads        — the prospect list + funnel stage per lead
  marketing_sends        — one row per drip email actually handed to Resend
  marketing_email_events — one row per Resend webhook event (opens/clicks/…)

No email content columns ever live on marketing_email_events.
"""
import secrets

# Funnel stages, lowest -> highest "progress". Terminal stages sit outside
# the ordered ladder: once a lead is unsubscribed/bounced we stop sending,
# and `replied`/`booked` are founder-set outcomes a passive signal (open/
# click) must never quietly overwrite.
ACTIVE_STAGES = ("new", "contacted", "opened", "engaged")
TERMINAL_STAGES = ("replied", "booked", "unsubscribed", "bounced")
ALL_STAGES = ACTIVE_STAGES + TERMINAL_STAGES
_STAGE_RANK = {"new": 0, "contacted": 1, "opened": 2, "engaged": 3,
               "replied": 4, "booked": 5}
SEGMENTS = ("solo", "firm", "corporate")

# Per-lead drip control, independent of the funnel stage. 'active' leads are
# eligible for the cron drip; 'paused' are held (resumable); 'stopped' are
# permanently excluded by the founder. Default 'active'.
LEAD_DRIP_STATUSES = ("active", "paused", "stopped")

# Campaign-level settings live as key/value rows in marketing_settings so the
# founder controls the engine from the admin UI (persistent state), while the
# env flag MARKETING_DRIP_ENABLED stays the OUTER server-level master gate.
# Values are stored as TEXT and coerced on read. An empty send-window means
# "no window" (send at any hour).
SETTINGS_DEFAULTS = {
    "campaign_active":   "0",    # bool: master Start/Pause within the app
    "daily_send_cap":    "25",   # int:  most drip emails to send per cron day
    "send_window_start": "",     # int 0–23 (UTC) or "" for no window
    "send_window_end":   "",     # int 0–23 (UTC) or "" for no window
}

# Cadence (days since the lead was created) that step N is due on.
CADENCE_DAYS = {1: 0, 2: 3, 3: 7, 4: 14, 5: 21, 6: 30, 7: 30}
# email_7 is the demo-spotlight; it rides the same day-30 slot as step 6 but
# only after step 6 has gone out (the scheduler sends at most one per lead
# per run and always the lowest un-sent due step), so in practice 7 lands on
# the next daily run after 6. Kept explicit so the cadence is readable.

SUBJECTS = {
    1: "See the risks before you read line one",
    2: "The three things most first drafts miss",
    3: "Review is half the job. Here is the other half.",
    4: "A workflow that fits how your firm works",
    5: "Where your documents go (and where they do not)",
    6: "Test LexAmplify on your own matters, free",
    7: "See the whole thing in two minutes",
}


def _conn():
    """Short-lived connection to the app's central store (Row access),
    delegated to utils.access._conn() so the marketing tables share the same
    database as usage_events/ai_events and ride the pg_compat shim in prod.
    Imported lazily to avoid an import cycle at module load."""
    from utils.access import _conn as _access_conn
    return _access_conn()


def new_unsubscribe_token():
    return secrets.token_urlsafe(24)


def bootstrap(conn=None):
    """Create the three marketing tables if they don't exist. Idempotent and
    safe to call on every boot. Accepts an existing connection (app.py's
    DATABASE BUILDER already has one open on the same file) or opens its own."""
    own = conn is None
    if own:
        conn = _conn()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS marketing_leads (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
                email             TEXT NOT NULL UNIQUE,
                name              TEXT,
                firm              TEXT,
                phone             TEXT,
                segment           TEXT,            -- solo | firm | corporate
                source            TEXT,
                stage             TEXT NOT NULL DEFAULT 'new',
                notes             TEXT,
                replied_from_seq  INTEGER,         -- which email # prompted the reply
                unsubscribe_token TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS marketing_sends (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
                lead_id             INTEGER NOT NULL,
                seq_no              INTEGER NOT NULL,     -- 1..7
                subject             TEXT,
                provider_message_id TEXT,                 -- Resend id, best-effort
                status              TEXT NOT NULL DEFAULT 'sent'  -- sent | failed
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS marketing_email_events (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
                lead_id             INTEGER,              -- nullable: unmapped event
                seq_no              INTEGER,              -- nullable
                event_type          TEXT NOT NULL,        -- sent|delivered|opened|clicked|bounced|complained
                url                 TEXT,                 -- for clicks
                provider_message_id TEXT,
                meta                TEXT                  -- small json: user-agent/ip only
            )
        """)
        # Campaign-level controls (persistent, UI-managed). Key/value so new
        # knobs can be added without a migration.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS marketing_settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        # Helpful indexes for the webhook mapping + the admin aggregations.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msend_msgid ON marketing_sends(provider_message_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msend_lead ON marketing_sends(lead_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mevt_lead ON marketing_email_events(lead_id)")

        # Idempotent migration: add the per-lead drip_status column if an older
        # DB predates it. ALTER TABLE ADD COLUMN is safe + cheap in sqlite; we
        # only run it when the column is actually missing.
        _ensure_lead_columns(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mlead_drip ON marketing_leads(drip_status)")

        # Seed campaign-setting defaults without clobbering any value the
        # founder has already set (INSERT OR IGNORE on the primary key).
        for k, v in SETTINGS_DEFAULTS.items():
            conn.execute("INSERT OR IGNORE INTO marketing_settings (key, value) VALUES (?, ?)", (k, v))

        conn.commit()
    finally:
        if own:
            conn.close()


def _lead_columns(conn):
    """Set of column names on marketing_leads (sqlite PRAGMA)."""
    try:
        return {r["name"] for r in conn.execute("PRAGMA table_info(marketing_leads)").fetchall()}
    except Exception:
        # PRAGMA rows aren't always Row-mapped depending on driver; fall back
        # to positional access (name is column index 1).
        try:
            return {r[1] for r in conn.execute("PRAGMA table_info(marketing_leads)").fetchall()}
        except Exception:
            return set()


def _ensure_lead_columns(conn):
    """Add any marketing_leads columns a newer build expects but an older DB
    lacks. Idempotent: checks PRAGMA first, only ALTERs what's missing."""
    cols = _lead_columns(conn)
    if "drip_status" not in cols:
        conn.execute(
            "ALTER TABLE marketing_leads ADD COLUMN drip_status TEXT NOT NULL DEFAULT 'active'"
        )


# ── Campaign settings (key/value) ───────────────────────────────────────────
def _coerce_settings(raw):
    """Turn the stored TEXT values into typed Python values with safe fallbacks."""
    def as_bool(v):
        return str(v).strip().lower() in ("1", "true", "yes", "on")

    def as_int(v, default):
        try:
            return int(str(v).strip())
        except (TypeError, ValueError):
            return default

    def as_hour(v):
        s = str(v).strip()
        if s == "":
            return None
        h = as_int(s, None)
        return h if (h is not None and 0 <= h <= 23) else None

    return {
        "campaign_active":   as_bool(raw.get("campaign_active", "0")),
        "daily_send_cap":    max(0, as_int(raw.get("daily_send_cap", "25"), 25)),
        "send_window_start": as_hour(raw.get("send_window_start", "")),
        "send_window_end":   as_hour(raw.get("send_window_end", "")),
    }


def get_settings(conn=None):
    """Return the campaign settings as typed values (see _coerce_settings),
    layering any stored rows over SETTINGS_DEFAULTS."""
    own = conn is None
    if own:
        conn = _conn()
    try:
        raw = dict(SETTINGS_DEFAULTS)
        try:
            for r in conn.execute("SELECT key, value FROM marketing_settings").fetchall():
                raw[r["key"]] = r["value"]
        except Exception:
            pass  # table may not exist yet on a pre-bootstrap read
        return _coerce_settings(raw)
    finally:
        if own:
            conn.close()


def set_settings(conn, patch):
    """Persist a {key: value} patch (only known keys). Values are stringified.
    Portable upsert (UPDATE then INSERT OR IGNORE) so it works without the
    ON CONFLICT syntax. Caller commits."""
    for k, v in patch.items():
        if k not in SETTINGS_DEFAULTS:
            continue
        sval = "" if v is None else str(v)
        cur = conn.execute("UPDATE marketing_settings SET value = ? WHERE key = ?", (sval, k))
        if getattr(cur, "rowcount", 0) == 0:
            conn.execute("INSERT OR IGNORE INTO marketing_settings (key, value) VALUES (?, ?)", (k, sval))


def advanced_stage(current, signal_stage):
    """Return the stage a lead should hold after an engagement `signal_stage`
    (opened|engaged) given its `current` stage — only ever moves forward on
    the ladder, and never disturbs a terminal/outcome stage. Terminal signals
    (bounced/unsubscribed) are handled by the caller directly, not here."""
    if current in TERMINAL_STAGES:
        return current
    cur_rank = _STAGE_RANK.get(current, 0)
    new_rank = _STAGE_RANK.get(signal_stage, 0)
    return signal_stage if new_rank > cur_rank else current
