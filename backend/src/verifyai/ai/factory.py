from __future__ import annotations

from verifyai.ai.base import AIProvider
from verifyai.ai.mock import MockAIProvider
from verifyai.ai.ollama import build_ollama
from verifyai.ai.real import RealAIProvider
from verifyai.core.config import Settings


def build_ai_provider(settings: Settings) -> AIProvider:
    """Select the provider from configuration; business code never imports a vendor."""
    if settings.ai_provider == "mock":
        return MockAIProvider()
    if settings.environment == "production":
        # Fail fast at startup rather than on the first document.
        raise RuntimeError("VERIFYAI_AI_PROVIDER=real is not available yet (planned milestone)")
    return RealAIProvider()


def build_chat_provider(settings: Settings) -> AIProvider | None:
    """The model that words chat explanations. None: answers are built by rules only. Separate
    from ``ai_provider``, so switching it on does not change how documents are read."""
    if settings.chat_ai_provider == "rules":
        return None
    return build_ollama(
        base_url=settings.chat_ollama_url, model=settings.chat_ollama_model,
        allow_remote=settings.chat_ollama_allow_remote,
        timeout_seconds=settings.chat_ai_timeout_seconds,
        max_output_tokens=settings.chat_ai_max_output_tokens,
        max_concurrent=settings.chat_ai_max_concurrent,
    )  # fmt: skip
