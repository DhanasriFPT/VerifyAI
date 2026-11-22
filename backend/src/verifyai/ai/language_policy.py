"""Language policy for AI-generated prose.

VerifyAI output must stay neutral and preliminary: no pass/fail, fraud, fake/genuine,
rejection, hiring, risk/trust scoring or claims of official verification.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# (code, pattern) - patterns are case-insensitive and word-bounded.
_RULES: tuple[tuple[str, str], ...] = (
    ("PASS_FAIL", r"\b(bgv|check|verification|candidate)\s+(has\s+)?(passed|failed)\b"),
    ("PASS_FAIL", r"\bpass\s*/\s*fail\b"),
    ("FRAUD", r"\bfraud\w*\b"),
    ("FAKE", r"\b(fake|forged|forgery|counterfeit|fabricated)\b"),
    ("GENUINE", r"\b(genuine|authentic|authenticated)\b"),
    ("REJECT", r"\breject(ed|ion|s)?\b"),
    (
        "HIRING",
        r"\b(approved\s+for\s+hire|do\s+not\s+hire|should\s+(not\s+)?(be\s+)?hire[d]?|hiring\s+(decision|recommendation))\b",
    ),
    (
        "RISK_SCORE",
        r"\b(risk\s+score|high[-\s]risk|low[-\s]risk|trust\s*score|trustworth\w*|untrustworth\w*)\b",
    ),
    ("ACCUSATION", r"\b(dishonest\w*|lying|lied|liar|cheat\w*|deceiv\w*|deception)\b"),
    ("OFFICIAL_VERIFICATION", r"(?<!not\s)(?<!un)\b(verified|officially\s+confirmed)\b"),
)

_COMPILED = tuple((code, re.compile(p, re.IGNORECASE)) for code, p in _RULES)


@dataclass(frozen=True)
class PolicyViolation:
    code: str
    match: str


def find_violations(text: str) -> list[PolicyViolation]:
    found: list[PolicyViolation] = []
    for code, pattern in _COMPILED:
        found.extend(PolicyViolation(code, m.group(0)) for m in pattern.finditer(text))
    return found


def is_compliant(text: str) -> bool:
    return not find_violations(text)


# Questions that ask the system to judge the candidate or recommend a hiring outcome. The case
# assistant refuses these before retrieving anything.
_HIRING_QUESTION = re.compile(
    r"\b(hire|hiring|hireable|onboard|recommend\w*|reject\w*|shortlist|risk\w*|trust\w*|"
    r"fraud\w*|fake|forg\w*|genuine|authentic\w*|lie|lied|lying|liar|honest\w*|cheat\w*|"
    r"(pass|passed|fail|failed)\s+(the\s+)?(bgv|background|check|verification)|"
    r"should\s+(we|i)\s+(hire|reject|proceed|trust))\b",
    re.IGNORECASE,
)


def is_judgement_request(question: str) -> bool:
    return bool(_HIRING_QUESTION.search(question))
