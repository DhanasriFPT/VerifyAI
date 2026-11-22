"""Deterministic, offline mock provider for development, tests and demos."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

from verifyai.ai.base import AIError, AIProvider, AIRequest, AIResponse, AITask

MockHandler = Callable[[AIRequest], dict[str, Any]]


class MockAIProvider(AIProvider):
    """Returns outputs from registered per-task handlers. Same input -> same output.

    Later milestones register handlers for classification/extraction backed by labelled
    synthetic fixtures. An unregistered task raises, so nothing is silently fabricated.
    """

    name = "mock"
    model_id = "mock-deterministic-v1"

    def __init__(self, handlers: Mapping[AITask, MockHandler] | None = None) -> None:
        self._handlers: dict[AITask, MockHandler] = dict(handlers or {})

    def register(self, task: AITask, handler: MockHandler) -> None:
        self._handlers[task] = handler

    def generate(self, request: AIRequest) -> AIResponse:
        handler = self._handlers.get(request.task)
        if handler is None:
            raise AIError(f"MockAIProvider has no handler for task '{request.task.value}'")
        start = time.perf_counter()
        output = handler(request)
        return AIResponse(
            output=output,
            provider=self.name,
            model_id=self.model_id,
            prompt_version=request.prompt_version,
            input_sha256=request.input_digest(),
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
        )
