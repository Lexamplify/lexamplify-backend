"""
utils/observability.py

Application-level observability for LexAmplify. Today: Sentry (error tracking +
optional performance tracing + release health). Inert until configured — exactly
like the Clerk/Turnstile pattern — so shipping it changes nothing until the env
is set.

TO ENABLE: create a Sentry project (Python/Flask), then set on the box
(/etc/lexamplify/backend.env) and restart:

    SENTRY_DSN=https://<key>@o<org>.ingest.sentry.io/<project>
    SENTRY_ENVIRONMENT=production            # optional (defaults to FLASK_ENV)
    SENTRY_TRACES_SAMPLE_RATE=0.1            # optional; 0 = errors only (no perf cost)
    SENTRY_RELEASE=$(git rev-parse --short HEAD)   # optional; enables release health

PII SAFETY: this is a legal product, so send_default_pii is FALSE and a
before_send scrubber drops the Authorization/Cookie headers and any request
body before the event leaves the process. Do not flip send_default_pii on.
"""
from __future__ import annotations

import os
import re
import logging

# Header/field names scrubbed from every event before it leaves the process.
_SCRUB_HEADERS = {"authorization", "cookie", "set-cookie", "x-csrf-token", "x-workspace-id"}


def _before_send(event, _hint):
    """Belt-and-braces PII scrub (on top of send_default_pii=False)."""
    try:
        req = event.get("request") or {}
        headers = req.get("headers")
        if isinstance(headers, dict):
            for k in list(headers):
                if k.lower() in _SCRUB_HEADERS:
                    headers[k] = "[scrubbed]"
        # Never ship request bodies (could carry client/matter text).
        if "data" in req:
            req["data"] = "[scrubbed]"
        if "cookies" in req:
            req["cookies"] = "[scrubbed]"
    except Exception:
        pass
    return event


def init_sentry(app) -> bool:
    """Initialise Sentry if SENTRY_DSN is set. Returns True if enabled."""
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        app.logger.info("observability: Sentry disabled (no SENTRY_DSN)")
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration
        from sentry_sdk.integrations.logging import LoggingIntegration
    except Exception:
        app.logger.warning("observability: SENTRY_DSN set but sentry-sdk missing")
        return False

    def _rate(name: str) -> float:
        try:
            return max(0.0, min(1.0, float(os.getenv(name, "0") or 0)))
        except ValueError:
            return 0.0

    environment = (os.getenv("SENTRY_ENVIRONMENT") or os.getenv("FLASK_ENV") or "production").strip()
    release = (os.getenv("SENTRY_RELEASE") or os.getenv("GIT_SHA") or "").strip() or None

    init_kwargs = dict(
        dsn=dsn,
        environment=environment,
        release=release,
        integrations=[
            FlaskIntegration(),
            # breadcrumbs from INFO logs; create an issue for ERROR+ logs.
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
        ],
        traces_sample_rate=_rate("SENTRY_TRACES_SAMPLE_RATE"),   # perf/APM (0 = off)
        send_default_pii=False,          # legal product — never auto-attach PII
        before_send=_before_send,
        max_request_body_size="never",
    )
    # Continuous-profiling option: only pass it when actually requested, and never
    # let an installed sentry-sdk that doesn't accept it break app boot (some
    # builds reject `profiles_sample_rate` with "Unknown option"). Default rate is
    # 0 -> the option is omitted entirely, so the common path can never raise.
    _prof = _rate("SENTRY_PROFILES_SAMPLE_RATE")
    if _prof > 0:
        init_kwargs["profiles_sample_rate"] = _prof
    # Boot robustly across sentry-sdk versions. Newer majors (the box ships 3.0.2)
    # reject several options this code passes — not only `profiles_sample_rate` but
    # also `send_default_pii` and `max_request_body_size` — each as
    # TypeError("Unknown option '<name>'"). A single pop only strips the first and
    # the retry re-raises on the next, so Sentry never initialised. Instead, strip
    # whichever option the SDK names and retry (bounded; each pass removes exactly
    # one key). PII stays protected regardless of what gets dropped: `_before_send`
    # scrubs every event and `send_default_pii` already defaults to False upstream.
    _init_ok = False
    for _ in range(len(init_kwargs) + 1):
        try:
            sentry_sdk.init(**init_kwargs)
            _init_ok = True
            break
        except TypeError as _e:
            _m = re.search(r"Unknown option '([^']+)'", str(_e))
            if not _m or _m.group(1) not in init_kwargs:
                app.logger.warning("observability: Sentry init TypeError (%s); leaving Sentry off", _e)
                return False
            _dropped = _m.group(1)
            init_kwargs.pop(_dropped, None)
            app.logger.warning("observability: sentry-sdk rejected %r; dropped it and retrying", _dropped)
        except Exception as _e:  # never let telemetry setup take down app boot
            app.logger.warning("observability: Sentry init failed (%s); leaving Sentry off", _e)
            return False
    if not _init_ok:
        app.logger.warning("observability: Sentry init still failing after stripping unknown options; left off")
        return False
    app.logger.info("observability: Sentry enabled (env=%s release=%s)", environment, release or "-")
    return True
