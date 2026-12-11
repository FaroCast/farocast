"""Build an EmbeddingProvider from a provider name + env-supplied
credentials. Mirrors llm_providers/factory.py's exact shape: adding a
provider means adding one branch here, not touching brand-voice-agent or
script-gen-agent.
"""

from __future__ import annotations

import os

from .base import EmbeddingProvider
from .openai_compatible import OpenAICompatibleEmbeddingProvider

_BASE_URLS = {
    "openai": None,  # SDK default (api.openai.com)
    "ollama": os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
}

_DEFAULT_MODELS = {
    "openai": "text-embedding-3-small",
    "ollama": os.environ.get("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text"),
}

_API_KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "ollama": None,  # no key needed for a local server
}


class UnknownEmbeddingProviderError(Exception):
    pass


def get_embedding_provider(provider_name: str, *, model_override: str = None) -> EmbeddingProvider:
    provider_name = provider_name.lower()

    if provider_name not in _BASE_URLS:
        raise UnknownEmbeddingProviderError(f"Unknown embedding provider '{provider_name}'. Known: {sorted(_BASE_URLS)}")

    key_env = _API_KEY_ENV[provider_name]
    api_key = os.environ.get(key_env) if key_env else None
    if key_env and not api_key:
        raise UnknownEmbeddingProviderError(f"{key_env} is not set; required for embedding provider '{provider_name}'")

    return OpenAICompatibleEmbeddingProvider(
        base_url=_BASE_URLS[provider_name],
        api_key=api_key,
        default_model=model_override or _DEFAULT_MODELS[provider_name],
    )
