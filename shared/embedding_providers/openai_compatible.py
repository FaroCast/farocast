"""One adapter for every backend that speaks the OpenAI embeddings wire
format: OpenAI itself (text-embedding-3-small/large) and Ollama via its
/v1 compatibility endpoint (nomic-embed-text, bge-large-en-v1.5, etc.) —
covering docs/internal/plan.md's dual local+hosted requirement with one
class parameterized by base_url, mirroring
llm_providers/openai_compatible.py's identical shape.
"""

from __future__ import annotations

from typing import List, Optional

from openai import APIError, APITimeoutError, OpenAI, RateLimitError

from .base import EmbeddingProvider, EmbeddingProviderError


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    def __init__(self, *, base_url: Optional[str], api_key: Optional[str], default_model: str, timeout: float = 60.0):
        # api_key is optional only for a fully local backend (Ollama) that
        # doesn't check it; the OpenAI SDK still requires a non-empty string.
        self._client = OpenAI(base_url=base_url, api_key=api_key or "not-needed", timeout=timeout)
        self.default_model = default_model

    def embed(self, texts: List[str], *, model: str = None) -> List[List[float]]:
        if not texts:
            return []
        try:
            response = self._client.embeddings.create(model=model or self.default_model, input=texts)
        except (APIError, APITimeoutError, RateLimitError) as exc:
            raise EmbeddingProviderError(f"OpenAI-compatible embedding call failed: {exc}") from exc
        # The API guarantees index-ordered results matching input order.
        return [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
