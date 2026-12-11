from __future__ import annotations

import time
from typing import Any, List

from google import genai
from google.genai.errors import APIError as GenAIAPIError

from .base import ChatResult, LLMProvider, LLMProviderError, Message, normalize_messages


class GeminiProvider(LLMProvider):
    default_model = "gemini-2.5-flash"

    def __init__(self, *, api_key: str, default_model: str = None):
        self._client = genai.Client(api_key=api_key)
        if default_model:
            self.default_model = default_model

    def chat(self, messages: List[Message], *, model: str = None, **kwargs: Any) -> ChatResult:
        normalized = normalize_messages(messages)
        system = "\n".join(m["content"] for m in normalized if m["role"] == "system") or None
        # google-genai's simple generate_content call takes plain text; fold
        # the non-system turns into one prompt (Phase 1 usage here is
        # single-turn generation, not multi-turn chat).
        prompt = "\n\n".join(f"{m['role']}: {m['content']}" for m in normalized if m["role"] != "system")
        resolved_model = model or self.default_model
        try:
            response = self._client.models.generate_content(
                model=resolved_model,
                contents=prompt,
                config={
                    "system_instruction": system,
                    "temperature": kwargs.get("temperature", 0.7),
                    "max_output_tokens": kwargs.get("max_tokens", 1024),
                    "top_p": kwargs.get("top_p", 1.0),
                },
            )
        except GenAIAPIError as exc:
            raise LLMProviderError(f"Gemini call failed: {exc}") from exc
        usage = response.usage_metadata
        return ChatResult(
            text=response.text or "",
            model=resolved_model,
            prompt_tokens=usage.prompt_token_count if usage else None,
            completion_tokens=usage.candidates_token_count if usage else None,
        )

    def analyze_video(self, video_path: str, *, prompt: str, model: str = None) -> str:
        """Native video understanding via Gemini's Files API — not part of
        the LLMProvider ABC's chat()-only contract, since video input isn't
        a cross-provider capability (repurposing-clipping-agent's
        gemini_video_pass.py is the one intentionally non-swappable caller;
        see docs/internal/plan.md §8c). Gemini returns edit-decision text
        (timestamps/reasons), never a rendered file — the actual cut still
        happens in FFmpeg."""
        try:
            uploaded = self._client.files.upload(file=video_path)
            # The Files API processes uploads asynchronously; poll until
            # the file leaves PROCESSING before referencing it below.
            while uploaded.state.name == "PROCESSING":
                time.sleep(2)
                uploaded = self._client.files.get(name=uploaded.name)
            if uploaded.state.name == "FAILED":
                raise LLMProviderError(f"Gemini file upload failed for {video_path}: {uploaded.state}")

            response = self._client.models.generate_content(
                model=model or self.default_model,
                contents=[uploaded, prompt],
            )
        except GenAIAPIError as exc:
            raise LLMProviderError(f"Gemini video analysis failed: {exc}") from exc
        return response.text or ""
