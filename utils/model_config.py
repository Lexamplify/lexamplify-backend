"""Model names from settings, with a safe fallback chain.

A model name is read from an environment setting (the NAME of the setting is what you configure; its value is never logged).
If the setting is empty, the built-in default is used. Defaults are models the Groq account is known to offer.
"""
from __future__ import annotations

import os


def _split(raw: str) -> list[str]:
    return [m.strip() for m in raw.split(",") if m.strip()]


def model_chain(primary_setting: str, fallbacks_setting: str, default_primary: str, default_fallbacks: list[str]) -> tuple[str, list[str]]:
    """(primary, fallbacks) with empty settings replaced by the defaults and duplicates removed.
    The fallbacks setting is a comma-separated list; set it to a single "-" to turn fallbacks off."""
    primary = (os.getenv(primary_setting) or "").strip() or default_primary
    raw = (os.getenv(fallbacks_setting) or "").strip()
    if raw == "-":
        fallbacks: list[str] = []
    else:
        fallbacks = _split(raw) if raw else list(default_fallbacks)
    chain: list[str] = []
    for m in [primary] + fallbacks:
        if m not in chain:
            chain.append(m)
    return chain[0], chain[1:]


# Research answer model. Defaults are on the account's list (gpt-oss-120b, then gpt-oss-20b).
RESEARCH_PRIMARY_SETTING = "RESEARCH_ANSWER_MODEL"
RESEARCH_FALLBACKS_SETTING = "RESEARCH_ANSWER_FALLBACKS"
RESEARCH_DEFAULT_PRIMARY = "groq/openai/gpt-oss-120b"
RESEARCH_DEFAULT_FALLBACKS = ["groq/openai/gpt-oss-20b"]


def research_models() -> tuple[str, list[str]]:
    return model_chain(RESEARCH_PRIMARY_SETTING, RESEARCH_FALLBACKS_SETTING, RESEARCH_DEFAULT_PRIMARY, RESEARCH_DEFAULT_FALLBACKS)


# Voice typing: turning one spoken sentence into a calendar entry (a small, fast job; the 20b model first).
STT_PARSE_PRIMARY_SETTING = "STT_PARSE_MODEL"
STT_PARSE_FALLBACKS_SETTING = "STT_PARSE_FALLBACKS"
STT_PARSE_DEFAULT_PRIMARY = "groq/openai/gpt-oss-20b"
STT_PARSE_DEFAULT_FALLBACKS = ["groq/openai/gpt-oss-120b"]


def stt_parse_models() -> tuple[str, list[str]]:
    return model_chain(STT_PARSE_PRIMARY_SETTING, STT_PARSE_FALLBACKS_SETTING, STT_PARSE_DEFAULT_PRIMARY, STT_PARSE_DEFAULT_FALLBACKS)


# ---------------------------------------------------------------------------
# Centralized model roles (AI-gateway formalization).
#
# Each getter returns the model id used at the call sites that share that role.
# Defaults are BYTE-IDENTICAL to the values previously hardcoded at those sites,
# so wiring a site to its getter changes nothing until an env override is set.
#
# Two id conventions coexist and must be preserved:
#   * llm_client.completion() callers use the "groq/..."-prefixed ids
#     (llm_client strips the prefix): chat/agent/calendar/argument/conflict/draft.
#   * raw-SDK callers (rag_pipeline, assistant_routes, ai_routes) build their own
#     Groq/OpenAI client and use the provider-native ids ("openai/gpt-oss-120b",
#     "llama-3.1-8b-instant", "gpt-4o-mini") — no "groq/" prefix.
# ---------------------------------------------------------------------------

def _model(setting: str, default: str) -> str:
    """A single model id from env `setting`, else `default`."""
    return (os.getenv(setting) or "").strip() or default


# -- llm_client.completion() paths ("groq/"-prefixed ids) --------------------
def chat_models() -> tuple[str, list[str]]:
    """ai_helper.ask_groq — the general chat/draft helper behind most routes."""
    # NOTE (metering audit): "groq/qwen/qwen3.6-27b" below is SUSPECT. No "3.6"
    # Qwen version and no 27B Qwen size exist in any public Qwen/Groq catalog
    # known here (27B is a Gemma-2 size; Groq's real qwen ids have been
    # qwen-qwq-32b / qwen/qwen3-32b), so this looks like a fabricated id whose
    # _PRICES entry is likewise guessed. It is LEFT IN PLACE only because
    # ai_helper.py's header + inline comments claim this chain was "verified
    # live against this account's actual model catalog" and this audit must not
    # make live API calls to confirm — leaving a genuine, unresolved conflict.
    # If a live `GET /openai/v1/models` shows it is absent, drop it here (the
    # chain degrades safely to gpt-oss-120b -> gpt-oss-20b) and remove its price.
    # Do NOT substitute a new unverified id.
    return model_chain("CHAT_MODEL", "CHAT_FALLBACKS",
                        "groq/openai/gpt-oss-120b",
                        ["groq/openai/gpt-oss-20b", "groq/qwen/qwen3.6-27b"])


def embedding_models() -> tuple[str, str]:
    """rag_pipeline embeddings: (primary, fallback) ids.

    Defaults are BYTE-IDENTICAL to the literals previously hardcoded in
    utils/rag_pipeline.get_embedding(), so routing the two litellm.embedding()
    calls through here changes nothing until an env override is set. Overridable
    via EMBEDDING_MODEL / EMBEDDING_FALLBACK_MODEL. These are litellm model ids
    (keep the provider prefix: litellm uses it to pick Groq vs OpenAI)."""
    return (_model("EMBEDDING_MODEL", "groq/nomic-embed-text-v1.5"),
            _model("EMBEDDING_FALLBACK_MODEL", "openai/text-embedding-3-small"))


