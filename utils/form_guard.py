"""
utils/form_guard.py

Lightweight, dependency-free anti-abuse helpers for PUBLIC forms (the demo
booking form today; reusable for any future public form). These are layered,
mostly-invisible defenses that stop the overwhelming majority of bots without
adding friction for a real advocate:

  - honeypot      : a hidden field no human fills; if filled -> bot
  - timing        : form submitted implausibly fast after render -> bot
  - link spam     : URLs stuffed into name/firm/message -> spam bot
  - disposable    : throwaway/temp email domains -> reject with a real message
  - per-key rate  : the same email / phone, capped independently of IP

Per-IP burst/hour/day limits stay on the Flask-Limiter decorators in the route.
This module adds the identity- and content-based layers the IP limiter can't
see (a bot on rotating IPs still trips the per-email cap, the honeypot and the
timing check). Counters here are in-process (fine for a handful of gunicorn
workers); move the per-key limiter to Redis if you ever run many workers or
need cross-process truth.

None of this is a CAPTCHA. It is the invisible first line. For a hard
guarantee against a determined, well-resourced attacker, add Cloudflare
Turnstile / reCAPTCHA v3 on top (see the demo route docstring) — that needs
site keys and is the one layer that adds a (tiny) bit of friction, so it is
kept optional and off by default.
"""
from __future__ import annotations

import re
import time
import threading
from collections import deque, defaultdict

# --- honeypot ----------------------------------------------------------------
# Field names the frontend renders hidden (off-screen, aria-hidden, tabindex -1).
# A real browser user never sees or fills them; naive bots that fill every
# input will. Keep these names plausible so bots are tempted to fill them.
HONEYPOT_FIELDS = ("company_url", "fax")


def honeypot_tripped(data: dict) -> bool:
    return any((str(data.get(f) or "")).strip() for f in HONEYPOT_FIELDS)


# --- submit timing -----------------------------------------------------------
# The frontend stamps `_ts` (ms since epoch) when the form mounts. A submission
# faster than MIN_FILL_SECONDS is a script, not a person typing name/email/phone.
# `_ts` is client-controlled, so this filters the dumb majority, not a
# determined forger — the other layers cover that one. A missing stamp is NOT
# punished (an old cached page, or a client that stripped it, should still get
# through and be caught by the other layers).
MIN_FILL_SECONDS = 2.5


def timing_suspicious(data: dict) -> bool:
    raw = data.get("_ts")
    if raw in (None, ""):
        return False
    try:
        started = float(raw) / 1000.0
    except (TypeError, ValueError):
        return True  # garbage stamp -> bot
    dt = time.time() - started
    if dt < 0:                       # stamped in the future -> forged clock
        return True
    return dt < MIN_FILL_SECONDS


# --- link / content spam -----------------------------------------------------
_URL_RE = re.compile(
    r"(https?://|www\.|\b[\w-]+\.(?:ru|cn|top|xyz|click|buzz|loan|work|live|online)\b)",
    re.I,
)
_BBCODE_RE = re.compile(r"\[(url|link)[=\]]", re.I)


def link_spam(data: dict) -> bool:
    """A name/firm/city with a URL in it is almost always a bot; a demo request
    free-text with 2+ links or BBCode is spam."""
    for f in ("name", "firm", "practice_area", "city"):
        if _URL_RE.search(str(data.get(f) or "")):
            return True
    msg = str(data.get("message") or "")
    if _BBCODE_RE.search(msg):
        return True
    if len(re.findall(r"https?://", msg, re.I)) >= 2:
        return True
    return False


# --- disposable / throwaway email domains ------------------------------------
# Not exhaustive — the common throwaway providers. A rejected user sees a real,
# friendly message ("please use a work email"), which already matches the form
# label, so this is legit UX, not a silent drop.
DISPOSABLE_DOMAINS = frozenset({
    "mailinator.com", "guerrillamail.com", "guerrillamail.info", "sharklasers.com",
    "grr.la", "10minutemail.com", "10minutemail.net", "tempmail.com", "temp-mail.org",
    "trashmail.com", "yopmail.com", "yopmail.net", "getnada.com", "nada.email",
    "dispostable.com", "maildrop.cc", "fakeinbox.com", "throwawaymail.com",
    "mohmal.com", "mailnesia.com", "tempr.email", "emailondeck.com", "spam4.me",
    "33mail.com", "mintemail.com", "mailcatch.com", "tempmailo.com", "mailtemp.net",
    "burnermail.io", "moakt.com", "inboxkitten.com", "harakirimail.com", "mytemp.email",
    "tmpmail.org", "tmpeml.com", "discard.email", "fake-mail.ml", "temp-inbox.com",
    "maileater.com", "wegwerfmail.de", "spambog.com", "anonbox.net", "einrot.com",
})


def disposable_email(email: str) -> bool:
    dom = (email or "").rsplit("@", 1)[-1].strip().lower()
    return dom in DISPOSABLE_DOMAINS


# --- per-key sliding-window rate limiter (in-process) ------------------------
class KeyRateLimiter:
    """Sliding-window counter keyed by an arbitrary string (email/phone).
    Thread-safe, in-process. NOT cross-worker — see module docstring."""

    def __init__(self, max_hits: int, window_seconds: int):
        self.max_hits = max_hits
        self.window = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if not key:
            return True
        now = time.time()
        cutoff = now - self.window
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= self.max_hits:
                return False
            dq.append(now)
            # Opportunistic memory bound: drop emptied keys if the map grows.
            if len(self._hits) > 5000:
                for k in [k for k, v in self._hits.items() if not v]:
                    self._hits.pop(k, None)
            return True


# Same email or phone: at most 3 demo requests per rolling 24h. This is the
# layer that stops a rotating-IP bot from mail-bombing one victim's address
# with "request received" confirmations (the open-relay risk of a public form
# that emails whatever address it's given).
email_limiter = KeyRateLimiter(max_hits=3, window_seconds=24 * 60 * 60)
phone_limiter = KeyRateLimiter(max_hits=3, window_seconds=24 * 60 * 60)


# --- helpers -----------------------------------------------------------------
def redact_email(email: str) -> str:
    """For logs: 'r****@firm.in' — enough to correlate, not enough to leak."""
    email = (email or "").strip()
    if "@" not in email:
        return "(none)"
    local, _, dom = email.partition("@")
    head = local[:1] if local else ""
    return f"{head}****@{dom}"


def digits_only(s: str) -> str:
    return re.sub(r"\D", "", s or "")
