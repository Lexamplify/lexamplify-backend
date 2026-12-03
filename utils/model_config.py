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
    return model_chain("CHAT_MODEL", "CHAT_FALLBACKS",
                        "groq/openai/gpt-oss-120b",
                        ["groq/openai/gpt-oss-20b", "groq/qwen/qwen3.6-27b"])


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
