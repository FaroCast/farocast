"""One adapter for every backend that speaks the OpenAI chat-completions
wire format: OpenAI itself, Ollama (via its /v1 compatibility endpoint),
OpenRouter, Groq, and xAI/Grok all expose this shape, so one class
parameterized by base_url covers all five rather than five bespoke files.
"""

from __future__ import annotations

from typing import Any, List, Optional

from openai import APIError, APITimeoutError, OpenAI, RateLimitError

from .base import ChatResult, LLMProvider, LLMProviderError, Message, normalize_messages


class OpenAICompatibleProvider(LLMProvider):
    def __init__(self, *, base_url: Optional[str], api_key: Optional[str], default_model: str, timeout: float = 60.0):
        # api_key is optional only for a fully local backend (Ollama) that
        # doesn't check it; the OpenAI SDK still requires a non-empty string.
        self._client = OpenAI(base_url=base_url, api_key=api_key or "not-needed", timeout=timeout)
        self.default_model = default_model

    def chat(self, messages: List[Message], *, model: str = None, **kwargs: Any) -> ChatResult:
        try:
            response = self._client.chat.completions.create(
                model=model or self.default_model,
                messages=normalize_messages(messages),
                temperature=kwargs.get("temperature", 0.7),
                max_tokens=kwargs.get("max_tokens", 1024),
                top_p=kwargs.get("top_p", 1.0),
                seed=kwargs.get("seed"),
                # Backend-specific options from the routing file, e.g. {"reasoning_effort": "low"} for gpt-oss.
                extra_body=kwargs.get("extra_body") or None,
            )
        except (APIError, APITimeoutError, RateLimitError) as exc:
            raise LLMProviderError(f"OpenAI-compatible provider call failed: {exc}") from exc
        return ChatResult(
            text=response.choices[0].message.content or "",
            model=response.model,
            # A local/self-hosted backend (e.g. Ollama's /v1 shim) doesn't
            # always populate `usage` — leave it unset rather than guessing.
            prompt_tokens=response.usage.prompt_tokens if response.usage else None,
            completion_tokens=response.usage.completion_tokens if response.usage else None,
        )
