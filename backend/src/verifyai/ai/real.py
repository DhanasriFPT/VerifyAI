"""Placeholder for a real (vendor-backed) provider.

Real AI integration is introduced after the core document-processing and verification workflow
is stable. A vendor adapter will subclass :class:`RealAIProvider`, read its credentials from
environment variables, use schema-constrained output, and never receive tools during
extraction/classification. No business module changes are needed to switch providers.
"""

from __future__ import annotations

from verifyai.ai.base import AIProvider, AIProviderNotConfiguredError, AIRequest, AIResponse


class RealAIProvider(AIProvider):
    name = "real"
    model_id = "unconfigured"

    def generate(self, request: AIRequest) -> AIResponse:
        raise AIProviderNotConfiguredError(
            "No real AI provider is configured. Use VERIFYAI_AI_PROVIDER=mock."
        )
