"""
utils/ai_events.py — per-call AI telemetry (the "thin AI gateway" metering leg).

Captures ONE row per LLM call: who / which feature / provider / model / token
counts / estimated cost / latency / outcome. This is the first token+cost
visibility in the app (the older utils/usage.py only counts "AI actions").

PRIVACY: this records METADATA ONLY — never the prompt text, the completion
text, or any document content. Legal matter is confidential; only counts and
model names are stored. Keep it that way.

Writes are best-effort and NEVER raise into the caller — an AI request must not
500 because metering hiccuped (same contract as utils/usage.py). Gated by the
AI_EVENTS_ENABLED env flag (default on); set it to "0" to disable all writes.

Lives in the main DB via the same shimmed connection the lpms_* tables use
(utils.access._conn), so rows sit alongside the rest of the practice data. The
table is created by the idempotent bootstrap in app.py; ensure_table() is also
safe to call lazily.
"""
from __future__ import annotations

import os
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

import utils.access as _access

_DDL = (
    "CREATE TABLE IF NOT EXISTS ai_events ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  created_at TEXT NOT NULL,"
    "  user_id INTEGER,"
    "  feature TEXT,"
    "  provider TEXT,"
    "  model TEXT,"
    "  prompt_tokens INTEGER,"
    "  completion_tokens INTEGER,"
    "  total_tokens INTEGER,"
    "  est_cost_usd REAL,"
    "  latency_ms INTEGER,"
    "  outcome TEXT,"
    "  fallback_from TEXT,"
    "  request_id TEXT"
    ")"
)
_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_ai_events_created ON ai_events(created_at)",
    "CREATE INDEX IF NOT EXISTS ix_ai_events_user_created ON ai_events(user_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_ai_events_model ON ai_events(model)",
)


def enabled() -> bool:
    return (os.getenv("AI_EVENTS_ENABLED") or "1").strip().lower() not in ("0", "false", "no", "off")


def ensure_table() -> None:
    try:
        conn = _access._conn()
        try:
            conn.execute(_DDL)
            for ix in _INDEXES:
                try:
                    conn.execute(ix)
                except Exception:
                    pass
            try:
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[ai_events] ensure_table failed: {exc}")


def _current_uid():
    """Best-effort signed-in user id; None outside an app/request context."""
    try:
        from utils import tenancy
        return tenancy.current_uid()
    except Exception:
        return None


def _current_request_id():
    try:
        from flask import g
        return getattr(g, "request_id", None)
    except Exception:
        return None


def record_ai_event(
    *,
    feature: str,
    provider: str | None,
    model: str | None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    latency_ms: int = 0,
    outcome: str = "ok",
    user_id=None,
    fallback_from: str | None = None,
    request_id: str | None = None,
    est_cost_usd=None,
) -> None:
    """Append one AI telemetry row. Best-effort — swallows all errors.

    Metadata only: pass token COUNTS, never prompt/response text.
    """
    if not enabled():
        return
    _ai_event_id = None
    try:
        if user_id is None:
            user_id = _current_uid()
        if request_id is None:
            request_id = _current_request_id()
        if est_cost_usd is None:
            try:
                from utils import model_config
                est_cost_usd = model_config.estimate_cost(model, prompt_tokens, completion_tokens)
            except Exception:
                est_cost_usd = None
        conn = _access._conn()
        try:
            cur = conn.execute(
                "INSERT INTO ai_events (created_at, user_id, feature, provider, model, "
                "prompt_tokens, completion_tokens, total_tokens, est_cost_usd, latency_ms, "
                "outcome, fallback_from, request_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    datetime.utcnow().isoformat(),
                    int(user_id) if user_id else None,
                    str(feature)[:60] if feature else None,
                    str(provider)[:20] if provider else None,
                    str(model)[:80] if model else None,
                    int(prompt_tokens or 0),
                    int(completion_tokens or 0),
                    int(total_tokens or 0),
                    float(est_cost_usd) if est_cost_usd is not None else None,
                    int(latency_ms or 0),
                    str(outcome)[:20] if outcome else None,
                    str(fallback_from)[:80] if fallback_from else None,
                    str(request_id)[:64] if request_id else None,
                ),
            )
            try:
                _ai_event_id = cur.lastrowid
            except Exception:
                _ai_event_id = None
            try:
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[ai_events] record failed: {exc}")

    # Credit ledger: mirror this metered call as a signed `consume` row on the
    # firm-scoped ledger (utils/ai_credits.py). This is the SINGLE decrement hook
    # -- llm_client.completion() and the raw-SDK meter() both funnel through here,
    # so every metered call is covered by one place. Best-effort and never raises;
    # a no-op unless CREDITS_ENABLED is on and a firm resolves for the user.
    # METADATA ONLY -- token counts, never prompt/response text. A successful AI
    # call is only charged (outcome ok/fallback); error rows consume nothing.
    if outcome in ("ok", "fallback"):
        try:
            from utils import ai_credits
            ai_credits.record_consumption(
                user_id=user_id,
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                ai_event_id=_ai_event_id,
            )
        except Exception:
            pass
    # Evaluation layer: best-effort Langfuse generation per metered call. This is
    # the SINGLE trace hook — llm_client.completion() and the raw-SDK meter()
    # context manager both funnel here, so every metered call is covered. It is a
    # complete no-op (and never raises) unless LANGFUSE_ENABLED=1 + keys are set
    # and the optional `langfuse` package is installed, so metering behaviour is
    # byte-identical when disabled. METADATA ONLY — counts, never prompt/response.
    try:
        from utils import langfuse_client
        langfuse_client.record_generation(
            feature=feature,
            model=model,
            provider=provider,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            outcome=outcome,
        )
    except Exception:
        pass


