"""
utils/circuit_breaker.py
------------------------
A tiny, dependency-light, in-process circuit breaker for outbound AI-provider
calls, wired into the single egress (utils/llm_client.completion -> _one_call).

Why: when a provider is down or hard rate-limiting, hammering it on every request
just piles up slow failures. A breaker trips after a few consecutive failures and
short-circuits further calls for a cooldown, so the gateway fails FAST and (when a
fallback provider exists) moves on to it immediately.

Flag-gated: OFF unless AI_CIRCUIT_BREAKER_ENABLED=1. When off, allow() is always
True and the recorders are no-ops — identical behaviour to before this module.

States per key (one key per provider, e.g. "ai:groq"):
  closed    -> calls allowed; consecutive failures counted.
  open      -> calls short-circuited until AI_CB_RECOVERY_SECONDS elapses.
  half-open -> after the cooldown, ONE trial call is allowed; success closes the
               breaker, failure re-opens it for another cooldown.

In-process (per gunicorn worker) and thread-safe. Each worker independently stops
hammering a dead provider — which is the goal. Cross-worker sharing is deliberately
out of scope to keep this off the network on a hot path.

Config (all optional):
  AI_CIRCUIT_BREAKER_ENABLED=1     enable (default off)
  AI_CB_FAIL_THRESHOLD=5           consecutive failures before opening
  AI_CB_RECOVERY_SECONDS=30        cooldown before a half-open trial
"""
from __future__ import annotations

import os
import time
import threading

_LOCK = threading.Lock()
# key -> {"fails": int, "opened_at": float|None, "half_open": bool}
_STATE: dict[str, dict] = {}


def _enabled() -> bool:
    return os.getenv("AI_CIRCUIT_BREAKER_ENABLED", "0") == "1"


def _cfg() -> tuple[int, float]:
    try:
        threshold = max(1, int(os.getenv("AI_CB_FAIL_THRESHOLD", "5")))
    except ValueError:
        threshold = 5
    try:
        recovery = max(1.0, float(os.getenv("AI_CB_RECOVERY_SECONDS", "30")))
    except ValueError:
        recovery = 30.0
    return threshold, recovery


def allow(key: str) -> bool:
    """True if a call to `key` may proceed. Opens into a half-open trial once the
    cooldown has elapsed."""
    if not _enabled():
        return True
    _, recovery = _cfg()
    now = time.time()
    with _LOCK:
        st = _STATE.get(key)
        if not st or st.get("opened_at") is None:
            return True                       # closed
        if now - st["opened_at"] >= recovery:
            st["half_open"] = True            # permit one trial call
            return True
        return False                          # open, still cooling down


def record_success(key: str) -> None:
    if not _enabled():
        return
    with _LOCK:
        _STATE[key] = {"fails": 0, "opened_at": None, "half_open": False}


def record_failure(key: str) -> None:
    if not _enabled():
        return
    threshold, _ = _cfg()
    now = time.time()
    with _LOCK:
        st = _STATE.get(key) or {"fails": 0, "opened_at": None, "half_open": False}
        if st.get("half_open"):
            # trial call failed -> re-open immediately for another cooldown
            _STATE[key] = {"fails": st.get("fails", 0) + 1, "opened_at": now, "half_open": False}
            return
        fails = st.get("fails", 0) + 1
        opened_at = now if fails >= threshold else st.get("opened_at")
        _STATE[key] = {"fails": fails, "opened_at": opened_at, "half_open": False}


def state(key: str) -> str:
    """'closed' | 'open' | 'half_open' — for diagnostics/health."""
    with _LOCK:
        st = _STATE.get(key)
        if not st or st.get("opened_at") is None:
            return "closed"
        return "half_open" if st.get("half_open") else "open"


def reset(key: str | None = None) -> None:
    """Clear one breaker, or all (tests)."""
    with _LOCK:
        if key is None:
            _STATE.clear()
        else:
            _STATE.pop(key, None)