def agent_model() -> str:
    return _model("AGENT_MODEL", "groq/openai/gpt-oss-120b")


def calendar_parse_model() -> str:
    return _model("CALENDAR_PARSE_MODEL", "groq/openai/gpt-oss-120b")


def argument_model() -> str:
    return _model("ARGUMENT_MODEL", "groq/openai/gpt-oss-120b")


def conflict_model() -> str:
    return _model("CONFLICT_MODEL", "groq/openai/gpt-oss-120b")


def draft_engine_model() -> str:
    return _model("DRAFT_ENGINE_MODEL", "groq/openai/gpt-oss-120b")


# -- raw-SDK paths (provider-native ids, NO "groq/" prefix) -------------------
def rag_fast_model() -> str:
    """rag_pipeline light calls: intent router, suggested actions, quick answer."""
    return _model("RAG_FAST_MODEL", "llama-3.1-8b-instant")


def rag_smart_model() -> str:
    """rag_pipeline heavy calls: edit, Q&A, simulate, streaming draft, chat."""
    return _model("RAG_SMART_MODEL", "openai/gpt-oss-120b")


def simulate_model() -> str:
    """ai_routes document-simulate stages."""
    return _model("SIMULATE_MODEL", "openai/gpt-oss-120b")


def assistant_fast_model() -> str:
    return _model("ASSISTANT_FAST_MODEL", "llama-3.1-8b-instant")


def assistant_smart_model() -> str:
    return _model("ASSISTANT_SMART_MODEL", "openai/gpt-oss-120b")


def assistant_openai_model() -> str:
    """Used when the box is OpenAI-only (no GROQ_API_KEY)."""
    return _model("ASSISTANT_OPENAI_MODEL", "gpt-4o-mini")


# ---------------------------------------------------------------------------
# Approximate per-model pricing for est_cost_usd on ai_events rows.
# USD per 1,000,000 tokens, (input, output). Estimates only — override the whole
# table with env AI_PRICE_OVERRIDES (JSON: {"model": [in_per_M, out_per_M]}).
# Unknown model -> None (cost left blank rather than guessed).
# ---------------------------------------------------------------------------
_PRICES: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.15, 0.75),
    "openai/gpt-oss-20b":  (0.10, 0.50),
    "qwen/qwen3.6-27b":    (0.10, 0.40),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "gpt-4o-mini":         (0.15, 0.60),
    # Embeddings (input-only; no completion tokens). Keys match the model id as
    # it reaches estimate_cost() — the "groq/" prefix is stripped there, the
    # "openai/" prefix is not. text-embedding-3-small is OpenAI's published
    # $0.02/1M; the nomic figure is an estimate of the same order.
    "nomic-embed-text-v1.5":        (0.02, 0.0),
    "openai/text-embedding-3-small": (0.02, 0.0),
}


def _price_table() -> dict[str, tuple[float, float]]:
    raw = (os.getenv("AI_PRICE_OVERRIDES") or "").strip()
    if not raw:
        return _PRICES
    try:
        import json
        over = json.loads(raw)
        table = dict(_PRICES)
        for k, v in over.items():
            if isinstance(v, (list, tuple)) and len(v) == 2:
                table[str(k)] = (float(v[0]), float(v[1]))
        return table
    except Exception:
        return _PRICES


def estimate_cost(model, prompt_tokens: int, completion_tokens: int):
    """USD estimate for a call, or None if the model has no known price."""
    key = str(model or "").strip()
    if key.startswith("groq/"):
        key = key[len("groq/"):]
    price = _price_table().get(key)
    if not price:
        return None
    try:
        return round((int(prompt_tokens or 0) / 1_000_000.0) * price[0]
                     + (int(completion_tokens or 0) / 1_000_000.0) * price[1], 6)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Credit decrement rule (tokens -> credits) for the firm-scoped credit ledger
# (utils/ai_credits.py). ONE function so the scheme can change in one place:
# today it is a flat token rate; a per-model or per-call-count scheme could
# replace the body without touching the decrement hook in ai_events.
#
# Default: 1 credit per CREDITS_TOKENS_PER_CREDIT tokens (1000 => 1 credit per
# 1,000 tokens). Fractional credits are kept (rounded to 4 dp) so the running
# balance is exact. `model` is accepted for a future per-model weighting but is
# unused by the default flat rule.
# ---------------------------------------------------------------------------
DEFAULT_TOKENS_PER_CREDIT = 1000.0


def tokens_per_credit() -> float:
    """Tokens that equal one credit, from env CREDITS_TOKENS_PER_CREDIT; the
    default (1000) on unset/blank/garbage/<=0."""
    raw = (os.getenv("CREDITS_TOKENS_PER_CREDIT") or "").strip()
    if not raw:
        return DEFAULT_TOKENS_PER_CREDIT
    try:
        val = float(raw)
        return val if val > 0 else DEFAULT_TOKENS_PER_CREDIT
    except (TypeError, ValueError):
        return DEFAULT_TOKENS_PER_CREDIT


def credits_for(model, prompt_tokens: int = 0, completion_tokens: int = 0, total_tokens: int = 0) -> float:
    """Credits a single AI call consumes. Never raises; returns 0.0 on garbage.

    Uses total_tokens when given, else prompt+completion. `model` is reserved for
    a future per-model weighting and is ignored by the default flat rule."""
    try:
        tt = int(total_tokens or 0) or (int(prompt_tokens or 0) + int(completion_tokens or 0))
        if tt <= 0:
            return 0.0
        return round(tt / tokens_per_credit(), 4)
    except Exception:
        return 0.0
