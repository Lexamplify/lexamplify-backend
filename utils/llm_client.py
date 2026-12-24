"""
utils/llm_client.py: a small, dependency-light client for Groq's chat API.

Why it exists: the `litellm` package we used before costs about 150 MB of memory just to be imported, and the free Render
plan stops the whole server at 512 MB ("Ran out of memory") while an analysis is running. Groq speaks the same JSON
protocol as OpenAI, so one plain HTTPS call (with the `requests` library the app already loads) does the job.

It keeps the parts of litellm the app relied on: model fallbacks, a per-call timeout, `num_retries` for transient errors,
unsupported parameters silently dropped, and a response object with `.choices[0].message.content`,
`.choices[0].finish_reason` and `.usage.total_tokens`. Errors carry the provider's own text, which the callers read to
find "Please try again in 32s" on a rate limit.
"""
import os
import time

import requests

from utils import circuit_breaker as _cb
from utils import otel as _otel

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"

# OpenAI fallback mapping — when only OPENAI_API_KEY is set, re-route Groq model
# names to OpenAI-compatible ones so existing callers (ai_helper.ask_groq) keep
# working without any change. gpt-4o-mini is the stable, cheap default here.
_OPENAI_MODEL_MAP = {
    "groq/openai/gpt-oss-120b":  "gpt-4o-mini",
    "groq/openai/gpt-oss-20b":   "gpt-4o-mini",
    "groq/qwen/qwen3.6-27b":     "gpt-4o-mini",
}

# Parameters Groq's chat endpoint accepts. Anything else a caller passes (litellm-only options) is dropped.
_ALLOWED = {"temperature", "top_p", "max_tokens", "max_completion_tokens", "stop", "response_format", "reasoning_effort",
            "seed", "frequency_penalty", "presence_penalty", "n", "tools", "tool_choice", "user"}


class LLMError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class RateLimitError(LLMError):
    """HTTP 429 / rate_limit_exceeded. The message contains the provider's own "try again in Ns"."""


class Timeout(LLMError):
    """No answer inside the time limit."""


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getitem__(self, key):
        return self.__dict__[key]

    def get(self, key, default=None):
        return self.__dict__.get(key, default)


def _wrap(data):
    choices = []
    for ch in data.get("choices") or []:
        msg = ch.get("message") or {}
        # Carry tool_calls through (OpenAI shape) so tool-calling callers — the
        # editor agent — can read tc.id / tc.function.name / tc.function.arguments.
        # The original _wrap kept only content/role, which silently dropped every
        # tool call (the model would answer with finish_reason=tool_calls but an
        # empty message).
        _raw_tcs = msg.get("tool_calls") or None
        _tcs = None
        if _raw_tcs:
            _tcs = []
            for _tc in _raw_tcs:
                _fn = _tc.get("function") or {}
                _tcs.append(_Obj(id=_tc.get("id"), type=_tc.get("type", "function"),
                                 function=_Obj(name=_fn.get("name", ""),
                                               arguments=_fn.get("arguments", "") or "")))
        choices.append(_Obj(message=_Obj(content=msg.get("content") or "", role=msg.get("role", "assistant"),
                                         tool_calls=_tcs),
                            finish_reason=ch.get("finish_reason")))
    usage = data.get("usage") or {}
    return _Obj(choices=choices, usage=_Obj(total_tokens=usage.get("total_tokens", 0), prompt_tokens=usage.get("prompt_tokens", 0),
                                            completion_tokens=usage.get("completion_tokens", 0)), model=data.get("model"))


def _model_name(model):
    m = str(model or "")
    return m.split("/", 1)[1] if m.startswith("groq/") else m


