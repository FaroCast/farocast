"""Common interface every embedding provider adapter implements. Mirrors
llm_providers/base.py's shape: framework-free, so it's usable from any
service, and swapping/adding a provider (per ai-engg.md's Horizon 2
requirement) never touches brand-voice-agent's or script-gen-agent's route
logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List


class EmbeddingProviderError(Exception):
    """Raised when a provider call fails after its own retry policy is exhausted."""


class EmbeddingProvider(ABC):
    """Embeds a batch of texts into fixed-size vectors, one provider per
    embedding model. The model actually used must stay consistent between
    ingestion and query time for a given Qdrant collection — see
    shared/rag/qdrant_client.py's payload-stamping convention."""

    default_model: str = ""

    @abstractmethod
    def embed(self, texts: List[str], *, model: str = None) -> List[List[float]]:
        """Return one embedding vector per input text, same order.

        Raises EmbeddingProviderError on failure (auth, rate limit, timeout)
        after exhausting the provider's own retry policy.
        """
        raise NotImplementedError
