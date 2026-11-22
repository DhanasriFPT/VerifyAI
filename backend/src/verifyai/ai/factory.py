from __future__ import annotations

from verifyai.ai.base import AIProvider
from verifyai.ai.mock import MockAIProvider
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
