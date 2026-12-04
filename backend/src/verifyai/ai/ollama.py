"""Optional local model through Ollama (free, runs on your own machine).

Case data must not leave the machine: only a loopback address is accepted unless the operator
explicitly allows another host. Errors never carry request or response text.
"""

from __future__ import annotations

import ipaddress
import json
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from verifyai.ai.base import (
    AIError,
    AIOutputValidationError,
    AIProvider,
    AIProviderNotConfiguredError,
    AIRequest,
    AIResponse,
)

MAX_RESPONSE_BYTES = 200_000


def is_local_url(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class OllamaProvider(AIProvider):
    name = "ollama"

    def __init__(
        self, base_url: str, model: str, *, timeout_seconds: float, max_output_tokens: int,
        max_concurrent: int, transport: httpx.BaseTransport | None = None,
    ) -> None:  # fmt: skip
        self.model_id = model
        self._max_output_tokens = max_output_tokens
        self._slots = threading.BoundedSemaphore(max_concurrent)
        # trust_env=False: a proxy from the environment never sees case data. No redirects.
        self._client = httpx.Client(
            base_url=base_url, timeout=timeout_seconds, trust_env=False, transport=transport
        )

    def generate(self, request: AIRequest) -> AIResponse:
        body = {
            "model": self.model_id,
            "stream": False,
            "format": request.output_schema or "json",
            "options": {"temperature": 0, "num_predict": self._max_output_tokens},
            "messages": [
                {"role": "system", "content": request.instructions},
                {
                    "role": "user",
                    "content": json.dumps(request.structured_input, default=str)
                    + "\n"
                    + (request.untrusted_content or ""),
                },
            ],
        }
        # A busy model is treated like an unavailable one; requests do not pile up.
        if not self._slots.acquire(timeout=1):
            raise AIError("The model is busy")
        start = time.perf_counter()
        try:
            data = self._post(body)
        finally:
            self._slots.release()
        try:
            output = json.loads(data["message"]["content"])
        except (KeyError, TypeError, ValueError) as exc:
            raise AIOutputValidationError("The model did not return JSON") from exc
        if not isinstance(output, dict):
            raise AIOutputValidationError("The model did not return a JSON object")
        usage = {
            k: data[k] for k in ("prompt_eval_count", "eval_count") if isinstance(data.get(k), int)
        }
        return AIResponse(
            output=output, provider=self.name, model_id=self.model_id,
            prompt_version=request.prompt_version, input_sha256=request.input_digest(),
            latency_ms=round((time.perf_counter() - start) * 1000, 3), token_usage=usage or None,
        )  # fmt: skip

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        """One retry, only when no connection could be made (nothing was processed yet)."""
        try:
            try:
                r = self._client.post("/api/chat", json=body)
            except httpx.ConnectError:
                r = self._client.post("/api/chat", json=body)
        except httpx.HTTPError as exc:
            raise AIError(f"The model could not be reached ({type(exc).__name__})") from None
        if r.status_code != 200:
            raise AIError(f"The model answered with status {r.status_code}")
        if len(r.content) > MAX_RESPONSE_BYTES:
            raise AIOutputValidationError("The model answer is too large")
        try:
            data = r.json()
        except ValueError:
            raise AIOutputValidationError("The model answer is not JSON") from None
        if not isinstance(data, dict):
            raise AIOutputValidationError("The model answer is not a JSON object")
        return data

    def health_check(self) -> bool:
        """Whether the server answers and has the model."""
        try:
            r = self._client.get("/api/tags", timeout=3)
            names = {m.get("name") for m in r.json()["models"]} if r.status_code == 200 else set()
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return False
        return self.model_id in names or f"{self.model_id}:latest" in names


def build_ollama(
    *, base_url: str, model: str | None, allow_remote: bool, timeout_seconds: float,
    max_output_tokens: int, max_concurrent: int,
) -> OllamaProvider:  # fmt: skip
    if not model:
        raise AIProviderNotConfiguredError("VERIFYAI_CHAT_OLLAMA_MODEL is not set")
    if not allow_remote and not is_local_url(base_url):
        raise AIProviderNotConfiguredError(
            "VERIFYAI_CHAT_OLLAMA_URL must be on this machine. Set "
            "VERIFYAI_CHAT_OLLAMA_ALLOW_REMOTE=true only for a server you run yourself."
        )
    return OllamaProvider(
        base_url, model, timeout_seconds=timeout_seconds, max_output_tokens=max_output_tokens,
        max_concurrent=max_concurrent,
    )  # fmt: skip
