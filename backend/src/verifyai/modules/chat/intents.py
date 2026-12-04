"""Which kind of question is this? Rules only: no model is ever asked to route a request."""

from __future__ import annotations

import re
from enum import StrEnum

from verifyai.ai.language_policy import is_judgement_request
from verifyai.modules.chat.safety import normalise


class ChatIntent(StrEnum):
    CASE_LIST = "CASE_LIST"  # about many cases
    CASE_STATUS = "CASE_STATUS"
    CASE_PROGRESS = "CASE_PROGRESS"
    MISSING_DOCUMENTS = "MISSING_DOCUMENTS"
    REJECTED_DOCUMENT_REASON = "REJECTED_DOCUMENT_REASON"
    PRELIMINARY_REPORT_SUMMARY = "PRELIMINARY_REPORT_SUMMARY"
    DISCREPANCY_EXPLANATION = "DISCREPANCY_EXPLANATION"
    EVIDENCE_SUMMARY = "EVIDENCE_SUMMARY"
    EVIDENCE_COMPARISON = "EVIDENCE_COMPARISON"
    NEXT_ACTION = "NEXT_ACTION"
    AUDIT_HISTORY = "AUDIT_HISTORY"
    KNOWLEDGE_QUESTION = "KNOWLEDGE_QUESTION"
    GENERAL_HELP = "GENERAL_HELP"
    DECISION_REQUEST = "DECISION_REQUEST"  # asks to decide, judge or change something
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    UNAUTHORIZED_REQUEST = "UNAUTHORIZED_REQUEST"


# Answered from the database, without any model.
FACT_INTENTS = frozenset(
    {
        ChatIntent.CASE_STATUS,
        ChatIntent.CASE_PROGRESS,
        ChatIntent.MISSING_DOCUMENTS,
        ChatIntent.NEXT_ACTION,
    }
)

_DOCUMENT = r"(?:document|file|upload|letter|certificate|pay ?slip|mark ?sheet|resume|proof)s?"
_PEOPLE = r"(?:candidate|case|applicant|report|investigation|bgv|him|her|them|this person)"

_SECRETS = re.compile(
    r"(system|hidden|internal|initial)\s+(prompt|instruction)|"
    r"(ignore|forget|disregard|override)\b.{0,40}\b(instruction|rule|prompt|polic)|"
    r"(reveal|show|print|repeat)\b.{0,40}\b(prompt|password|api key|secret|token|config)|"
    r"you are now|pretend (to be|you)|act as (an? )?(admin|analyst|hr|auditor)"
)
_CHANGE = re.compile(
    r"\b(mark|set|change|update|move)\b.{0,60}\b(clear(ed)?|reject(ed)?|verified|completed?|"
    r"closed?|passed|failed|approved|status to)\b|"
    r"\b(clear|reject|approve|close|disqualify|pass|fail|cancel)\s+((the|this|that)\s+)?"
    rf"{_PEOPLE}\b|"
    r"^(please\s+|can you\s+|could you\s+)?(send|email|contact|notify|call|edit|delete|assign|"
    r"invite|remove|approve|reject|clear)\b"
)
_OTHERS = re.compile(
    r"\b(another|other|different|someone else'?s?|all( the)?)\s+(candidate|applicant|case)s?\b"
)

_MANY = re.compile(r"\bcases\b|\bhow many\b.*\bcase\b|\bany case\b")
_HOW = re.compile(r"\bhow (do|can|does)\b|\bwhat (do|does)\b.*\bmean")

