"""AI gateway: the only entry point business modules use to call a model.

Responsibilities: call the configured provider, validate output against a Pydantic schema,
enforce the language policy on prose fields and return traceability metadata. It never
persists anything or changes workflow state.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from verifyai.ai.base import AIOutputValidationError, AIProvider, AIRequest, AIResponse
from verifyai.ai.language_policy import PolicyViolation, find_violations

logger = logging.getLogger("verifyai.ai")


class LanguagePolicyError(AIOutputValidationError):
    def __init__(self, violations: list[PolicyViolation]) -> None:
        super().__init__(f"AI output violates language policy: {[v.code for v in violations]}")
        self.violations = violations


@dataclass(frozen=True)
class GatewayResult[T: BaseModel]:
    value: T
    response: AIResponse


class AIGateway:
    def __init__(self, provider: AIProvider) -> None:
        self.provider = provider

    def run[T: BaseModel](
        self,
        request: AIRequest,
        output_model: type[T],
        *,
        prose_fields: tuple[str, ...] = (),
    ) -> GatewayResult[T]:
        if not request.output_schema:
            request = AIRequest(
                task=request.task,
                prompt_version=request.prompt_version,
                instructions=request.instructions,
                structured_input=request.structured_input,
                untrusted_content=request.untrusted_content,
                output_schema=output_model.model_json_schema(),
            )
        response = self.provider.generate(request)
        try:
            value = output_model.model_validate(response.output)
        except ValidationError as exc:
            logger.warning(
                "ai_output_schema_invalid",
                extra={"task": request.task.value, "provider": response.provider},
            )
            raise AIOutputValidationError("AI output did not match the expected schema") from exc

        violations: list[PolicyViolation] = []
        for name in prose_fields:
            text = getattr(value, name, None)
            if isinstance(text, str):
                violations.extend(find_violations(text))
        if violations:
            logger.warning(
                "ai_output_language_policy_violation",
                extra={"task": request.task.value, "codes": sorted({v.code for v in violations})},
            )
            raise LanguagePolicyError(violations)

        logger.info(
            "ai_invocation",
            extra={
                "task": request.task.value,
                "provider": response.provider,
                "model_id": response.model_id,
                "prompt_version": response.prompt_version,
                "input_sha256": response.input_sha256,
                "latency_ms": response.latency_ms,
            },
        )
        return GatewayResult(value=value, response=response)