def _one_call(model, messages, timeout, params):
    # Prefer Groq when its key is present (free tier is faster for the models
    # the app was built around). Fall back to OpenAI when only OPENAI_API_KEY
    # is configured — same wire protocol, so one `requests.post` works for both.
    groq_key = os.getenv("GROQ_API_KEY", "")
    openai_key = os.getenv("OPENAI_API_KEY", "")
    # Provider order: Groq first (when configured), then OpenAI. If a provider
    # fails on auth / rate-limit / connection, fall through to the next — so a
    # bad or expired GROQ_API_KEY no longer breaks the agent when a valid
    # OPENAI_API_KEY is also set (same wire protocol, one requests.post for both).
    providers = []
    if groq_key:
        providers.append((GROQ_URL, groq_key, _model_name(model)))
    if openai_key:
        base = _model_name(model)
        om = _OPENAI_MODEL_MAP.get(model) or _OPENAI_MODEL_MAP.get(base) or (base if base.startswith(("gpt-", "o1-", "o3-")) else "gpt-4o-mini")
        providers.append((OPENAI_URL, openai_key, om))
    if not providers:
        raise LLMError("No LLM provider configured — set GROQ_API_KEY or OPENAI_API_KEY in backend/.env.", status=401)

    carried = None
    for i, (url, api_key, resolved_model) in enumerate(providers):
        more = i + 1 < len(providers)   # is there another provider to fall through to?
        prov = "groq" if url == GROQ_URL else "openai"
        cb_key = f"ai:{prov}"
        # Circuit breaker (flag-gated, no-op when disabled): skip a provider whose
        # breaker is open so we fail fast / move to the next provider instead of
        # hammering a dead or hard-rate-limited one.
        if not _cb.allow(cb_key):
            carried = LLMError(f"circuit open for {prov}", status=503)
            carried.circuit_open = True   # completion() must not retry-sleep on an open breaker
            if more:
                continue
            raise carried
        body = {"model": resolved_model, "messages": messages}
        body.update({k: v for k, v in params.items() if k in _ALLOWED and v is not None})
        try:
            res = requests.post(url, json=body, headers={"Authorization": f"Bearer {api_key}"}, timeout=(8, max(5.0, float(timeout))))
        except requests.exceptions.Timeout as e:
            _cb.record_failure(cb_key)
            if more:
                carried = Timeout(f"request timed out after {timeout}s"); continue
            raise Timeout(f"request timed out after {timeout}s") from e
        except requests.exceptions.RequestException as e:
            _cb.record_failure(cb_key)
            if more:
                carried = LLMError(f"connection problem: {type(e).__name__}"); continue
            raise LLMError(f"connection problem: {type(e).__name__}") from e
        if res.status_code == 200:
            try:
                obj = _wrap(res.json())
                # Record which provider actually answered so completion() can meter it.
                obj.provider = prov
                # Record the model id ACTUALLY sent to the provider (already resolved
                # above, e.g. gpt-4o-mini on an OpenAI-only box) so _meter can label
                # the ai_events row + cost with the real model, not the groq chain id.
                obj.used_model = resolved_model
                _cb.record_success(cb_key)
                return obj
            except ValueError as e:
                _cb.record_failure(cb_key)      # a 200 we can't parse is a provider-health issue
                raise LLMError("the AI service returned an unreadable answer", status=502) from e
        text = res.text[:600]
        is_rate = res.status_code == 429 or "rate_limit_exceeded" in text
        # Count only provider-health failures toward the breaker: 5xx, 429, auth.
        # A 4xx bad-request (our own malformed call) must NOT trip it.
        if is_rate or res.status_code >= 500 or res.status_code in (401, 403):
            _cb.record_failure(cb_key)
        if more and (res.status_code in (401, 403) or is_rate):
            # bad/expired key or a busy provider — try the next provider instead
            carried = (RateLimitError(f"rate_limit_exceeded: {text}", status=429) if is_rate
                       else LLMError(f"HTTP {res.status_code}: {text}", status=res.status_code))
            continue
        if is_rate:
            raise RateLimitError(f"rate_limit_exceeded: {text}", status=429)
        raise LLMError(f"HTTP {res.status_code}: {text}", status=res.status_code)
    raise carried or LLMError("all LLM providers failed", status=502)


