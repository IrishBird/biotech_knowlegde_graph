"""Thin wrapper around the Anthropic SDK for the answer-generation step."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import anthropic

from .config import Settings

# Models that accept the server-side `fallbacks` parameter.
FALLBACK_MODELS = {
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-fable-5-1",
    "claude-fable-5-2",
}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class LLMAnswer:
    text: str
    model: str  # the model that actually served the answer
    stop_reason: str | None
    refused: bool = False
    refusal_category: str | None = None
    truncated: bool = False
    usage: dict[str, Any] | None = None


class ClaudeClient:
    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None) -> None:
        settings.require_llm()
        self.settings = settings
        self.client = client or anthropic.Anthropic(api_key=settings.api_key)

    def _fallbacks(self) -> Any | None:
        value = self.settings.fallbacks
        if not value or self.settings.model not in FALLBACK_MODELS:
            return None
        return "default" if value == "default" else [{"model": value}]

    def answer(self, system: str, user_message: str) -> LLMAnswer:
        s = self.settings
        params: dict[str, Any] = {
            "model": s.model,
            "max_tokens": s.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user_message}],
        }
        if s.effort:
            params["output_config"] = {"effort": s.effort}

        fallbacks = self._fallbacks()
        if fallbacks is not None:
            # On a safety decline the API re-runs the request on a fallback model.
            response = self.client.beta.messages.create(
                betas=[FALLBACK_BETA], fallbacks=fallbacks, **params
            )
        else:
            response = self.client.messages.create(**params)

        text = "".join(b.text for b in response.content if b.type == "text")
        refused = response.stop_reason == "refusal"
        details = getattr(response, "stop_details", None)
        return LLMAnswer(
            text=text,
            model=response.model,
            stop_reason=response.stop_reason,
            refused=refused,
            refusal_category=getattr(details, "category", None) if refused and details else None,
            truncated=response.stop_reason == "max_tokens",
            usage=response.usage.to_dict() if response.usage else None,
        )
