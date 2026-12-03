"""Metering-correctness self-test for utils/llm_client.completion().

Proves the cost-mislabel fix: on an OpenAI-only box (only OPENAI_API_KEY set),
the groq-prefixed chain id "groq/openai/gpt-oss-120b" resolves to "gpt-4o-mini"
inside _one_call, and the ai_events row must record the model ACTUALLY called
("gpt-4o-mini") — not the groq chain id — so token cost is attributed correctly.
"""
import utils.llm_client as llm_client
from utils import ai_events


class _FakeResp:
    status_code = 200
    text = ""

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def test_openai_only_box_records_resolved_model(monkeypatch):
    # OpenAI-only: valid OpenAI key, no Groq key -> _one_call resolves to gpt-4o-mini.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    captured_event = {}
    monkeypatch.setattr(ai_events, "record_ai_event",
                        lambda **kw: captured_event.update(kw))

    sent = {}

    def _fake_post(url, **kwargs):
        sent["url"] = url
        sent["model"] = (kwargs.get("json") or {}).get("model")
        return _FakeResp({
            "choices": [{"message": {"content": "ok", "role": "assistant"},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": 10, "prompt_tokens": 7, "completion_tokens": 3},
            "model": "gpt-4o-mini",
        })

    monkeypatch.setattr(llm_client.requests, "post", _fake_post)

    resp = llm_client.completion(
        model="groq/openai/gpt-oss-120b",
        messages=[{"role": "user", "content": "hi"}],
        _feature="chat", _user_id=42,
    )

    # The provider was actually called with the resolved OpenAI model.
    assert sent["url"] == llm_client.OPENAI_URL
    assert sent["model"] == "gpt-4o-mini"
    assert getattr(resp, "used_model", None) == "gpt-4o-mini"

    # The ai_events row records the model ACTUALLY called, not the groq chain id.
    assert captured_event["model"] == "gpt-4o-mini"
    assert captured_event["model"] != "groq/openai/gpt-oss-120b"
    assert captured_event["provider"] == "openai"

    # The chain primary succeeded, so outcome stays "ok" with no fallback_from
    # (fallback detection keys off the chain id, not the resolved model).
    assert captured_event["outcome"] == "ok"
    assert captured_event["fallback_from"] is None
