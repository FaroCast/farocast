import pytest

from llm_providers import UnknownProviderError, get_provider
from llm_providers.anthropic_provider import AnthropicProvider
from llm_providers.gemini_provider import GeminiProvider
from llm_providers.openai_compatible import OpenAICompatibleProvider


def test_openai_provider_selected_with_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    provider = get_provider("openai")
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.default_model == "gpt-4o"


def test_ollama_provider_needs_no_key(monkeypatch):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    provider = get_provider("ollama")
    assert isinstance(provider, OpenAICompatibleProvider)


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(UnknownProviderError):
        get_provider("openai")


def test_anthropic_provider_selected(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    provider = get_provider("anthropic")
    assert isinstance(provider, AnthropicProvider)


def test_gemini_provider_selected(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    provider = get_provider("gemini")
    assert isinstance(provider, GeminiProvider)


def test_unknown_provider_raises():
    with pytest.raises(UnknownProviderError):
        get_provider("not-a-real-provider")


def test_vllm_provider_works_without_key_and_sends_key_when_set(monkeypatch):
    monkeypatch.delenv("VLLM_API_KEY", raising=False)
    provider = get_provider("vllm")
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider._client.api_key == "not-needed"

    monkeypatch.setenv("VLLM_API_KEY", "test-key-not-real")
    provider = get_provider("vllm", model_override="openai/gpt-oss-20b")
    assert provider._client.api_key == "test-key-not-real"
    assert provider.default_model == "openai/gpt-oss-20b"


def test_llm_timeout_is_configurable(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "600")
    provider = get_provider("ollama")
    assert provider._client.timeout == 600.0


def test_ollama_sends_key_only_when_set(monkeypatch):
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    assert get_provider("ollama")._client.api_key == "not-needed"
    monkeypatch.setenv("OLLAMA_API_KEY", "proxy-key-not-real")
    assert get_provider("ollama")._client.api_key == "proxy-key-not-real"




def test_factory_import_leaves_vendor_sdks_unloaded():
    """The SDKs are imported when a provider is built, so importing the factory (the Studio API does at start) stays light."""
    import subprocess
    import sys
    code = ("import sys; import llm_providers, llm_providers.factory as f; "
            "print(sorted(m for m in ('anthropic', 'openai', 'google.genai') if m in sys.modules)); "
            "print(f.OpenAICompatibleProvider.__name__)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={**__import__("os").environ, "PYTHONPATH": ":".join(sys.path)}).stdout.split("\n")
    assert out[0] == "[]"
    assert out[1] == "OpenAICompatibleProvider"
