"""
utils/ist_time.py — all billing/subscription timing is in IST (Asia/Kolkata).

Use now_ist() for tz-aware IST, now_ist_naive() for SQLAlchemy naive-DateTime
columns, and today_ist_str() / ist_date_str() for the ISO date strings stored in
the subscription ledger's TEXT date columns.
"""

from datetime import datetime, timedelta

try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:  # pragma: no cover
    IST = None


def now_ist() -> datetime:
    """Timezone-aware current time in IST."""
    if IST is not None:
        return datetime.now(IST)
    return datetime.utcnow() + timedelta(hours=5, minutes=30)


def now_ist_naive() -> datetime:
    """IST wall-clock as a naive datetime (for SQLAlchemy naive DateTime columns)."""
    return now_ist().replace(tzinfo=None)


def today_ist():
    """Current IST date (date object)."""
    return now_ist().date()


def ist_date_str(dt=None) -> str:
    """ISO 'YYYY-MM-DD' in IST (for the ledger's TEXT date columns)."""
    d = dt or now_ist()
    return d.strftime("%Y-%m-%d")


def today_ist_str() -> str:
    return today_ist().strftime("%Y-%m-%d")
