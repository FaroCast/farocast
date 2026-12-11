"""Common interface every LLM provider adapter implements.

Framework-free (no FastAPI/Django imports) so it's usable from any service
and, per ai-engg.md's "keep provider calls behind a thin interface" rule,
swapping or adding a provider never touches orchestrator-service.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union


@dataclass
class ChatMessage:
    role: str
    content: str

    def as_dict(self) -> Dict[str, str]:
        return {"role": self.role, "content": self.content}


Message = Union[Dict[str, str], ChatMessage]


def normalize_messages(messages: List[Message]) -> List[Dict[str, str]]:
    return [m.as_dict() if isinstance(m, ChatMessage) else m for m in messages]


@dataclass
class ChatResult:
    """A chat completion's text plus the real token usage the provider
    reported for that call, when the provider's SDK exposes it. Usage
    fields are Optional (not 0) because "the provider didn't report this"
    and "the provider reported zero" are different facts; a caller doing
    per-job cost tracking must be able to tell them apart rather than
    silently pricing a call as free."""

    text: str
    model: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None


class LLMProviderError(Exception):
    """Raised when a provider call fails after its own retry policy is exhausted."""


class LLMProvider(ABC):
    """Chat-completion interface shared by every backend. Callers pass
    OpenAI-style {"role": ..., "content": ...} messages and get back the
    completion text plus real token usage, regardless of which
    provider/model is configured."""

    default_model: str = ""

    @abstractmethod
    def chat(self, messages: List[Message], *, model: str = None, **kwargs: Any) -> ChatResult:
        """Send a chat completion request and return its text and usage.

        Raises LLMProviderError on failure (auth, rate limit, timeout) after
        exhausting the provider's own retry policy — callers should not have
        to know which underlying SDK exception type to catch.
        """
        raise NotImplementedError
