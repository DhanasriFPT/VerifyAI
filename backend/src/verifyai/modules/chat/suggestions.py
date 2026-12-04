"""Suggested questions per audience. Only questions the assistant can answer today."""

from __future__ import annotations

from verifyai.modules.chat.policy import Audience

HELP = "What can you help with?"
PROMPTS: dict[Audience, tuple[str, ...]] = {
    Audience.CANDIDATE: (
        "What is my BGV status?",
        "Which documents are missing?",
        "What should I do next?",
        "Which corrections were requested?",
    ),
    Audience.HR: (
        "What is the status of this case?",
        "Show pending verification items.",
        "What is the next step?",
        "Summarize the report.",
        "Explain the discrepancies.",
    ),
    Audience.ANALYST: (
        "What is the status of this case?",
        "Which documents are missing?",
        "Suggest manual-review steps.",
        "Summarize the extracted evidence.",
        "Compare entered and extracted information.",
        "Show unresolved discrepancies.",
    ),
    Audience.AUDITOR: (
        "Show the case audit history.",
        "Who changed this status?",
        "What evidence supports this result?",
        "Show AI-generated explanations for this case.",
    ),
    Audience.ADMIN: (
        "What is the status of this case?",
        "Which documents are missing?",
        "What should happen next?",
    ),
}


NO_CASE: dict[Audience, tuple[str, ...]] = {
    Audience.ADMIN: (
        "Show open cases.",
        "Which cases have missing documents?",
        "Which cases are overdue?",
    ),
    Audience.HR: (
        "Show open cases.",
        "Which cases are in AI processing?",
        "Which cases have missing documents?",
        "Which cases are incomplete?",
    ),
    Audience.ANALYST: (
        "Show my open cases.",
        "Which cases need review?",
        "Which cases are overdue?",
    ),
    Audience.AUDITOR: ("Show open cases.", "Which cases are completed?"),
}


def suggestions(audience: Audience, *, has_case: bool) -> list[str]:
    return list(PROMPTS[audience]) if has_case else [*NO_CASE.get(audience, ()), HELP]
