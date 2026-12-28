"""Build an LLMProvider from a provider name + env-supplied credentials.

Every model route's provider (core/models.yaml) is one of the
keys below; this is the one place that turns that string into a live
client, so adding a provider means adding one branch here, not touching
every service that calls an LLM.
"""

from __future__ import annotations

import os

from .base import LLMProvider

# The vendor SDKs (anthropic, openai, google-genai) take about a second and tens of MB to import, so each provider
# module is imported the first time that provider is built, not when the factory is imported.


def __getattr__(name):
    """`factory.AnthropicProvider` and the like still work (old imports, tests), imported on first use."""
    if name == "AnthropicProvider":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider
    if name == "GeminiProvider":
        from .gemini_provider import GeminiProvider
        return GeminiProvider
    if name == "OpenAICompatibleProvider":
        from .openai_compatible import OpenAICompatibleProvider
        return OpenAICompatibleProvider
    raise AttributeError(name)

_OPENAI_COMPATIBLE_BASE_URLS = {
    "openai": None,  # SDK default (api.openai.com)
    "ollama": os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
    "vllm": os.environ.get("VLLM_BASE_URL", "http://localhost:8000/v1"),
    "lmstudio": os.environ.get("LMSTUDIO_BASE_URL", "http://localhost:1234/v1"),
    "llamacpp": os.environ.get("LLAMACPP_BASE_URL", "http://localhost:8080/v1"),
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "xai": "https://api.x.ai/v1",
}

_OPENAI_COMPATIBLE_DEFAULT_MODELS = {
    "lmstudio": "local-model",
    "llamacpp": "local-model",
    "openai": "gpt-4o",
    "ollama": os.environ.get("OLLAMA_DEFAULT_MODEL", "llama3.1"),
    "vllm": os.environ.get("VLLM_DEFAULT_MODEL", "openai/gpt-oss-20b"),
    "openrouter": "openai/gpt-4o",
    "groq": "llama-3.3-70b-versatile",
    "xai": "grok-4",
}

_OPENAI_COMPATIBLE_API_KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "ollama": None,  # no key needed for a local server
    "lmstudio": None,
    "llamacpp": None,
    "vllm": None,  # optional: VLLM_API_KEY is sent when set (servers started with --api-key need it)
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
    "xai": "XAI_API_KEY",
}


class UnknownProviderError(Exception):
    pass


def _v1(provider_name: str, base_url):
    """Ollama's settings keep its native address (http://host:11434, used to list models); chat goes to /v1."""
    if base_url and provider_name == "ollama" and not base_url.rstrip("/").endswith("/v1"):
        return base_url.rstrip("/") + "/v1"
    return base_url


def get_provider(provider_name: str, *, model_override: str = None, base_url: str = None, api_key: str = None,
                 timeout: float = None) -> LLMProvider:
    """base_url, api_key and timeout come from Farocast settings when given; the environment is the fallback."""
    provider_name = provider_name.lower()

    if provider_name in _OPENAI_COMPATIBLE_BASE_URLS or (base_url and provider_name not in ("anthropic", "gemini")):
        key_env = _OPENAI_COMPATIBLE_API_KEY_ENV.get(provider_name)
        if api_key is None:
            api_key = os.environ.get(key_env) if key_env else None
            if provider_name == "vllm":
                api_key = os.environ.get("VLLM_API_KEY")
            if provider_name == "ollama":
                # Optional: a shared GPU box may put Ollama behind a key-checking proxy.
                api_key = os.environ.get("OLLAMA_API_KEY")
        api_key = api_key or None
        if key_env and not api_key:
            raise UnknownProviderError(f"{key_env} is not set; required for provider '{provider_name}'")
        from .openai_compatible import OpenAICompatibleProvider
        return OpenAICompatibleProvider(
            base_url=_v1(provider_name, base_url) or _OPENAI_COMPATIBLE_BASE_URLS.get(provider_name),
            api_key=api_key,
            default_model=model_override or _OPENAI_COMPATIBLE_DEFAULT_MODELS.get(provider_name),
            timeout=float(timeout or os.environ.get("LLM_TIMEOUT_SECONDS", "60")),
        )

    if provider_name == "anthropic":
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise UnknownProviderError("ANTHROPIC_API_KEY is not set")
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider(api_key=api_key, default_model=model_override)

    if provider_name == "gemini":
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            raise UnknownProviderError("GEMINI_API_KEY (or GOOGLE_API_KEY) is not set")
        from .gemini_provider import GeminiProvider
        return GeminiProvider(api_key=api_key, default_model=model_override)

    raise UnknownProviderError(
        f"Unknown provider '{provider_name}'. Known: "
        f"{sorted(set(_OPENAI_COMPATIBLE_BASE_URLS) | {'anthropic', 'gemini'})}"
    )