@contextmanager
def meter(feature: str, provider: str, model: str, user_id=None):
    """Instrument a raw-SDK LLM call that bypasses llm_client.completion().

    Usage:
        with meter("chat", "groq", model, uid) as m:
            resp = client.chat.completions.create(...)
            u = resp.usage
            m["prompt_tokens"] = u.prompt_tokens
            m["completion_tokens"] = u.completion_tokens
            m["total_tokens"] = u.total_tokens
        # row is written on exit (outcome 'error' if the block raised)

    For a streaming call, accumulate and set the token counts from the final
    usage chunk (request stream_options={"include_usage": True}) before the
    `with` block exits.

    The yielded dict is mutable; fill in token counts (and optionally override
    `model`/`outcome`). Never raises from the metering itself.
    """
    t0 = time.time()
    rec = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "outcome": "ok",
        "fallback_from": None,
        "model": model,
    }
    errored = False
    try:
        yield rec
    except Exception:
        errored = True
        rec["outcome"] = "error"
        raise
    finally:
        try:
            latency_ms = int((time.time() - t0) * 1000)
            tt = rec.get("total_tokens") or ((rec.get("prompt_tokens") or 0) + (rec.get("completion_tokens") or 0))
            record_ai_event(
                feature=feature,
                provider=provider,
                model=rec.get("model") or model,
                prompt_tokens=rec.get("prompt_tokens") or 0,
                completion_tokens=rec.get("completion_tokens") or 0,
                total_tokens=tt,
                latency_ms=latency_ms,
                outcome=rec.get("outcome") or ("error" if errored else "ok"),
                user_id=user_id,
                fallback_from=rec.get("fallback_from"),
            )
        except Exception:
            pass


# ── Read helpers for the admin AI-usage endpoint ──────────────────────────────
def usage_summary(days: int = 30) -> dict:
    """Aggregate ai_events for the admin dashboard. Best-effort; {} on failure."""
    cutoff = (datetime.utcnow() - timedelta(days=int(days))).isoformat()
    out: dict = {"days": int(days), "totals": {}, "by_model": [], "by_day": [], "top_users": []}
    try:
        conn = _access._conn()
        try:
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(total_tokens),0), COALESCE(SUM(est_cost_usd),0), "
                "COALESCE(AVG(latency_ms),0) FROM ai_events WHERE created_at >= ?",
                (cutoff,),
            ).fetchone()
            if row:
                out["totals"] = {
                    "calls": int(row[0] or 0),
                    "total_tokens": int(row[1] or 0),
                    "est_cost_usd": round(float(row[2] or 0), 4),
                    "avg_latency_ms": int(row[3] or 0),
                }
            out["by_model"] = [
                {"model": r[0], "calls": int(r[1] or 0), "total_tokens": int(r[2] or 0),
                 "est_cost_usd": round(float(r[3] or 0), 4)}
                for r in conn.execute(
                    "SELECT model, COUNT(*), COALESCE(SUM(total_tokens),0), COALESCE(SUM(est_cost_usd),0) "
                    "FROM ai_events WHERE created_at >= ? GROUP BY model ORDER BY 3 DESC",
                    (cutoff,),
                ).fetchall()
            ]
            out["by_day"] = [
                {"day": r[0], "calls": int(r[1] or 0), "total_tokens": int(r[2] or 0),
                 "est_cost_usd": round(float(r[3] or 0), 4)}
                for r in conn.execute(
                    "SELECT substr(created_at,1,10) AS d, COUNT(*), COALESCE(SUM(total_tokens),0), "
                    "COALESCE(SUM(est_cost_usd),0) FROM ai_events WHERE created_at >= ? "
                    "GROUP BY d ORDER BY d DESC",
                    (cutoff,),
                ).fetchall()
            ]
            out["top_users"] = [
                {"user_id": r[0], "calls": int(r[1] or 0), "total_tokens": int(r[2] or 0),
                 "est_cost_usd": round(float(r[3] or 0), 4)}
                for r in conn.execute(
                    "SELECT user_id, COUNT(*), COALESCE(SUM(total_tokens),0), COALESCE(SUM(est_cost_usd),0) "
                    "FROM ai_events WHERE created_at >= ? AND user_id IS NOT NULL "
                    "GROUP BY user_id ORDER BY 3 DESC LIMIT 20",
                    (cutoff,),
                ).fetchall()
            ]
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[ai_events] usage_summary failed: {exc}")
    return out