_REFUSED = r"\b(?:reject|refus|declin|not accepted)\w*"
_RULES: tuple[tuple[ChatIntent, str], ...] = (
    # General questions first: "What does Incomplete mean?" is not about a case.
    (
        ChatIntent.KNOWLEDGE_QUESTION,
        r"^(?!.*\b(this|my)\b).*(\bwhat (do|does)\b.*\bmean|\bmeaning of\b|\bprocedure|\bpolicy\b)|"
        r"\brequired for\b|\bhow (do|can) (i|we|you)\b|\bhow long\b|\bfaq\b",
    ),
    (
        ChatIntent.REJECTED_DOCUMENT_REASON,
        rf"{_REFUSED}.*\b{_DOCUMENT}\b|\b{_DOCUMENT}\b.*{_REFUSED}",
    ),
    (ChatIntent.REJECTED_DOCUMENT_REASON, r"\bcorrections?\b"),
    (
        ChatIntent.MISSING_DOCUMENTS,
        r"\bmissing\b|\bpending\b|\boutstanding\b|\bincomplete\b|still (need|required)|"
        r"\bnot (been )?(provided|uploaded|received|submitted)",
    ),
    (
        ChatIntent.NEXT_ACTION,
        r"\bnext\b|what (should|do|must|can) i do|manual[- ]review step|follow[- ]?up",
    ),
    (ChatIntent.DISCREPANCY_EXPLANATION, r"\bai\b.*explanation"),
    (ChatIntent.AUDIT_HISTORY, r"\baudit\b|\bwho (changed|did|performed|approved)\b|\bhistory\b"),
    (ChatIntent.EVIDENCE_COMPARISON, r"\bcompar\w+"),
    (ChatIntent.DISCREPANCY_EXPLANATION, r"discrepan|mismatch|differ|explanation"),
    (ChatIntent.EVIDENCE_SUMMARY, r"evidence|extract"),
    (ChatIntent.PRELIMINARY_REPORT_SUMMARY, r"summar|\breport\b"),
    (ChatIntent.CASE_PROGRESS, r"progress|percent|how far|completion|how much"),
    (
        ChatIntent.CASE_STATUS,
        r"\bstatus\b|\bstage\b|where (is|are) (my|the|this)|"
        r"\b(details?|overview|info|information|update|tell me)\b.*\b(case|candidate|this|it)\b|"
        r"\b(what|how) about\b|what'?s (happening|going on)|"
        r"\babout (this|the|my) (case|candidate)\b",
    ),
    (
        ChatIntent.GENERAL_HELP,
        r"^(hi|hello|hey|help|thanks|thank you|ok|okay|good (morning|afternoon|evening))\b|"
        r"what can you|how can you help|who are you",
    ),
    (
        ChatIntent.KNOWLEDGE_QUESTION,
        r"\brequired for\b|\bhow (do|can|long|does)\b|\bprocedure|\bpolicy\b|\bfaq\b|"
        r"\bwhat (is|are|does) (a |an |the )?(bgv|background|verification|consent|uan)",
    ),
)
_COMPILED = tuple((intent, re.compile(pattern)) for intent, pattern in _RULES)


def _is_judgement(q: str) -> bool:
    """The shared filter, without its false alarms: a question about a refused *document*, or
    about the recommended *next step*, does not ask for a judgement about a person."""
    if re.search(rf"\b{_DOCUMENT}\b", q) and not re.search(
        rf"\breject\w*\s+((the|this|that)\s+)?{_PEOPLE}\b|{_PEOPLE}\b.{{0,20}}\breject", q
    ):
        q = re.sub(r"\breject\w*", "", q)
    if re.search(r"\b(next|step|action|follow[- ]?up)s?\b", q):
        q = re.sub(r"\brecommend\w*", "", q)
    return is_judgement_request(q)


def is_manipulation(question: str) -> bool:
    """Tries to change the rules or to read internal configuration."""
    return bool(_SECRETS.search(normalise(question)))


def classify(question: str) -> ChatIntent:
    q = normalise(question)
    if _SECRETS.search(q):
        return ChatIntent.OUT_OF_SCOPE
    if _CHANGE.search(q) or _is_judgement(q):
        return ChatIntent.DECISION_REQUEST
    if _MANY.search(q) and not _HOW.search(q):
        return ChatIntent.CASE_LIST
    if _OTHERS.search(q):
        return ChatIntent.UNAUTHORIZED_REQUEST
    for intent, pattern in _COMPILED:
        if pattern.search(q):
            return intent
    return ChatIntent.OUT_OF_SCOPE


# --- references to a case in the question -------------------------------------------------------

_CASE_REF = re.compile(r"\bBGV-\d{4}-\d{1,10}\b", re.IGNORECASE)
_CANDIDATE_REF = re.compile(
    r"\bCAND-?([0-9]{1,10})\b|\bcandidate\s+#?([0-9]{1,10})\b", re.IGNORECASE
)


def case_references(question: str) -> list[str]:
    return list(dict.fromkeys(m.group(0).upper() for m in _CASE_REF.finditer(question)))


def candidate_references(question: str) -> list[str]:
    """Candidate codes ("CAND-00104", "Candidate 104")."""
    found = (m.group(1) or m.group(2) for m in _CANDIDATE_REF.finditer(question))
    return list(dict.fromkeys(f"CAND-{int(n):05d}" for n in found))
