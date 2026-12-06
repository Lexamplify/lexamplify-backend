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
        # Helpful indexes for the webhook mapping + the admin aggregations.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msend_msgid ON marketing_sends(provider_message_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msend_lead ON marketing_sends(lead_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mevt_lead ON marketing_email_events(lead_id)")
        conn.commit()
    finally:
        if own:
            conn.close()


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