def _meter(resp, chain_model, primary_model, feature, user_id, t0):
    """Best-effort ai_events write for a successful completion. Never raises.

    `chain_model` is the id from the fallback chain (a "groq/..." id) and keys the
    ok/fallback outcome. The `model` field + cost, however, record the model the
    provider ACTUALLY ran (resolved inside _one_call and stamped on `resp.used_model`,
    e.g. gpt-4o-mini on an OpenAI-only box) so telemetry and cost are not mislabelled
    with the groq primary id that was never called.
    """
    try:
        from utils import ai_events
        usage = getattr(resp, "usage", None)
        resolved_model = getattr(resp, "used_model", None) or chain_model
        ai_events.record_ai_event(
            feature=feature or "llm",
            provider=getattr(resp, "provider", None),
            model=resolved_model,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) if usage else 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) if usage else 0,
            total_tokens=getattr(usage, "total_tokens", 0) if usage else 0,
            latency_ms=int((time.time() - t0) * 1000),
            outcome="ok" if chain_model == primary_model else "fallback",
            user_id=user_id,
            fallback_from=None if chain_model == primary_model else primary_model,
        )
    except Exception:
        pass


def _meter_error(primary_model, feature, user_id, t0):
    try:
        from utils import ai_events
        ai_events.record_ai_event(
            feature=feature or "llm", provider=None, model=primary_model,
            latency_ms=int((time.time() - t0) * 1000), outcome="error", user_id=user_id,
        )
    except Exception:
        pass


def completion(model="groq/openai/gpt-oss-120b", messages=None, fallbacks=None, timeout=60,
               num_retries=0, _feature=None, _user_id=None, **params):
    """Same call shape as litellm.completion for what this app uses. Tries `model`, then each fallback in turn.

    `_feature`/`_user_id` are optional metering hints (recorded to ai_events, never sent to the provider).
    """
    messages = messages or []
    models = [model] + list(fallbacks or [])
    primary = models[0]
    first = last = None
    t0 = time.time()
    # One span per logical completion (covers its fallback chain). Metadata only —
    # feature, model, provider, token counts, outcome. No prompt/response text.
    with _otel.span("ai.completion", **{"ai.feature": _feature or "llm", "ai.model.primary": primary}) as _sp:
        for m in models:
            attempts = 1 + max(0, int(num_retries or 0))
            for attempt in range(attempts):
                try:
                    resp = _one_call(m, messages, timeout, params)
                    _meter(resp, m, primary, _feature, _user_id, t0)
                    if _sp is not None:
                        try:
                            usage = getattr(resp, "usage", None)
                            _sp.set_attribute("ai.provider", getattr(resp, "provider", "") or "")
                            _sp.set_attribute("ai.model.used", getattr(resp, "used_model", "") or m)
                            _sp.set_attribute("ai.total_tokens", getattr(usage, "total_tokens", 0) if usage else 0)
                            _sp.set_attribute("ai.outcome", "ok" if m == primary else "fallback")
                        except Exception:
                            pass
                    return resp
                except RateLimitError as e:
                    first, last = first or e, e
                    break                                   # a refused model is not retried: the next model has its own allowance
                except Timeout as e:
                    first, last = first or e, e
                    break                                   # a stuck model is not retried either
                except LLMError as e:
                    first, last = first or e, e
                    if getattr(e, "circuit_open", False):
                        break                               # breaker open — fail fast, don't sleep/retry a short-circuit
                    if e.status and e.status < 500 and e.status != 408:
                        break                               # a bad request or a bad key will not get better by repeating it
                    if attempt + 1 < attempts:
                        time.sleep(min(2.0 * (attempt + 1), 6.0))
        _meter_error(primary, _feature, _user_id, t0)
        if _sp is not None:
            try:
                _sp.set_attribute("ai.outcome", "error")
            except Exception:
                pass
        raise first or LLMError("no model to call")          # the first model's reason is the informative one
