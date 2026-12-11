import pytest

from embedding_providers import UnknownEmbeddingProviderError, get_embedding_provider
from embedding_providers.openai_compatible import OpenAICompatibleEmbeddingProvider


def test_openai_provider_selected_with_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    provider = get_embedding_provider("openai")
    assert isinstance(provider, OpenAICompatibleEmbeddingProvider)
    assert provider.default_model == "text-embedding-3-small"


def test_ollama_provider_needs_no_key(monkeypatch):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    provider = get_embedding_provider("ollama")
    assert isinstance(provider, OpenAICompatibleEmbeddingProvider)


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(UnknownEmbeddingProviderError):
        get_embedding_provider("openai")


def test_unknown_provider_raises():
    with pytest.raises(UnknownEmbeddingProviderError):
        get_embedding_provider("not-a-real-provider")


def test_model_override_respected(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    provider = get_embedding_provider("openai", model_override="text-embedding-3-large")
    assert provider.default_model == "text-embedding-3-large"
