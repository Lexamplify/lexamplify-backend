"""
utils/dead_letter.py
--------------------
A tiny dead-letter record for Celery tasks that fail terminally, so a failed
contract analysis / headnote job is not lost silently — an operator can see what
failed, when, and why. Wired from celery_app.FlaskTask.on_failure.

PRIVACY: records METADATA ONLY — task name, task id, exception type + truncated
message, timestamp. It NEVER stores task args/kwargs, which for these tasks carry
the full contract text (confidential legal content). Same discipline as the
ai_events metering store.

Backing store: a bounded Redis list (reusing the app's Redis via scale_cache) when
available, else a bounded local JSON file. Best-effort: every function swallows all
errors and never raises into a task.

Flag-gated: on by default (AI_DLQ_ENABLED=1); set AI_DLQ_ENABLED=0 to disable.
"""
from __future__ import annotations

import os
import json
import time
import tempfile
import threading

_LOCK = threading.Lock()
_KEY = "lx:dlq"                     # Redis list key
_MAX = 500                          # cap entries in either backend
_FILE = os.path.join(tempfile.gettempdir(), "lexamplify_dead_letter.json")


def _enabled() -> bool:
    return os.getenv("AI_DLQ_ENABLED", "1") == "1"


def _entry(task_name, task_id, exc) -> dict:
    msg = str(exc or "")
    return {
        "task": str(task_name or "")[:200],
        "task_id": str(task_id or "")[:120],
        "error_type": type(exc).__name__ if exc is not None else "",
        "error": msg[:500],
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ts": time.time(),
    }


def record(task_name, task_id, exc) -> None:
    """Record a terminal task failure. Metadata only. Never raises."""
    if not _enabled():
        return
    entry = _entry(task_name, task_id, exc)
    # Prefer Redis (shared across workers); fall back to a local file.
    try:
        from utils import scale_cache
        c = scale_cache._client()      # resolved redis client or None
        if c is not None:
            c.lpush(_KEY, json.dumps(entry))
            c.ltrim(_KEY, 0, _MAX - 1)
            return
    except Exception:
        pass
    try:
        with _LOCK:
            data = []
            if os.path.exists(_FILE):
                try:
                    with open(_FILE, "r", encoding="utf-8") as f:
                        data = json.load(f) or []
                except Exception:
                    data = []
            data.insert(0, entry)
            data = data[:_MAX]
            tmp = f"{_FILE}.tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, _FILE)
    except Exception:
        pass


def recent(limit: int = 50) -> list:
    """Most-recent dead-letter entries (metadata only). Never raises."""
    limit = max(1, min(int(limit or 50), _MAX))
    try:
        from utils import scale_cache
        c = scale_cache._client()
        if c is not None:
            raw = c.lrange(_KEY, 0, limit - 1) or []
            out = []
            for r in raw:
                try:
                    out.append(json.loads(r))
                except Exception:
                    pass
            return out
    except Exception:
        pass
    try:
        with _LOCK:
            if os.path.exists(_FILE):
                with open(_FILE, "r", encoding="utf-8") as f:
                    return (json.load(f) or [])[:limit]
    except Exception:
        pass
    return []
