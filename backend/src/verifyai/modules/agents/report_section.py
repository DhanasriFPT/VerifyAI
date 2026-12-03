"""The agents' part of the preliminary report (added only when the agents were run for the case)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from verifyai.core.masking import mask_identifiers
from verifyai.modules.agents.domain import AgentStatus, AgentType
from verifyai.modules.agents.models import AgentRun
from verifyai.modules.agents.service import input_digest
from verifyai.modules.cases.models import BgvCase


def _mask(value: Any) -> Any:
    if isinstance(value, str):
        return mask_identifiers(value)
    if isinstance(value, dict):
        return {k: _mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


def ai_analysis(
    db: Session, case: BgvCase, *, total: int, open_count: int, follow_up: int
) -> dict[str, Any] | None:
    run = db.execute(
        select(AgentRun)
        .where(
            AgentRun.case_id == case.id,
            AgentRun.agent_type == AgentType.REPORT.value,
            AgentRun.provisional.is_(False),  # reports use checked values only
        )
        .order_by(AgentRun.analysis_no.desc())
        .limit(1)
    ).scalar_one_or_none()
    if run is None:
        return None
    available = run.status == AgentStatus.COMPLETED.value
    return {
        "available": available,
        "analysis_no": run.analysis_no,
        "analysed_at": run.completed_at.isoformat(),
        # False: the case information changed after the agents ran.
        "current": run.input_digest == input_digest(db, case.id),
        "summary": run.summary,
        "human_review": {
            "status": "AWAITING_DECISIONS" if open_count else "DECISIONS_RECORDED",
            "findings": total,
            "awaiting": open_count,
            "follow_up": follow_up,
            "resolved": total - open_count - follow_up,
        },
        "sections": _mask(run.output) if available else None,
    }
