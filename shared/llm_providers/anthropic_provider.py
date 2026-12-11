from __future__ import annotations

from typing import Any, List

import anthropic

from .base import ChatResult, LLMProvider, LLMProviderError, Message, normalize_messages


class AnthropicProvider(LLMProvider):
    default_model = "claude-sonnet-4-5"

    def __init__(self, *, api_key: str, default_model: str = None, timeout: float = 60.0):
        self._client = anthropic.Anthropic(api_key=api_key, timeout=timeout)
        if default_model:
            self.default_model = default_model

    def chat(self, messages: List[Message], *, model: str = None, **kwargs: Any) -> ChatResult:
        normalized = normalize_messages(messages)
        system = "\n".join(m["content"] for m in normalized if m["role"] == "system") or None
        turns = [m for m in normalized if m["role"] != "system"]
        try:
            response = self._client.messages.create(
                model=model or self.default_model,
                system=system,
                messages=turns,
                max_tokens=kwargs.get("max_tokens", 1024),
                temperature=kwargs.get("temperature", 0.7),
                top_p=kwargs.get("top_p", 1.0),
            )
        except anthropic.APIError as exc:
            raise LLMProviderError(f"Anthropic call failed: {exc}") from exc
        return ChatResult(
            text="".join(block.text for block in response.content if block.type == "text"),
            model=response.model,
            prompt_tokens=response.usage.input_tokens if response.usage else None,
            completion_tokens=response.usage.output_tokens if response.usage else None,
        )
