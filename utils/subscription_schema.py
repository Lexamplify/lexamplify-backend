"""
utils/subscription_schema.py — idempotent bootstrap for LexAmplify's own
subscription / PayU-mandate / payment records.

These live in the same raw-SQLite / pg_compat-shimmed store the LPMS routes use
(utils.access._conn), keyed by user_id. The authoritative plan state stays on
User.plan / User.plan_status; these tables are the billing ledger + mandate
bookkeeping that drive renewals, invoices and the admin console.

Dialect: uses ONLY the idioms the pg_compat / legacy_sqlite_shim layer already
translates to Postgres (see utils/schema_bootstrap.py) — `INTEGER PRIMARY KEY
AUTOINCREMENT`, `TIMESTAMP DEFAULT CURRENT_TIMESTAMP`, inline `UNIQUE(...)`,
`CREATE INDEX IF NOT EXISTS`. No `datetime('now')`, no `CREATE UNIQUE INDEX`.

Strictly additive: CREATE TABLE IF NOT EXISTS only. Call once at app boot with a
_conn() connection; the caller owns the connection lifecycle.
"""


def bootstrap_subscription_schema(conn) -> None:
    c = conn.cursor()

    # One row per user's current/previous subscription intent + period window.
    c.execute('''
        CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            plan TEXT NOT NULL,
            period TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            amount_inr REAL NOT NULL DEFAULT 0,
            autopay INTEGER NOT NULL DEFAULT 0,
            mandate_id INTEGER,
            current_period_start TEXT,
            current_period_end TEXT,
            cancel_at_period_end INTEGER NOT NULL DEFAULT 0,
            buyer_state_code TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            canceled_at TIMESTAMP
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_subscriptions_status ON subscriptions(status)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_subscriptions_period_end ON subscriptions(current_period_end)')

    # Registered PayU Standing Instructions (UPI AutoPay mandates).
    c.execute('''
        CREATE TABLE IF NOT EXISTS payu_mandates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            subscription_id INTEGER,
            registration_txnid TEXT NOT NULL,
            si_reference TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            amount_inr REAL NOT NULL DEFAULT 0,
            billing_cycle TEXT NOT NULL DEFAULT 'MONTHLY',
            start_date TEXT,
            end_date TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            activated_at TIMESTAMP,
            revoked_at TIMESTAMP,
            raw_callback TEXT,
            UNIQUE(registration_txnid)
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_mandates_user ON payu_mandates(user_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_mandates_status ON payu_mandates(status)')

    # Every payment attempt (registration, renewal debit, or one-time).
    c.execute('''
        CREATE TABLE IF NOT EXISTS payment_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            subscription_id INTEGER,
            mandate_id INTEGER,
            txnid TEXT NOT NULL,
            mihpayid TEXT,
            kind TEXT NOT NULL DEFAULT 'registration',
            amount_inr REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            mode TEXT,
            bank_ref_num TEXT,
            is_autopay INTEGER NOT NULL DEFAULT 0,
            error_message TEXT,
            buyer_state_code TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            raw TEXT,
            UNIQUE(txnid)
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_txn_user ON payment_transactions(user_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_txn_status ON payment_transactions(status)')

    # LexAmplify's OWN invoices to the subscriber (distinct from client-billing
    # invoices in the `invoices` table).
    c.execute('''
        CREATE TABLE IF NOT EXISTS subscription_invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            subscription_id INTEGER,
            transaction_id INTEGER,
            invoice_number TEXT NOT NULL,
            plan TEXT,
            period TEXT,
            amount_inr REAL NOT NULL DEFAULT 0,
            gst_inr REAL NOT NULL DEFAULT 0,
            total_inr REAL NOT NULL DEFAULT 0,
            gst_rate REAL NOT NULL DEFAULT 18,
            currency TEXT NOT NULL DEFAULT 'INR',
            status TEXT NOT NULL DEFAULT 'paid',
            issued_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            pdf_path TEXT,
            period_start TEXT,
            period_end TEXT,
            buyer_state_code TEXT,
            UNIQUE(invoice_number)
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_subinv_user ON subscription_invoices(user_id)')

    # Idempotency / audit for autopay lifecycle jobs (pre-debit notices, charges)
    # so a re-run never double-notifies or double-charges a mandate for a cycle.
    c.execute('''
        CREATE TABLE IF NOT EXISTS autopay_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mandate_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            period_end TEXT,
            status TEXT NOT NULL DEFAULT 'done',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            detail TEXT,
            UNIQUE(mandate_id, kind, period_end)
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_autopay_mandate ON autopay_events(mandate_id)')

    # Admin-set per-customer price overrides (negotiated / enterprise deals). When
    # a row exists for a user, checkout uses these amounts instead of the plan
    # defaults. NULL amount => fall back to the plan's standard price for that period.
    c.execute('''
        CREATE TABLE IF NOT EXISTS user_price_overrides (
            user_id INTEGER PRIMARY KEY,
            monthly_inr REAL,
            annual_inr REAL,
            note TEXT,
            set_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # Anonymous marketing-funnel capture: a row per visitor event (pricing
    # pageview, plan click, checkout intent). Privacy-preserving — we store a
    # client-generated anon id and a salted IP HASH, never the raw IP, and no
    # personal data. user_id is filled only when a real session is present.
    c.execute('''
        CREATE TABLE IF NOT EXISTS visitor_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            visitor_id TEXT,
            event TEXT NOT NULL DEFAULT 'pageview',
            path TEXT,
            referrer TEXT,
            utm_source TEXT,
            utm_medium TEXT,
            utm_campaign TEXT,
            utm_term TEXT,
            utm_content TEXT,
            plan TEXT,
            period TEXT,
            device TEXT,
            user_agent TEXT,
            user_id INTEGER,
            ip_hash TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_visitor_event ON visitor_events(event)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_visitor_vid ON visitor_events(visitor_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_visitor_created ON visitor_events(created_at)')

    conn.commit()

    # Additive column migrations for tables created by an earlier version
    # (place-of-supply state code for GST CGST/SGST vs IGST). Each runs in its
    # own commit so a pre-existing column (which raises) can't poison the rest.
    for table in ("subscriptions", "payment_transactions", "subscription_invoices"):
        try:
            conn.cursor().execute(f"ALTER TABLE {table} ADD COLUMN buyer_state_code TEXT")
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
