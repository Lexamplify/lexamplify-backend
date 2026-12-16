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
import re
import csv
import io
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

# Organizations/teams group PEOPLE (leads). A lead is a person; an org is the
# firm/company/team they belong to.
ORG_TYPES = ("firm", "org", "team")

# Role labels are DYNAMIC — this is just the seed set the admin starts with;
# they can add/edit/remove labels from the UI (marketing_roles table), and a
# lead's role is free text so any label (seeded or not) is allowed.
ROLE_PRESETS = (
    "Managing Partner", "Partner", "Of Counsel", "Senior Associate", "Associate",
    "General Counsel", "Legal Ops", "Managing Director", "Founder", "Advocate",
)

# Email-less person rows (LinkedIn/phone-only prospects) get a surrogate value
# in the NOT NULL UNIQUE email column plus has_real_email=0 so they are fully
# representable WITHOUT a schema rebuild — and the drip only ever sends to rows
# with has_real_email=1. This domain is non-deliverable by construction.
SURROGATE_EMAIL_DOMAIN = "import.invalid"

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
        # Organizations/teams — a group of PEOPLE (leads).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS marketing_orgs (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                name       TEXT NOT NULL,
                type       TEXT NOT NULL DEFAULT 'firm',   -- firm | org | team
                segment    TEXT,
                website    TEXT,
                city       TEXT,
                notes      TEXT
            )
        """)
        # Dynamic role labels the admin curates (the lead.role field is free text).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS marketing_roles (
                id    INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL UNIQUE
            )
        """)
        # Helpful indexes for the webhook mapping + the admin aggregations.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msend_msgid ON marketing_sends(provider_message_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_msend_lead ON marketing_sends(lead_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mevt_lead ON marketing_email_events(lead_id)")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_morg_name ON marketing_orgs(name)")

        # Idempotent migrations: add any newer marketing_leads columns an older
        # DB predates. PRAGMA-checked ALTER ADD COLUMN — only runs when missing.
        _ensure_lead_columns(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mlead_drip ON marketing_leads(drip_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mlead_org ON marketing_leads(org_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mlead_role ON marketing_leads(role)")

        # Seed campaign-setting defaults + role presets without clobbering any
        # value/label the founder has already set (INSERT OR IGNORE).
        for k, v in SETTINGS_DEFAULTS.items():
            conn.execute("INSERT OR IGNORE INTO marketing_settings (key, value) VALUES (?, ?)", (k, v))
        for label in ROLE_PRESETS:
            conn.execute("INSERT OR IGNORE INTO marketing_roles (label) VALUES (?)", (label,))

        # Backfill orgs from existing leads' firm text (idempotent — links only
        # leads with no org yet, reuses orgs by normalized name).
        backfill_orgs(conn)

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
    lacks. Idempotent: checks PRAGMA first, only ALTERs what's missing. Every
    added column is nullable or has a DEFAULT, so existing rows are untouched."""
    cols = _lead_columns(conn)
    additions = [
        ("drip_status",    "ALTER TABLE marketing_leads ADD COLUMN drip_status TEXT NOT NULL DEFAULT 'active'"),
        ("org_id",         "ALTER TABLE marketing_leads ADD COLUMN org_id INTEGER"),
        ("role",           "ALTER TABLE marketing_leads ADD COLUMN role TEXT"),
        ("tier",           "ALTER TABLE marketing_leads ADD COLUMN tier TEXT"),
        # 1 = has a real, deliverable email (the default for every existing row);
        # 0 = email-less person row carrying a surrogate address (never emailed).
        ("has_real_email", "ALTER TABLE marketing_leads ADD COLUMN has_real_email INTEGER NOT NULL DEFAULT 1"),
        # Direct, person-level contact (the unit that matters is reaching the
        # PERSON, not a firm inbox). `phone` already exists from the base table;
        # `mobile` + `direct_email` are separate from any generic firm `email`.
        ("mobile",         "ALTER TABLE marketing_leads ADD COLUMN mobile TEXT"),
        ("direct_email",   "ALTER TABLE marketing_leads ADD COLUMN direct_email TEXT"),
        ("linkedin_url",   "ALTER TABLE marketing_leads ADD COLUMN linkedin_url TEXT"),
        ("title",          "ALTER TABLE marketing_leads ADD COLUMN title TEXT"),
        # Enrichment provenance (e.g. Apollo): where/when enriched + verification
        # flags + a raw blob for anything extra the provider returned.
        ("enrichment_source", "ALTER TABLE marketing_leads ADD COLUMN enrichment_source TEXT"),
        ("enriched_at",       "ALTER TABLE marketing_leads ADD COLUMN enriched_at DATETIME"),
        ("email_verified",    "ALTER TABLE marketing_leads ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0"),
        ("mobile_verified",   "ALTER TABLE marketing_leads ADD COLUMN mobile_verified INTEGER NOT NULL DEFAULT 0"),
        ("enrichment_raw",    "ALTER TABLE marketing_leads ADD COLUMN enrichment_raw TEXT"),
    ]
    for name, sql in additions:
        if name not in cols:
            conn.execute(sql)


# ── Organizations / teams ────────────────────────────────────────────────────
def _norm_name(v):
    """Normalized org-name key for idempotent matching (trim + lower)."""
    return (v or "").strip().lower()


def find_or_create_org(conn, name, segment=None, otype="firm"):
    """Return the id of the org whose normalized name matches `name`, creating
    it if none exists. Idempotent — safe to call repeatedly."""
    key = _norm_name(name)
    if not key:
        return None
    row = conn.execute("SELECT id FROM marketing_orgs WHERE lower(trim(name)) = ?", (key,)).fetchone()
    if row:
        return row["id"]
    ot = otype if otype in ORG_TYPES else "firm"
    conn.execute(
        "INSERT INTO marketing_orgs (name, type, segment) VALUES (?, ?, ?)",
        (name.strip(), ot, (segment or None)),
    )
    row = conn.execute("SELECT id FROM marketing_orgs WHERE lower(trim(name)) = ?", (key,)).fetchone()
    return row["id"] if row else None


def backfill_orgs(conn):
    """Group existing leads by their free-text `firm` into marketing_orgs and
    link them via org_id. Idempotent: only touches leads with org_id IS NULL and
    a non-empty firm, and reuses an org when its normalized name already exists."""
    linked = 0
    rows = conn.execute(
        "SELECT id, firm, segment FROM marketing_leads "
        "WHERE org_id IS NULL AND firm IS NOT NULL AND trim(firm) <> ''"
    ).fetchall()
    for r in rows:
        oid = find_or_create_org(conn, r["firm"], r["segment"], "firm")
        if oid:
            conn.execute("UPDATE marketing_leads SET org_id = ? WHERE id = ?", (oid, r["id"]))
            linked += 1
    return linked


# ── Dynamic role labels ──────────────────────────────────────────────────────
def list_roles(conn):
    return [dict(r) for r in conn.execute(
        "SELECT id, label FROM marketing_roles ORDER BY label ASC").fetchall()]


def add_role(conn, label):
    """Add a role label if new (case-sensitive label, UNIQUE). Returns the row."""
    label = (label or "").strip()
    if not label:
        return None
    conn.execute("INSERT OR IGNORE INTO marketing_roles (label) VALUES (?)", (label,))
    row = conn.execute("SELECT id, label FROM marketing_roles WHERE label = ?", (label,)).fetchone()
    return dict(row) if row else None


# ── Email surrogates for person rows without an email ────────────────────────
def surrogate_email(key=None):
    """A unique, non-deliverable placeholder for the NOT NULL UNIQUE email
    column, for LinkedIn/phone-only people. Always unique (random suffix) so
    re-imports never collide; callers set has_real_email=0 alongside."""
    base = re.sub(r"[^a-z0-9._-]+", "-", (key or "").strip().lower()).strip("-")[:40]
    base = base or "person"
    return f"no-email+{base}-{secrets.token_hex(4)}@{SURROGATE_EMAIL_DOMAIN}"


def is_surrogate_email(email):
    return bool(email) and email.strip().lower().endswith("@" + SURROGATE_EMAIL_DOMAIN)


# ── Lead import (shared by the HTTP add-leads endpoint and the CLI importer) ──
def parse_csv(text):
    """Parse a CSV string with a header row into a list of lowercase-keyed dicts.
    Column names are matched case-insensitively (so an Apollo export's
    `Name,Title,Firm,Email,City,LinkedIn,Source` maps straight onto
    name/title/firm/email/city/linkedin/source). Unknown columns are kept but
    ignored by import_records; rows with no email string are still returned so
    import_records can treat them as email-less people (keyed on name+org)."""
    out = []
    reader = csv.DictReader(io.StringIO(text))
    for raw in reader:
        if not raw:
            continue
        rec = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        if any(rec.values()):
            out.append(rec)
    return out


def _imp_norm_email(v):
    return (v or "").strip().lower()


def _imp_norm_segment(v):
    v = (v or "").strip().lower()
    return v if v in SEGMENTS else None


def import_records(conn, records):
    """Insert the given lead records (list of dicts), deduping idempotently.

    Recognized per-record keys (all optional unless noted): email, name, firm,
    phone, mobile, direct_email, linkedin_url (or linkedin), title, segment,
    source, role, tier, org (or org_id), notes.

    Dedup: a record WITH a real email is skipped if that email already exists.
    A record with NO (real) email is treated as a person row — deduped on
    name+org so a re-import doesn't duplicate the same person — and stored with
    a unique surrogate email + has_real_email=0. Caller owns commit()/close().
    Returns {added, added_count, skipped, skipped_count, errors}. The `city`
    column (present in Apollo exports) is not a lead field and is ignored here;
    only the org carries a city.
    """
    added, skipped, errors = [], [], []
    for rec in records:
        name = (rec.get("name") or "").strip() or None
        firm = (rec.get("firm") or "").strip() or None
        role = (rec.get("role") or "").strip() or None
        tier = (rec.get("tier") or "").strip() or None
        segment = _imp_norm_segment(rec.get("segment"))

        # Resolve organization: explicit org_id, else org/firm name (created if new).
        org_id = None
        if str(rec.get("org_id") or "").isdigit():
            org_id = int(rec["org_id"])
        else:
            org_name = (rec.get("org") or firm or "").strip()
            if org_name:
                org_id = find_or_create_org(conn, org_name, segment, "firm")

        email = _imp_norm_email(rec.get("email"))
        has_email = bool(email) and "@" in email and not is_surrogate_email(email)

        if has_email:
            existing = conn.execute(
                "SELECT id FROM marketing_leads WHERE email = ?", (email,)).fetchone()
            if existing:
                skipped.append(email)
                continue
            store_email, has_real = email, 1
        else:
            if not name:
                errors.append({"email": rec.get("email"), "reason": "no email and no name"})
                continue
            if org_id is None:
                dup = conn.execute(
                    "SELECT id FROM marketing_leads WHERE has_real_email = 0 "
                    "AND lower(trim(name)) = ? AND org_id IS NULL",
                    (name.strip().lower(),),
                ).fetchone()
            else:
                dup = conn.execute(
                    "SELECT id FROM marketing_leads WHERE has_real_email = 0 "
                    "AND lower(trim(name)) = ? AND org_id = ?",
                    (name.strip().lower(), org_id),
                ).fetchone()
            if dup:
                skipped.append(name)
                continue
            store_email, has_real = surrogate_email(name or firm), 0

        token = new_unsubscribe_token()
        conn.execute(
            "INSERT INTO marketing_leads "
            "(email, name, firm, phone, mobile, direct_email, linkedin_url, title, "
            " segment, source, role, tier, org_id, has_real_email, "
            " stage, drip_status, notes, unsubscribe_token) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', 'active', ?, ?)",
            (store_email, name, firm,
             (rec.get("phone") or "").strip() or None,
             (rec.get("mobile") or "").strip() or None,
             (rec.get("direct_email") or "").strip() or None,
             (rec.get("linkedin_url") or rec.get("linkedin") or "").strip() or None,
             (rec.get("title") or "").strip() or None,
             segment, (rec.get("source") or "").strip() or None,
             role, tier, org_id, has_real,
             (rec.get("notes") or "").strip() or None,
             token),
        )
        if role:
            add_role(conn, role)   # keep the dynamic role list growing
        added.append(email or name)
    return {"added": added, "added_count": len(added),
            "skipped": skipped, "skipped_count": len(skipped),
            "errors": errors}


# ── One-call idempotent migrate (also exposed via CLI + admin endpoint) ──────
def migrate(conn=None):
    """Create/upgrade the whole marketing schema and backfill orgs, returning a
    small summary. Safe to run post-deploy — bootstrap() is fully idempotent and
    works reliably when called directly (the app.py boot path can be flaky under
    gunicorn, so this gives an explicit trigger)."""
    own = conn is None
    if own:
        conn = _conn()
    try:
        bootstrap(conn)  # creates tables/columns, seeds, backfills, commits
        def count(sql):
            try:
                return conn.execute(sql).fetchone()[0]
            except Exception:
                return None
        return {
            "ok": True,
            "orgs_total": count("SELECT COUNT(*) FROM marketing_orgs"),
            "roles_total": count("SELECT COUNT(*) FROM marketing_roles"),
            "leads_total": count("SELECT COUNT(*) FROM marketing_leads"),
            "leads_linked_to_org": count("SELECT COUNT(*) FROM marketing_leads WHERE org_id IS NOT NULL"),
            "leads_without_email": count("SELECT COUNT(*) FROM marketing_leads WHERE has_real_email = 0"),
        }
    finally:
        if own:
            conn.close()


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
