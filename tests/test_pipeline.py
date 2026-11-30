from types import SimpleNamespace

import pytest

from graphrag.config import ConfigError, Settings
from graphrag.llm import ClaudeClient
from graphrag.pipeline import GraphRAG


class FakeUsage:
    def to_dict(self):
        return {"input_tokens": 1, "output_tokens": 1}


def _response(text="answer [E1]", stop_reason="end_turn", category=None):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        model="claude-opus-5-5",
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category=category) if category else None,
        usage=FakeUsage(),
    )


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def _fake_client(response):
    client = SimpleNamespace(messages=FakeMessages(response))
    client.beta = SimpleNamespace(messages=FakeMessages(response))
    return client


def test_ask_sends_graph_context_and_uses_fallbacks(graph, settings):
    fake = _fake_client(_response())
    rag = GraphRAG(settings, graph=graph, llm=ClaudeClient(settings, client=fake))
    result = rag.ask("Which blood sample is used for HbA1c?")

    assert result.text == "answer [E1]"
    (call,) = fake.beta.messages.calls
    assert call["model"] == "claude-opus-5-5"
    assert call["fallbacks"] == "default"
    assert call["output_config"] == {"effort": "high"}
    assert "Whole blood (EDTA)" in call["messages"][0]["content"]


def test_unsupported_fallback_model_uses_plain_endpoint(graph, settings):
    s = Settings(**{**settings.__dict__, "model": "claude-haiku-5-5"})
    fake = _fake_client(_response())
    GraphRAG(s, graph=graph, llm=ClaudeClient(s, client=fake)).ask("fever")
    assert fake.messages.calls and not fake.beta.messages.calls
    assert "fallbacks" not in fake.messages.calls[0]


def test_refusal_is_reported(graph, settings):
    fake = _fake_client(_response(text="", stop_reason="refusal", category="bio"))
    result = GraphRAG(settings, graph=graph, llm=ClaudeClient(settings, client=fake)).ask("sepsis")
    assert result.answer.refused and "bio" in result.text


def test_no_match_skips_the_model_call(graph, settings):
    fake = _fake_client(_response())
    result = GraphRAG(settings, graph=graph, llm=ClaudeClient(settings, client=fake)).ask("hello")
    assert result.answer is None and not fake.beta.messages.calls


def test_missing_env_values_raise_clear_error(graph, settings):
    s = Settings(**{**settings.__dict__, "api_key": "", "model": ""})
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY, ANTHROPIC_MODEL"):
        GraphRAG(s, graph=graph).ask("fever")
